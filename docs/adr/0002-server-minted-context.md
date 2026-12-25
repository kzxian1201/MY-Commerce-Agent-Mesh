# ADR 0002: Server-minted request context

Status: accepted, 2026-12-26

## Decision

1. `RequestContext` is minted from a server-side channel binding. Inbound messages use a different
   schema, `InboundEnvelope`, which has no scope fields.
2. A payload carrying a scope key at any depth is rejected with `SCOPE_CALLER_FIELD`. It is not
   ignored, because silent dropping hides attacks and integration mistakes.
3. `trace_id` is reserved too. A sender's correlation id is stored as `external_ref` only.
4. The market value (`MY` today) is injected from the pack registry. The schema checks its format
   and does not hard-code it, so the contract stays market-neutral.
5. The context is signed per target core with HMAC-SHA256 and a key derived from the master key and
   the core id. It carries an audience and expires after five minutes.
6. `channel_id` is opaque (`ch_01`). Brand names appear only in `packs/`.

## Consequences

A leaked core key cannot sign for another core. Keys are created per process today; a deployment
needs managed keys and rotation. Reuse of a token on the same core before expiry is not detected.
