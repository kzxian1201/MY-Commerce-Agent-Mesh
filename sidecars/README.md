# Sidecars (placeholder, no code)

| Sidecar | Reference | Rating | Starts only when |
|---|---|---|---|
| Content generation | `graph_xiaohongshu` | P2 | A seller shows a need that existing tools do not meet |
| Live-stream clips | `ai-slice-course` | P2 | Same |
| Voice | `rtc_basic` | P2 | Same, and a decision on recording consent exists |
| Tuning export (SFT/DPO) | parts of `ai-sale-course` | P2 | At least 1,000 human-reviewed real conversations exist and prompting has failed to fix the same defect in two consecutive rounds. The number is a starting value, not a standard. |

## Isolation

| Boundary | Rule | Checked by |
|---|---|---|
| Code | The main repository never imports a sidecar. No source is copied from the references (ADR 0012). | `check_repo.py` `boundaries` |
| Dependencies | A sidecar has its own environment. The mesh keeps zero runtime dependencies. | `pyproject.toml` |
| Start | `adapters/compose.py` starts without any sidecar and does not look for one. | every test |
| Data in | Results arrive as `AssetRecord` with `origin: sidecar`, status `pending`. A person approves them. | `asset-record` schema, `AssetRegistry` |
| Data out | A sidecar may read only assets approved for its purpose. Tuning needs `tuning` in `usage.allowed`. | `AssetRegistry.read_for` |
| Identity | Voice is another channel: speech becomes a signed `InboundEnvelope` and passes the same checks as text. | `adapters/channels` |

## If one fails

Nothing in a customer conversation waits for a sidecar. If it is down, new assets do not arrive and everything else runs as before.
