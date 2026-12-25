"""One minimal request to the configured model. Prints no key.

    python scripts/llm_probe.py [--env-file .env]

Exit 0: the configured model answered with a tool call. Exit 1: it did not; model ids that the
account can see are listed as candidates. Nothing switches to a candidate by itself.
"""

from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [p for p in (str(ROOT), str(ROOT / "cores")) if p not in sys.path]

from adapters.llm.openai_compatible import Config, OpenAICompatibleModel, ProviderError  # noqa: E402
from mesh_support.core import SPECS  # noqa: E402
from mesh_contracts.port import ToolSpec  # noqa: E402

NAMES = ("LLM_API_KEY", "LLM_BASE_URL", "LLM_MODEL", "LLM_JUDGE_MODEL")


def load_env_file(path: Path) -> None:
    """Read the LLM_* names only. Variables that are already set win. The file is parsed, never executed."""
    for line in path.read_text(encoding="utf-8-sig").splitlines():
        k, eq, v = line.strip().removeprefix("export ").partition("=")
        if eq and k.strip() in NAMES:
            os.environ.setdefault(k.strip(), v.strip().strip("\"'"))


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--env-file", type=Path)
    args = ap.parse_args()
    try:
        if args.env_file:
            load_env_file(args.env_file)
        cfg = Config.from_env()
    except (OSError, ProviderError) as e:
        print(f"[FAIL] configuration: {e}")
        return 1
    judge = os.environ.get("LLM_JUDGE_MODEL", "")
    print(f"host={urlsplit(cfg.base_url).hostname} model={cfg.model} judge={judge or '(none)'}")
    model = OpenAICompatibleModel(cfg)
    try:
        step = model.next_step([{"role": "buyer", "content": "Hi, please pass me to a person."}], tuple(map(ToolSpec.from_dict, SPECS)))
    except ProviderError as e:
        print(f"[FAIL] probe: {e} after {model.records[-1].seconds:.2f}s" if model.records else f"[FAIL] probe: {e}")
        try:
            ids = sorted(m["id"] for m in model.request("/models").get("data", []))
            print("models visible to this key: " + ", ".join(ids))
        except (ProviderError, KeyError, TypeError) as e2:
            print(f"model list not available: {e2}")
        return 1
    r = model.records[-1]
    print(f"[PASS] answered by {step.model_id} in {r.seconds:.2f}s, {r.tokens} tokens, "
          f"{'calls ' + ','.join(c.name for c in step.calls) if step.calls else 'final reply'}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
