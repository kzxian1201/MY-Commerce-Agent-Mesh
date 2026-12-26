# Release gates

`python scripts/ci_gate.py --release` computes the current list. This page says who can close each item
and what counts as closed. Both parts must be empty before a release.

## A. Code and configuration we can close

| Item | Closed when |
|---|---|
| Real-model evaluation | Three complete runs on the current dataset version, zero hard failures, reported as they are. Subset runs do not count. |
| Policy lookup misses | No case carries `lookup_miss`, without tuning on holdout cases |
| Quota and assets in memory | Both survive a restart |
| State files | Encryption at rest, retention period and a tested restore |
| Draft policy | `unstated_amount` is `block` and `allow_shops` is empty, or the exemption has a named owner and reason |

The first item also depends on the provider account: it allows 100 requests a day and three complete runs
need roughly 600 to 700.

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
| Channel access | Marketplace and chat platforms | API access approved for this use |

Until part B is closed, the statements in [boundaries.md](boundaries.md) apply unchanged.
