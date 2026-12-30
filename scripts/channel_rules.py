"""Who signed which rule of which marketplace? One row per rule in packs/<pack>/channel_rules.json.

    python scripts/channel_rules.py     # lists every open rule; exit 1 while one is open

The file holds no value of its own. A row points at the pack row that holds the value, so the two cannot differ:
  synthetic_fixture   an invented value exists in the pack; `pack_ref` names it
  unverified          nobody supplied a value, so there is none here either (all courier fees)
  verified            a value with source, named approver, start and end. Impossible while the pack is synthetic
Only a verified rule in force is signed. Everything else blocks ci_gate.py --release.
"""

from __future__ import annotations

import json
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [p for p in (str(ROOT), str(ROOT / "cores")) if p not in sys.path]

from mesh_contracts.schema import validate  # noqa: E402
from mesh_runtime.packs import Pack, load_pack  # noqa: E402
from scripts.onboard import named  # noqa: E402

FILE = "channel_rules.json"
# kind -> what closes it: an item of scripts/onboard.py, or a row of docs/release-gates.md that no bundle covers yet
CLOSED_BY = {"return_window": "TERMS", "opened_or_activated": "seal and activation (part B)", "cod_fee": "B2", "epp": "B4", "purchase_limit": "B4", "voucher": "B6"}
_TIME, _NAME = {"type": ["string", "null"], "format": "date-time"}, {"type": ["string", "null"], "maxLength": 300}
SCHEMA = {"type": "array", "minItems": 1, "items": {
    "type": "object", "additionalProperties": False,
    "required": ["rule_id", "kind", "channel_ids", "basis", "pack_ref", "effective_from", "effective_to", "source_ref", "approved_by"],
    "properties": {
        "rule_id": {"type": "string", "pattern": "^[a-z0-9-]{4,60}$"}, "kind": {"enum": list(CLOSED_BY)},
        "channel_ids": {"type": "array", "minItems": 1, "uniqueItems": True, "items": {"type": "string", "pattern": "^ch_[a-z0-9]{2,30}$"}},
        "basis": {"enum": ["synthetic_fixture", "unverified", "verified"]}, "pack_ref": _NAME,
        "effective_from": _TIME, "effective_to": _TIME, "source_ref": _NAME, "approved_by": _NAME}}}


def read(pack_dir: Path) -> Any:
    try:
        return json.loads((pack_dir / FILE).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None  # the schema refuses it


def _targets(pack: Pack) -> dict[str, tuple[set[str], str | None, str | None]]:
    """pack_ref -> (channels, valid from, valid until)"""
    every = {c["channel_id"] for c in pack.channels}

    def row(r: dict[str, Any]) -> tuple[set[str], str | None, str | None]:
        return every if "*" in r["channel_ids"] else set(r["channel_ids"]), r["valid_from"], r["valid_until"]
    return {**{f"policy:{p['policy_id']}@{p['version']}": row(p) for p in pack.policies}, **{f"voucher:{v['code']}@{v['version']}": row(v) for v in pack.promotions},
            **{f"epp:{e['channel_id']}@{e['version']}": ({e["channel_id"]}, None, None) for e in pack.epp},
            "products:purchase_limit_per_buyer": ({x["channel_id"] for p in pack.products for x in p["listings"]}, None, None)}


def errors(pack: Pack, rows: Any) -> list[str]:
    if errs := validate(rows, SCHEMA):
        return [f"{FILE}: {e}" for e in errs]
    out, targets = [], _targets(pack)
    if len({r["rule_id"] for r in rows}) != len(rows):
        out.append(f"{FILE}: duplicate rule_id")
    for r in rows:
        name, basis, ref = r["rule_id"], r["basis"], r["pack_ref"]
        if set(r["channel_ids"]) - pack.registry.channel_ids:
            out.append(f"{name}: unknown channel")
        if basis != "verified" and (r["source_ref"] or r["approved_by"]):
            out.append(f"{name}: a rule with a source or an approver must be verified, or have neither")
        if basis == "verified" and pack.data_basis != "verified":
            out.append(f"{name}: a synthetic pack cannot hold a verified rule")
        if basis == "unverified":
            if ref or r["effective_from"] or r["effective_to"]:
                out.append(f"{name}: an unverified rule has no value and no dates")
        elif ref not in targets:
            out.append(f"{name}: pack_ref names nothing in the pack")
        else:
            channels, start, end = targets[ref]
            if set(r["channel_ids"]) - channels:
                out.append(f"{name}: the pack row does not cover these channels")
            if basis == "synthetic_fixture" and (r["effective_from"], r["effective_to"]) != (start, end):
                out.append(f"{name}: dates differ from the pack row")
    have = {(c, r["kind"]) for r in rows for c in r["channel_ids"]}
    out += [f"{c['channel_id']}: no {k} rule" for c in pack.channels if c["kind"] == "marketplace" for k in CLOSED_BY if (c["channel_id"], k) not in have]
    return out + [f"{t}: no rule" for t in targets if t.startswith("voucher:") and t not in {r["pack_ref"] for r in rows}]


def why_open(r: dict[str, Any], now: datetime) -> str:
    """Empty only for a rule that somebody signed and that is in force now."""
    start, end = r["effective_from"], r["effective_to"]
    return (r["basis"] if r["basis"] != "verified" else "no source" if not (r["source_ref"] or "").strip() else "no named approver" if not named(r["approved_by"])
            else "no start or end date" if not (start and end) else "not in force yet" if now < datetime.fromisoformat(start)
            else "expired" if now >= datetime.fromisoformat(end) else "")


def open_rules(pack: Pack, rows: Any, now: datetime) -> list[str]:
    """A broken or missing file is open as a whole, never empty."""
    return errors(pack, rows) or [f"{r['rule_id']} ({CLOSED_BY[r['kind']]}): {why}" for r in rows if (why := why_open(r, now))]


def main() -> int:
    d = ROOT / "packs/my"
    rows = open_rules(load_pack(d), read(d), datetime.now(timezone.utc))
    print("\n".join(f"[OPEN] {r}" for r in rows) or "every rule is signed and in force")
    return 1 if rows else 0


if __name__ == "__main__":
    sys.exit(main())
