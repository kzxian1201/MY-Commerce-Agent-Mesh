# LLM adapters

`mesh_runtime.loop.Model` is the port. `scripted.py` serves unit tests. `openai_compatible.py` talks to a
provider configured by `LLM_API_KEY`, `LLM_BASE_URL` and `LLM_MODEL`. See ADR 0009.

    python scripts/llm_probe.py --env-file .env    # one request; lists visible models if it fails
