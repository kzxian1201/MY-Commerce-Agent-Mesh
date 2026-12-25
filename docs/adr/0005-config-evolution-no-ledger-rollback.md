# ADR 0005: Configuration evolves, the ledger never rolls back

Status: accepted, 2026-12-26. Contract and rules are frozen in Phase 1; storage and activation are Phase 2.

## Decision

1. Playbooks, reply templates, knowledge, triage policy and fee rules change only through:
   proposal, eval gate, human approval, activation.
2. The eval result is bound to the content digest. Any edit needs a new release and a new run.
3. A proposer cannot approve. Phase 2 must also prove that the approver is a human session.
4. Fee rules additionally need a source, a named verifier and an expiry date.
5. Rollback means activating an earlier approved version again, as a new event.
6. Ledger events, approvals and UNKNOWN refunds are not valid targets and have no rollback. An
   unknown refund is resolved by lookup with the same key.
7. Past reports keep the rule version they were made with. They are not recalculated on rollback.
8. The evolution core gets no credentials for, or path to, a ledger or approval store.

## Consequences

Handoff answers are never stored as knowledge directly. Until Phase 2, pack changes go through code
review and the development gate.
