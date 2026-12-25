# Sidecars (placeholder, no code)

| Sidecar | Rating | Starts only when |
|---|---|---|
| Tuning export (SFT/DPO) | P2 | At least 1,000 human-reviewed real conversations exist and prompting has failed to fix the same defect in two consecutive rounds. The number is a starting value, not a standard. |
| Content generation | P2 | A seller shows a need that existing tools do not meet |
| Live-stream clips | P2 | Same |

A sidecar runs on its own and hands over results as `AssetRecord` entries that people review.
The main repository never imports a sidecar (`scripts/check_repo.py`, `boundaries`).
