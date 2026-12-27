# Reference mapping

Reference material was sampled, not audited line by line. Ideas were used; no source code, prompt,
fixture, key or brand name was copied. The archives stay outside this repository.

The chat export inside the sales platform reference was neither opened nor imported: it may hold personal data.

| Reference | Idea kept | Changed or rejected |
|---|---|---|
| Agent safety demo (7 stages) | Ownership checks per buyer (`adapters/returns_guard/orders.py`), role and phase exposure, claims need proof, red-team gate | Rejected: rollback after a payment timeout, float amounts, a parameter that skips human approval, global security switches |
| Agent loop | Step and time limits, trace of each step, handoff when unsure; dropping tool output between turns and a bounded window (its T1 and T2, `mesh_support/memory.py`) | Time limit also covers a single hung call; exception text is not returned to the model; taught answers are not stored without review; T3 and T4 (summaries by a model) are deferred |
| Shared MCP services | Trace per call, usage per caller, tool registry with versions | Per-shop scope instead of project keys; missing quota denies; registered tools only. An MCP facade is Phase 2 |
| Evaluation course | Deterministic checks first, expectations hidden from the agent, unknown is not a pass; price change, stock out and lost answer as situations | No model judge until it is calibrated against people |
| Sales data platform | Raw to staging to review to export | Short messages are kept ("cod?" is a real question); sensitive text is redacted, not dropped; Malaysian identifiers |
| Material library | Search text describes an asset; manual and machine descriptions stay separate | Validity, price and voucher rules are structured data, not retrieval |
| Clip, content and voice agents | Human review of generated media | Sidecar placeholders only, see [sidecars](../sidecars/README.md) |
| `returns-guard` at `340115d` | Ledger, approval and refund kernel | Used as is, in its own process |
