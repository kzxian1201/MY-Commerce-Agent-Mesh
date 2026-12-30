# Capability matrix

What this repository covers, and what it does not. It is one path in depth, not a platform: a buyer's question, a lookup, a refund
draft, a person. [boundaries.md](boundaries.md) stays binding; if this page and that one differ, that one counts.

**How to read the state.** *Closed*: works on synthetic data, and a gate turns red when it breaks. *Skeleton*: code and tests exist, but
the result that would make it useful is missing. *Planned* or *out of scope*: no working code. No state means "in production".

## Closed: locked kernel and gates

| Capability | Where | Proof | Limit |
|---|---|---|---|
| Refund kernel, locked | `returns-reconcile-guard@340115d`, own process | `scripts/verify_pin.py --full` | A separate repository, used as is. No money can move from here |
| Server-minted identity and scope | `cores/mesh_contracts` | T10, T16 | No login; a real channel's buyer id is unproven (B1) |
| Tool tiers, stated amounts, return window | `cores/mesh_runtime`, `adapters/returns_guard` | T02, T09, T13 | Drafts only |
| Claims need proof | `packs/my/claims.py` | T05-T07, T11 | Word patterns; will miss wording |
| Doubt goes to a person | `mesh_support.copilot` | T09, `tests/test_low_confidence.py` | Works only if the lookup notices the doubt, see below |
| Fault gate | `evals/mutate.py` | 30 selected guards, each switched off once | Chosen by hand; not mutation coverage of all code |
| CI in parallel shards | `.github/workflows/ci.yml` | 7 jobs, passed on `ddcbec2` | Later commits count only after their own run |

## Skeleton: built, not closed

| Capability | Exists | Missing |
|---|---|---|
| Policy search by meaning | Keyword lookup, a port for a sentence model, blind set | **`blind_b` 2 of 24.** The second search gave no gain and is off. Keywords are also fooled: 9 of 9 lookalikes, such as "my old phone is dead, which one should I buy", find the damage policy |
| Real-model evaluation | `micro`, `slice` and full profiles with hard budgets | **B3: 0 of 3 complete runs** |
| Judge | Rules and a statistic for agreement | 0 of 20 human labels; it only advises |
| Seller admission | `scripts/onboard.py` checks a signed bundle | B1, B2, B4, B6 and the terms are open; B5 stays forbidden |
| Malaysian marketplace rules | `packs/my/channel_rules.json`: who signed which rule for Shopee, Lazada, TikTok Shop | Nobody has signed any. All courier fees are empty. Each open rule blocks a release |
| Cash-on-delivery check | `cores/mesh_recon` lists differences | No verdict without a verified fee |
| Asset register | `cores/mesh_assets` | No real asset or seller |

## Planned or out of scope

| Capability | State | Note |
|---|---|---|
| Configuration changes with approval and rollback | Planned | `cores/mesh_evolution` holds a README only |
| Sentence model on this machine | Planned | Conditions in [next-stage-admission.md](next-stage-admission.md); never tested |
| Real channel connection | Planned | Needs approval by the platform and a seller |
| Images, clips, voice | Out of scope | `sidecars/` holds a README only |
| Vector retrieval as its own service | Out of scope | The second search is a function inside one core |
| Full middle platform: labelling, fine-tuning, content production, analytics, CRM | Out of scope | Not started |

## Against the reference material

The reference material came as 8 archives, and its overview picture shows 11 projects. This repository is **not** 8 or 11 projects and
should not be counted that way. The references are far broader. The mesh took ideas for one path and went deeper there; which idea
came from where is in [reference-mapping.md](reference-mapping.md).

| Reference area | Here |
|---|---|
| Agent safety | Closed on synthetic data, with the locked kernel instead of its refund code |
| Agent loop | Closed for one conversation path |
| Evaluation | Skeleton: scripted scenarios are closed, real-model runs and judge are not |
| Shared tool services | Partly: registry, scope, trace, quota in memory. No separate service |
| Data platform | Only the idea of raw, review, export, as asset register and seller admission |
| Material library | Not built. Asset records only |
| Clips, content, voice | Out of scope |
