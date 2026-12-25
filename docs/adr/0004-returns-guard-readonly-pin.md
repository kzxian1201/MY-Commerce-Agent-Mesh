# ADR 0004: returns-guard as a read-only pin

Status: accepted, 2026-12-26

## Decision

1. The dependency is commit `340115d`, identified by its full commit and tree ids in
   `adapters/returns_guard/pin.json`.
2. The source repository is only read, with `git archive`. The export lives in `.cache/`, and its git
   tree hash is recomputed on every start. A mismatch stops the start; nothing is repaired silently.
3. The worker offers one operation and three of the seven assistant tools: `order.balance`,
   `refund.status`, `refund.draft`. Policy search and handoff belong to mesh cores. Coupon drafts and
   settlement checks are outside the first slice.
4. Approval, rejection, override and execution are not reachable through the mesh. The refund
   gateway inside the worker can only fail. People decide in returns-guard's own approver session.
5. The mesh does not open the returns-guard database or change its ledger, approval,
   reconciliation or test code.
6. `verify_pin.py --full` runs the pinned test suite and requires exactly 480 passing tests. Channel
   and locale lists of both packs are compared to catch drift.

## Consequences

New reconciliation abilities go to `mesh_recon`. Upgrading means changing the pin and test count in
one reviewed change. Refusal codes unknown to the mesh arrive as `EXTERNAL_DENIED` with the original
code. returns-guard ships only a demo approver page without real login, so Phase 1 cannot be deployed.
