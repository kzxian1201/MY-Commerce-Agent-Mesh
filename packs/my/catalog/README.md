# Catalogue and data lineage

18 Samsung articles as a shop on third-party platforms (3PD) could list them: 9 phones, 2 tablets, 2 watches, 2 earbuds,
2 monitors, 1 washing machine. This project is not connected to Samsung or to any marketplace.

Every row carries `data_origin`. `scripts/check_repo.py` refuses a row without it.

| Data | File | Origin | What it is |
|---|---|---|---|
| Article code, name, storage, colour | `products.json` | Public pages | Codes come from the pages; names are shortened |
| `rrp_minor` | `products.json`, `public_refs.json` | Public pages, seen 2026-12-27 | Online price listed at that moment. It may contain a promotion. It is not confirmed as the RRP |
| `price_minor` | `products.json` | `synthetic_3pd_fixture` | Invented shop price. The only price a model can see |
| Stock, purchase limit, channel listing, `epp_eligible` | `products.json` | `synthetic_3pd_fixture` | Invented |
| Instalment (EPP) minimum and months | `epp.json` | `synthetic_3pd_fixture` | Invented. Not the official programme and not a bank offer |
| Vouchers | `../promotions/vouchers.json` | `synthetic_3pd_fixture` | Invented codes, all start with `SYN` |
| Shop policies | `../policies/shop_policies.json` | `synthetic_3pd_fixture` | Invented, also the 14 and 15 day windows. Not confirmed, so 7 days count |
| `maker-warranty` | `../policies/shop_policies.json` | `public_web_paraphrase` | Own words, with source address and time. Not confirmed by the shop |
| Orders, buyers, payment type | `adapters/returns_guard/synthetic_orders.json` | `synthetic_3pd_fixture` | Invented. No real customer |
| Cash-on-delivery settlements | `evals/datasets/scenarios.json` (T08) | Synthetic | Invented |
| Courier fees | `../fees/cod_fees.json` | None | Empty on purpose: no verified rate, so no verdict |

`synthetic: true` on a product means that the row as a whole must not be used for selling, although the code and the
reference price are public.

## Public references

`public_refs.json` holds address, time of the request, price and a digest of each page. It is written only by

    python scripts/catalog_refs.py --write

Without `--write` the script compares and exits 1 on a difference. It needs the network, so no gate runs it. The pages
change; an old digest cannot be recomputed. A reference that was not seen on a page must say
`public_ref_unverified_offline` and may carry neither time nor digest. There is none today.

## Snapshot

`snapshot.json` freezes six data files by digest. `scripts/check_repo.py` fails when one changes without `scripts/snapshot.py`.

- Public pages were seen on 2026-12-27 (UTC). The exact times are in `public_refs.json`.
- Fixtures, vouchers included, were frozen on the same day.
- Tests start at the fixed instant 2026-12-26T04:00:00Z. It decides which vouchers and policies are valid. It is not a time of
  observation and never replaces `observed_at`.
- `cod_fees.json` is empty. Empty means `NO_RULE_VERSION`: differences are listed, a verdict is refused.

## Known differences from the official terms

| | Brand's own online store (public page, seen 2026-12-27) | Webstore `ch_04` (fixture) | Marketplaces `ch_01` to `ch_03` (fixture) |
|---|---|---|---|
| Window | 7 working days | 14 days written, 7 count | 15 days written, 7 count |
| Reason | Wrong, damaged or defective goods only | Also change of mind, unused | Also change of mind, seal intact, not activated |
| Status | Applies to that store only | `terms_confirmed: false` | `terms_confirmed: false`; the marketplaces' own rules were not checked |

`ch_04` is the seller's webstore of this template, not the brand's store.

## Needed from the business before real use

Shop prices and RRP from merchandising; stock from the order system; limits, vouchers and instalment rules per campaign;
return terms per channel from a named person; warranty wording; courier fee contract and one settlement cycle.
See part B of [release gates](../../../docs/release-gates.md).
