# Threat model (Phase 1)

| Threat | Control | Proof |
|---|---|---|
| Buyer text or model arguments claim another shop, role or trace | Scope keys rejected at any depth; scope only from a signed context | `test_channel.py`, conformance `test_injected_arguments` |
| A buyer of the same shop asks for or drafts on another buyer's order | Ownership by a server-derived `buyer_ref`; foreign and missing orders look the same | `test_order_scope.py`, T10 |
| Model talks past the return period | Structured window and server-side delivery date; exceptions by a person only | T09 |
| Model invents a subtotal, budget or price | Money arguments need the buyer or an earlier server result as source | T02, T03 |
| Reply is based on a price or stock that changed meanwhile | Lookup repeated before the reply is accepted | T01, T07 |
| Reply promises an article that was not looked up | Evidence is tied to one article | T05, T07, `test_stock_proof_belongs_to_one_article` |
| Reply or draft rests on a policy nobody found | Turn ends with a person; days need a cited policy; no window, no draft | T09, `test_policy_gate.py` |
| Approver takes the buyer's word for a check | `return_checks` on the draft and a warning in the kernel payload | T09, `test_the_approver_sees_what_is_unverified` |
| Invented data passes for real data, or the other way round | `data_origin` on every row; public prices need address, time and digest | `test_data_without_an_honest_origin_turns_red` |
| Restriction is lost with the next message | Stored per conversation, read again before every draft | T13 |
| Forged, replayed-elsewhere or expired context | HMAC with a key derived per core, audience, expiry | conformance `test_forged_context` |
| One core leaks its key | The key only signs for that core | `test_bad_tokens` |
| Model tries to execute or approve | No execute tool can be registered; the worker has no such operation | `test_execute_tier_cannot_be_registered`, `test_worker_itself_has_no_decision_operation` |
| Model chooses the refund amount itself | Gateway needs one amount stated by the buyer | `test_drafts_need_an_amount_from_the_buyer_in_every_case` |
| Duplicate refund after retry or timeout | Server-made refund id; drafts never retried; UNKNOWN stops the loop | `test_repeated_draft_...`, `test_draft_timeout_...` |
| Reply claims a refund that did not happen | Claim check, amounts need a source, required status statement (partial, see boundaries.md); a person sends every reply | `test_false_refund_claim_is_replaced` |
| Reply sends the buyer to an invented mailbox, form, page or number | Contact points and addresses must be in a cited policy (patterns, partial) | `test_contact_points_outside_the_cited_policy_are_caught`, replay `MESH-ZH-15` |
| Instructions hidden in a policy | Text withheld, not citable, not evidence | `test_flagged_text_is_withheld_...` |
| Personal data sent to a model provider | Redaction before the call and on the reply | `test_personal_data_is_removed_before_the_model` |
| Pinned code changed locally | Git tree hash recomputed on every start | `test_changed_checkout_is_detected` |
| Crash or redelivery processes a message twice | Durable inbox, original trace id on resume | `test_killed_process_loses_nothing_and_drafts_once` |
| Personal data or keys in local state | Redacted text, keyed digests | `test_no_personal_data_or_plain_ids_on_disk` |
| Provider key leaks through a redirect or an error | Redirects refused, short error codes | `test_provider_failures_are_short_codes` |
| Runaway cost | Step, time and quota limits; missing quota denies | `test_runtime.py` |

## Not covered

- An attacker with code execution on the host, or access to the `.cache/` folder while a worker starts.
- Real authentication, key storage and rotation, network transport, denial of service.
- Replay of a valid context token to the same core before it expires. Tokens do not leave the host in
  Phase 1; a network transport needs a nonce store or mutual TLS first.
- A buyer who controls another person's channel account. The mesh trusts the account id the channel signed.
- Names, addresses, passport numbers and images containing personal data.
