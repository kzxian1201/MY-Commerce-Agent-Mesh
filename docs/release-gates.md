# Release gates

`python scripts/ci_gate.py --release` computes the current list. This page says who can close each item
and what counts as closed. Both parts must be empty before a release.

## A. Code and configuration we can close

| Item | Closed when |
|---|---|
| Real-model evaluation | Three complete runs on the current dataset version, zero hard failures, reported as they are. Subset runs do not count. |
| Policy lookup misses | No case carries `lookup_miss`, without tuning on holdout cases, and another kind of index reaches a target, set in advance, in one measurement on a new blind set written by somebody else (`blind_b` has been measured twice). Nobody may tune on either |
| Quota in memory | It survives a restart |
| Judge | 20 replies labelled by a named person, 80% agreement per item, and an ADR on whether it blocks |
| State files | Encryption at rest, retention period and a tested restore |
| Draft policy | `unstated_amount` is `block` and `allow_shops` is empty, or the exemption has a named owner and reason |

The first item also depends on the provider account: it allows 100 requests a day. Three complete runs
need about 730 requests (8 days), or 1050 if the model looks up more; `evals/budget.py` shows how this is counted.

## B. External and compliance blockers

No code change in this repository closes these.

| Item | Needed from | Closed when |
|---|---|---|
| Data processing agreement | Model provider, seller, legal advisor | Signed, covering cross-border transfer and retention of redacted buyer text |
| Login and roles | Identity provider chosen by the operator | Agents and approvers sign in; the drafting actor cannot be the approver |
| Key custody | Operator | Master, channel and provider keys live in a managed store with rotation |
| Real seller data | A consenting seller | Two channels, one full settlement cycle each, with written permission |
| Policies | The same seller | A named person confirms each policy; the pack becomes `active` and `verified` |
| Fee and tax sources | Named verifier | Each rate has a source and an expiry date |
| Buyer identity | Marketplace and chat platforms | The signed message carries a buyer id that stays the same; the link between accounts on several channels has a source |
| Courier fees and settlements | Seller and courier | A verified rule in `fees/cod_fees.json` and one settlement cycle that reconciles |
| Prices, limits, instalments | Merchandising | Rows in `packs/my/catalog` are no longer `synthetic_3pd_fixture` and name their source |
| Return terms | Seller, per channel | A named person confirms them; only then may `terms_confirmed` be true |
| Seal and activation | Seller | A source that proves them, for example photos at the courier desk or an activation check by serial number |
| Channel rules | Seller, per channel | Each row of `packs/my/channel_rules.json` is `verified`, with source, named approver, start and end (`scripts/channel_rules.py`) |
| Return window | Seller | How the days are counted (from which event, calendar days or 24 hours) |
| Channel access | Marketplace and chat platforms | API access approved for this use |

## C. Admission of seller data

`scripts/onboard.py` checks what a seller hands over against B1, B2, B4, B6 and the return and warranty terms. The release gate
reads the bundle again on every run. Without one, all of them are open. B3 counts complete real-model runs. B5, the reference SQL
dump, has no way to be closed here: it is neither read nor accepted as a source. Checklist:
[packs/my/ingestion](../packs/my/ingestion/README.md). An item that is closed here still has to be entered in the pack by a
person, so parts A and B stay as they are until that is done.

Until part B is closed, the statements in [boundaries.md](boundaries.md) apply unchanged.
