# Contract changelog

Schemas are versioned with semantic versions in `$id` and, where a record is stored or sent,
in `schema_version`. A breaking change needs a new major version, an ADR and new examples.

## 1.1.0

Additive, see [ADR 0012](../docs/adr/0012-extend-the-mesh-do-not-merge-references.md). Risk tier values are unchanged.

- `inbound-envelope`: optional `external_buyer_id`. 1.0.0 messages are still accepted; without a buyer, order tools are refused.
- `request-context`: optional `buyer_ref` and `conversation_ref`, derived by the server. Contexts live five minutes, so only 1.1.0 is accepted.
- `asset-record`: optional `source.conversation_ref`. Stored 1.0.0 records stay valid.
- `tool-spec`: optional `needs_buyer`.
- `trace-event`: new. Adds time, duration and conversation to what the audit trail held; `action` is now called `event`.
- Reserved in every caller payload: `buyer_id`, `buyer_ref`, `conversation_ref`.
- Policies (`mesh_knowledge`) may carry `window_days`, the return window as a number.
- Policies may carry `person_only`, `data_origin`, `source_url` and `observed_at`. New error code `RETURN_NEEDS_PERSON`, see [ADR 0014](../docs/adr/0014-articles-origin-and-bound-claims.md).
- Policies may carry `terms_confirmed` and `strict_window_days`. `policy.lookup` returns `match`, `refund.draft` returns `return_checks`, see [ADR 0015](../docs/adr/0015-doubt-goes-to-a-person.md).

- `seller-bundle` 1.0.0: new. What a seller hands over before real data may be used, checked by `scripts/onboard.py`.
- `policy.lookup` can return `match` as `second_search` or `unsure`, see [ADR 0016](../docs/adr/0016-second-search-budget-and-seller-admission.md). Packs name a `search` file.

## 1.0.0

- Initial `inbound-envelope`, `request-context`, `asset-record`, `tool-spec`, `config-release` and `error`.
