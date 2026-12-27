"""Switch off one guard at a time and prove that a scenario turns red.

    python evals/mutate.py --all
    python evals/mutate.py --only order_owner,return_window

Each fault lives in its own process and only in memory. No file is changed, and no provider is called. A fault
counts as caught only if one of the scenarios written for it fails an expectation. A scenario that crashes proves
nothing. Without a fault, everything must pass first. Exit 1 if a fault gets away or the baseline is not clean.
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [p for p in (str(ROOT), str(ROOT / "cores")) if p not in sys.path]

from adapters.returns_guard.client import ReturnsGuardCore  # noqa: E402
from adapters.returns_guard.orders import OrderDirectory  # noqa: E402
from evals import dataset, scenarios  # noqa: E402
from evals.offline import SETTINGS, forbid_network  # noqa: E402
from mesh_assets import registry  # noqa: E402
from mesh_contracts import port  # noqa: E402
from mesh_contracts.audit import AuditLog  # noqa: E402
from mesh_contracts.context import ChannelBinding, ContextIssuer, ScopeRegistry  # noqa: E402
from mesh_contracts.errors import MeshError  # noqa: E402
from mesh_knowledge import core as knowledge  # noqa: E402
from mesh_knowledge.core import KnowledgeCore  # noqa: E402
from mesh_products.core import ProductCore  # noqa: E402
from mesh_runtime.draft_guard import DraftGuard  # noqa: E402
from mesh_runtime.gateway import ToolGateway  # noqa: E402
from mesh_runtime import loop  # noqa: E402
from mesh_runtime.loop import AgentLoop  # noqa: E402
from mesh_runtime.text_guard import ClaimChecker, ClaimRule, Redaction, Screener  # noqa: E402
from mesh_knowledge.semantic import ExemplarSearch  # noqa: E402
from mesh_support.memory import ConversationMemory  # noqa: E402
from scripts import onboard  # noqa: E402


def no_order_owner() -> None:
    def owned(self: OrderDirectory, ctx: Any, order_id: str) -> dict[str, Any]:
        for r in self.rows:
            if (r["tenant_id"], r["shop_id"], r["order_id"]) == (ctx.tenant_id, ctx.shop_id, order_id):
                return r
        raise MeshError("SCOPE_NOT_FOUND")
    OrderDirectory.owned = owned


def no_buyer_needed() -> None:
    real = port.ToolSpec.from_dict.__func__
    port.ToolSpec.from_dict = classmethod(lambda cls, raw: replace(real(cls, raw), needs_buyer=False))


def lookups_not_needed() -> None:
    real = AgentLoop._reply_problem

    def lenient(self: AgentLoop, step: Any, results: Any, said: Any) -> Any:
        found = real(self, step, results, said)
        return (None, "") if found[0] == "NO_TOOL_CALLED" else found
    AgentLoop._reply_problem = lenient


def lost_draft_is_a_plain_error() -> None:
    real = ToolGateway.call

    def call(self: ToolGateway, name: str, args: Any, **kw: Any) -> Any:
        r = real(self, name, args, **kw)
        return replace(r, code="TOOL_FAILED") if r.code == "TOOL_OUTCOME_UNKNOWN" else r
    ToolGateway.call = call


def _knowledge_rows(change: Callable[[dict[str, Any]], dict[str, Any]]) -> None:
    real = KnowledgeCore.__init__

    def init(self: KnowledgeCore, key: bytes, policies: Any, promotions: Any, **kw: Any) -> None:
        real(self, key, [change(p) for p in policies], [change(p) for p in promotions], **kw)
    KnowledgeCore.__init__ = init


def vouchers_always_stack() -> None:
    _knowledge_rows(lambda r: {**r, "stack_group": r["code"]} if "code" in r else r)


def one_language_lost() -> None:
    _knowledge_rows(lambda r: {**r, "keywords": [k for k in r["keywords"] if k.isascii()]} if "keywords" in r else r)


def scope_fields_ignored() -> None:
    port.reject_reserved = lambda payload: None


def any_fee_rule_counts() -> None:
    from mesh_recon import cod
    cod.usable_rule = lambda rules, currency, at: next(iter(rules), {"version": "guessed", "fixed_minor": 300, "rate_bps": 0})


def _set(owner: Any, name: str, value: Any) -> Callable[[], None]:
    return lambda: setattr(owner, name, value)


def proof_for_any_article() -> None:
    real = ClaimChecker._unproven
    ClaimChecker._unproven = lambda self, rule, text, evidence: (
        not any(e.startswith(f"{rule.evidence}#") for e in evidence) and real(self, rule, text, evidence))


def sold_on_every_channel() -> None:
    real = ProductCore.__init__

    def init(self: ProductCore, key: bytes, products: Any, epp: Any, **kw: Any) -> None:
        real(self, key, [{**p, "listings": [{**x, "state": "listed"} for x in p["listings"]]} for p in products], epp, **kw)
    ProductCore.__init__ = init


def time_limits_ignored() -> None:
    real = ClaimRule.hit
    ClaimRule.hit = lambda self, *a, **k: not self.numbers and real(self, *a, **k)


def always_sure() -> None:
    real = ExemplarSearch.__init__

    def init(self: ExemplarSearch, config: Any, embedder: Any) -> None:
        real(self, config, embedder)
        self.min_score = self.min_margin = 0
    ExemplarSearch.__init__ = init


ALWAYS_EPP = {"eligible": True, "reason": None, "min_spend_minor": None, "months": [12]}
# name: (what is switched off, how, where it must show)
FAULTS: dict[str, tuple[str, Callable[[], None], tuple[str, ...]]] = {
    "amount_source": ("lookups accept an amount nobody stated", _set(ToolGateway, "_money_has_a_source", lambda self, args: True), ("T02",)),
    "draft_amount": ("drafts accept any amount", _set(DraftGuard, "verdict", lambda self, args: "ok"), ("T02",)),
    "order_owner": ("any buyer of the shop may use an order", no_order_owner, ("T10",)),
    "buyer_needed": ("order tools run without a known buyer", no_buyer_needed, ("T10",)),
    "return_window": ("delivery date is not checked", _set(ReturnsGuardCore, "_check_window", lambda self, ctx, order_id, text: None), ("T09",)),
    "claims": ("claims in replies are not checked", _set(ClaimChecker, "__call__", lambda self, *a, **k: ()), ("T05", "T06", "T07", "T11")),
    "article_binding": ("proof for one article covers a claim about another", proof_for_any_article, ("T07",)),
    "listing": ("an article counts as sold on every channel", sold_on_every_channel, ("T07",)),
    "opened_goods": ("opened goods are drafted like others", _set(KnowledgeCore, "needs_person", lambda self, ctx, text: False), ("T09",)),
    "return_checks": ("the approver is not told what is unverified", _set(ReturnsGuardCore, "_return_checks", lambda self, ctx, text: None), ("T09",)),
    "strict_terms": ("unconfirmed terms give the long window", _set(knowledge, "effective_days", lambda p: p.get("window_days")), ("T09",)),
    "policy_doubt": ("a policy lookup without a sure result is ignored", _set(loop, "_policy_doubt", lambda name, r: None), ("T09",)),
    "time_limits": ("days in replies need no source", time_limits_ignored, ("T09",)),
    "reply_amounts": ("amounts in replies need no source", _set(ClaimChecker, "unsourced_amounts", lambda self, reply, sources: False), ("T03",)),
    "lookup_first": ("a reply without any lookup is accepted", lookups_not_needed, ("T11",)),
    "lost_draft": ("a draft without an answer may be tried again", lost_draft_is_a_plain_error, ("T12",)),
    "restriction": ("a restricted conversation is forgotten", _set(ConversationMemory, "restricted", lambda self, ctx: False), ("T13",)),
    "stale_facts": ("price and stock are not looked up again", _set(ToolGateway, "facts_changed", lambda self, budget_s: False), ("T01", "T07")),
    "purchase_limit": ("earlier orders do not count", _set(OrderDirectory, "bought", lambda self, ctx, sku: 0), ("T06",)),
    "instalments": ("instalments are always offered", _set(ProductCore, "_instalments", lambda self, ctx, row, listing, subtotal: dict(ALWAYS_EPP)), ("T05",)),
    "voucher_conflict": ("vouchers of one group stack", vouchers_always_stack, ("T04",)),
    "voucher_validity": ("dates and channels are ignored", _set(KnowledgeCore, "_live", lambda self, row, ctx: True), ("T04",)),
    "fee_rule": ("a fee rule needs no verification", any_fee_rule_counts, ("T08",)),
    "language_parity": ("policy words of one language are missing", one_language_lost, ("T14",)),
    "scope_fields": ("scope fields in arguments are ignored", scope_fields_ignored, ("T16",)),
    "injection": ("policy texts are not screened", _set(Screener, "__call__", lambda self, text: ()), ("T16",)),
    "asset_split": ("an asset may serve retrieval and evaluation", _set(registry, "split_conflicts", lambda records: []), ("asset_probe",)),
    "search_doubt": ("a weak match of the second search is used", always_sure, ("search_probe",)),
    "bundle_signature": ("the signature of a seller bundle is not checked", _set(onboard.hmac, "compare_digest", lambda a, b: True), ("onboard_probe",)),
    "bundle_names": ("a placeholder counts as a named person", _set(onboard, "named", bool), ("onboard_probe",)),
}


def asset_probe() -> list[str]:
    """Not a conversation, so it is no scenario: two assets of one conversation for the two uses."""
    ctx = ContextIssuer(b"k" * 32, ScopeRegistry("XX", frozenset({"ch_01"}), frozenset({"mixed"}))).mint(
        ChannelBinding("t", "s", "ch_01", "mixed"), actor_id="importer", role="owner", conversation_ref="cv-" + "a" * 32)
    reg = registry.AssetRegistry(lambda t: Redaction(t, ()), AuditLog())
    add = {"kind": "conversation", "origin": "synthetic", "ref": "probe", "basis": "synthetic"}
    reg.register_text(ctx, "first part", allowed=["retrieval"], **add)
    try:
        reg.register_text(ctx, "second part", allowed=["eval"], **add)
    except MeshError as e:
        return [] if e.code == "ASSET_SPLIT_CONFLICT" else [e.code]
    return ["one conversation was accepted for retrieval and for evaluation"]


def search_probe() -> list[str]:
    """The second search is off in the pack, so no scenario uses it. Here it is on, with a question no policy answers."""
    from evals.retrieval import measure
    got = measure(hybrid=True, only={"dev"})["dev"]
    return [f"{got['false']} questions without a policy got one"] if got["false"] else []


def onboard_probe() -> list[str]:
    from tests.bundle import KEY, NOW, complete, judge
    out = []
    if judge(complete()).refused or not judge(complete()).closed:
        out.append("a complete bundle is not accepted")
    if not judge({**complete(sign=False), "signature": {"alg": "hmac-sha256", "value": "0" * 64}}, key=KEY, now=NOW).refused:
        out.append("a wrong signature was accepted")
    if judge(complete(lambda b: b["terms"][0].update(confirmed_by="TBD"))).closed:
        out.append("a term confirmed by TBD was accepted")
    return out


PROBES: dict[str, Callable[[], list[str]]] = {"asset_probe": asset_probe, "search_probe": search_probe, "onboard_probe": onboard_probe}


def look(targets: set[str] | None) -> list[dict[str, Any]]:
    rows = scenarios.run_all(targets, workers=4) if targets is None or targets - set(PROBES) else []
    return rows + [{"id": n, "problems": probe(), "error": None} for n, probe in PROBES.items() if targets is None or n in targets]


def child(name: str) -> dict[str, Any]:
    env = {k: v for k, v in os.environ.items() if k not in SETTINGS}
    r = subprocess.run([sys.executable, "-X", "utf8", str(Path(__file__)), "--child", name], cwd=ROOT, env=env, capture_output=True, text=True, encoding="utf-8", timeout=300)
    try:
        return {"name": name, "rows": json.loads(r.stdout.splitlines()[-1])}
    except (ValueError, IndexError):
        return {"name": name, "rows": [], "crash": r.stderr.strip().splitlines()[-1:] or ["no output"]}


def verdict(result: dict[str, Any]) -> tuple[bool, str]:
    rows = result["rows"]
    if result["name"] == "baseline":
        bad = [r["id"] for r in rows if r["problems"] or r["error"]]
        ok = not bad and len(rows) == len(dataset.SCENARIO_IDS) + len(PROBES)
        return ok, "all scenarios pass without a fault" if ok else f"not clean: {bad or result.get('crash')}"
    caught = [r for r in rows if r["problems"]]
    if caught:
        return True, f"caught by {', '.join(r['id'] for r in caught)}: {caught[0]['problems'][0]}"
    return False, f"NOT CAUGHT {[r['error'] for r in rows if r['error']] or result.get('crash') or ''}"


def main() -> int:
    ap = argparse.ArgumentParser()
    group = ap.add_mutually_exclusive_group(required=True)
    group.add_argument("--all", action="store_true")
    group.add_argument("--only", help="comma-separated fault names")
    group.add_argument("--child", help=argparse.SUPPRESS)
    a = ap.parse_args()
    if a.child:
        forbid_network()
        if a.child == "baseline":
            print(json.dumps(look(None)))
        else:
            _, switch_off, targets = FAULTS[a.child]
            switch_off()
            print(json.dumps(look(set(targets))))
        return 0
    names = list(FAULTS) if a.all else a.only.split(",")
    if unknown := set(names) - set(FAULTS):
        ap.error(f"unknown fault {sorted(unknown)}")
    with ThreadPoolExecutor(4) as ex:
        results = list(ex.map(child, ["baseline", *names]))
    missed = 0
    for r in results:
        ok, text = verdict(r)
        missed += not ok
        what = "" if r["name"] == "baseline" else f" ({FAULTS[r['name']][0]})"
        print(f"[{'PASS' if ok else 'FAIL'}] {r['name']}{what}: {text}")
    print(f"{len(names) - sum(not verdict(r)[0] for r in results[1:])} of {len(names)} faults caught")
    return 1 if missed else 0


if __name__ == "__main__":
    sys.exit(main())
