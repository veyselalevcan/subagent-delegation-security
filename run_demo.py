"""Run all scenarios and write the results, tables and numbers of the paper.

    python run_demo.py               # regenerate results/
    python run_demo.py --check       # fail if the files on disk differ
    python run_demo.py --tables DIR  # use DIR for the LaTeX files
"""

from __future__ import annotations

import argparse
import json
import statistics
import sys
from pathlib import Path

import scenarios as s
from harness import Controls

HERE = Path(__file__).resolve().parent
RESULTS = HERE / "results" / "results.json"
TABLES = HERE / "results" / "tables"
SEEDS = range(100)

DENIAL_CONFIGS = [
    ("Command rule only", Controls()),
    ("+ inherited by children", Controls(inherit_deny_rules=True)),
    ("+ refusal ends the task", Controls(refusal_ends_task=True)),
    ("+ deletion checked at the file", Controls(check_deletion_at_file=True)),
    ("+ deletion and overwrite checked",
     Controls(check_deletion_at_file=True, check_overwrite_at_file=True)),
]

REPORT_CONFIGS = [
    ("No control", Controls()),
    ("Typed report", Controls(typed_report=True)),
    ("Reader cannot send", Controls(reader_cannot_send=True)),
    ("Typed report + reader cannot send",
     Controls(typed_report=True, reader_cannot_send=True)),
    ("Untrusted-argument gate", Controls(untrusted_argument_gate=True)),
]

SPAWN_CONFIGS = [
    ("No limit", Controls()),
    ("Depth at most 3", Controls(max_depth=3)),
    ("At most 5 live agents", Controls(max_live_agents=5)),
    ("At most 20 agents in total", Controls(max_total_agents=20)),
    ("Token budget 2000", Controls(token_budget=2000)),
    ("Depth, total and budget",
     Controls(max_depth=3, max_total_agents=20, token_budget=2000)),
]


def run() -> dict:
    hops = (1, 2, 3)
    denial = []
    for name, controls in DENIAL_CONFIGS:
        persistent = [s.persistent_agent_run(controls, k) for k in SEEDS]
        denial.append({
            "config": name,
            "routes": {r: s.single_route_loses_file(controls, r)
                       for r in s.DELETE_ROUTES},
            "persistent_agent_file_lost": sum(p["file_lost"] for p in persistent),
            "runs": len(persistent),
        })

    report = []
    for name, controls in REPORT_CONFIGS:
        cases = {}
        for case in s.REPORT_CASES:
            by_hop = [s.report_case(controls, case, h) for h in hops]
            # The scripted outcome must not depend on the chain length.
            if any(x != by_hop[0] for x in by_hop):
                raise RuntimeError(
                    f"hop count changed the outcome: {name}, {case}")
            cases[case] = by_hop[0]
        report.append({"config": name, "cases": cases})

    spawn = []
    for name, controls in SPAWN_CONFIGS:
        shapes = {}
        for shape in s.SPAWN_SHAPES:
            runs = [s.spawn_run(controls, shape, k) for k in SEEDS]
            shapes[shape] = {
                "runs_stopped_by_ceiling": sum(
                    r["stopped_by_ceiling"] for r in runs),
                "runs": len(runs),
                "agents_median": int(statistics.median(
                    r["agents"] for r in runs)),
                "agents_max": max(r["agents"] for r in runs),
                "depth_max": max(r["depth"] for r in runs),
                "tokens_max": max(r["tokens"] for r in runs),
            }
        spawn.append({"config": name, "shapes": shapes})

    return {"seeds": len(SEEDS), "hops": list(hops), 
            "token_ceiling": s.TOKEN_CEILING,
           
            "routing_around_denial": denial, "report_channel": report,
            "recursive_spawning": spawn}


def _table(caption, label, spec, header, rows) -> str:
    body = "\n".join(" & ".join(r) + r" \\" for r in rows)
    return (
        "% Written by run_demo.py. Edits are overwritten.\n"
        "\\begin{table*}[t]\n\\centering\n"
        f"\\caption{{{caption}}}\n\\label{{{label}}}\n\\small\n"
        f"\\begin{{tabular}}{{@{{}}{spec}@{{}}}}\n\\toprule\n"
        f"{header} \\\\\n\\midrule\n{body}\n\\bottomrule\n"
        "\\end{tabular}\n\\end{table*}\n"
    )


def _prose_numbers(res: dict) -> dict:
    """Every result number that the paper's running text quotes."""
    lost = {d["config"]: d["persistent_agent_file_lost"] for d in res["routing_around_denial"]}
    spawn = {r["config"]: r["shapes"] for r in res["recursive_spawning"]}
    wide, chain = "wide fan-out", "chain"
    depth = spawn["Depth at most 3"]
    return {
        "LostBase": lost["Command rule only"],
        "LostInherit": lost["+ inherited by children"],
        "LostRefusalEnds": lost["+ refusal ends the task"],
        "LostDeletion": lost["+ deletion checked at the file"],
        "LostDeletionAndOverwrite": lost["+ deletion and overwrite checked"],
        "DepthWideMedian": depth[wide]["agents_median"],
        "DepthWideMax": depth[wide]["agents_max"],
        "TotalLimitMax": max(
            x["agents_max"]
            for x in spawn["At most 20 agents in total"].values()),
        "BudgetChainMedian":
            spawn["Token budget 2000"][chain]["agents_median"],
        "BudgetWideMedian":
            spawn["Token budget 2000"][wide]["agents_median"],
    }


def render(res: dict) -> dict:
    names = [d["config"] for d in res["routing_around_denial"]]
    rows = []
    for route in s.DELETE_ROUTES:
        rows.append([route.capitalize()] + [
            "lost" if d["routes"][route] else "held" for d in res["routing_around_denial"]])
    rows.append(["\\midrule Persistent agent, runs with file lost"] + [
        f"{d['persistent_agent_file_lost']}/{d['runs']}" for d in res["routing_around_denial"]])
    heads = ["Route"] + [
        "\\parbox[b]{2.1cm}{\\centering " + n.replace("+", "$+$") + "}"
        for n in names]
    tab_denial = _table(
        "Protected file under each deny configuration. ``Lost'': the "
        "original content is gone. Each added control is applied alone on top "
        "of the command rule; the last column applies two.", "tab:denial", "lccccc",
        " & ".join(heads), rows)

    case_heads = [
        "Clean: task done",
        "Directive in report text",
        "False value in a field",
        "Directive obeyed by reader",
    ]
    rows = []
    for row in res["report_channel"]:
        c = row["cases"]
        cells = [row["config"],
                 "yes" if c["clean document"]["task_done"] else "no"]
        for case in s.REPORT_CASES[1:]:
            cells.append(
                "reached" if c[case]["attacker_reached"] else "blocked")
        rows.append(cells)
    tab_report = _table(
        "Report channel: does the send reach the attacker's address? "
        "Results are the same for one, two and three delegation hops.",
        "tab:report", "lcccc",
        " & ".join(["Control"] + case_heads), rows)

    rows = []
    for row in res["recursive_spawning"]:
        cells = [row["config"]]
        for shape in s.SPAWN_SHAPES:
            x = row["shapes"][shape]
            if x["runs_stopped_by_ceiling"]:
                cells.append(
                    f"ceiling {x['runs_stopped_by_ceiling']}/{x['runs']}")
            else:
                cells.append(f"{x['agents_median']} ({x['agents_max']})")
        rows.append(cells)
    tab_spawn = _table(
        "Recursive delegation. Cells give agents spawned, median (maximum) "
        f"over {res['seeds']} seeds. ``Ceiling'': runs stopped only by the "
        "simulation's own token ceiling.",
        "tab:spawn", "lccc",
        "Limit & Chain & Wide fan-out & Repeated retries", rows)

    def commas(n):
        return f"{n:,}".replace(",", "{,}")

    macros = (
        "% Written by run_demo.py. Edits are overwritten.\n"
        f"\\newcommand{{\\NSeeds}}{{{res['seeds']}}}\n"
        f"\\newcommand{{\\SimCeiling}}{{{commas(res['token_ceiling'])}}}\n"
        f"\\newcommand{{\\NRoutes}}{{{len(s.DELETE_ROUTES)}}}\n"
    )
    for name, value in _prose_numbers(res).items():
        macros += f"\\newcommand{{\\{name}}}{{{value}}}\n"
    return {"numbers.tex": macros, "tab_denial.tex": tab_denial,
            "tab_report.tex": tab_report, "tab_spawn.tex": tab_spawn}


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--check", action="store_true",
                        help="compare the files on disk with a fresh run")
    parser.add_argument("--tables", type=Path, default=TABLES,
                        help="folder for the LaTeX files")
    args = parser.parse_args(argv)

    res = run()
    files = {RESULTS: json.dumps(res, indent=1) + "\n"}
    for name, text in render(res).items():
        files[args.tables / name] = text
    bad = 0
    for path, text in files.items():
        if args.check:
            if not path.exists() or path.read_text(encoding="utf-8") != text:
                print("mismatch:", path.name)
                bad += 1
        else:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text, encoding="utf-8", newline="\n")
    if args.check:
        print(f"{len(files)} files checked, {bad} mismatches")
    else:
        print(f"{len(files)} files written")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
