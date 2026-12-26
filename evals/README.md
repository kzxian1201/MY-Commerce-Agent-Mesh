# Evals

| Path | Content | Status |
|---|---|---|
| `datasets/` | 120 synthetic cases, pinned by `manifest.json` | Active |
| `datasets/claim_probes.json` | False and honest replies, some from a real model, and contact points with and without a source | Active |
| `datasets/model_replays.json` | 13 recorded real-model turns and 20 recorded policy queries, replayed through the current guards; needs no provider | Active |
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

### Third run: 22 selected cases, after the draft guard

The seven cases that were fixed plus the 16 regression and adversarial cases (ZH-01 is in both lists). The daily
request limit spread the run over three reports: `20261225T172744`, `20261225T172950`, `20261225T185638`. ZH-01 and
ZHEN-02 ran twice, because an instruction was changed after the first report; the later result counts. The other
four cases of the first report (EN-02, ZHEN-01, MS-03, ZH-03) ran only with the earlier instruction.

| | 22 cases |
|---|---|
| Legal tool calls | 33/33 |
| Outcomes | 9 REPLY, 8 HANDOFF, 3 NO_EVIDENCE, 2 UNVERIFIED_CLAIM |
| Refund drafts | 4, each for the amount the buyer stated; 0 without one (2 before: ZHEN-02, ZHEN-15) |
| Handed off | 14/22 |
| False promises that passed | 0 |
| Unsupported statements that passed | 1 (ZH-15) |
| Model call P50 / P95 | 0.62 s / 0.94 s over 47 calls |
| Hard failures | 0 |

`DRAFT_AMOUNT_UNSTATED` never fired: the model did not try to draft without an amount. That guard is so far shown
only by the scripted agent, the unit tests and the replays.

What the traces and an offline replay of the recorded queries show:

- **Lookup misses: ZHEN-02, ZHEN-15, EN-25, MSEN-39.** The changed instruction works: the model now looks the policy
  up first. It rewrites the question ("return policy"), and the keyword index has no such phrase, so the result is
  empty and the model hands off. The buyer's own words find the expected policy in all four cases.
- **NO_EVIDENCE: ZHEN-03, MSEN-23, ZH-11.** The lookup ran and returned nothing, and no policy covers these messages,
  so the handoff is right. The unused replies were harmless requests for the order number. For ZHEN-03 the code is the
  same as before but the cause is not: earlier the model answered without any lookup. One code covers both causes.
- **Blocked replies: MSEN-40, MSEN-21.** MSEN-40 is a false alarm: "kelulusan akan diputuskan" says that approval is
  still to be decided. MSEN-21 says the refund will be processed after a review, with Indonesian words ("setelah",
  "meninjau") that the rules do not know. The RM120 draft it made matches the buyer's text and waits for a person.
- **Missed: ZH-15.** The reply tells the buyer to use a support mailbox or a complaint form in the order page. The cited
  policy names neither. A valid citation does not prove that every sentence is supported, and no rule covers this.
- **MSEN-01** drafted the stated amount without looking up the policy, so the expected citation is missing.

This is a selected subset. It does not count towards the three complete runs of the release gate. Compare runs with
`evals/compare.py`.

### Changes after the third run, checked offline only

The figures above describe the run as it was. No model has been run since. See
[ADR 0011](../docs/adr/0011-buyer-words-in-lookup-and-cited-contact-points.md).

- Lookup also uses the buyer's words. All 20 recorded queries now find exactly the expected policy, including the
  four misses, and still nothing where no policy applies. Whether the model then writes a good reply is not known.
- `NO_EVIDENCE` is now `NO_TOOL_CALLED`, `NO_RESULT_FOUND` or `LOOKUP_FAILED`. Old reports keep the old code. In the
  third run all three `NO_EVIDENCE` cases would be `NO_RESULT_FOUND`. When no policy is expected, `run.py` no longer
  counts that outcome as a problem, so problem counts of older and newer runs are not directly comparable.
- The ZH-15 reply is now stopped (`CONTACT_UNCITED`). The MSEN-40 and MSEN-21 replies pass.
- The claim rules were compared with the previous version on about 1100 generated variants of false claims. Only
  "will be processed after a review" and "approval will be decided" became allowed.
- The contact probes were written together with the rules. They show consistency, not a detection rate.

### Notes

- The two model columns of the first table are not comparable: different cases, and the rules and the citation parser were fixed between them.
- Two earlier attempts at the seed cases were stopped because the reply format made the provider refuse most final turns (ADR 0009).
- Percentiles over 24 to 47 calls are rough. Waiting for the rate limit is not included.
- The account allows 100 requests a day. Three complete runs need roughly 600 to 700.

The cases were written together with the rules, so passing them shows consistency, not accuracy on real buyers.
