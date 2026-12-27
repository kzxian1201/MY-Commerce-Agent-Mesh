# mesh_recon

`cod.py` compares cash-on-delivery orders with courier remittances. It lists facts (missing, duplicate, wrong amount,
wrong net) and gives a verdict only with a verified fee rule in force; otherwise `NO_RULE_VERSION`. It is a pure function:
no tool for the model, no writes, no import of real settlement files yet.

Still Phase 2: per-order and category fees, tax on fees and on shipping, settlement cycles. The pinned `returns-guard`
engine models only percentage fees chosen by date, and that kernel is not modified (ADR 0004).

Entry gate for real use: one consenting seller, two channels, one full settlement cycle each, plus fee sources verified
by a named person. The assumed fee formula (fixed part plus basis points, rounded down) has to be confirmed too.
