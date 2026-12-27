"""Cash on delivery: what the courier collected and paid out, against what the orders say.

Two kinds of answer are kept apart. Facts need no fee rule: money missing, collected twice or in another
amount. A verdict ("balanced" or not) needs to know what the courier may keep. Without a verified rule that is
in force, the verdict is NO_RULE_VERSION, whatever the facts look like. Amounts are integer minor units.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from mesh_contracts.errors import MeshError
from mesh_contracts.schema import validate

NO_RULE, BALANCED, DIFFERENCES = "NO_RULE_VERSION", "BALANCED", "DIFFERENCES"
_ID = {"type": "string", "pattern": "^[A-Za-z0-9._:-]{1,64}$"}
_MONEY = {"type": "integer", "minimum": 0}
_CURRENCY = {"type": "string", "pattern": "^[A-Z]{3}$"}


def _closed(properties: dict[str, Any]) -> dict[str, Any]:
    return {"type": "object", "additionalProperties": False, "required": list(properties), "properties": properties}


ORDER = _closed({"order_id": _ID, "cod_minor": {"type": "integer", "minimum": 1}, "currency": _CURRENCY, "delivered": {"type": "boolean"}})
REMITTANCE = _closed({"remittance_id": _ID, "order_id": _ID, "collected_minor": _MONEY, "fee_minor": _MONEY, "net_minor": _MONEY, "currency": _CURRENCY})
RULE = _closed({
    "version": {"type": "string", "pattern": "^[0-9A-Za-z.-]{1,32}$"}, "basis": {"enum": ["synthetic", "verified"]},
    "source": {"type": "string", "maxLength": 300}, "verified_by": {"type": "string", "maxLength": 100},
    "currency": _CURRENCY, "fixed_minor": _MONEY, "rate_bps": {"type": "integer", "minimum": 0, "maximum": 10000},
    "valid_from": {"type": "string", "format": "date-time"}, "valid_until": {"type": "string", "format": "date-time"}})


@dataclass(frozen=True)
class Finding:
    kind: str
    order_id: str
    difference_minor: int | None = None  # actual minus expected


@dataclass(frozen=True)
class CodReport:
    verdict: str
    rule_version: str | None
    findings: tuple[Finding, ...]


def _checked(rows: Iterable[dict[str, Any]], schema: dict[str, Any], what: str) -> list[dict[str, Any]]:
    rows = list(rows)
    if errs := [e for i, r in enumerate(rows) for e in validate(r, schema, f"{what}[{i}]")]:
        raise MeshError("RECON_INVALID", "; ".join(errs))
    return rows


def usable_rule(rules: Iterable[dict[str, Any]], currency: str, at: datetime) -> dict[str, Any] | None:
    """The one verified rule in force. Synthetic, unsigned, expired or ambiguous rules count as none."""
    live = [r for r in _checked(rules, RULE, "rule")
            if r["basis"] == "verified" and r["source"].strip() and r["verified_by"].strip() and r["currency"] == currency
            and datetime.fromisoformat(r["valid_from"]) <= at < datetime.fromisoformat(r["valid_until"])]
    return live[0] if len(live) == 1 else None


def reconcile(orders: Iterable[dict[str, Any]], remittances: Iterable[dict[str, Any]], rules: Iterable[dict[str, Any]], *,
              currency: str, at: datetime) -> CodReport:
    orders, remittances = _checked(orders, ORDER, "order"), _checked(remittances, REMITTANCE, "remittance")
    for rows, key in ((orders, "order_id"), (remittances, "remittance_id")):
        if len({r[key] for r in rows}) != len(rows):
            raise MeshError("RECON_INVALID", f"duplicate {key}")
    rule, found = usable_rule(rules, currency, at), []
    by_order: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for r in remittances:
        by_order[r["order_id"]].append(r)
    for o in orders:
        paid = by_order.pop(o["order_id"], [])
        if not paid:
            if o["delivered"]:
                found.append(Finding("MISSING_REMITTANCE", o["order_id"], -o["cod_minor"]))
            continue
        if not o["delivered"]:
            found.append(Finding("REMITTED_BUT_NOT_DELIVERED", o["order_id"], sum(r["collected_minor"] for r in paid)))
        if len(paid) > 1:
            found.append(Finding("DUPLICATE_REMITTANCE", o["order_id"], sum(r["collected_minor"] for r in paid) - o["cod_minor"]))
            continue
        [r] = paid
        if {r["currency"], o["currency"]} != {currency}:
            found.append(Finding("CURRENCY_MISMATCH", o["order_id"]))
            continue
        if r["collected_minor"] != o["cod_minor"]:
            found.append(Finding("COLLECTED_MISMATCH", o["order_id"], r["collected_minor"] - o["cod_minor"]))
        if r["net_minor"] != r["collected_minor"] - r["fee_minor"]:
            found.append(Finding("NET_MISMATCH", o["order_id"], r["net_minor"] - (r["collected_minor"] - r["fee_minor"])))
        if rule:
            fee = rule["fixed_minor"] + r["collected_minor"] * rule["rate_bps"] // 10_000
            if r["fee_minor"] != fee:
                found.append(Finding("FEE_MISMATCH", o["order_id"], r["fee_minor"] - fee))
    found += [Finding("ORPHAN_REMITTANCE", k, sum(r["collected_minor"] for r in v)) for k, v in by_order.items()]
    verdict = NO_RULE if rule is None else DIFFERENCES if found else BALANCED
    return CodReport(verdict, rule["version"] if rule else None, tuple(sorted(found, key=lambda f: (f.order_id, f.kind))))
