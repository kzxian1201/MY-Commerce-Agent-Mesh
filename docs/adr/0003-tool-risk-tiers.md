# ADR 0003: Tool risk tiers and exposure

Status: accepted, 2026-12-26

| Tier | intake | escalated | Roles |
|---|---|---|---|
| `read` | visible | visible | as declared |
| `draft` | visible | hidden | never `viewer` |
| `handoff` | visible | visible | all |
| `execute` | never | never | none through the mesh |

## Decision

1. Exposure is role AND phase AND registration. Hidden tools are not sent to the model, and calling
   one returns `TOOL_NOT_EXPOSED`.
2. Phases only narrow.
3. The gateway refuses to register an execute tool. The tier exists in the contract so that such a
   tool can be described and recognised, not so that it can be called.
4. Argument schemas are closed objects without scope fields. JSON `number` is unsupported, so money
   can only be integer minor units.
5. A draft that times out is `TOOL_OUTCOME_UNKNOWN`. It is not retried; the loop stops and hands off.
6. The caller of a draft tool never supplies the idempotency key. The adapter derives the refund id
   from tenant, shop, trace and order.

## Consequences

One message can create at most one refund draft per order. A second amount for the same order needs
a new message or a person.
