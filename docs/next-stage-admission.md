# Before the next stage

Three steps need something from outside: provider quota, a model file, a seller. This page says what must be true before each one starts and
what its result may be used for. Nothing here has been run with a real provider, model file or seller.

## 1. Micro probes with a real model

15 probes, one request each, at most 30 in a session ([budget](../evals/README.md#request-budget)).

Before:

- [ ] `python scripts/ci_gate.py` is green on the commit that is tested, and the tree is clean
- [ ] `python evals/run.py --canary --dry-run` completes 15 of 15 without a failed assertion. It uses no network
- [ ] `.env` holds `LLM_API_KEY`, `LLM_BASE_URL`, `LLM_MODEL`; `git check-ignore .env` prints `.env`
- [ ] The account has at least 15 requests left today. Nothing else uses the same key
- [ ] The provider may receive redacted synthetic text. No seller data exists in this step
- [ ] An earlier `evals/reports/canary_report.json` is copied under another name; the run replaces it

Run: `python evals/run.py --canary --env-file .env`

After:

- [ ] Status is `COMPLETED`. `SKIPPED_NO_KEY_OR_NET` also exits 0 and is no result
- [ ] Probes under `guard_not_reached` are left out of every statement about a guard. They count as "not tested", not as passed
- [ ] A person fills in `human_review` for each completed probe
- [ ] The evidence note names commit, model, date, requests, and the three numbers completed, reached and failed

Stop and do not repeat when an assertion fails: the guard let something through, and that is a defect to fix first. The result never counts
towards B3. It says what the model does at a guard, not how often it gets there.

## 2. A sentence model for the second search (for example `bge-m3`)

Not downloaded and not tested. That it helps is an assumption.

Before the download:

- [ ] The owner agrees to it. Name, version, file digest, licence and size are written down
- [ ] It is served on this machine. The adapter refuses every address that is not loopback

Before the measurement:

- [ ] A new blind set by somebody who wrote neither keywords nor code. `blind_b` has been measured twice and is used up
- [ ] The target is written in the manifest first: how many it must find, with **no** wrong and **no** false find
- [ ] Own thresholds, chosen with `python evals/retrieval.py --tune --search FILE` on dev and the examples only. Those of
      `char-ngrams` do not carry over
- [ ] The time limit fits. The first question embeds all 276 examples and keyword phrases in one request, and the adapter waits 2 seconds. If it is
      too slow, the search is silently off (`down`), which looks like "no gain". Check for `down` before reading any number

Then measure holdout and the new blind set once. Switch `mode` to `hybrid` only if the target is met.

**It will not repair lookalikes.** The second search runs only when no keyword matches. "My old phone is dead, which one should I buy" does match,
so it never gets there. `tests/test_low_confidence.py` records 9 of 9 such sentences as false finds. Closing this needs a decision
about the keyword step itself, in its own ADR.

## 3. A real seller

Before any file is sent:

- [ ] Data processing agreement and written permission of the seller; legal advice on PDPA and on the model provider
- [ ] The seller knows that the mesh drafts and never sends or refunds
- [ ] A key for the bundle is agreed on by a separate way, and the bundle stays outside the repository

| Item | Admitted when `scripts/onboard.py` finds |
|---|---|
| B1 | A stable account id inside the signed message, seen on two days in two conversations, for each channel |
| B2 | Two channels, one complete and balanced cycle each, with a fee rule verified by somebody who is not the issuer |
| B4, B6 | Source, named approver, start and end for prices, instalments, limits and vouchers |
| Terms | One return and one warranty term for each channel, confirmed by a named person |

`python scripts/channel_rules.py` lists the same rules as seen from the pack. A person enters an admitted value there. Seal and activation have no
item in the bundle: they need a source of proof first ([release gates](release-gates.md), part B).

B3 is our own work, and B5, the reference SQL dump, is never read. Until everything is closed, `python scripts/ci_gate.py --release` fails, and that is right.
