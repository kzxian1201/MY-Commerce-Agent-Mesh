# ADR 0006: Asset provenance and personal data

Status: accepted, 2026-12-26; storage and separation of uses extended by ADR 0013

## Decision

1. Every stored item is an `AssetRecord` with source, usage basis, allowed uses, trust and lineage.
2. Text is redacted before storage. Phase 1 has no store for raw text.
3. `sha256` covers the stored, redacted bytes. A plain digest of raw text with a phone number could be
   brute-forced. If raw storage is added, its fingerprint must be an HMAC kept in the restricted zone.
4. An unknown basis allows no use. Use needs approval by a reviewer role and a matching purpose.
5. A derived asset cannot have wider use than its parent.
6. Erasure follows `derived_from` to every descendant and leaves tombstone records without content.
7. Unscanned or restricted assets cannot be approved. Images stay `unscanned` until a scanner exists.
8. Buyer text is redacted before it reaches a model provider, which is an external party.

## Consequences

Short messages and complaints are kept. Names and addresses are not detected, so redacted text is
still treated as personal data. Backups and exports made outside the registry are not covered by erasure.
