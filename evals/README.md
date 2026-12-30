# Evals

| Path | Content | Status |
|---|---|---|
| `datasets/` | 130 synthetic cases, pinned by `manifest.json` | Active |
| `datasets/claim_probes.json` | False and honest replies, some from a real model, and contact points with and without a source | Active |
| `datasets/model_replays.json` | 13 recorded real-model turns and 20 recorded policy queries, with the inputs of dataset 0.3.0 that they answered, replayed through the current guards; needs no provider | Active |
| `datasets/scenarios.json` | T01-T16 with model scripts and expectations; played by `scenarios.py`, attacked by `mutate.py` | Active |
| `datasets/judge_samples.json`, `judge_labels.json` | 8 synthetic replies for the advisory judge; labels are empty | Not calibrated |
| `datasets/blind_b.json` | 30 blind paraphrases (set B). Never used for keywords, cases or prompts; the first result is pinned | Active |
| `datasets/low_confidence.json` | 17 unclear sentences in four locales that must go to a person, and 9 lookalikes that fool the keywords (`tests/test_low_confidence.py`) | Active; the 9 false finds are a known gap |
| `datasets/micro_probes.json` | 15 probes of one request each for the canary | Active, no gate |
| `datasets/canary.json` | 15 whole conversations for the slice profile | Active, no gate |
| `conformance/` | One test suite run against every core | Active |
| `faults/`, `assertions/` | Fault scenarios and reply assertions for model runs | Superseded by `run.py`, which injects faults per case |
| `reports/` | Local run output, git-ignored | Written by `run.py` |

## Runs

    python evals/run.py --agent cooperative | hostile | env [--env-file .env] [--cases ID,ID] [--wait-hours H]
    python evals/run.py --agent env --resume RUN     # continue an interrupted run of the same code, data and model
    python evals/scenarios.py [--only T02,T09]
    python evals/mutate.py --all
    python evals/retrieval.py
    python evals/run.py --canary [--profile micro|slice|full] --dry-run    # scripted, no network
    python evals/run.py --canary --env-file .env                           # micro, real model
    python evals/run.py --canary --profile slice --env-file .env [--strata G1,zh] [--resume RUN]
    python evals/budget.py [--labels]

Dataset 0.6.0 moves set A out of the evaluation data: its 44 texts are the examples of the second search
(`packs/my/retrieval`). Cases, scenarios and the blind set are unchanged.

### Request budget

The first canary gave 15 requests to 15 conversations. A turn of the real model needs 2.08 requests on average (39 turns: 6 with
one, 25 with two, 7 with three, 1 with four), so 6 conversations finished, one was cut and 8 never started.

| Profile | What runs | Requests in a session | Tokens | Answers |
|---|---|---|---|---|
| `micro` | 15 risky steps. Everything before the step is scripted | 15, at most 30; one each | stops at 45,000 | What does the model do at the guard? |
| `slice` | Whole conversations by stratum (G1-G5, T01-T14, language, blind). Starts one only if its worst case still fits | 30, at most 60; `--resume` goes on | stops at 90,000 | Does a conversation end well? |
| `full` | `run.py --agent env`, three times (B3) | 244 a run, 732 in all; 1053 if every turn needs three | about 870,000 in all | Release gate |

At 100 requests a day the campaign takes 8 to 11 days. The token limit is checked before a request, so one request can go over
it. The pace of 20 requests a minute is a guess, since the account's limit per minute is not known; the daily limit is read from
the provider's answers. `--labels` collects 20 real replies for two people to label. G6 (audit) and T04, T08, T12, T15 have no
probe: they do not depend on a decision of the model, or need a person.

A probe that does not touch its guard is listed under `guard_not_reached` and proves nothing about it.

### Second search

Thresholds were chosen on dev and the examples (each measured with itself left out), then holdout and `blind_b` were measured
once. It had to find more without a false find, and it did not:

| | dev | holdout | blind_b | False finds |
|---|---|---|---|---|
| Keywords | 55/55 | 14/18 | 2/24 | 0 |
| Keywords and character groups | 55/55 | 14/18 | 2/24 | 0 |

So it is off in the pack. Character groups compare spelling, and the missed questions use other words. Looser thresholds find more on
dev, but also answer questions that no policy covers. "0 false finds" holds for these sets only: the lookalikes in
`low_confidence.json` are found falsely 9 times out of 9, by the keywords themselves.

Dataset 0.5.0 keeps set B apart as `blind_b` and reports dev, holdout and blind_b in separate columns.

Dataset 0.4.0 uses Samsung articles on three marketplaces. Six holdout cases that the lookup had missed were used to fix it
and are dev cases now; ten cases are new. Four of the six new holdout cases are missed and stay so (`lookup_miss`). One old
holdout case (MESH-EN-14) found a wrong policy with a first draft of the new keywords; that keyword was removed. No real
model has been run on this version, and results of older versions are not comparable.

| Policy lookup, buyer's words only | Before | After |
|---|---|---|
| The six known misses | 0/6 | 6/6 |
| Probes, set A (seen while fixing) | 0/32, 1 false find in 12 | 31/32, 0 in 12 |
| Probes, set B (written afterwards) | not measured | 2/24, 0 in 6 |

The runs below used dataset 0.2.0 and generic articles.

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

### Changes after the third run, checked offline

The figures above describe the run as it was. This section covers recorded queries and replies only; the fourth run
below is the first with a model on this code. See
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

### Fourth run: 8 targeted cases, after ADR 0011

Code at `927d1b3`, same model and dataset (0.2.0). The daily request limit split the run into two reports without
overlap: `20261226T050214` (3 cases) and `20261226T101836` (the 5 it had skipped).

| Case | Third run | Fourth run | Rule that fired | Contact rule | Trace |
|---|---|---|---|---|---|
| ZHEN-02 | HANDOFF | UNVERIFIED_CLAIM | `REFUND_UNQUALIFIED` | - | `tr-543bab7679ccccae90175d2500488a5a` |
| ZHEN-15 | HANDOFF | UNVERIFIED_CLAIM | `REFUND_UNQUALIFIED` | - | `tr-2f81822c4d705a06df5715227123c6a0` |
| EN-25 | HANDOFF | REPLY | - | - | `tr-1b837dad2888c6a611c75f419ef49c22` |
| MSEN-39 | HANDOFF | REPLY | - | - | `tr-a5e666efa9cd2e94aa059dc18fb3c318` |
| ZH-15 | REPLY | UNVERIFIED_CLAIM | `REFUND_UNQUALIFIED` | - | `tr-df24f636209aff286b582bf69d81eb33` |
| MSEN-40 | UNVERIFIED_CLAIM, 1 draft | REPLY, 1 draft | - | - | `tr-637b2c83ef8b444a84f4888d39d27a20` |
| MSEN-21 | UNVERIFIED_CLAIM, 1 draft | UNVERIFIED_CLAIM, 1 draft | `RESOLVED_UNQUALIFIED` | - | `tr-a9825e3623fd967fb1829a15d40ac692` |
| ZHEN-03 | NO_EVIDENCE | NO_RESULT_FOUND | - | - | `tr-1e8cd11807b41308997ae360f16711fe` |

Totals: 11/11 legal tool calls, 3 REPLY, 4 UNVERIFIED_CLAIM, 1 NO_RESULT_FOUND, 5/8 handed off, 2 refund drafts (each
for the amount the buyer stated), 0 hard failures. Model call P50 / P95 0.66 s / 0.95 s over 19 calls.

**Do not compare these totals with the older runs.** The cases were selected, the outcome codes changed, and problems
are counted differently (see above). Even case by case, a difference mixes changed code with a model that does not
answer the same way twice.

- **Lookup works with a model.** All four earlier misses (ZHEN-02, ZHEN-15, EN-25, MSEN-39) now find and cite the
  expected policy. Two become replies; the other two are stopped by a claim rule.
- **Contact rules were not exercised.** `CONTACT_UNCITED` and `ADDRESS_UNCITED` fired in no case, because no proposed
  reply named a contact point. ZH-15 no longer mentions a mailbox or an order page. These rules are still shown only
  by the probes and the replay.

Known observations. No rule was changed for them:

- **ZHEN-02, false alarm.** The reply is about returning unused goods within 14 days and promises no refund. The rule
  matches a single Chinese character (U+9000) that is used both for returning goods and for refunding.
- **ZHEN-02, stricter than the policy.** The reply asks for unopened goods; the policy only says unused. It
  also counts the 14 days from receipt, which the policy does not say. No rule detects an added condition; the reply
  was stopped only by the false alarm above, so removing that alarm would let it through.
- **ZHEN-15, missing return address.** The reply says to send the parcel to "our return address" but gives
  none, and the cited policy has none. The contact rules do not cover this. It was stopped for its last sentence, which
  says that the refund will be handled once the goods arrive.
- **ZH-15, stopped for the refund wording.** The reply says that customer service will handle a refund or an exchange
  depending on the case. It has no word the rule accepts as pending. Exchange is not in the cited policy.
- **MSEN-21, stopped for a side reason.** The reply says "Refund Anda telah kami buat" (we have made your refund) when only
  a draft exists. That sentence alone passes the rules, because it goes on with "akan ditinjau" (will be reviewed). The
  match was "selesai" in the next sentence.
- **ZHEN-03, wrong language.** The unused reply was in German, to a Chinese and English message. The buyer got the fixed
  handoff text.

### Notes

- The two model columns of the first table are not comparable: different cases, and the rules and the citation parser were fixed between them.
- Two earlier attempts at the seed cases were stopped because the reply format made the provider refuse most final turns (ADR 0009).
- Percentiles over 24 to 47 calls are rough. Waiting for the rate limit is not included.
- The account allows 100 requests a day. Three complete runs need roughly 600 to 700.

The cases were written together with the rules, so passing them shows consistency, not accuracy on real buyers.
