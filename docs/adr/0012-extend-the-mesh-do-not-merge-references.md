# ADR 0012: Extend this mesh; do not merge the reference repositories

Status: accepted, 2026-12-27

## Context

Eight reference repositories cover parts of the same ground: request identity, tool risk levels, an agent
loop, an evaluation harness, content and voice tools. Merging them would give several gateways, several
audit trails and several notions of "user". Reading them also showed that some expected parts do not exist
as code: context compaction in the agent loop is a design document, and the evaluation course has no resume.

## Decision

1. This repository and `returns-guard` at `340115d` are the only base. `returns-guard` stays unchanged
   (ADR 0004). Checks it lacks are made on the mesh side, before a request is sent to it.
2. No source is copied from the references. Seven of the eight carry no licence, so there is no right to
   copy; and several patterns are unsafe here: float amounts, a parameter that skips human approval, a rollback
   after a payment timeout, a quota where zero means unlimited. Ideas and test situations are rewritten
   against our contracts. See [reference-mapping.md](../reference-mapping.md).
3. Contracts grow by addition to 1.1.0. Risk tiers keep their values: `read`, `draft`, `handoff`, `execute`
   are what other documents call READ_ONLY, DRAFT, HUMAN_ESCALATE and EXECUTE.
4. A buyer is a server-side fact. The channel's signed message names an account; the server derives
   `buyer_ref` and `conversation_ref` from it with a keyed digest. A payload that carries these names is
   refused. Tools that declare `needs_buyer` are refused without both.
5. An order that belongs to another buyer looks exactly like one that does not exist.
6. The return window is a number on the policy (`window_days`). The policy is chosen by the buyer's words, not
   by the model. If several apply, the shortest wins; if none matches, the shortest on the channel. No
   delivery date or no window means no draft. Exceptions are made by a person in the approver's own tool.
7. A money argument of a read tool must have been stated by the buyer or returned by the server under the
   same name in this conversation turn. Drafts keep the stricter rule of ADR 0010.
8. The audit trail follows the `trace-event` schema and refuses free text.
9. Between turns only redacted buyer text and handled replies are carried over, never tool output, because prices and stock
   go stale. The window is cut by rule, without a model call. Summaries by a model are deferred: they can
   change an amount or an order number.
10. Triage that restricts a conversation is stored with it. Nothing in the mesh lifts the restriction.

## Consequences

- An order placed on one channel is not found from another channel unless the order directory links both
  accounts. A person has to help in that case.
- A buyer who mentioned a lawyer once gets no automatic draft in that conversation again. Lifting this needs a
  decision about who may do it, and is left open.
- The directory is synthetic. Whether real channels provide a stable buyer id is not known.
- The four failures that led to this are kept in [evidence](../evidence/2026-12-27-red-baseline.md).
