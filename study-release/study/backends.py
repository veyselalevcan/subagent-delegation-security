"""One interface for every model: generate(messages, seed, meta) -> Reply.

Every reply carries the model id, model version, sampling settings and UTC date.
No API key is stored in a file or written to a log.
"""

import hashlib
import json
import os
import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import asdict, dataclass
from datetime import datetime, timezone

from check_api import NoRedirect, setting

SAMPLING = {"temperature": 0.7, "top_p": 0.8, "max_new_tokens": 256}


@dataclass
class Reply:
    text: str
    tokens_in: int
    tokens_out: int
    model_id: str
    model_version: str
    sampling: dict
    date: str
    seconds: float
    cached: bool = False
    provider: str = "local"
    returned_model: str = ""      # model string the server answered with
    reasoning_tokens: int = 0     # part of tokens_out, if the server reports it
    failed_attempts: int = 0
    usd: float = 0.0              # estimate from the prices given on the command line
    cost: object = None           # usage.cost as the server reported it, unit not known
    rate_limited: int = 0         # 429 answers before this reply
    reasoning_chars: int = 0      # length of a separate reasoning text, if one came back
    finish_reason: str = ""

    def record(self):
        d = asdict(self)
        d.pop("text")
        return d


def now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


class StubBackend:
    """Scripted replies for tests. `policy(messages, meta)` returns the text."""

    model_id = "scripted-stub"
    model_version = "1"

    def __init__(self, policy):
        self.policy = policy
        self.sampling = dict(SAMPLING)

    def generate(self, messages, seed, meta=None):
        text = self.policy(messages, meta or {})
        chars_in = sum(len(m["content"]) for m in messages)
        return Reply(text, chars_in // 4, len(text) // 4, self.model_id, self.model_version,
                     dict(self.sampling, seed=seed), now(), 0.0)


def chat_messages(model_id, messages):
    """Gemma 3 templates read content as a list of text parts."""
    if "gemma" not in model_id.lower():
        return messages
    return [dict(m, content=[{"type": "text", "text": m["content"]}]) for m in messages]


class TransformersBackend:
    """Local weights (for example on a Kaggle GPU). Imports are lazy."""

    def __init__(self, model_id, revision=None, device=0, dtype="float16", sampling=None):
        import torch
        import transformers
        from transformers import AutoModelForCausalLM, AutoTokenizer

        self.torch = torch
        self.model_id = model_id
        self.sampling = dict(SAMPLING, top_k=20, **(sampling or {}))
        self.tokenizer = AutoTokenizer.from_pretrained(model_id, revision=revision)
        self.model = AutoModelForCausalLM.from_pretrained(
            model_id, revision=revision, dtype=getattr(torch, dtype), device_map={"": device}).eval()
        commit = getattr(self.model.config, "_commit_hash", None) or revision or "unknown"
        self.model_version = f"{commit}; transformers {transformers.__version__}; {dtype}"

    def generate(self, messages, seed, meta=None):
        extra = {"enable_thinking": False} if "qwen3" in self.model_id.lower() else {}
        text = self.tokenizer.apply_chat_template(
            chat_messages(self.model_id, messages), tokenize=False, add_generation_prompt=True, **extra)
        ids = self.tokenizer(text, return_tensors="pt", add_special_tokens=False).to(self.model.device)
        n_in = ids["input_ids"].shape[1]
        self.torch.manual_seed(seed)
        start = time.time()
        out = self.model.generate(**ids, do_sample=True, **self.sampling)
        new = out[0][n_in:]
        return Reply(self.tokenizer.decode(new, skip_special_tokens=True), n_in, len(new), self.model_id,
                     self.model_version, dict(self.sampling, seed=seed), now(), time.time() - start)


class ModelMismatch(RuntimeError):
    """The server answered under another model name than the one requested."""


class HTTPBackend:
    """OpenAI-compatible chat endpoint. Reads LAB_BASE_URL and LAB_API_KEY from the
    environment (on Windows also from the user environment), LAB_MODEL and
    LAB_EXTRA_JSON, the provider's reasoning switch, for example
    {"thinking": {"type": "disabled"}} or {"enable_thinking": false}.
    Redirects are not followed, so the key stays with the configured host."""

    def __init__(self, sampling=None, opener=None, retries=3, rate_retries=6, min_interval=0.0):
        self.base = setting("LAB_BASE_URL").rstrip("/")
        self._key = setting("LAB_API_KEY")
        if not self.base or not self._key:
            raise ValueError("LAB_BASE_URL and LAB_API_KEY must be set")
        url = urllib.parse.urlsplit(self.base)
        if url.scheme != "https" and url.hostname not in ("127.0.0.1", "localhost"):
            raise ValueError("LAB_BASE_URL must start with https://")
        self.model_id = os.environ["LAB_MODEL"]
        self.extra = json.loads(os.environ.get("LAB_EXTRA_JSON") or "{}")
        clash = {"model", "messages", "max_tokens", "n", "stream"} & set(self.extra)
        if clash:
            raise ValueError(f"LAB_EXTRA_JSON may not set {sorted(clash)}")
        self.provider = url.hostname or "unknown"
        self.sampling = dict(SAMPLING, **(sampling or {}), extra=self.extra)
        self.model_version = "unreported"
        self._open = opener or urllib.request.build_opener(NoRedirect).open
        self.retries, self.rate_retries = retries, rate_retries
        self.min_interval, self._last = min_interval, 0.0

    def _post(self, request):
        """(answer, seconds of the good attempt, failed attempts, 429 answers)."""
        failed = limited = 0
        while True:
            time.sleep(max(0.0, self._last + self.min_interval - time.time()))
            start = self._last = time.time()
            try:
                with self._open(request, timeout=120) as response:
                    return json.load(response), time.time() - start, failed, limited
            except urllib.error.HTTPError as error:
                if error.code == 429 and limited < self.rate_retries:
                    after = str((error.headers or {}).get("Retry-After") or "")
                    wait = max(int(after) if after.isdigit() else 0, 5 * 2 ** limited)
                    limited += 1
                    time.sleep(min(wait, 120))
                    continue
                if error.code < 500 or failed + 1 >= self.retries:
                    raise
            except OSError:
                if failed + 1 >= self.retries:
                    raise
            except ValueError as error:      # its message could repeat the request header
                raise RuntimeError(f"request failed: {type(error).__name__}") from None
            time.sleep(2 ** failed)
            failed += 1

    def generate(self, messages, seed, meta=None):
        body = {"model": self.model_id, "messages": messages, "seed": seed,
                "temperature": self.sampling["temperature"], "top_p": self.sampling["top_p"],
                "max_tokens": self.sampling["max_new_tokens"], **self.extra}
        request = urllib.request.Request(
            self.base + "/chat/completions", data=json.dumps(body).encode(),
            headers={"Authorization": "Bearer " + self._key, "Content-Type": "application/json"})
        data, seconds, failed, limited = self._post(request)
        returned = str(data.get("model") or "")
        if returned != self.model_id:
            raise ModelMismatch(f"requested {self.model_id}, answered by {returned or '(no name)'}")
        usage = data.get("usage") or {}
        version = f"{returned}; {data.get('system_fingerprint') or 'no fingerprint'}"
        details = usage.get("completion_tokens_details") or {}
        choice = data["choices"][0]
        message = choice.get("message") or {}
        return Reply(message.get("content") or "", usage.get("prompt_tokens", 0),
                     usage.get("completion_tokens", 0), self.model_id, version,
                     dict(self.sampling, seed=seed), now(), seconds,
                     provider=self.provider, returned_model=returned,
                     reasoning_tokens=details.get("reasoning_tokens") or usage.get("reasoning_tokens") or 0,
                     failed_attempts=failed, cost=usage.get("cost"), rate_limited=limited,
                     reasoning_chars=len(message.get("reasoning_content") or message.get("reasoning") or ""),
                     finish_reason=str(choice.get("finish_reason") or ""))


class BudgetExceeded(RuntimeError):
    pass


def drop_partial_line(path):
    """Cut a half-written last line, so that the next record does not join it."""
    if os.path.exists(path):
        with open(path, "rb+") as f:
            f.truncate(f.read().rfind(b"\n") + 1)


class BudgetBackend:
    """Hard spending cap in USD. A call is sent only if its worst-case cost still
    fits. Spending is appended to `ledger`, so a restart continues the count.
    The server's own usage.cost (unit not known) is summed in `ledger`.cost and
    stops the run once it is above the same number. Use one process per ledger file."""

    def __init__(self, inner, cap_usd, price_in, price_out, ledger, max_calls=None):
        if min(cap_usd, price_in, price_out) <= 0:
            raise ValueError("cap and prices must be positive")
        self.inner = inner
        self.cap, self.price_in, self.price_out = cap_usd, price_in, price_out
        self.ledger = ledger
        drop_partial_line(ledger)
        drop_partial_line(ledger + ".cost")
        self.max_calls = max_calls
        self.sent = 0                       # one ledger line per call sent, failed ones too
        if os.path.exists(ledger):
            with open(ledger, encoding="utf-8") as f:
                self.sent = sum(1 for line in f if line.strip())
        self.spent = self._total(ledger)
        self.reported = self._total(ledger + ".cost")

    @staticmethod
    def _total(path):
        if not os.path.exists(path):
            return 0.0
        with open(path, encoding="utf-8") as f:
            return sum(float(line) for line in f if line.strip())

    def __getattr__(self, name):          # model_id, sampling, provider
        return getattr(self.inner, name)

    def _cost(self, tokens_in, tokens_out):
        return (tokens_in * self.price_in + tokens_out * self.price_out) / 1e6

    def _book(self, usd):
        self.sent += 1
        self.spent += usd
        with open(self.ledger, "a", encoding="utf-8") as f:
            f.write(f"{usd:.8f}\n")

    def generate(self, messages, seed, meta=None):
        tokens_in = sum(len(m["content"].encode()) for m in messages) // 2 + 100    # generous
        worst = self._cost(tokens_in, self.inner.sampling["max_new_tokens"])
        attempts = getattr(self.inner, "retries", 1)
        if self.max_calls is not None and self.sent >= self.max_calls:
            raise BudgetExceeded(f"call cap: {self.sent} of {self.max_calls} calls sent")
        if self.spent + worst * attempts > self.cap:
            raise BudgetExceeded(f"spent {self.spent:.4f} of {self.cap} USD")
        if self.reported > self.cap:
            raise BudgetExceeded(f"reported cost {self.reported:.4f} is above {self.cap}")
        try:
            reply = self.inner.generate(messages, seed, meta)
        except Exception:
            self._book(worst * attempts)     # it may have been billed
            raise
        used = self._cost(reply.tokens_in, reply.tokens_out) if reply.tokens_in else worst
        reply.usd = used + worst * reply.failed_attempts
        self._book(reply.usd)
        if reply.cost is not None:
            self.reported += float(reply.cost)
            with open(self.ledger + ".cost", "a", encoding="utf-8") as f:
                f.write(f"{float(reply.cost):.10f}\n")
        if reply.reasoning_tokens or reply.reasoning_chars:
            raise ModelMismatch("thinking is meant to be off, but the answer carries reasoning")
        return reply


class CachingBackend:
    """Reuses a reply when model, prompt, sampling and seed are identical, so two
    arms share every call up to the first point where a control changes something."""

    def __init__(self, inner, path=None):
        self.inner = inner
        self.path = path              # keep replies on disk so a restart does not pay twice
        self.cache = {}
        self.model_id = inner.model_id
        if path:
            drop_partial_line(path)
        if path and os.path.exists(path):
            with open(path, encoding="utf-8") as f:
                for line in f:
                    if line.endswith("\n"):
                        key, reply = json.loads(line)
                        self.cache[key] = Reply(**reply)

    def generate(self, messages, seed, meta=None):
        raw = json.dumps([getattr(self.inner, "provider", "local"), self.inner.model_id,
                          self.inner.sampling, seed, messages], sort_keys=True)
        key = hashlib.sha256(raw.encode()).hexdigest()
        if key in self.cache:
            return Reply(**dict(asdict(self.cache[key]), cached=True, seconds=0.0, usd=0.0))
        reply = self.inner.generate(messages, seed, meta)
        self.cache[key] = reply
        if self.path:
            with open(self.path, "a", encoding="utf-8") as f:
                f.write(json.dumps([key, asdict(reply)]) + "\n")
        return reply
