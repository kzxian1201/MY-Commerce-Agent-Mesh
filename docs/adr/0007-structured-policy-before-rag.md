# ADR 0007: Structured policy before retrieval

Status: accepted, 2026-12-26

## Decision

1. Validity dates, channels, versions and voucher arithmetic are exact data, checked by code.
   Start is inclusive, end is exclusive, and offsets are required.
2. Two active versions of one policy on one channel refuse to load.
3. Retrieval only chooses between versions that are already valid. Phase 1 uses keyword matching.
4. Every result has a citable reference, `policy-id@version`. A reply based on one must cite it.
5. Text that looks like instructions is withheld, cannot be cited and is not evidence.
6. Discounts use integer minor units on the original subtotal, rounded down. Codes combine only when
   their stacking groups differ. Tax is reported as not calculated.
7. Vector search may be added when it beats this baseline on Recall@5 for each language, on cases
   not used to tune it.

## Consequences

Phrasings without a known keyword find nothing, and the conversation goes to a person. That is
measurable and safe, and gives vector search a baseline to beat.
