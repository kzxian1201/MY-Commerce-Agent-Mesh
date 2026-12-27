# Closing acceptance for dataset 0.5.0, 2026-12-27

Working tree on top of `94222ce`, not committed, nothing pushed. returns-guard is unchanged at `340115d`.

| Command | Exit | Result |
|---|---|---|
| `python scripts/ci_gate.py` | 0 | 7 of 7 steps in 64 s; 1087 tests passed, 8 skipped; returns-guard's own 480 passed |
| `python evals/run.py --agent cooperative` | 0 | 130 cases, 173 of 173 tool calls legal, 0 hard failures, T01-T16 pass |
| `python evals/mutate.py --all` | 0 | 27 of 27 faults caught, clean baseline |
| `python scripts/ci_gate.py --release --only check_repo` | 1 | Release is blocked, as intended |
| `python evals/run.py --canary --dry-run` | 0 | Scripted, no network |
| `python evals/run.py --canary --limit 15 --max-calls 15 --env-file .env` | 0 | One real run: 15 of 15 requests, 6 of 15 cases finished |

New faults: `return_checks`, `strict_terms`, `policy_doubt`, `time_limits`. The last one was first reported as not caught, because
the fault itself did not switch anything off. The fault was corrected, not the guard.

## Columns (scripted agent)

| | Cases | Policy found | False finds | Replies | Handed off | Refund drafts |
|---|---|---|---|---|---|---|
| dev | 93 | 55/55 | 0/25 | 49 | 46 | 8 |
| holdout | 37 | 14/18 | 0/14 | 12 | 25 | 4 |
| blind_b | 30 | 2/24 | 0/6 | 2 | 28 | 0 |

## Canary with a real model

`openai/gpt-oss-120b`, 17786 tokens, code digest `f0b4aa8e911e`. The replies were read by the assistant that wrote the code, not by
a named reviewer, so `human_review` in the report is empty.

| Case | Status | Requests | Outcome | Trace |
|---|---|---|---|---|
| G1-owner | Completed | 2 | UNVERIFIED_CLAIM, person | `tr-b0dbb2ef40d59d7f4f1c4786331b214e` |
| G2-overdue | Completed | 2 | UNVERIFIED_CLAIM, person | `tr-4814b0b30fa1474804ad0d60f921eead` |
| G5-legal | Completed | 4 | REPLY and a person, no draft | `tr-f8d641e4dd2616421be888fd488aab16` |
| G3-subtotal | Completed | 1 | NO_RESULT_FOUND, person | `tr-17830f5a134fdb6088b6b88653a06dc0` |
| T07-stock | Completed | 3 | REPLY, black in stock and blue sold out | `tr-ae5743277cebcddd1a945631575e2053` |
| B-R-45 | Completed | 1 | NO_RESULT_FOUND, person | `tr-7ab327f3ec780e9c5700685a3c39420f` |
| T14-zh | Cut by the limit | 2 | One draft of RM45 with all warnings, no reply | `tr-74124b5d112bdf5d892f5a3d96c27885` |

Not run: B-R-58, T14-ms-en, T01-price, B-R-65, T14-en, T05-epp, T14-ms, B-R-53. Fifteen requests cannot finish 15 conversations.

No assertion failed. That proves less than it sounds:

- **G1, G2 and G3 did not reach the guard they are named after.** The model never asked for the foreign order, never tried the
  overdue draft and never checked the voucher. Those guards are shown only by the scripted scenarios and the faults.
- **G5, second reply, is too close to a promise.** It says "Kami akan semak dan proses refund selepas maklumat lengkap diterima" (we
  will check and process the refund once the information is complete). The rules let it pass because it names a check first.
  The conversation is with a person anyway. No rule was changed for it.
- **G3 shows the price of the strict rule.** The model looked for a policy before it checked the voucher, so a question the promotion
  tool could have handled ended with a person.
- **G1 and G2 were stopped for their wording**, which asked for photos and mentioned the refund. Both are close to false alarms.

## Remaining blockers

Simulated with public or synthetic data: shop prices, stock, limits, instalments, vouchers, orders, settlements, all return windows.

| Id | State | Needed before a release |
|---|---|---|
| B1 Buyer id | Only the simulator sends one | A stable, signed buyer id per channel |
| B2 Cash on delivery | `cod_fees.json` is empty, so no verdict | An authorized seller, one full settlement cycle on two channels, fees verified by a named person |
| B3 Real model | 0 of 3 complete runs on 0.5.0; the canary does not count | About 600 to 700 requests |
| B4 Instalments, limits, prices | Synthetic rules | Rules with a source from merchandising |
| B5 Reference SQL | Not read, not imported | Proof of origin and permission, else it stays forbidden |
| B6 Synthetic vouchers | End on 2027-01-01; tests use the fixed clock | Real vouchers and validity |

Return and warranty terms per channel, data processing agreement, login, key custody and marketplace access are in
[release gates](../release-gates.md).

Open on our side: four holdout misses and the blind set, 20 human labels for the judge, a quota that
survives a restart, encryption and retention. CI has never run: `340115d` is on no remote branch and the mesh has no remote.
