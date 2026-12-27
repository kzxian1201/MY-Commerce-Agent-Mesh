"""Recall of the policy lookup, in separate columns, with the buyer's words only (a model adds its own query).

    python evals/retrieval.py
    python evals/retrieval.py --tune --search FILE   # other thresholds or another embedder: dev and exemplars only

dev        cases the keywords were written for, and the thresholds of the second search
holdout    cases that were not used for either
exemplars  the examples of the second search (packs/my/retrieval), each one measured with itself left out
blind_b    paraphrases nobody may tune on; see the rule in datasets/blind_b.json
The columns are never added up: they do not mean the same. "keyword" is the lookup alone, "hybrid" adds the second search.
"""

from __future__ import annotations

import argparse
import json
import sys
from dataclasses import replace
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [p for p in (str(ROOT), str(ROOT / "cores")) if p not in sys.path]

from adapters.compose import second_search  # noqa: E402
from evals import dataset  # noqa: E402
from evals.clock import frozen_date  # noqa: E402
from mesh_contracts.context import ChannelBinding, ContextIssuer, derive_key  # noqa: E402
from mesh_knowledge.core import KnowledgeCore  # noqa: E402
from mesh_runtime.packs import Pack, load_pack  # noqa: E402
from mesh_runtime.text_guard import normalize  # noqa: E402


def questions(pack: Pack) -> dict[str, list[tuple[str, str, str, set[str]]]]:
    """column -> (id, channel, text, expected policy ids)"""
    out = {s: [(c["case_id"], c["channel_id"], c["input"], {r.split("@")[0] for r in c["expect"]["policy_refs"]})
               for c in dataset.load(s) if c["expect"]["tier"] != "high" and c.get("fault") != "policy_missing"] for s in dataset.manifest()["splits"]}
    here = {c["channel_id"]: {p["policy_id"] for p in pack.policies if {"*", c["channel_id"]} & set(p["channel_ids"])} for c in pack.channels}
    out["exemplars"] = [(e["id"], e["channel_id"], e["text"], set(e["policy_ids"]) & here[e["channel_id"]]) for e in pack.search["exemplars"]]
    out["blind_b"] = [(p["probe_id"], p["channel_id"], p["text"], {p["policy_id"]} - {None}) for p in dataset.suite("blind_b")["probes"]]
    return out


def measure(*, hybrid: bool = False, only: set[str] | None = None, search: dict[str, Any] | None = None) -> dict[str, dict[str, Any]]:
    """`wrong`: a policy was returned, but not the expected one. `false`: one was returned where none applies."""
    pack, key, clock = load_pack(ROOT / "packs/my"), b"k" * 32, frozen_date()
    pack = replace(pack, search=search or pack.search)
    issuer = ContextIssuer(key, pack.registry, clock=clock)

    def core(left_out: str = "") -> KnowledgeCore:
        rows = [e for e in pack.search["exemplars"] if e["id"] != left_out]
        return KnowledgeCore(derive_key(key, "knowledge"), pack.policies, (), normalize=normalize, screen=lambda t: (), clock=clock,
                             second=second_search(replace(pack, search={**pack.search, "exemplars": rows})) if hybrid else None)
    shared = core()
    out: dict[str, dict[str, Any]] = {}
    for column, rows in questions(pack).items():
        if only and column not in only:
            continue
        o = out[column] = {"found": 0, "expected": 0, "wrong": 0, "false": 0, "negatives": 0, "unsure": 0, "missed": []}
        for name, channel, text, want in rows:
            ctx = issuer.mint(ChannelBinding("t", "s", channel, "mixed"), actor_id="probe", role="viewer")
            r = (core(name) if hybrid and column == "exemplars" else shared).call(issuer.token(ctx, "knowledge"), "policy.lookup", {"query": text}, buyer_text=text)
            found = {ref.split("@")[0] for ref in r.refs}
            o["unsure"] += r.value["match"] == "unsure"
            if not want:
                o["negatives"] += 1
                o["false"] += bool(found)
                continue
            o["expected"] += 1
            o["found"] += want <= found
            o["wrong"] += bool(found) and not want <= found
            o["missed"] += [] if want <= found else [name]
    return out


def compare(only: set[str] | None = None, search: dict[str, Any] | None = None) -> dict[str, dict[str, Any]]:
    return {"keyword": measure(only=only), "hybrid": measure(hybrid=True, only=only, search=search)}


def show(both: dict[str, dict[str, Any]]) -> None:
    print(f"{'':<10}" + "".join(f"| {m:<8} recall  wrong  false  unsure " for m in both))
    for column in next(iter(both.values())):
        print(f"{column:<10}" + "".join(f"| {'':<8} {c['found']:>2}/{c['expected']:<3}  {c['wrong']:>4}  {c['false']:>2}/{c['negatives']:<3} {c['unsure']:>5}  " for c in (m[column] for m in both.values())))


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--tune", action="store_true", help="leave holdout and blind_b out, so nobody tunes on them")
    ap.add_argument("--search", type=Path, help="a file like packs/my/retrieval/search.json; needs --tune")
    a = ap.parse_args()
    if a.search and not a.tune:
        ap.error("measure a new search on holdout and blind_b once, after it is in the pack")
    show(compare({"dev", "exemplars"} if a.tune else None, json.loads(a.search.read_text(encoding="utf-8")) if a.search else None))
