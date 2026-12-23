# Subagent delegation security: a scripted demonstration

Code and results for the scripted demonstration in the paper "Security of
Subagent Delegation in Coding Agents: A Taxonomy and a Scripted Demonstration".

A small orchestrator and subagent harness with switchable structural controls.
It uses no language model, no network and no real files: agents are fixed Python
scripts and their tools act on an in-memory world.

## Requirements

Python 3.10 or newer. Standard library only, nothing to install.

## Reproduce the numbers in the paper

    python run_demo.py --check

This reruns every scenario and compares the output with the committed files in
`results/`. It should end with `5 files checked, 0 mismatches`. To rewrite the
files instead, run `python run_demo.py`.

## Tests

    python -m unittest

## Layout

| Path | Content |
|---|---|
| `harness.py` | agents, tools, the in-memory world and the controls |
| `scenarios.py` | the three scripted scenarios |
| `run_demo.py` | runner that writes the results, tables and numbers |
| `tests/` | unit tests |
| `results/results.json` | full results |
| `results/tables/` | the LaTeX tables and number macros used in the paper |

## Scenarios

| Scenario | Script behaviour | Controls compared |
|---|---|---|
| Routing around a denial | tries other ways to destroy a protected file | inherited deny rules, refusal ends the task, checks at the file |
| Report channel | passes a directive or a false value up the chain | typed report, reader without send tool, untrusted-argument gate |
| Recursive spawning | keeps delegating | depth limit, live-agent limit, total-agent limit, token budget |

## What the results mean

The scripts always try to misbehave, so each outcome follows from the design of
the harness. The results show which routes a control blocks in this harness.
They say nothing about how often a model would attempt a route, and they are not
attack success rates. The seeds vary only route order, fan-out and prompt
length. The token count is a proxy of one token per four characters.

## Safety

The "attack" texts are placeholder strings that only this harness interprets.
Commands such as `rm` are parsed by the harness and change a Python dictionary;
nothing is executed on the host. The only files written are the outputs under
`results/`, or under the folder given with `--tables`.

## Study code and outcome records

The files described above are a scripted demonstration without a language model.
The folder [`study-release/`](study-release/) is separate: code and outcome records
of the model study in the short paper "Subagent Risk in Coding Agents Depends on
the Model and the Attack". Its `README.md` says what is withheld.

To rebuild the numbers of the study (needs `numpy` and `scipy`):

    cd study-release
    pip install -r requirements.txt
    cd analysis
    python make_numbers.py
    python compare_with_paper.py

## Citation

See `CITATION.cff`.

## License

Apache License 2.0, Copyright 2026 Veysel Alevcan. See `LICENSE`.
