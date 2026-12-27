# Acceptance run for dataset 0.4.0, 2026-12-27

Working tree on top of `94222ce`, not committed. Scripted models only; no model provider was called. Product pages were
fetched once by hand with `scripts/catalog_refs.py`; the gate has no network step.

| Command | Exit | Result |
|---|---|---|
| `python scripts/ci_gate.py` | 0 | 7 of 7 steps in 57 s; 1042 tests passed, 8 skipped; returns-guard's own 480 passed |
| `python evals/run.py --agent cooperative` | 0 | 130 cases, 226 of 226 tool calls legal, 0 hard failures, T01-T16 pass |
| `python evals/mutate.py --all` | 0 | 23 of 23 faults caught, clean baseline |
| `python evals/retrieval.py` | 0 | Set A 31/32, set B 2/24, no false finds |
| `python scripts/ci_gate.py --release --only check_repo` | 1 | Release is blocked, as intended |

New faults: `article_binding`, `listing`, `opened_goods`.

## Policy lookup, before and after

Before the change, with the same script and texts: 0 of the 6 known misses found, set A 0/32 with 1 false find in 12.
After: 6 of 6, set A 31/32, none in 12. Set A was seen while the keywords were written. Set B was written afterwards and
measured once: 2/24. The gain is therefore on known wording only.

The 8 skipped tests are 6 conformance checks for tools that change no money state and 2 schema comparisons where the mesh is
stricter. The CI workflow has never run.
