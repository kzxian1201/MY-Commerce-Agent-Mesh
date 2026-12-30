# Handover of seller data

Nothing real is in this folder. `bundle.template.json` is invented and is refused on purpose. Contract:
[seller-bundle](../../../contracts/schemas/seller-bundle.schema.json).

```
python scripts/onboard.py packs/my/ingestion/bundle.template.json --dry-run   # shows every open item
python scripts/onboard.py D:/handover/bundle.json --sign                      # issuer: signature for the finished file
python scripts/onboard.py D:/handover/bundle.json --dry-run                   # check only
python scripts/onboard.py D:/handover/bundle.json                             # check, then used by ci_gate.py --release
```

`MESH_ONBOARDING_KEY` holds the shared key, at least 32 characters. Agree on it by a separate way; never put it in a file
of the repository. Exit 0: all closed. 1: items open. 2: refused.

## Checklist

Before anything is sent:

- [ ] Data processing agreement signed, permission of the seller on file (`authorization_ref`)
- [ ] A copy of the template outside the repository, `sample: false`, with the channels the issuer may speak for
- [ ] No name, phone number, address, chat text or plain buyer id. Buyer and conversation ids as HMAC-SHA-256 with a key the seller keeps

| Item | The seller provides | Closed when |
|---|---|---|
| B1 Buyer id | Interface document; for each channel, digests from two conversations of one buyer | Account id, inside the signed message, same digest on two days in two conversations |
| B2 Cash on delivery | Two channels, one full cycle each: orders, payouts, statement total, fee rule | Every cycle is over and balanced, payouts add up to the statement, the rule is in force during the cycle and today, its verifier is not the issuer |
| B4 Prices, instalments, limits | Rows with `effective_from`, `effective_to`, `source_ref`, `approved_by` | At least one row of each kind, all verified |
| B6 Vouchers | The same fields | At least one, all verified, no invented `SYN` code |
| Terms | Return and warranty for each channel: `confirmed_by`, `confirmed_at`, `channel_scope`, source | One confirmed row per channel and kind |

Until the return terms of a channel are confirmed, 7 calendar days or fewer count there, and a person decides.

B3 (three complete real-model runs) is our work. B5 (the reference SQL dump) stays forbidden; a bundle that names it is refused.

## After an item is closed

A person enters the data in the pack, changes `data_origin`, signs the row in `../channel_rules.json`, and runs `scripts/snapshot.py` and the gates. `cod_fees.json` stays empty
as long as the pack is synthetic: the development gate refuses a fee rule there.
