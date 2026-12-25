# mesh_recon (Phase 2 placeholder, no code)

Read-only settlement reconciliation: fixed per-order fees, category rates, tax on fees and on
shipping, COD state. It is a new core because the pinned `returns-guard` engine models only
percentage fees chosen by date, and that kernel is not modified (ADR 0004).

Entry gate: one consenting seller, two channels, one full settlement cycle each, plus fee sources
verified by a named person. Without verified rules the only allowed answer is `NO_RULE_VERSION`.
