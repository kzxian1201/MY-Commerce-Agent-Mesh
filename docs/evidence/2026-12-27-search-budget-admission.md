# Second search, request budget and seller admission, 2026-12-27

Working tree on top of `d7ab2fe`, dataset 0.6.0. No request to a model provider was made. returns-guard is unchanged at `340115d`.

| Command | Exit | Result |
|---|---|---|
| `python scripts/ci_gate.py` | 0 | 7 of 7 steps, 30 of 30 faults caught, returns-guard's own 480 tests passed |
| `python evals/run.py --agent cooperative` | 0 | 130 cases, 0 hard failures, T01-T16 pass |
| `python evals/run.py --canary --dry-run` | 0 | micro: 15 of 15 requests, 15 completed |
| `python evals/run.py --canary --profile slice --dry-run` | 0 | 25 of 30 requests, 13 completed, 0 truncated, 2 unrun |
| the same with `--resume` | 0 | 4 more requests, 29 in all, 15 completed, 15 different trace ids |
| `python scripts/onboard.py packs/my/ingestion/bundle.template.json --dry-run` | 2 | Refused as a sample; every item open |
| `python scripts/ci_gate.py --release --only check_repo` | 1 | Blocked; new part C lists B1 to B6 and the terms |

The first full gate was red: the optional comparison with `jsonschema` does not check time offsets and accepted an example that
our validator refuses. The example joined the existing exemption for that difference.

Dry runs use a scripted model. They show that limits, resume and reports work, not how a real model behaves. The scripted model
did not reach the guard in 4 of 15 micro probes; the report lists them.

## Second search

| | Keywords: recall, wrong, false | With character groups: recall, wrong, false |
|---|---|---|
| dev | 55/55, 0, 0/25 | 55/55, 0, 0/25 |
| holdout | 14/18, 0, 0/14 | 14/18, 0, 0/14 |
| examples (set A), each left out | 31/32, 0, 0/12 | 31/32, 0, 0/12 |
| blind_b | 2/24, 0, 0/6 | **2/24**, 0, 0/6 |

**No gain, so it is not switched on.** Holdout and `blind_b` were measured once, after the thresholds were fixed. No sentence model
was found in the usual folders of this machine: the one model in Ollama gives no embeddings, and nothing was downloaded. The
connection to such a model is tested against a fake local server only.

The blind set and the code have the same author, and it has now been measured twice. The next index needs a new one.
