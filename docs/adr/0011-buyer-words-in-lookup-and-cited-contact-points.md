# ADR 0011: Lookup uses the buyer's words, and contact points need a cited policy

Status: accepted, 2026-12-26

## Context

In the 22-case real-model run, four cases (ZHEN-02, ZHEN-15, EN-25, MSEN-39) ended in a handoff because the
model rewrote the question into words the keyword index does not have. The buyer's own words matched. One
outcome, `NO_EVIDENCE`, covered both an answer without any lookup and a lookup without a result. And in ZH-15 a
reply with a valid citation told the buyer to use a mailbox and an order page that the policy does not mention.

## Decision

1. `policy.lookup` searches twice: with the model's query and with the buyer's redacted text. The lists
   alternate, starting with the model's best match, without duplicates, three documents at most. So a long
   buyer message cannot crowd out a precise follow-up query, and the other way round.
2. The gateway adds the buyer's text, only for tools a core lists in `buyer_text_tools`, after the arguments
   were validated. The model's schema does not contain it and a forged value is refused as `TOOL_BAD_ARGS`.
3. `NO_EVIDENCE` is split into `NO_TOOL_CALLED`, `NO_RESULT_FOUND` and `LOOKUP_FAILED`. The third exists because a
   timeout or a refused call says nothing about whether a policy exists. All three hand off as before.
4. `CONTACT_UNCITED` stops a reply that names a contact point no cited policy names. A pattern stands for one
   contact point in all languages. `ADDRESS_UNCITED` needs the same address, link or number in a cited policy.
   Only documents the reply cites count, not everything a tool returned. The outcome is `UNVERIFIED_CLAIM`, and
   the audit names the rule.

## Consequences

- A buyer's words can bring up a policy the model did not ask for. The model must then cite something or the
  reply is `UNCITED`.
- An evaluation case that no policy covers may end in `NO_RESULT_FOUND` without counting as a problem. It still
  counts as handed off.
- A reply that mentions a contact point only to rule it out goes to a person.
- A shop that wants replies to mention its mailbox puts it into a policy.
- Other invented facts behind a valid citation are still not detected.
