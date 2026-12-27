# ADR 0014: Real article names, declared origin and claims bound to one article

Status: accepted, 2026-12-27. Replaces the first consequence of [ADR 0013](0013-changeable-facts-assets-and-gates.md).

## Decision

1. The catalogue uses public Samsung article codes. Everything a seller decides is invented and says
   `data_origin: synthetic_3pd_fixture`. Lineage: [catalogue README](../../packs/my/catalog/README.md).
2. The public price is a reference with address, time and page digest. It is never returned to a model, because a buyer
   would read it as the shop's price.
3. A tool result can name its `subject`, one article. "In stock", "you can buy", "within budget" and "EPP" need
   evidence about the article that the clause names. Without a name it is the last one mentioned, else the next one,
   else all that were looked up. "Both" or "all" means every article mentioned. A model without its variant means all
   its variants that were looked up. An unknown model, or one that was not looked up, has no proof.
4. How articles are named is pack data (`product_terms`). The core contains no brand and no model name.
5. Policy keywords may combine parts: `send + back` (both, any order), `deliver*` (beginning of a word), `!refund`
   (must be absent).
6. A policy can be `person_only`. If the buyer's words match it, no refund is drafted (`RETURN_NEEDS_PERSON`). Used
   for opened or activated goods.
7. `ProductCore.take` books a sale in one step. It is not a tool; it exists so that tests can sell the last unit while a
   reply is being written.

## Why six policy lookups failed

Not chunking: a policy is one short text. The index looked for fixed, contiguous phrases taken from the wording of the
dev cases. "Send it back" did not match "send one back". Formal Malay verbs were missing, for example "pulangkan", "belum
tiba". The Chinese words were about clothes. Cash on delivery was known by its name, not by "pay the courier in cash".

## Consequences

- The six cases are found. This does not generalise: on 24 paraphrases written after the change, the lookup finds 2
  (`evals/retrieval.py`). Keywords cannot close this gap. A semantic index or a larger real corpus is needed, and a
  miss hands the buyer to a person.
- In a real run the model also sends its own query. How much that helps is not measured on this dataset.
- Naming is recognised by patterns. A nickname ("the big Ultra") is no name; the claim is then checked against the last
  article mentioned, or all that were looked up. "These phones are in stock" after a list is checked against the
  last article only.
- Opened goods are recognised by the buyer's words. If the buyer does not say it, a draft is made and the approver decides.
- Return days differ by reason. If several policies match, the shortest window counts.
