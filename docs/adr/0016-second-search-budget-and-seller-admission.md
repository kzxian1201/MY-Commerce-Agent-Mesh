# ADR 0016: A second search that may only propose, request budgets, and admission of seller data

Status: accepted, 2026-12-27. Extends [ADR 0015](0015-doubt-goes-to-a-person.md).

## Decision

1. A second policy search runs only if the buyer's words hit no keyword. It sees only policies valid now on this channel. A sure
   match may be cited; an unsure one, or one whose policy is `person_only`, goes to a person. Refund drafts and return windows
   still need a keyword.
2. The embedder can be exchanged. `char-ngrams` needs nothing and gives the same result everywhere. Any other name is a sentence model
   served on this machine; other addresses are refused, because buyer text must not leave. Thresholds belong to one embedder.
3. A search is switched on only if it finds more on holdout or the blind set without one false or wrong find. `char-ngrams` found
   nothing more, so the pack says `mode: keyword`.
4. Set A became the examples of the search and left the evaluation data: a text serves retrieval or evaluation, not both.
5. The canary has profiles: one real request per probe (`micro`), or whole conversations that start only if they can
   finish (`slice`, resumable). Every case ends as completed, truncated, unrun or provider_error.
6. A seller hands over one signed bundle, kept outside the repository. `scripts/onboard.py` checks it and never writes to a pack.
   A row without source, named approver or end date, or out of date, is unverified. `ci_gate.py --release` reads the bundle
   again and trusts no stored result.
7. A synthetic pack cannot hold a courier fee rule; the development gate turns red.

## Consequences

- The blind result is still 2 of 24. The next step is a multilingual sentence model on the machine, new thresholds from dev and
  the examples, and a new blind set by somebody who did not write the keywords.
- Micro probes do not show how a model gets to a step. Slices and complete runs do.
- The bundle signature uses a shared key. It shows that the content was not changed, not who wrote it, and not that it is true.
- The settlement check needs a cycle without any difference. A real one may have explained differences; that needs a
  decision when the first seller hands one over.
- Personal data in a bundle is found by the pack's patterns. Names and addresses are not.
