# What this repository does and does not show

Binding for the README, demos and any external description.

| Topic | Fact |
|---|---|
| Data | All shop prices, stock, policies, vouchers, orders and eval cases are invented and marked `synthetic_3pd_fixture`. Article codes and reference prices come from public Samsung pages. See [lineage](../packs/my/catalog/README.md). |
| Samsung and marketplaces | No connection, permission or data from any of them. Their real third-party terms were not checked. |
| Commercial value | Unproven. No seller has authorized an export. Do not claim customers, savings or validation. |
| Model quality | One model (`openai/gpt-oss-120b`) was run once on the 15 seed cases once on 16 regression and adversarial cases, and partly on a later subset. No complete run on the whole dataset exists. See [evals/README.md](../evals/README.md). Do not quote a pass rate. |
| Scenarios | T01 to T16 use a scripted model that makes the mistake on purpose. They show that the guard stops it, not how often a model does it. No real-model run exists on dataset 0.5.0. A canary of at most 15 requests is not a run; see [evidence](evidence/2026-12-27-closing-acceptance.md). |
| Shopping facts | 18 articles and two synthetic instalment rules. A claim must be proven for the article it names; both are recognised by word patterns. |
| Buyer identity | Order ownership relies on an account id in the signed message. The simulator sends one; no evidence exists that real channels do. |
| Cash on delivery | Differences are listed. No verdict is given, because no fee is verified. |
| Judge | Uncalibrated: 0 of 20 human labels. Its scores are not results. |
| Seed cases | 130, all synthetic and written by the same author as the rules. |
| Policy lookup | Literal keywords. On 24 paraphrases written after the last change it finds 2. The six misses known before are found, because the keywords were extended for them. Four holdout cases are missed. A miss always goes to a person. A false hit does not: 9 of 9 lookalikes ("my old phone is dead, which one should I buy") find the damage policy as a sure match, so there is no automatic handoff. Without an amount no refund draft opens; with the buyer's own order number and an amount, 9 of 9 open one. What is left is people: every reply waits to be released, and every draft waits for a refund approver. |
| Claim check | A filter, not a guarantee. On 12 unseen false claims it caught 10 when the buyer had asked about a refund, and none of the same 12 without that context. The first real-model run got one approval promise past it (fixed since) and had three honest replies blocked. This is why auto-send is not allowed. |
| Return terms | None is confirmed. The stricter limit of 7 calendar days counts, and a person approves every draft. |
| Seal and activation | Never verified. The mesh sees words, no photo, serial number or activation record. Every draft says so. |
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
