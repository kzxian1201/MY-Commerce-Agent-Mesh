# ADR 0010: Money drafts need an amount the buyer stated

Status: accepted, 2026-12-26

## Context

In both real-model runs the model drafted a refund for the full balance although the buyer had named no
amount, against its instructions. No money moved, but the balance was reserved until a person decided.

## Decision

1. The gateway lets a draft tool run only if the buyer's message holds exactly one distinct, readable
   amount and every `*_minor` argument equals it. Otherwise the result is `DRAFT_AMOUNT_UNSTATED`: the
   owning core is not called, the loop stops and a person takes over. A gateway built without a guard
   refuses every money draft.
2. `packs/<id>/draft_policy.json` is the configuration hook. `unstated_amount` is `block` or `allow`;
   `allow_shops` lists `{"tenant", "shop"}` pairs. The shipped file blocks with an empty list. Unknown
   keys or values stop the pack from loading.
3. An exemption covers a missing or unclear amount only. An amount that differs from the stated one is
   always refused. Every use is audited as `gateway.draft_exempt`, and any exemption is a release blocker.
4. A reply before any tool call is never used. The model gets one chance to look the question up, then
   the conversation is handed off with `NO_TOOL_CALLED` (called `NO_EVIDENCE` until ADR 0011).

## Consequences

"Please refund everything" and "refund 45" without a currency go to a person. A stated price can still be
taken for the wanted refund ("I paid RM120, it is broken"); the approver has to notice. The order number
is not checked against the buyer's text; the owning core still checks that it belongs to the shop.
