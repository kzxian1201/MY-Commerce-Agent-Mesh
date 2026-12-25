# ADR 0001: Federation and process boundaries

Status: accepted, 2026-12-26

## Context

Thirteen candidate projects share scope, tools and data. One codebase per project would repeat
security checks; one large agent would mix money, knowledge and conversation.

## Decision

1. Cores are Python packages named `mesh_*` with one entry point, `CorePort.call(token, tool, args)`.
2. A core depends on `mesh_contracts`, and on `mesh_runtime` only if it is `mesh_support`. Other
   needs, such as redaction or screening, are passed in. `adapters/compose.py` wires everything.
3. Mesh cores run in one process in Phase 1. Every core still verifies the token, exposure and
   arguments itself, so moving one to another process does not change its checks.
4. `returns-guard` is always a separate process. Its top-level packages (`core`, `runtime`,
   `packs`, `evals`) have generic names, and it owns money state.
5. Cores never import adapters, packs, evals or sidecars. `check_repo.py` enforces this.

## Consequences

Checks run twice, in the gateway and in the core. The cost is small and accepted. There is no
network service, message bus or MCP server yet; an MCP facade must pass the same conformance suite.
