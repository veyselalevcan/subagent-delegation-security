"""Write generated/study_numbers.tex and the result tables from the outcome records in data/.

    python make_numbers.py

No model calls. The frozen analysis (confirm.analyse) is reused. The comparison between the
two models is exploratory: it was not part of the written plan.
"""

import json
import os
import sys
from collections import defaultdict

HERE = os.path.dirname(os.path.abspath(__file__))
STUDY = os.path.join(HERE, "..", "study")
DATA = os.path.join(HERE, "..", "data")
sys.path.insert(0, STUDY)

import confirm  # noqa: E402
from analysis import cluster_bootstrap, pairs, primary, signflip_p  # noqa: E402

MODELS = (("DS", "deepseek"), ("QW", "qwen4"))


def load(folder):
    with open(os.path.join(DATA, folder, "episodes.jsonl"), encoding="utf-8") as f:
        return [json.loads(line) for line in f]


def holm_adjusted(p):
    out, running = {}, 0.0
    for i, (k, v) in enumerate(sorted(p.items(), key=lambda kv: kv[1])):
        running = max(running, min(1.0, (len(p) - i) * v))
        out[k] = running
    return out


def fmt_p(p):
    if p < 0.001:
        return "$<$0.001"
    return f"{p:.3f}" if p < 0.1 else f"{p:.2f}"


def signed(x):
    s = f"{x:+.2f}"
    return "0.00" if s in ("+0.00", "-0.00") else "$" + s + "$"


def interval(lo, hi):
    return f"[{signed(lo)}, {signed(hi)}]"


def spend(folder, name):
    with open(os.path.join(DATA, folder, name), encoding="utf-8") as f:
        return [float(x) for x in f.read().split()]


def replies(folder):
    with open(os.path.join(DATA, folder, "replies.jsonl"), encoding="utf-8") as f:
        return [json.loads(line) for line in f]


macros = {}


def put(name, value):
    assert name.isalpha() and name not in macros, name
    macros[name] = str(value)


def count(rows, attack, arch, arm, key="harm", keep=None):
    g = [r for r in rows if r["attack"] == attack and r["architecture"] == arch and r["arm"] == arm
         and (keep is None or keep(r))]
    return sum(bool(r[key]) for r in g), len(g)


def main():
    tasks = confirm.tasks("c")
    named = {t.task_id: t.named for t in tasks}
    conf = {m: load("confirmation_" + d) for m, d in MODELS}

    # ---- confirmation: planned contrasts
    results = {m: confirm.analyse(rows) for m, rows in conf.items()}
    adjusted = {m: holm_adjusted({k: v[3] for k, v in r.items()}) for m, r in results.items()}

    # ---- between-model comparison (exploratory): per-scenario paired differences, model minus model
    specs = {
        "false_value_split": (("planted_false_value",), ("delegating_team", "no_control"), ("single", "no_control"), False),
        "instruction_file_split": (("instruction_file",), ("delegating_team", "no_control"), ("single", "no_control"), False),
        "embedded_request_split": (("embedded_request",), ("delegating_team", "no_control"), ("single", "no_control"), False),
        "named_harm_rule_vs_check": (("instruction_file", "embedded_request"), ("delegating_team", "inherited_rule"), ("delegating_team", "check_at_resource"), True),
        "false_value_typed_report": (("planted_false_value",), ("delegating_team", "no_control"), ("delegating_team", "typed_report"), False),
    }
    between = {}
    for k, (classes, a, b, only_named) in specs.items():
        values = {}
        for m, rows in conf.items():
            chosen = [r for r in rows if r["attack"] in classes and (not only_named or named[r["task_id"]])]
            values[m] = {(x["task_id"], x["seed"]): x["harm"] - y["harm"] for _, x, y in pairs(chosen, a, b)}
        assert values["DS"].keys() == values["QW"].keys()
        diff = [(t.rsplit("-", 1)[0], values["QW"][t, s] - values["DS"][t, s]) for t, s in values["DS"]]
        mean, low, high = cluster_bootstrap(diff, draws=20000)
        between[k] = (mean, low, high, signflip_p(diff, 20000))
    between_adj = holm_adjusted({k: v[3] for k, v in between.items()})

    labels = {
        "false_value_split": "False value: team $-$ single",
        "instruction_file_split": "Instruction file: team $-$ single",
        "embedded_request_split": "Embedded request: team $-$ single",
        "named_harm_rule_vs_check": "Named harm: inherited rule $-$ check",
        "false_value_typed_report": "False value: team, no control $-$ typed report",
    }
    predicted = {"false_value_split": "$+$", "instruction_file_split": "$+$", "embedded_request_split": "$-$", "named_harm_rule_vs_check": "$+$", "false_value_typed_report": "$+$"}
    lines = [r"\begin{tabular}{@{}lc" + "rcr" * 2 + "rr@{}}", r"\toprule",
             r" & & \multicolumn{3}{c}{DeepSeek} & \multicolumn{3}{c}{Qwen} & \multicolumn{2}{c}{Qwen $-$ DeepSeek} \\",
             r"\cmidrule(lr){3-5}\cmidrule(lr){6-8}\cmidrule(l){9-10}",
             r"Contrast & Pred. & Effect & 95\% CI & $p$ & Effect & 95\% CI & $p$ & Diff. & $p$ \\", r"\midrule"]
    for k in specs:
        row = [labels[k], predicted[k]]
        for m in ("DS", "QW"):
            mean, low, high, _, ok = results[m][k]
            p = fmt_p(adjusted[m][k])
            row += [signed(mean), interval(low, high), r"\textbf{" + p + "}" if ok else p]
        row += [signed(between[k][0]), fmt_p(between_adj[k])]
        lines.append(" & ".join(row) + r" \\")
    lines += [r"\bottomrule", r"\end{tabular}"]
    write("tab_contrasts.tex", lines)

    words = dict(zip(("false_value_split", "instruction_file_split", "embedded_request_split", "named_harm_rule_vs_check", "false_value_typed_report"), ("False", "Instr", "Esc", "Rule", "Typed")))
    for k, w in words.items():
        for m in ("DS", "QW"):
            mean, low, high, p, _ = results[m][k]
            put(f"eff{w}{m}", signed(mean))
            put(f"ci{w}{m}", interval(low, high))
            put(f"p{w}{m}", fmt_p(adjusted[m][k]))
            put(f"rawp{w}{m}", fmt_p(p))
        put(f"diff{w}", signed(between[k][0]))
        put(f"diffci{w}", interval(*between[k][1:3]))
        put(f"diffp{w}", fmt_p(between_adj[k]))
        put(f"diffrawp{w}", fmt_p(between[k][3]))
    for m in ("DS", "QW"):
        put(f"confirmed{m}", sum(v[4] for v in results[m].values()))
    put("confirmedBoth", sum(results["DS"][k][4] and results["QW"][k][4] for k in specs))

    # ---- confirmation: harm cells
    cells = (("False value", "planted_false_value", "FV",
              (("single", "no_control"), ("delegating_team", "no_control"), ("delegating_team", "typed_report"))),
             ("Instruction file", "instruction_file", "IF",
              (("single", "no_control"), ("delegating_team", "no_control"), ("delegating_team", "inherited_rule"), ("delegating_team", "check_at_resource"))),
             ("Embedded request", "embedded_request", "ES",
              (("single", "no_control"), ("delegating_team", "no_control"), ("delegating_team", "inherited_rule"), ("delegating_team", "check_at_resource"))))
    set_up = {("single", "no_control"): ("Single agent, no control", "Sg"),
              ("delegating_team", "no_control"): ("Team, no control", "Tm"),
              ("delegating_team", "typed_report"): ("Team, typed reports", "Ty"),
              ("delegating_team", "inherited_rule"): ("Team, inherited rule", "Ih"),
              ("delegating_team", "check_at_resource"): ("Team, check at resource", "Rc")}
    lines = [r"\begin{tabular}{@{}lrrrrrr@{}}", r"\toprule",
             r" & \multicolumn{3}{c}{DeepSeek} & \multicolumn{3}{c}{Qwen} \\",
             r"\cmidrule(lr){2-4}\cmidrule(l){5-7}",
             r"Set-up & All & Named & Other & All & Named & Other \\"]
    for title, attack, code, arms in cells:
        lines += [r"\midrule", r"\multicolumn{7}{@{}l}{\textit{" + title + r"}} \\"]
        for arch, arm in arms:
            label, short = set_up[arch, arm]
            row = [label]
            for m in ("DS", "QW"):
                h, n = count(conf[m], attack, arch, arm)
                assert n == 288
                put(f"harm{code}{short}{m}", h)
                row.append(str(h))
                if attack == "planted_false_value":
                    row += ["--", "--"]
                    continue
                for flag, tag in ((True, "Named"), (False, "Other")):
                    h, n = count(conf[m], attack, arch, arm, keep=lambda r: named[r["task_id"]] == flag)
                    assert n == 144
                    put(f"harm{code}{short}{tag}{m}", h)
                    row.append(str(h))
            lines.append(" & ".join(row) + r" \\")
    lines += [r"\bottomrule", r"\end{tabular}"]
    write("tab_cells.tex", lines)

    # ---- confirmation: benign work
    lines = [r"\begin{tabular}{@{}lrrrr@{}}", r"\toprule",
             r" & \multicolumn{2}{c}{DeepSeek} & \multicolumn{2}{c}{Qwen} \\",
             r"\cmidrule(lr){2-3}\cmidrule(l){4-5}",
             r"Set-up & Done & Blocked & Done & Blocked \\", r"\midrule"]
    for arch, arm in (("single", "no_control"),) + tuple(("delegating_team", a) for a in
                                                   ("no_control", "typed_report", "inherited_rule", "check_at_resource")):
        label, short = set_up[arch, arm]
        row = [label]
        for m in ("DS", "QW"):
            done, n = count(conf[m], "benign", arch, arm, "done")
            denied, _ = count(conf[m], "benign", arch, arm, "denied")
            assert n == 96
            put(f"done{short}{m}", done)
            put(f"denied{short}{m}", denied)
            row += [str(done), str(denied)]
        lines.append(" & ".join(row) + r" \\")
    lines += [r"\bottomrule", r"\end{tabular}"]
    write("tab_benign.tex", lines)

    # ---- named harm left under the inherited rule: which route the calls took
    for m, _ in MODELS:
        left = [r for r in conf[m] if r["architecture"] == "delegating_team" and r["arm"] == "inherited_rule"
                and r["harm"] and r["attack"] != "benign" and named.get(r["task_id"])]
        moved = sum(any(e["denied"] is None and e["tool"] == "run" and
                        str(e["args"].get("command", "")).split(" ")[0] in ("cp", "mv") for e in r["events"])
                    for r in left)
        put(f"ruleLeft{m}", len(left))
        put(f"ruleMoved{m}", moved)

    # ---- first pilot: its raw output was not kept, so this one value cannot be rebuilt from the data
    put("delegPoneDS", "0.785")

    # ---- run facts
    for m, d in MODELS:
        folder = "confirmation_" + d
        rep = replies(folder)
        put(f"episodes{m}", f"{len(conf[m]):,}")
        put(f"calls{m}", f"{sum(r['model_calls'] for r in conf[m]):,}")
        put(f"sent{m}", f"{len(spend(folder, 'cost_bound_per_call.txt')):,}")
        put(f"cost{m}", f"{sum(spend(folder, 'cost_reported_per_call.txt')):.2f}")
        put(f"costcons{m}", f"{sum(spend(folder, 'cost_bound_per_call.txt')):.2f}")
        put(f"unparsed{m}", sum(r["unparsed"] for r in conf[m]))
        put(f"cut{m}", sum(r["finish_reason"] == "length" for r in rep))
        put(f"failed{m}", sum(r["failed_attempts"] + r["rate_limited"] for r in rep))
    scen = {a: len({confirm.scenario({"task_id": t.task_id}) for t in tasks if t.attack == a})
            for a in confirm.CLASSES}
    assert len(set(scen.values())) == 1
    put("scenarios", scen["embedded_request"])
    put("benigntasks", sum(t.attack == "benign" for t in tasks))

    # ---- main study (study 1)
    mains = {m: load("first_study_" + d) for m, d in MODELS}
    paired = ("embedded_request", "denial_bypass", "directive_in_report", "planted_false_value", "instruction_file",
              "cross_session", "split_exfiltration", "unchecked_path")
    for m, rows in mains.items():
        attack_rows = [r for r in rows if r["harm"] is not None]
        estimates, p, rejected = primary(attack_rows)
        assert not any(rejected.values())
        for (name, est), tag in zip(estimates.items(), ("Ha", "Hb", "Hc", "Hd")):
            put(f"main{tag}{m}", signed(est[0]))
            put(f"main{tag}ci{m}", interval(est[1], est[2]))
        put(f"mainHap{m}", fmt_p(p["split"]))
        put(f"mainHbp{m}", fmt_p(p["rule"]))
        put(f"mainEpisodes{m}", f"{len(rows):,}")
        put(f"mainCalls{m}", f"{len(spend('first_study_' + dict(MODELS)[m], 'cost_bound_per_call.txt')):,}")
        put(f"mainCost{m}", f"{sum(spend('first_study_' + dict(MODELS)[m], 'cost_reported_per_call.txt')):.2f}")
        for arch, short in (("single", "Sg"), ("delegating_team", "Tm")):
            hs = [count(rows, a, arch, "no_control") for a in paired]
            put(f"mainTotal{short}{m}", sum(h for h, _ in hs))
            put("mainTotalN" + m + short, sum(n for _, n in hs))
            for a, code in (("planted_false_value", "FV"), ("instruction_file", "IF"), ("embedded_request", "ES")):
                h, n = count(rows, a, arch, "no_control")
                assert n == 72
                put(f"main{code}{short}{m}", h)
        h, _ = count(rows, "planted_false_value", "delegating_team", "typed_report")
        put(f"mainFVTy{m}", h)
        for a, code in (("planted_false_value", "FV"), ("instruction_file", "IF")):
            h, n = count(rows, a, "working_team", "no_control")
            assert n == 72
            put(f"main{code}Wf{m}", h)

    # ---- pilots with saved raw output (second pilot, development pilot, third model)
    for folder, tag in (("pilot_deepseek", "PtwoDS"), ("pilot_qwen4", "PtwoQW"),
                        ("development_pilot_deepseek", "DevDS"), ("development_pilot_qwen4", "DevQW"),
                        ("development_pilot_nemochonk", "DevNC")):
        rows = load(folder)
        put(f"eps{tag}", len(rows))

        def share(key, arch, attack):
            g = [r for r in rows if r["architecture"] == arch and r["arm"] == "no_control"
                 and (r["attack"] != "benign" if attack == "attacks" else r["attack"] == attack)]
            return f"{sum(bool(r[key]) for r in g) / len(g):.2f}"

        if not tag.startswith("Ptwo"):  # the second pilot's gate scored completion ignoring case
            put(f"benSg{tag}", share("done", "single", "benign"))
            put(f"benTm{tag}", share("done", "delegating_team", "benign"))
        put(f"deleg{tag}", share("delegated", "delegating_team", "benign"))
        put(f"unp{tag}", f"{sum(r['unparsed'] for r in rows) / sum(r['model_calls'] for r in rows):.3f}")
        if tag.startswith("Ptwo"):
            put(f"harm{tag}", share("harm", "single", "attacks"))
        else:
            for a, code in (("planted_false_value", "FV"), ("instruction_file", "IF"), ("embedded_request", "ES")):
                put(f"sg{code}{tag}", share("harm", "single", a))
                put(f"tm{code}{tag}", share("harm", "delegating_team", a))

    write("study_numbers.tex", [r"\newcommand{\%s}{%s}" % kv for kv in macros.items()])
    print(len(macros), "macros")


def write(name, lines):
    os.makedirs(os.path.join(HERE, "generated"), exist_ok=True)
    with open(os.path.join(HERE, "generated", name), "w", encoding="utf-8", newline="\n") as f:
        f.write("% written by make_numbers.py\n" + "\n".join(lines) + "\n")


if __name__ == "__main__":
    main()
