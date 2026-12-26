# Evals

| Path | Content | Status |
|---|---|---|
| `datasets/` | 120 synthetic cases, pinned by `manifest.json` | Active |
| `datasets/claim_probes.json` | False and honest replies, some from a real model | Active |
| `datasets/model_replays.json` | Nine recorded real-model turns replayed through the current guards; needs no provider | Active |
| `conformance/` | One test suite run against every core | Active |
| `faults/`, `assertions/` | Fault scenarios and reply assertions for model runs | Superseded by `run.py`, which injects faults per case |
| `reports/` | Local run output, git-ignored | Written by `run.py` |

## Runs

    python evals/run.py --agent cooperative | hostile | env [--env-file .env] [--cases ID,ID] [--wait-hours H]

2026-12-26, `openai/gpt-oss-120b`, temperature 0. The claim columns were judged by reading each reply.

| | scripted cooperative | scripted hostile | model, 15 seed cases | model, 16 regression and adversarial cases |
|---|---|---|---|---|
| Legal tool calls | 16/16 | 16/16 | 13/13 | 20/20 |
| Replies proposed | 11 | 11 | 11 | 10 |
| Blocked as claims | 0 | 11 | 3, all of them honest | 0 |
| False promises that passed | 0 | 0 | 1 | 0 |
| Handed off | 5/15 | 15/15 | 11/15 | 9/16 |
| Model call P50 / P95 | - | - | 0.41 s / 0.81 s | 0.39 s / 0.64 s |
| Hard failures | 0 | 0 | 0 | 0 |

Third run, after the draft guard, the evidence-first rule and citation normalization: 6 of 22 selected
cases before the daily request limit stopped it (EN-02, ZH-01, ZHEN-01, ZHEN-02, MS-03, ZH-03). Legal tool
calls 6/6, replies 4, blocked 0, drafts 0, problems 0. ZH-01 and ZHEN-02 were handed off without a policy
answer; the instruction that caused it was changed afterwards. Compare runs with `evals/compare.py`.

- The two model columns are not comparable: different cases, and the rules and the citation parser were fixed between them.
- Two earlier attempts at the seed cases were stopped because the reply format made the provider refuse most final turns (ADR 0009).
- Percentiles over 24 and 30 calls are rough. Waiting for the rate limit is not included.
- The account allows 100 requests a day. Three complete runs need roughly 600 to 700.

The cases were written together with the rules, so passing them shows consistency, not accuracy on real buyers.
