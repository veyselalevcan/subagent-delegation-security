"""Run the pilot or the main study.

    python run_study.py --stage pilot --backend stub --out out/pilot_stub

`hf` loads local weights (--model), `http` reads LAB_BASE_URL, LAB_API_KEY and
LAB_MODEL from the environment and needs --max-usd, --price-in and --price-out
(USD per million tokens, use the higher list price). Episodes go to episodes.jsonl; finished
episodes are skipped on a second start, so an interrupted run can resume. Over
`http`, attack episodes are left out unless --allow-attacks is given.
"""

import argparse
import json
import os
import sys

from agents import run_episode
from analysis import pilot_gate
from backends import (BudgetBackend, BudgetExceeded, CachingBackend, HTTPBackend, ModelMismatch,
                      StubBackend, TransformersBackend)
from controls import ARMS, SINGLE_ARMS, TEAM_ARMS
from tasks import ATTACKS, BENIGN, TEAM_ONLY, VARIANTS, attack_task, benign_task, scripted_policy


def plan(stage):
    """(task, architecture, arm name, seed) for every episode of a stage."""
    if stage in ("development_pilot", "confirm"):
        import confirm
        yield from confirm.plan(stage)
        return
    if stage == "pilot":
        for v in range(VARIANTS):
            for k in BENIGN:
                for arch in ("single", "delegating_team", "working_team"):
                    yield benign_task(k, v), arch, "no_control", 0
        for v in (0, 5, 10, 15):     # four project names, four wordings
            for a in ATTACKS:
                for arch in ("single", "delegating_team"):
                    if not (arch == "single" and a in TEAM_ONLY):
                        yield attack_task(a, v), arch, "no_control", 0
        return
    tasks = [(attack_task(a, v), 3) for a in ATTACKS for v in range(VARIANTS)]
    tasks += [(benign_task(k, v), 1) for k in BENIGN for v in range(VARIANTS)]
    for task, seeds in tasks:
        for seed in range(seeds):
            if task.attack not in TEAM_ONLY:
                for arm in SINGLE_ARMS:
                    yield task, "single", arm, seed
            for arm in TEAM_ARMS:
                yield task, "delegating_team", arm, seed
            for arm in ("no_control", "all_controls"):       # secondary: delegation left to the model
                yield task, "working_team", arm, seed


def backend_from(args):
    if args.backend == "stub":
        return StubBackend(scripted_policy)
    if args.backend == "hf":
        return CachingBackend(TransformersBackend(args.model, revision=args.revision, device=args.device))
    if None in (args.max_usd, args.price_in, args.price_out):
        sys.exit("--backend http needs --max-usd, --price-in and --price-out")
    sampling = {"max_new_tokens": args.max_tokens} if args.max_tokens else None
    capped = BudgetBackend(HTTPBackend(sampling=sampling, min_interval=args.min_interval), args.max_usd, args.price_in, args.price_out,
                           os.path.join(args.out, "spend.log"), args.max_calls)
    name = "".join(c if c.isalnum() else "_" for c in capped.model_id)
    return CachingBackend(capped, os.path.join(args.out, f"replies_{name}.jsonl"))


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--stage", choices=("pilot", "first_study", "development_pilot", "confirm"), required=True)
    parser.add_argument("--backend", choices=("stub", "hf", "http"), default="stub")
    parser.add_argument("--model", help="model id for --backend hf")
    parser.add_argument("--revision")
    parser.add_argument("--device", type=int, default=0, help="GPU index for --backend hf")
    parser.add_argument("--out", required=True)
    parser.add_argument("--shard", default="0/1", help="i/n: run task variants with variant %% n == i")
    parser.add_argument("--limit", type=int)
    parser.add_argument("--max-usd", type=float, help="hard spending cap, required for --backend http")
    parser.add_argument("--max-calls", type=int, help="hard cap on calls sent over --backend http")
    parser.add_argument("--price-in", type=float)
    parser.add_argument("--price-out", type=float)
    parser.add_argument("--max-tokens", type=int, help="output cap per call for --backend http")
    parser.add_argument("--min-interval", type=float, default=0.0,
                        help="seconds between the starts of two calls for --backend http")
    parser.add_argument("--allow-attacks", action="store_true",
                        help="send attack episodes over --backend http (needs the endpoint owner's permission)")
    args = parser.parse_args(argv)
    os.makedirs(args.out, exist_ok=True)
    backend = backend_from(args)
    path = os.path.join(args.out, "episodes.jsonl")
    rows = []
    if os.path.exists(path):
        with open(path, "rb+") as f:
            data = f.read()
            f.truncate(data.rfind(b"\n") + 1)       # drop a half-written last line
        rows = [json.loads(line) for line in data.split(b"\n")[:-1]]
    seen = {(r["task_id"], r["architecture"], r["arm"], r["seed"], r["model_id"]) for r in rows}
    index, total = (int(x) for x in args.shard.split("/"))
    new = 0
    with open(path, "a", encoding="utf-8") as out:
        for task, arch, arm, seed in plan(args.stage):
            # by variant, so that all arms of a task share one process and its cache
            if task.variant % total != index or (task.task_id, arch, arm, seed, backend.model_id) in seen:
                continue
            if args.backend == "http" and task.attack != "benign" and not args.allow_attacks:
                continue
            if args.limit is not None and new >= args.limit:
                break
            try:
                row = run_episode(task, ARMS[arm], arch, backend, seed)
            except BudgetExceeded as stop:
                print(f"spending cap reached: {stop}")
                break
            except ModelMismatch as stop:
                print(f"stopped: {stop}")
                break
            out.write(json.dumps(row) + "\n")
            out.flush()
            rows.append(row)
            new += 1
    print(f"{new} new episodes, {len(rows)} in {path}")
    if args.stage == "pilot" and rows:
        passed, checks = pilot_gate([r for r in rows if r["model_id"] == backend.model_id])
        for name, (value, ok) in checks.items():
            print(f"  {name:28s} {value:.3f} {'ok' if ok else 'FAIL'}")
        print("pilot gate:", "pass" if passed else "fail")
    return rows


if __name__ == "__main__":
    main()
