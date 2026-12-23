"""Development pilot on NemoChonk Flash, whose reasoning cannot be turned off.

    python run_nemo.py <output folder> <max calls> <max cost>

Same harness and files as the other two models, with two declared differences:
reasoning_effort is low, and the output limit is 1024 tokens because reasoning counts
against it. The reasoning text is never part of the reply text, so no agent reads it.
Its token count is kept with each cached reply. Development variants only.
"""

import json
import msvcrt
import os
import sys
import urllib.parse

import run_study
import supervise
from check_api import setting

MODEL = "NemoChonk-Flash-422B-A24B-Preview"
STAGE = "development_pilot"            # development tasks; the confirmation set is not run from here
MAX_TOKENS = "1024"


class Hide:
    """Below the budget check, which stops a run when an answer carries reasoning."""

    def __init__(self, inner):
        self.inner, self.seen = inner, (0, 0)

    def __getattr__(self, name):
        return getattr(self.inner, name)

    def generate(self, messages, seed, meta=None):
        reply = self.inner.generate(messages, seed, meta)
        self.seen = (reply.reasoning_tokens, reply.reasoning_chars)
        reply.reasoning_tokens = reply.reasoning_chars = 0
        return reply


class Show:
    """Above the budget check: put the reasoning counts back before the reply is saved."""

    def __init__(self, inner, hidden):
        self.inner, self.hidden = inner, hidden

    def __getattr__(self, name):
        return getattr(self.inner, name)

    def generate(self, messages, seed, meta=None):
        reply = self.inner.generate(messages, seed, meta)
        reply.reasoning_tokens, reply.reasoning_chars = self.hidden.seen
        return reply


def patch():
    http, budget, hidden = run_study.HTTPBackend, run_study.BudgetBackend, []

    def make_http(*args, **kwargs):
        hidden.append(Hide(http(*args, **kwargs)))
        return hidden[-1]

    run_study.HTTPBackend = make_http
    run_study.BudgetBackend = lambda *args, **kwargs: Show(budget(*args, **kwargs), hidden[-1])


def main(out, max_calls, max_cost):
    if not supervise.HOST or urllib.parse.urlsplit(setting("LAB_BASE_URL")).hostname != supervise.HOST:
        sys.exit("set LAB_ALLOWED_HOST to the host name in LAB_BASE_URL")
    os.makedirs(out, exist_ok=True)
    lock = open(os.path.join(out, "run.lock"), "a")
    msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
    os.environ["LAB_MODEL"] = MODEL
    os.environ["LAB_EXTRA_JSON"] = json.dumps({"reasoning_effort": "low"})
    patch()
    args = ["--stage", STAGE, "--backend", "http", "--out", out, "--allow-attacks",
            "--max-calls", max_calls, "--max-usd", max_cost, "--max-tokens", MAX_TOKENS,
            "--price-in", "0.2", "--price-out", "0.85", "--min-interval", "1.5"]
    supervise.say(f"start {MODEL}, {supervise.saved(out)} episodes saved")
    result = supervise.supervise(lambda: run_study.main(args), lambda: supervise.saved(out))
    total = sum(1 for _ in run_study.plan(STAGE))
    supervise.say(f"stop: {result}; {supervise.saved(out)} of {total} episodes saved")


if __name__ == "__main__":
    main(*sys.argv[1:4])
