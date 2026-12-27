# ADR 0008: Minimal durable state on one machine

Status: accepted, 2026-12-26; assets became durable with ADR 0013

## Decision

1. Audit trail, inbox, handoffs and the reply queue share one append-only journal. A state change is a
   new record; nothing is updated or deleted. A unique key per stream makes "first writer wins" atomic.
2. The directory is the `state_dir` argument, else `MESH_STATE_DIR`, else memory only. It holds
   `mesh.sqlite` and `returns_guard.sqlite`. The mesh never opens the second file; returns-guard owns it.
3. One process owns the files. A second one is refused with `STORE_UNAVAILABLE`.
4. A message is recorded before processing and closed afterwards. An unfinished one is resumed with its
   original trace id. The refund id derives from that trace, so a second attempt cannot reserve twice.
5. The inbox stores redacted text. Message ids and bodies are HMAC digests under the channel secret.
6. The reply queue records what a person did (`handled`, `discarded`), once, and not by the actor that
   wrote the draft. It cannot approve a refund; that stays in returns-guard.
7. If the audit cannot be written, the action fails.

## Consequences

- Changing the channel secret resets deduplication.
- A resumed message is processed from redacted text, without its conversation id or attachments.
- If a process dies after the refund draft and the model decides differently on the second attempt, the
  first draft stays in the approver queue. Both carry the same trace id. The approver sees it; money does
  not move.
- A message that crashes the process on every attempt is retried on every resume. There is no poison queue.
- Quota counters are still in memory. No retention, encryption at rest or backup exists.
- SQLite on one machine is not a multi-instance design.
