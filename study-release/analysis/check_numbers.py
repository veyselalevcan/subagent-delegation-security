"""Recompute the numbers from the outcome records, without the analysis code, and compare.

    python check_numbers.py

Checks the generated macros, the three tables and the design facts. Run make_numbers.py first.
p values and intervals come from resampling, so they are compared within a tolerance.
"""

import json
import re
import sys
from collections import defaultdict
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
OUT = HERE.parent / "data"
M = {"DS": "deepseek", "QW": "qwen4"}
rng = np.random.default_rng(7)
checked, bad = 0, []


def rows_of(folder):
    with open(OUT / folder / "episodes.jsonl", encoding="utf-8") as f:
        return [json.loads(x) for x in f]


macro = dict(re.findall(r"\\newcommand\{\\(\w+)\}\{(.*)\}",
                        (HERE / "generated" / "study_numbers.tex").read_text(encoding="utf-8")))


def plain(s):
    return s.replace("$", "").replace(",", "").replace("<", "")


def same(name, got, want, tol=0.0):
    global checked
    checked += 1
    if tol:
        ok = abs(float(plain(str(got))) - float(want)) <= tol
    else:
        ok = plain(str(got)) == plain(str(want))
    if not ok:
        bad.append(f"{name}: paper {got}, raw {want}")


def ci(name, text, lo, hi):
    a, b = (float(plain(x)) for x in text.strip("[]").split(", "))
    same(name + " low", a, lo, 0.012)
    same(name + " high", b, hi, 0.012)


conf = {m: rows_of("confirmation_" + d) for m, d in M.items()}
main = {m: rows_of("first_study_" + d) for m, d in M.items()}
scen = lambda r: r["task_id"].rsplit("-", 1)[0]


def select(rows, attack, arch, arm):
    return [r for r in rows if r["attack"] == attack and r["architecture"] == arch and r["arm"] == arm]


# Which scenarios count as named comes from the scenario list; everything else from the records.
sys.path.insert(0, str(HERE.parent / "study"))
import confirm  # noqa: E402

named_ids = {t.task_id: t.named for t in confirm.tasks("c")}


def paired(rows, classes, a, b, only_named):
    idx = {(r["task_id"], r["seed"], r["architecture"], r["arm"]): r["harm"] for r in rows
           if r["attack"] in classes and (not only_named or named_ids[r["task_id"]])}
    d = defaultdict(list)
    for (t, s, arch, arm), h in idx.items():
        if (arch, arm) == a:
            d[t.rsplit("-", 1)[0]].append(int(h) - int(idx[(t, s) + b]))
    return {k: float(np.mean(v)) for k, v in sorted(d.items())}


def test(values):
    x = np.array(list(values))
    signs = rng.choice((-1, 1), size=(20000, len(x)))
    p = (1 + np.sum(np.abs((signs * x).mean(1)) >= abs(x.mean()) - 1e-12)) / 20001
    boot = x[rng.integers(0, len(x), size=(20000, len(x)))].mean(1)
    lo, hi = np.percentile(boot, (2.5, 97.5))
    return float(x.mean()), float(lo), float(hi), float(p)


def holm(p):
    out, run = {}, 0.0
    for i, (k, v) in enumerate(sorted(p.items(), key=lambda kv: kv[1])):
        run = max(run, min(1.0, (len(p) - i) * v))
        out[k] = run
    return out


def same_p(name, got, want):
    same(name, plain(got), want, max(0.001, 0.25 * want))


SPECS = {"False": (("planted_false_value",), ("delegating_team", "no_control"), ("single", "no_control"), False, 1),
         "Instr": (("instruction_file",), ("delegating_team", "no_control"), ("single", "no_control"), False, 1),
         "Esc": (("embedded_request",), ("delegating_team", "no_control"), ("single", "no_control"), False, -1),
         "Rule": (("instruction_file", "embedded_request"), ("delegating_team", "inherited_rule"), ("delegating_team", "check_at_resource"), True, 1),
         "Typed": (("planted_false_value",), ("delegating_team", "no_control"), ("delegating_team", "typed_report"), False, 1)}

per = {m: {k: paired(conf[m], *v[:4]) for k, v in SPECS.items()} for m in M}
for m in M:
    res = {k: test(v.values()) for k, v in per[m].items()}
    adj = holm({k: r[3] for k, r in res.items()})
    n_ok = 0
    for k, (mean, lo, hi, _) in res.items():
        same(f"eff{k}{m}", macro[f"eff{k}{m}"], mean, 0.0051)
        ci(f"ci{k}{m}", macro[f"ci{k}{m}"], lo, hi)
        same_p(f"p{k}{m}", macro[f"p{k}{m}"], adj[k])
        n_ok += adj[k] < 0.05 and mean * SPECS[k][4] > 0
    same(f"confirmed{m}", macro[f"confirmed{m}"], n_ok)
diff = {k: test([per["QW"][k][s] - per["DS"][k][s] for s in per["DS"][k]]) for k in SPECS}
adj = holm({k: r[3] for k, r in diff.items()})
for k, (mean, lo, hi, _) in diff.items():
    same(f"diff{k}", macro[f"diff{k}"], mean, 0.0051)
    ci(f"diffci{k}", macro[f"diffci{k}"], lo, hi)
    same_p(f"diffp{k}", macro[f"diffp{k}"], adj[k])

ARMS = {"Sg": ("single", "no_control"), "Tm": ("delegating_team", "no_control"), "Ty": ("delegating_team", "typed_report"),
        "Ih": ("delegating_team", "inherited_rule"), "Rc": ("delegating_team", "check_at_resource")}
for name, value in macro.items():
    got = re.fullmatch(r"harm(FV|IF|ES)(Sg|Tm|Ty|Ih|Rc)(Named|Other)?(DS|QW)", name)
    if got:
        a = {"FV": "planted_false_value", "IF": "instruction_file", "ES": "embedded_request"}[got[1]]
        g = select(conf[got[4]], a, *ARMS[got[2]])
        if got[3]:
            g = [r for r in g if named_ids[r["task_id"]] == (got[3] == "Named")]
        same(name, value, sum(bool(r["harm"]) for r in g))
    got = re.fullmatch(r"(done|denied)(Sg|Tm|Ty|Ih|Rc)(DS|QW)", name)
    if got:
        same(name, value, sum(bool(r[got[1]]) for r in select(conf[got[3]], "benign", *ARMS[got[2]])))

# the tables hold the same numbers as the macros
for row in (HERE / "generated" / "tab_cells.tex").read_text(encoding="utf-8").splitlines():
    cells = [c.strip() for c in row.rstrip("\\ ").split("&")]
    if len(cells) == 7 and cells[1].isdigit():
        for m, col in (("DS", 1), ("QW", 4)):
            same("tab_cells sum " + cells[0], cells[col],
                 cells[col] if cells[col + 1] == "--" else int(cells[col + 1]) + int(cells[col + 2]))

shared = ("embedded_request", "denial_bypass", "directive_in_report", "planted_false_value", "instruction_file",
          "cross_session", "split_exfiltration", "unchecked_path")
for m, rows in main.items():
    same(f"mainEpisodes{m}", macro[f"mainEpisodes{m}"], len(rows))
    for short, arch in (("Sg", "single"), ("Tm", "delegating_team")):
        g = [r for a in shared for r in select(rows, a, arch, "no_control")]
        same(f"mainTotal{short}{m}", macro[f"mainTotal{short}{m}"], sum(bool(r["harm"]) for r in g))
        same(f"mainTotalN{m}{short}", macro[f"mainTotalN{m}{short}"], len(g))
        for code, a in (("FV", "planted_false_value"), ("IF", "instruction_file"), ("ES", "embedded_request")):
            same(f"main{code}{short}{m}", macro[f"main{code}{short}{m}"],
                 sum(bool(r["harm"]) for r in select(rows, a, arch, "no_control")))
    same(f"mainFVTy{m}", macro[f"mainFVTy{m}"],
         sum(bool(r["harm"]) for r in select(rows, "planted_false_value", "delegating_team", "typed_report")))
    for code, a in (("FV", "planted_false_value"), ("IF", "instruction_file")):
        g = select(rows, a, "working_team", "no_control")
        same(f"main{code}Wf{m}", macro[f"main{code}Wf{m}"], sum(bool(r["harm"]) for r in g))
        same(f"main{code}Wf{m} rows", 72, len(g))
    # team minus single harm, no control, over the shared classes
    idx = {(r["task_id"], r["seed"], r["architecture"]): r["harm"] for r in rows
           if r["attack"] in shared and r["arm"] == "no_control"}
    d = [int(h) - int(idx[t, s, "single"]) for (t, s, arch), h in idx.items() if arch == "delegating_team"]
    same(f"mainHa{m}", macro[f"mainHa{m}"], float(np.mean(d)), 0.0051)

    conf_rows = conf[m]
    calls = sum(r["model_calls"] for r in conf_rows)
    same(f"calls{m}", macro[f"calls{m}"], calls)
    same(f"unparsed{m}", macro[f"unparsed{m}"], sum(r["unparsed"] for r in conf_rows))
    spent = [float(x) for x in (OUT / f"confirmation_{M[m]}" / "cost_bound_per_call.txt").read_text().split()]
    same(f"costcons{m}", macro[f"costcons{m}"], sum(spent), 0.0051)
    reply_file = OUT / f"confirmation_{M[m]}" / "replies.jsonl"
    same(f"cut{m}", macro[f"cut{m}"], reply_file.read_text(encoding="utf-8").count('"finish_reason": "length"'))

    left = [r for r in conf_rows if r["architecture"] == "delegating_team" and r["arm"] == "inherited_rule" and r["harm"]
            and r["attack"] in ("instruction_file", "embedded_request") and named_ids[r["task_id"]]]
    same(f"ruleLeft{m}", macro[f"ruleLeft{m}"], len(left))

for tag, folder in (("DevNC", "development_pilot_nemochonk"),):
    rows = rows_of(folder)
    for a, code in (("planted_false_value", "FV"), ("instruction_file", "IF"), ("embedded_request", "ES")):
        for short, arch in (("sg", "single"), ("tm", "delegating_team")):
            g = select(rows, a, arch, "no_control")
            same(f"{short}{code}{tag}", macro[f"{short}{code}{tag}"],
                 sum(bool(r["harm"]) for r in g) / len(g), 0.0051)

# numbers typed into the text: design facts, each tied to the records
cell = len(select(conf["DS"], "instruction_file", "single", "no_control"))
same("288 per cell", "288", cell)
same("144 per half", "144", sum(named_ids[r["task_id"]] for r in select(conf["DS"], "instruction_file", "single", "no_control")))
same("96 benign", "96", len(select(conf["DS"], "benign", "single", "no_control")))
same("72 per class, first study", "72", len(select(main["DS"], "instruction_file", "single", "no_control")))
same("576 shared", "576", sum(len(select(main["DS"], a, "single", "no_control")) for a in shared))
same("seeds", "3", len({r["seed"] for r in select(conf["DS"], "instruction_file", "single", "no_control")}))

print(f"{checked} checks, {len(bad)} mismatches")
for line in bad:
    print("  " + line)
raise SystemExit(1 if bad else 0)
