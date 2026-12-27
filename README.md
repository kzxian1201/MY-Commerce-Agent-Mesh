# MY-Commerce Agent Mesh

An engineering template for a guarded, multi-core agent federation for multichannel commerce in
Malaysia. Phase 1 covers one path only:

    mixed-language question -> policy/order lookup -> refund draft -> human approval queue

> **Status: engineering template on synthetic data.** Articles have public Samsung codes; prices, stock, vouchers and
> orders are invented ([lineage](packs/my/catalog/README.md)). Not connected to Samsung. No seller has supplied data, no real channel
> is connected, one model was tried on a few synthetic cases, and no fee or tax rate is verified. Nothing here is commercially
> validated. See [docs/boundaries.md](docs/boundaries.md).

## Run

Python 3.11+, git, and `returns-guard` checked out next to this folder (read only; or set
`MESH_RETURNS_GUARD_REPO`). There are no runtime dependencies; tests need `pytest`.

```
python -m pytest                      # tests and conformance suite
python scripts/check_repo.py          # static checks
python scripts/verify_pin.py --full   # pinned returns-guard: content, parity, its own tests
python scripts/ci_gate.py             # all of the above, tests in 4 shards, plus the fault gate
python evals/scenarios.py             # release scenarios T01-T16
python evals/mutate.py --all          # switch off each guard once; every fault must be caught
python evals/retrieval.py             # recall of the policy lookup on paraphrases
python evals/run.py --canary --dry-run    # shape of the real-model sample, no provider
python evals/run.py --agent cooperative   # 130 cases and the scenarios, no provider
python scripts/ci_gate.py --release   # adds release blockers; fails by design today
```

State is kept in memory unless `MESH_STATE_DIR` names a directory. Model settings: see `.env.example`.

CI is defined in `.github/workflows/ci.yml` and needs the repository variable `RETURNS_GUARD_REPOSITORY`.

## Layout

| Path | Role |
|---|---|
| `contracts/` | JSON Schemas, error codes, valid and invalid examples |
| `cores/mesh_contracts` | Schema validator, signed context, tool declarations, core port |
| `cores/mesh_runtime` | Bounded loop, tool gateway, triage, claim check, redaction, quota |
| `cores/mesh_support` | Copilot that produces drafts and conversation memory; it cannot send |
| `cores/mesh_knowledge` | Versioned policy and promotion lookup |
| `cores/mesh_assets` | Asset provenance, redaction, purpose limits, erasure |
| `cores/mesh_products` | Price, stock, purchase limit and instalment facts, read only |
| `cores/mesh_recon` | Cash-on-delivery differences; no verdict without a verified fee |
| `cores/mesh_evolution` | Phase 2 placeholder |
| `adapters/` | Channel simulator, SQLite journal, scripted and OpenAI-compatible models, returns-guard process client, composition |
| `packs/my/` | Everything specific to Malaysia, including channel names |
| `evals/` | Synthetic cases and the conformance suite run against every core |
| `sidecars/` | Phase 2+ placeholder |

Start with [docs/architecture.md](docs/architecture.md) and the [ADRs](docs/adr/).
