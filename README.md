# MY-Commerce Agent Mesh

An engineering template for a guarded, multi-core agent federation for multichannel commerce in
Malaysia. Phase 1 covers one path only:

    mixed-language question -> policy/order lookup -> refund draft -> human approval queue

> **Status: engineering template on synthetic data, not for production.**
>
> - **Data.** Article codes and reference prices were read from public Samsung Malaysia pages (`public_web_observed`). They are not a
>   confirmed RRP. Shop prices, stock, vouchers, orders and settlements for Shopee, Lazada, TikTok Shop and the webstore are invented
>   (`synthetic_3pd_fixture`), not real back-office records. See the [lineage](packs/my/catalog/README.md).
> - **Checked.** `v0.5.0-dev` passed the development gate, and [CI](https://github.com/kzxian1201/MY-Commerce-Agent-Mesh/actions/workflows/ci.yml)
>   passed on `ddcbec2`, which adds only the CI trigger fix. Both use
>   [`returns-reconcile-guard@340115d`](https://github.com/kzxian1201/returns-reconcile-guard/commit/340115df32584b41fc2d9c3bf3c7f091dd2a8388).
> - **Not ready.** `--release` is blocked by design. Complete real-model runs: 0 of 3.
>   [Blockers B1-B6](docs/evidence/2026-12-27-closing-acceptance.md#remaining-blockers) are open. No seller or real channel is connected, and
>   nothing is commercially validated ([boundaries](docs/boundaries.md)).
> - **Independent.** Not affiliated with or endorsed by Samsung or any marketplace. Names and trademarks belong to their owners.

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
python evals/retrieval.py             # recall of the policy lookup, with and without the second search
python evals/run.py --canary --dry-run    # 15 one-request probes for a real model; here scripted, no provider
python evals/budget.py                # requests and days a real-model run needs
python scripts/onboard.py packs/my/ingestion/bundle.template.json --dry-run   # check of seller data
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

Start with [docs/architecture.md](docs/architecture.md) and the [ADRs](docs/adr/). What is closed, half built or out of scope:
[capability matrix](docs/capability-matrix.md). What must be true before the next step: [admission](docs/next-stage-admission.md).

## License

[MIT](LICENSE) for the code, documents and synthetic data of this repository. It gives no rights to third-party trademarks or web pages, and does
not cover `returns-reconcile-guard`, which is a separate repository.
