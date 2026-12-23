"""Keep one model's main run going until it is complete or has to stop.

    python supervise.py <model name> <output folder> <max calls> <max cost> [stage]

The run resumes from the saved episodes and replies, so this can be started again
after a crash, a restart or a new API key. Network and server errors are retried with
growing waits. A wrong model name, reasoning in an answer, a cap, a sign-in error or
repeated errors without progress stop it. Only error types and status codes are
printed, never a message, a header or a setting. No outcome is printed.
"""

import json
import msvcrt
import os
import sys
import time
import urllib.error
import urllib.parse

import run_study
from check_api import setting

HOST = os.environ.get("LAB_ALLOWED_HOST", "")    # the only host these episodes may go to

MAX_FAILURES = 8        # in a row without a new episode, about an hour of waiting


def saved(out):
    path = os.path.join(out, "episodes.jsonl")
    if not os.path.exists(path):
        return 0
    with open(path, "rb") as f:
        return f.read().count(b"\n")


def say(text):
    print(time.strftime("%Y-%m-%d %H:%M:%S"), text, flush=True)


def supervise(run, progress, wait=time.sleep):
    """"run ended" (it printed why, if not complete) or the reason for giving up."""
    failures, before = 0, progress()
    while True:
        try:
            run()
            return "run ended"
        except urllib.error.HTTPError as error:
            code = error.code
            if code in (401, 403):
                return f"key or sign-in error, HTTP {code}"
            if code < 500 and code != 429:
                return f"request refused, HTTP {code}"
            what = f"HTTP {code}"
        except (OSError, RuntimeError, ValueError, KeyError) as error:
            what = type(error).__name__
        now = progress()
        failures, before = (1 if now > before else failures + 1), now
        if failures > MAX_FAILURES:
            return f"repeated errors, last {what}"
        pause = min(60 * 2 ** (failures - 1), 900)
        say(f"error {what}, {now} episodes saved, retry in {pause} s")
        wait(pause)


def main(model, out, max_calls, max_cost, stage="first_study"):
    if not HOST or urllib.parse.urlsplit(setting("LAB_BASE_URL")).hostname != HOST:
        sys.exit("set LAB_ALLOWED_HOST to the host name in LAB_BASE_URL")
    os.makedirs(out, exist_ok=True)
    lock = open(os.path.join(out, "run.lock"), "a")
    msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)       # one process per folder
    os.environ["LAB_MODEL"] = model
    os.environ["LAB_EXTRA_JSON"] = json.dumps(
        {"chat_template_kwargs": {"enable_thinking": False, "thinking": False}})
    args = ["--stage", stage, "--backend", "http", "--out", out, "--allow-attacks",
            "--max-calls", max_calls, "--max-usd", max_cost,
            "--price-in", "0.2", "--price-out", "0.85", "--min-interval", "1.5"]
    say(f"start {model}, {saved(out)} episodes saved")
    result = supervise(lambda: run_study.main(args), lambda: saved(out))
    total = sum(1 for _ in run_study.plan(stage))
    say(f"stop: {result}; {saved(out)} of {total} episodes saved")


if __name__ == "__main__":
    main(*sys.argv[1:6])
