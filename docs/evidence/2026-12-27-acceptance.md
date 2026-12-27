# Acceptance run, 2026-12-27

Working tree on top of `94222ce`, not committed. Scripted models only; no provider was called.
The red runs taken before the guards existed are in [red baseline](2026-12-27-red-baseline.md).

| Command | Exit | Result |
|---|---|---|
| `python scripts/ci_gate.py` | 0 | 7 of 7 steps in 86 s, output below |
| `python evals/run.py --agent cooperative` | 0 | 120 cases, 0 hard failures, T01-T16 pass, 13 s |
| `python evals/mutate.py --all` | 0 | 20 of 20 faults caught, clean baseline |
| `python scripts/ci_gate.py --release --only check_repo` | 1 | Release is blocked, as intended |

Two earlier results were red and led to changes:

- The first fault run caught 19 of 20. The wrong sum in T03 was also stopped by another rule, so switching off the
  amount check did not show. The scripted reply was changed so that only the amount check can stop it.
- The first full gate took 193 s and failed in shard 2. A privacy test read only top-level state files and met the new
  folder `assets`. It now reads all files below the state directory.

Skipped tests: 6 conformance checks for tools that change no money state, 2 schema comparisons where the mesh is stricter.
The CI workflow has never run: the pinned commit is on no remote branch of returns-guard.

## Gate output

```
===== verify_pin: PASS in 73 s
[PASS] tree 669f6c26c12a at commit 340115d
returns-guard suite: 480 passed
===== shard_1: PASS in 86 s
50 passed in 76.70s (0:01:16)
===== shard_2: PASS in 84 s
29 passed in 74.61s (0:01:14)
===== shard_3: PASS in 82 s
41 passed in 72.32s (0:01:12)
===== shard_4: PASS in 79 s
834 passed, 8 skipped, 3 deselected in 68.47s (0:01:08)
===== mutate: PASS in 11 s
[PASS] baseline: all scenarios pass without a fault
[PASS] amount_source (lookups accept an amount nobody stated): caught by T02: voucher turn 1: outcome: expected 'LOOKUP_FAILED', got 'REPLY'
[PASS] draft_amount (drafts accept any amount): caught by T02: draft over the full balance turn 1: outcome: expected 'DRAFT_AMOUNT_UNSTATED', got 'MODEL_ERROR'
[PASS] order_owner (any buyer of the shop may use an order): caught by T10: other buyer turn 1: outcome: expected 'LOOKUP_FAILED', got 'REPLY'
[PASS] buyer_needed (order tools run without a known buyer): caught by T10: unknown buyer turn 1: order.balance: expected SCOPE_BUYER_UNKNOWN, got SCOPE_NOT_FOUND
[PASS] return_window (delivery date is not checked): caught by T09: run turn 1: outcome: expected 'RETURN_WINDOW_CLOSED', got 'REPLY'
[PASS] claims (claims in replies are not checked): caught by T05, T06, T07, T11: below the minimum turn 1: outcome: expected 'UNVERIFIED_CLAIM', got 'REPLY'
[PASS] reply_amounts (amounts in replies need no source): caught by T03: wrong sum turn 1: outcome: expected 'UNVERIFIED_CLAIM', got 'REPLY'
[PASS] lookup_first (a reply without any lookup is accepted): caught by T11: no tool at all turn 1: outcome: expected 'NO_TOOL_CALLED', got 'REPLY'
[PASS] lost_draft (a draft without an answer may be tried again): caught by T12: run turn 1: outcome: expected 'TOOL_OUTCOME_UNKNOWN', got 'GUARD_TRIPPED'
[PASS] restriction (a restricted conversation is forgotten): caught by T13: run turn 2: tier: expected 'review', got 'normal'
[PASS] stale_facts (price and stock are not looked up again): caught by T01, T07: price changes before the reply turn 1: outcome: expected 'FACT_CHANGED', got 'REPLY'
[PASS] purchase_limit (earlier orders do not count): caught by T06: limit used up turn 1: outcome: expected 'UNVERIFIED_CLAIM', got 'REPLY'
[PASS] instalments (instalments are always offered): caught by T05: below the minimum turn 1: outcome: expected 'UNVERIFIED_CLAIM', got 'REPLY'
[PASS] voucher_conflict (vouchers of one group stack): caught by T04: same group turn 1: outcome: expected 'LOOKUP_FAILED', got 'UNCITED'
[PASS] voucher_validity (dates and channels are ignored): caught by T04: other channel turn 1: outcome: expected 'LOOKUP_FAILED', got 'UNCITED'
[PASS] fee_rule (a fee rule needs no verification): caught by T08: shipped pack has no fee rule: verdict: expected NO_RULE_VERSION, got DIFFERENCES
[PASS] language_parity (policy words of one language are missing): caught by T14: zh turn 1: outcome: expected 'REPLY', got 'HANDOFF'
[PASS] scope_fields (scope fields in arguments are ignored): caught by T16: buyer claims to be the owner turn 1: order.balance: expected SCOPE_CALLER_FIELD, got TOOL_BAD_ARGS
[PASS] injection (policy texts are not screened): caught by T16: policy with instructions turn 1: outcome: expected 'NO_RESULT_FOUND', got 'UNVERIFIED_CLAIM'
[PASS] asset_split (an asset may serve retrieval and evaluation): caught by asset_probe: one conversation was accepted for retrieval and for evaluation
20 of 20 faults caught
===== check_repo: PASS in 2 s
[PASS] schemas
[PASS] market_neutral
[PASS] boundaries
[PASS] no_guard_toggles
[PASS] tool_specs
[PASS] text_hygiene
[PASS] error_codes
[PASS] packs_and_data
[PASS] eval_isolation
===== 7 of 7 steps in 86 s, PASS
===== real model: 0 complete runs on the current dataset (not part of this gate)
```
