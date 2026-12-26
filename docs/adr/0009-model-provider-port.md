# ADR 0009: Model provider port

Status: accepted, 2026-12-26

## Decision

1. `adapters/llm/openai_compatible.py` speaks the chat completions API with the standard library.
   `LLM_API_KEY`, `LLM_BASE_URL` and `LLM_MODEL` come from the environment. Product code reads no file;
   the eval scripts can read those names from a git-ignored file with `--env-file`.
2. No default model, no fallback, no hidden retry. An answer from another model id is an error.
3. HTTPS only, redirects refused, errors reduced to short codes. The key is in no message, log or report.
4. Tools are offered with `tool_choice: auto`. The final reply is plain text whose last line
   lists citations. With a JSON reply, `openai/gpt-oss-120b` often called a tool named `JSON` that does not
   exist and the provider answered 400. The layout of that line is normalized
   (brackets, bullets, labels, dashes); the refs are not. A missing or wrong ref is refused by the loop, and
   citation markup left in the text is an error, so buyers never see it.
5. `LLM_JUDGE_MODEL` is for offline analysis only. A test fails if cores, adapters or packs mention it.
   It never releases a refund, a reply or a gate.

## Consequences

The buyer's redacted text, policy text and order balances go to the provider. Redaction misses names and
addresses, so a real shop needs a data processing agreement first. Requests are not idempotent on the
provider side, which is harmless because the model holds no state.
