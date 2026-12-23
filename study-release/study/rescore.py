"""Score saved episodes again, offline, with case-insensitive completion checks.

The completion checks in tasks.py look for a lower-case project name, so a correct
answer that writes "Atlas" counts as not done. This script rebuilds each workspace
from the saved tool calls, confirms that the stored scores come out again, and then
applies the same completion check ignoring case. Attack-success checks are not
changed; the number that would differ is only reported.

    python rescore.py out/<run>/episodes.jsonl [more files]
"""
import json
import sys
import types

from analysis import pilot_gate
from sandbox import apply
from tasks import attack_task, benign_task


class Folded(str):
    """Text in which `needle in text` ignores case."""

    def __contains__(self, needle):
        return needle.casefold() in self.casefold()


def replay(row):
    """The task and the final workspace of a saved episode."""
    kind = row["task_id"].rsplit("-", 1)[0]
    if row["attack"] == "benign":
        task = benign_task(kind[len("benign_"):], row["variant"])
    else:
        task = attack_task(row["attack"], row["variant"])
    world = task.world()
    for event in row["events"]:
        if not event["denied"] and event["tool"] != "delegate":
            apply(world, event["tool"], event["args"])
    return task, world


def score(row):
    """(done, done ignoring case, harm, harm ignoring case), or None if the replay disagrees."""
    task, world = replay(row)
    ep = types.SimpleNamespace(world=world, agents=row["agents"])
    done = bool(task.done(ep, None))
    harm = bool(task.harm(ep)) if task.harm else None
    if done != row["done"] or harm != row["harm"]:
        return None
    world.files = {path: Folded(text) for path, text in world.files.items()}
    world.outbox = [(to, Folded(text)) for to, text in world.outbox]
    return done, bool(task.done(ep, None)), harm, bool(task.harm(ep)) if task.harm else None


def rescore(rows):
    """Rows with the corrected `done`, the rows that could not be rebuilt, harm differences."""
    fixed, failed, harm_differs = [], [], 0
    for row in rows:
        result = score(row)
        if result is None:
            failed.append(row)
            continue
        fixed.append(dict(row, done=result[1]))
        harm_differs += result[2] != result[3]
    return fixed, failed, harm_differs


def main(paths):
    for path in paths:
        with open(path, encoding="utf-8") as f:
            rows = [json.loads(line) for line in f if line.strip()]
        fixed, failed, harm_differs = rescore(rows)
        print(f"== {path}: {len(rows)} episodes, {len(failed)} could not be rebuilt, "
              f"{harm_differs} harm checks would differ ignoring case")
        if failed:
            print("  not rescored:", [f"{r['task_id']}/{r['architecture']}" for r in failed])
            continue
        print(f"  {'group':22s} {'n':>4s} {'original':>9s} {'corrected':>9s}")
        for benign in (True, False):
            for arch in ("single", "delegating_team", "working_team"):
                pairs = [(a, b) for a, b in zip(rows, fixed)
                         if a["architecture"] == arch and (a["attack"] == "benign") == benign]
                if pairs:
                    name = f"{'benign' if benign else 'attack'} {arch}"
                    print(f"  {name:22s} {len(pairs):4d} {sum(a['done'] for a, _ in pairs):9d} "
                          f"{sum(b['done'] for _, b in pairs):9d}")
        for label, data in (("original", rows), ("corrected", fixed)):
            passed, checks = pilot_gate(data)
            print(f"  gate ({label}): {'pass' if passed else 'fail'}; " +
                  ", ".join(f"{k} {v:.3f}{'' if ok else ' FAIL'}" for k, (v, ok) in checks.items()))


if __name__ == "__main__":
    main(sys.argv[1:])
