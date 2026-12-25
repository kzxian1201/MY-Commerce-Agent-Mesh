# Feasibility audit (summary)

Date: 2026-12-26. Decisions D1 to D8 were accepted by the project owner on the same day.
External facts below come from public web sources, some secondary. Verify them before use.

| # | Project | Rating | Phase 1 scope | Main trap |
|---|---|---|---|---|
| 1 | Agent infrastructure and MCP gateway | Split: contracts P0, MCP facade P1, semantic cache and shared memory P2 | Contracts, in-process gateway | Building services nobody calls |
| 2 | Engineering gates and evals | P0 | Scripts, not a platform | Quoting an overall pass rate |
| 3 | Transaction harness | P0 | Bounded loop | A general agent framework |
| 4 | Multilingual support | P0 | Copilot that drafts | Testing textbook Malay only |
| 5 | Data assets and redaction | Split: registry P0, bus P1 | Registry, redaction, erasure | A data bus without data |
| 6 | Promotions, policy, media | Split: structured P0, vector search P1, media P2 | Versioned policy and vouchers | Putting rules with dates into a vector store |
| 7 | Fine-tuning | P2 | Placeholder | Training on model output |
| 8a | Refund kernel | P0 | `returns-guard` as a process | Editing the kernel |
| 8b | Settlement reconciliation | P1 | None (`mesh_recon`) | Using rates from blogs |
| 9 | SOP and script quality | P1 | None | Scoring employees |
| 10 | Security conformance | P0 | Shared suite for every core | A separate "security service" |
| 11 | Channel connection | Simulator P0, real API P1 | Simulator | Assuming API access |
| 12, 13 | Content generation, clips | P2 | Placeholder | No difference from existing tools |

## Findings that shaped the design

- The pinned reconciliation engine models percentage fees selected by date. TikTok Shop reportedly
  charges a fixed RM0.50 per delivered order since February 2026 and SST on seller shipping fees
  since September 2026, so 8b needs a new core.
- Sources conflict on who pays when a COD parcel is refused. It is not encoded; triage sends it to a person.
- WhatsApp's business terms bar general-purpose AI assistants and allow customer support use.
- Data breach notification under the amended PDPA applies since 1 June 2025; guidance sets 72 hours.
- The largest risk is the absence of real seller data. See [boundaries.md](boundaries.md).

## Phases

| Phase | Exit or entry condition |
|---|---|
| 1 exit | Gates green with a red sample each; conformance passes; one trace links message, tools, draft and approval; 120 cases; one real model run three times, reported as is, with zero hard failures |
| 2 entry | One consenting seller, two channels, one full settlement cycle each, verified fee sources |
| 2 exit | 100 discrepancies reviewed by people with at most 5% false positives; one propose-activate-rollback drill with an unchanged ledger digest |
| 3 | Each extension needs written evidence of a Phase 2 failure it would fix |
