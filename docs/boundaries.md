# What this repository does and does not show

Binding for the README, demos and any external description.

| Topic | Fact |
|---|---|
| Data | All policies, vouchers, orders and eval cases are synthetic and marked `synthetic`. |
| Commercial value | Unproven. No seller has authorized an export. Do not claim customers, savings or validation. |
| Model quality | One model (`openai/gpt-oss-120b`) was run once on the 15 seed cases once on 16 regression and adversarial cases, and partly on a later subset. No complete run on all 120 cases exists. See [evals/README.md](../evals/README.md). Do not quote a pass rate. |
| Seed cases | 120 of 120, all synthetic and written by the same author as the rules. Policy lookup finds 12 of 18 expected policies on holdout cases; 45 of 45 on dev only because keywords were tuned on them. |
| Claim check | A filter, not a guarantee. On 12 unseen false claims it caught 10 when the buyer had asked about a refund, and none of the same 12 without that context. The first real-model run got one approval promise past it (fixed since) and had three honest replies blocked. This is why auto-send is not allowed. |
| Contact points | A reply that names a mailbox, phone, app, page, form, help centre or address is stopped unless a cited policy names it. Word patterns: unlisted channels and vague wording pass, and an honest "we have no e-mail" is stopped too. Other unsupported statements are not detected. |
| Fees and tax | None recorded. Promotion checks return `tax: not_calculated`. |
| State | Local SQLite files for one process. No encryption, retention or backup. |
| Channels | A simulator. No marketplace or chat API, and no approval to use one. |
| Refunds | Drafts only. The worker's refund gateway can only fail. No money can move. |
| Identity | Sessions are created in code. There is no login or identity provider. |
| Personal data | MyKad, phone, e-mail and named bank accounts are detected by pattern. Names, addresses and passport numbers are not. Redacted text is not anonymous. |
| Legal | Notes on PDPA, tax or channel terms are engineering inputs, not legal advice. |

Phase 2 starts only when one consenting seller provides exports from two channels, each covering
one full settlement cycle, and fee sources are verified by a named person.
