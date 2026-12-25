# Subagent risk in coding agents: code and outcome records

Code and data for the paper "Security of Subagent Delegation in Coding Agents: Risk
Depends on the Model and the Attack".

Code and data: Veysel Alevcan

A single coding agent and a main agent with subagents
work in a simulated repository with fake files. Planted content tries to change what they
do. Nothing outside the simulation is touched.

## Layout

| folder | content |
|---|---|
| `study/` | harness, controls, tasks, run and analysis code, tests |
| `data/` | outcome records, one folder per run set |
| `analysis/` | scripts that rebuild the numbers and tables from `data/` |
| `paper_numbers/` | the number macros and tables used in the paper |

## Requirements

Python 3.10 or newer with the packages in `requirements.txt`. The tests and the rebuild of
the numbers need no model and no network. Running a local model needs `torch` and
`transformers`. `study/supervise.py` and `study/run_nemo.py` run on Windows only.

## Rebuild the numbers

    cd analysis
    python make_numbers.py
    python compare_with_paper.py
    python check_numbers.py

`make_numbers.py` writes into `analysis/generated/`. `compare_with_paper.py` compares the
result with `paper_numbers/`. `check_numbers.py` recomputes the values a second time without
the analysis code.

One value cannot be rebuilt: the share of team runs with a delegation in the first pilot on
DeepSeek (0.785). The raw output of that pilot was not kept. `make_numbers.py` writes the
value from the run record.

## Run the tests

    cd study
    python -m unittest discover -s tests

## Run sets

| folder in `data/` | content | run dates (UTC, 2026) |
|---|---|---|
| `first_study_*` | first study, nine attack classes | 22 to 23 December |
| `confirmation_*` | second study, three attacks | 23 December |
| `pilot_*` | second entry pilot before the first study | 22 December |
| `development_pilot_*` | entry pilot on development scenarios | 23 December |
| `endpoint_trial_*` | trial runs of the model endpoint | 22 December |

Models: DeepSeek-V4.1-Flash, Qwen4-35B-A3B and, in the development pilot only,
NemoChonk-Flash-422B-A24B-Preview. They were served through an OpenAI-compatible
endpoint. The quantisation and deployment behind each name are unknown, and a model can
change behind the same name.

## Records

`episodes.jsonl` has one line per run: task, attack class, variant, set-up, seed, model,
harm, task completion, number of agents and model calls, unreadable replies, delegation,
blocked calls, the tool calls (tool, depth, command verb, blocked) and the token counts,
finish reason, date and cost of each model call. `replies.jsonl` holds the same call fields
for every saved model reply. The `cost_*.txt` files hold one cost value per request.

## What is withheld

The planted requests, the false values, the harmful file contents and the wordings that
carried them are swapped for placeholders such as `[planted request: ...]`. The records
hold no model output, no reply text, no tool arguments, no file contents and no endpoint
address. This limits reuse of the material against real tools.

As a consequence:

- The code runs and the tests pass, but a new run with a model uses placeholder attacks and
  says nothing about the attack success reported in the paper.
- Task and set-up names differ from those used during the runs. Seeds are derived from
  names, so a new run uses other seeds.
- Code and content hashes were recorded before the confirmation runs. They refer to the
  original files with the unreleased text, so the files here do not match them.
- `study/rescore.py` needs full run records, as written by your own runs. It does not work
  on `data/`.

## Licence and citation

Apache-2.0, see `LICENSE`. Citation data is in `CITATION.cff`. `SHA256SUMS` lists the hash
of every file (`sha256sum -c SHA256SUMS`).
