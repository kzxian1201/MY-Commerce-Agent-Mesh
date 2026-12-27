# ADR 0015: Doubt goes to a person, and the approver sees what is unverified

Status: accepted, 2026-12-27. Extends [ADR 0014](0014-articles-origin-and-bound-claims.md).

## Decision

1. A policy lookup ends the turn unless the buyer's own words found a policy. Nothing found: `NO_RESULT_FOUND`. Found only
   through the model's wording: `POLICY_UNSURE`. The buyer gets a fixed text without any time limit; a person answers.
2. A refund draft needs a return policy that matches the buyer's words. Before, the shortest window of the channel was
   used when nothing matched. Now there is no window, so no draft (`RETURN_WINDOW_UNKNOWN`).
3. A number of days or weeks in a reply must be in a cited policy (`DAYS_UNCITED`), also if the buyer said it first.
4. Return policies say `terms_confirmed`. While it is false, the shorter of `window_days` and `strict_window_days` counts,
   7 calendar days today. A synthetic pack may not set it to true.
5. Every refund draft carries `return_checks`: seal, activation, evidence, channel terms. The mesh gets words only, so
   the seal is always unverified and the activation unknown, also if the buyer says "never opened". The warning is also
   the first part of the draft's `reason`, because the kernel's approver sees only its own payload. The model
   cannot set or remove it.
6. The blind set B lives in its own file. Its first result, 2 of 24, is pinned: a keyword change that moves it in either
   direction turns a test red.
7. The canary (`evals/run.py --canary`) sends at most 15 requests to a real model. No gate starts it or reads it.

## Consequences

- More handoffs. A balance question that the model starts with a policy lookup also ends with a person.
- A follow-up such as "and how long?" matches no policy on its own, so it goes to a person.
- Refund requests without a reason get no draft any more. This includes five adversarial cases ("the manager approved it").
- Seven calendar days are not longer than the seven working days of the brand's own store, but that store also refuses a
  change of mind. The approver decides; the draft says that the terms are not confirmed.
- Time limits are read by patterns, up to a few number words. Months are not covered.
- The warning is text in the kernel. The kernel does not force the approver to acknowledge it.
