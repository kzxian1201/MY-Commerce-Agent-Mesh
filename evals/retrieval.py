"""Recall of the policy lookup, in separate columns, with the buyer's words only (a model adds its own query).

    python evals/retrieval.py

dev       cases the keywords were written for
holdout   cases that were not used for keywords
probes_a  paraphrases that were seen while the keywords were written
blind_b   paraphrases nobody may tune on; see the rule in datasets/blind_b.json
The columns are never added up: they do not mean the same.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [p for p in (str(ROOT), str(ROOT / "cores")) if p not in sys.path]

from evals import dataset  # noqa: E402
from evals.clock import frozen_date  # noqa: E402
from mesh_contracts.context import ChannelBinding, ContextIssuer, derive_key  # noqa: E402
from mesh_knowledge.core import KnowledgeCore  # noqa: E402
from mesh_runtime.packs import load_pack  # noqa: E402
from mesh_runtime.text_guard import normalize  # noqa: E402


def questions() -> dict[str, list[tuple[str, str, str, set[str]]]]:
    """column -> (id, channel, text, expected policy ids)"""
    out = {s: [(c["case_id"], c["channel_id"], c["input"], {r.split("@")[0] for r in c["expect"]["policy_refs"]})
               for c in dataset.load(s) if c["expect"]["tier"] != "high" and c.get("fault") != "policy_missing"] for s in dataset.manifest()["splits"]}
    for name, suite in (("probes_a", "retrieval_probes"), ("blind_b", "blind_b")):
        out[name] = [(p["probe_id"], p["channel_id"], p["text"], {p["policy_id"]} - {None}) for p in dataset.suite(suite)["probes"]]
    return out


def measure() -> dict[str, dict[str, Any]]:
    pack, key, clock = load_pack(ROOT / "packs/my"), b"k" * 32, frozen_date()
    issuer = ContextIssuer(key, pack.registry, clock=clock)
    core = KnowledgeCore(derive_key(key, "knowledge"), pack.policies, (), normalize=normalize, screen=lambda t: (), clock=clock)
    out: dict[str, dict[str, Any]] = {}
    for column, rows in questions().items():
        o = out[column] = {"found": 0, "expected": 0, "false": 0, "negatives": 0, "missed": []}
        for name, channel, text, want in rows:
            ctx = issuer.mint(ChannelBinding("t", "s", channel, "mixed"), actor_id="probe", role="viewer")
            found = {ref.split("@")[0] for ref in core.call(issuer.token(ctx, "knowledge"), "policy.lookup", {"query": text}, buyer_text=text).refs}
            if not want:
                o["negatives"] += 1
                o["false"] += bool(found)
                continue
            o["expected"] += 1
            o["found"] += want <= found
            o["missed"] += [] if want <= found else [name]
    return out


def show(columns: dict[str, dict[str, Any]]) -> None:
    for name, r in columns.items():
        print(f"{name:<9} recall {r['found']}/{r['expected']}, false finds {r['false']}/{r['negatives']}")


if __name__ == "__main__":
    show(measure())
