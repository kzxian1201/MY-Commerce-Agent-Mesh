# Architecture (Phase 1)

```
signed raw message
   v
adapters/channels        signature -> parse -> reject scope keys -> schema -> dedupe
   |                     ContextIssuer.mint(server-side binding): new trace_id, market from pack
   v
mesh_support.copilot     triage -> redact -> loop -> DraftReply(awaiting_human_send)
   v
mesh_runtime             AgentLoop (bounded) -> ToolGateway (role AND phase AND registered core)
   |                     one signed token per target core
   +--> support          handoff.human
   +--> knowledge        policy.lookup, promotion.check
   +--> returns_guard    order.balance, refund.status, refund.draft
           | JSON lines over a pipe
           v
        child process: pinned returns-guard 340115d + its own store
           ^
           | separate human approver session, never through the mesh
```

## Core boundaries

| Core | May | Must not |
|---|---|---|
| `mesh_contracts` | Validate, sign, declare | Do I/O beyond reading `contracts/`; know a market or brand |
| `mesh_runtime` | Run the loop and route tools | Hold money state; register an execute tool |
| `mesh_support` | Draft replies, queue handoffs | Send; talk to a ledger |
| `mesh_knowledge` | Return versions valid now on this channel | Return expired text; store balances or approvals |
| `mesh_assets` | Store redacted bytes with provenance | Store raw personal data; widen use on derivation |
| `returns-guard` (external) | Own ledger, approvals, refunds | Be edited, imported in process, or reached through its database |
| `mesh_evolution` (Phase 2) | Propose and activate configuration | Reach a ledger or approval store |
| `mesh_recon` (Phase 2) | Read settlements | Write anything; conclude without verified rules |

## How a conversation can end

`REPLY` requires evidence, citations that match returned references, and no unproven commitment.
Every other outcome is a fixed reply plus a handoff: `TRIAGED`, `HANDOFF`, `NO_EVIDENCE`, `UNCITED`,
`BAD_CITATION`, `UNVERIFIED_CLAIM`, `TOOL_OUTCOME_UNKNOWN`, `GUARD_TRIPPED`, `STEP_CAP`, `TIMEOUT`,
`MODEL_ERROR`, `MODEL_ID_MISSING`, `QUOTA_MISSING`, `QUOTA_EXCEEDED`.

Even a `REPLY` is a draft that a person sends.

## State and restart

`Slice.handle` = inbox record, draft, reply queue, inbox done. `Slice.resume` finishes what an earlier
process accepted but did not complete, under the original trace id. See
[ADR 0008](adr/0008-local-durable-state.md). The model port is described in
[ADR 0009](adr/0009-model-provider-port.md).

## Known limits

- Quota counters and assets are in memory. Audit, inbox, handoffs and reply queue are durable only with a state directory.
- A timed-out call's thread is abandoned, not killed. Its late result is dropped.
- Claim, injection, triage and PII rules are patterns and will miss phrasings.
- The external store allows one writer, so the approver opens it after the mesh releases it.
- If a draft times out, a person must look for it in the approver queue. There is no automatic lookup.
- The model may draft a refund for the full balance when the buyer named no amount (seen in both real runs).
  Nothing in code stops this; it reserves the balance until a person decides.
