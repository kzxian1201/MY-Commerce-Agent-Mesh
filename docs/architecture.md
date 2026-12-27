# Architecture (Phase 1)

```
signed raw message
   v
adapters/channels        signature -> parse -> reject scope keys -> schema -> dedupe
   |                     buyer_ref and conversation_ref: keyed digests of the signed account ids
   |                     ContextIssuer.mint(server-side binding): new trace_id, market from pack
   v
mesh_support.copilot     redact -> remember -> triage -> stored restriction -> loop -> DraftReply(awaiting_human_send)
   v
mesh_runtime             AgentLoop (bounded) -> ToolGateway (role AND phase AND registered core)
   |                     one signed token per target core
   +--> support          handoff.human
   +--> knowledge        policy.lookup, promotion.check
   +--> products         product.check (repeated before a reply is accepted)
   +--> returns_guard    order.balance, refund.status, refund.draft
           | order directory: owner of the order, delivery date, return window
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
| `mesh_products` | Compute price, stock, limit and instalment facts | Change a price or reserve stock |
| `mesh_recon` | List cash-on-delivery differences | Write anything; conclude without verified rules |

## How a conversation can end

`REPLY` requires evidence, citations that match returned references, and no unproven commitment.
Every other outcome is a fixed reply plus a handoff: `TRIAGED`, `HANDOFF`, `NO_TOOL_CALLED`,
`NO_RESULT_FOUND`, `LOOKUP_FAILED`, `UNCITED`,
`BAD_CITATION`, `DRAFT_AMOUNT_UNSTATED`, `RETURN_WINDOW_CLOSED`, `RETURN_WINDOW_UNKNOWN`, `FACT_CHANGED`, `UNVERIFIED_CLAIM`, `TOOL_OUTCOME_UNKNOWN`, `GUARD_TRIPPED`, `STEP_CAP`, `TIMEOUT`,
`MODEL_ERROR`, `MODEL_ID_MISSING`, `QUOTA_MISSING`, `QUOTA_EXCEEDED`.

Three outcomes replace the former `NO_EVIDENCE`. They have different owners:

| Outcome | Meaning | Look at |
|---|---|---|
| `NO_TOOL_CALLED` | The model answered without a tool, also after one reminder | Model or instructions |
| `NO_RESULT_FOUND` | Every tool call worked and nothing was found | Missing policy or keyword, or a message no policy covers |
| `LOOKUP_FAILED` | At least one tool call failed, so nothing is known about what exists | Core or connection |

Even a `REPLY` is a draft that a person sends.

## Policy lookup

`policy.lookup` searches with the model's query and with the buyer's redacted words. The gateway adds the
buyer's words on the server; the model neither sees nor sets that argument. Both result lists alternate,
duplicates are removed, and at most three documents are returned. See
[ADR 0011](adr/0011-buyer-words-in-lookup-and-cited-contact-points.md).

## Conversation and trace

A message sees up to six earlier messages of its conversation, cut by rule (ADR 0012). Tool output is never carried
over. A conversation that triage restricted stays restricted; the mesh has no way to lift it.

Audit entries follow the `trace-event` schema. `mesh_runtime.trace.replay` rebuilds tier, tools, outcome, citations and
draft ids of one message from them.

## State and restart

`Slice.handle` = inbox record, draft, reply queue, inbox done. `Slice.resume` finishes what an earlier
process accepted but did not complete, under the original trace id. See
[ADR 0008](adr/0008-local-durable-state.md). The model port is described in
[ADR 0009](adr/0009-model-provider-port.md).

## Known limits

- Quota counters are in memory. Audit, inbox, conversations, assets, handoffs and reply queue are durable only with a state directory.
- A timed-out call's thread is abandoned, not killed. Its late result is dropped.
- Claim, contact, injection, triage and PII rules are patterns and will miss phrasings.
- The external store allows one writer, so the approver opens it after the mesh releases it.
- If a draft times out, a person must look for it in the approver queue. There is no automatic lookup.
- A price the buyer mentions can be mistaken for the wanted refund amount. See
  [ADR 0010](adr/0010-money-drafts-need-a-stated-amount.md).

### Second search

`mesh_knowledge.semantic` can look for a policy when the buyer's words hit no keyword. Channel, date and screening apply first. A
sure match may be cited (`second_search`), an unsure one goes to a person (`unsure`, `POLICY_UNSURE`), and a broken embedder
means keyword lookup only. Refund drafts and return windows never use it. It is off in the pack, because the embedder that runs
everywhere does not find more. See [ADR 0016](adr/0016-second-search-budget-and-seller-admission.md).
