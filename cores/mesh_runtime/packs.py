"""Market pack loading. Code is referenced as "module:attribute"; no pack is named here."""

from __future__ import annotations

import importlib
import json
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from mesh_contracts.context import ScopeRegistry
from mesh_contracts.errors import MeshError
from mesh_runtime.draft_guard import MODES, DraftPolicy
from mesh_runtime.subjects import SubjectIndex
from mesh_runtime.text_guard import ClaimChecker, Redactor, Screener
from mesh_runtime.triage import Triage

KEYS = {"pack_id", "market", "currency", "currency_exponent", "status", "data_basis", "channels", "policies", "promotions", "products", "product_terms", "epp", "cod_fees",
        "fixed_replies", "unconfirmed_replies", "triage_policy", "draft_policy", "search", "detectors", "claim_rules", "injection_rules", "triage_rules"}
_REF = re.compile(r"[a-z_][\w.]*:[A-Za-z_]\w*")


@dataclass(frozen=True)
class Pack:
    pack_id: str
    status: str
    data_basis: str
    currency: str
    registry: ScopeRegistry
    channels: tuple[dict[str, Any], ...]
    policies: tuple[dict[str, Any], ...]
    promotions: tuple[dict[str, Any], ...]
    products: tuple[dict[str, Any], ...]
    epp: tuple[dict[str, Any], ...]
    cod_fees: tuple[dict[str, Any], ...]
    fixed_replies: dict[str, str]
    unconfirmed_replies: dict[str, str]
    redactor: Redactor
    screener: Screener
    claims: ClaimChecker
    triage: Triage
    draft_policy: DraftPolicy
    search: dict[str, Any]  # second policy search, checked by mesh_knowledge.semantic


def _bad(why: str) -> MeshError:
    return MeshError("PACK_INVALID", why)


def _json(d: Path, name: str) -> Any:
    try:
        return json.loads((d / name).read_text(encoding="utf-8"))
    except (OSError, ValueError) as e:
        raise _bad(f"{name}: {type(e).__name__}") from None


def _code(ref: str) -> Any:
    if not _REF.fullmatch(ref):
        raise _bad(f"bad code reference {ref!r}")
    mod, attr = ref.split(":")
    try:
        return getattr(importlib.import_module(mod), attr)
    except (ImportError, AttributeError):
        raise _bad(f"cannot resolve {ref}") from None


def load_pack(pack_dir: Path) -> Pack:
    m = _json(pack_dir, "pack.json")
    if set(m) != KEYS or m["pack_id"] != pack_dir.name or m["status"] not in ("development", "active"):
        raise _bad("pack.json keys, pack_id or status")
    if m["data_basis"] not in ("synthetic", "verified") or type(m["currency_exponent"]) is not int:
        raise _bad("data_basis or currency_exponent")
    ch = _json(pack_dir, m["channels"])
    ids, locales = [c["channel_id"] for c in ch["channels"]], ch["locales"]
    if len(set(ids)) != len(ids) or len(set(locales)) != len(locales):
        raise _bad("duplicate channel or locale")
    replies, unconfirmed = _json(pack_dir, m["fixed_replies"]), _json(pack_dir, m["unconfirmed_replies"])
    if set(replies) != set(locales) or set(unconfirmed) != set(locales):
        raise _bad("fixed_replies and unconfirmed_replies must cover every locale exactly")
    tp, rules = _json(pack_dir, m["triage_policy"]), _code(m["triage_rules"])
    if set(tp) != {"version", "high_value_minor"} or type(tp["high_value_minor"]) is not int or tp["high_value_minor"] <= 0:
        raise _bad("triage_policy")  # exact keys: an auto-approve flag cannot be added by data
    dp = _json(pack_dir, m["draft_policy"])
    shops = dp.get("allow_shops")
    if set(dp) != {"version", "unstated_amount", "allow_shops"} or dp["unstated_amount"] not in MODES or not isinstance(shops, list):
        raise _bad("draft_policy")
    if not all(isinstance(s, dict) and set(s) == {"tenant", "shop"} and all(isinstance(v, str) and v for v in s.values()) for s in shops):
        raise _bad("draft_policy: allow_shops")
    products = tuple(_json(pack_dir, m["products"]))
    try:
        subjects = SubjectIndex(products, _code(m["product_terms"]))
    except (KeyError, TypeError, ValueError) as e:
        raise _bad(f"products: {e}") from None
    claims = ClaimChecker(_code(m["claim_rules"]), rules["amount"], m["currency_exponent"], subjects)
    return Pack(
        m["pack_id"], m["status"], m["data_basis"], m["currency"],
        ScopeRegistry(m["market"], frozenset(ids), frozenset(locales)), tuple(ch["channels"]),
        tuple(p for f in m["policies"] for p in _json(pack_dir, f)), tuple(p for f in m["promotions"] for p in _json(pack_dir, f)),
        products, tuple(_json(pack_dir, m["epp"])), tuple(_json(pack_dir, m["cod_fees"])), replies, unconfirmed, Redactor(_code(m["detectors"])), Screener(_code(m["injection_rules"])),  claims,
        Triage(rules["high"], rules["review"], rules["amount"], high_value_minor=tp["high_value_minor"],
               exponent=m["currency_exponent"], policy_version=tp["version"]),
        DraftPolicy(dp["unstated_amount"], ((s["tenant"], s["shop"]) for s in shops), claims.amounts),
        _json(pack_dir, m["search"]),
    )
