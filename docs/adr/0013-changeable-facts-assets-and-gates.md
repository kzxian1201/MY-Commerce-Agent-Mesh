# ADR 0013: Changeable facts, separate assets and gates that prove themselves

Status: accepted, 2026-12-27

## Decision

1. `product.check` is one read tool. Price, stock, purchase limit, budget and instalment eligibility are computed on
   the server for the buyer in the context. A missing instalment rule means "not eligible", an unknown buyer means
   that the limit cannot be confirmed. All product data and the instalment rule are synthetic.
2. Tools whose results change within minutes are listed in `volatile_tools`. Before a reply is accepted, the gateway
   repeats those calls. Any difference or failure ends in `FACT_CHANGED` and a person takes over. The stored draft
   carries `facts_as_of`, because stock can still change before the person sends it.
3. A reply that says "in stock", "you can buy", "within budget" or "EPP" needs evidence from such a lookup.
4. Cash-on-delivery checks list facts always and give a verdict only with a verified fee rule in force. The pack
   ships none, so the verdict is `NO_RULE_VERSION`. The check is a library; the model has no tool for it.
5. Asset records are durable in the journal. Bytes are files, because the journal cannot forget and erasure must.
   A conversation with everything derived from it, and every exact copy, serves retrieval or evaluation, not both.
6. A guard counts as tested only if a scenario turns red when the guard is switched off (`evals/mutate.py`). Faults
   exist in memory in a child process; the product has no switch for them.
7. Tone, language and added conditions are scored but never block. That needs 20 replies labelled by people with 80%
   agreement per item, and then a new ADR. There are no labels today.
8. Scripted runs, tests and faults cannot reach the network, so they cannot use up the provider's daily requests.

## Consequences

- Evidence is per turn, not per article. Changed by [ADR 0014](0014-articles-origin-and-bound-claims.md).
- The model needs the article number. There is no product search.
- "Within your budget" is only checked when the model passes the budget; without it the claim is refused.
- The knowledge index still reads the pack, not the asset registry. The separation rule is enforced where assets are
  registered; nothing feeds assets into the index yet.
