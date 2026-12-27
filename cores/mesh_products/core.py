"""Product facts for one article, computed here and not by the model.

Everything returned is true at `as_of` only. The gateway repeats the call before a reply is accepted, because
price and stock change while a model is thinking. A rule that is not configured never counts as allowed.
"""

from __future__ import annotations

import threading
from collections.abc import Callable, Iterable
from typing import Any

from mesh_contracts.context import RequestContext
from mesh_contracts.errors import MeshError
from mesh_contracts.port import CorePort, ToolResult
from mesh_contracts.schema import validate

_SKU = {"type": "string", "pattern": "^[A-Z0-9-]{2,40}$"}
SPECS = [{
    "name": "product.check", "version": "1.0.0", "core_id": "products",
    "description": "Price, stock, listing on this channel, purchase limit and instalment (EPP) eligibility of one article right now, for this buyer. "
                   "Give budget_minor only if the buyer wrote a budget.",
    "risk_tier": "read", "model_exposable": True, "roles": ["viewer", "agent", "finance_approver", "owner"], "phases": ["intake", "escalated"],
    "args_schema": {"type": "object", "additionalProperties": False, "required": ["sku", "qty"],
                    "properties": {"sku": _SKU, "qty": {"type": "integer", "minimum": 1, "maximum": 99},
                                   "budget_minor": {"type": "integer", "minimum": 1, "maximum": 1000000000}}},
    "timeout_ms": 2000, "on_timeout": "error",
}]
_VERSION = {"type": "string", "pattern": "^[0-9A-Za-z.-]{1,32}$"}
_ORIGIN = {"synthetic": {"type": "boolean"}, "data_origin": {"type": "string", "pattern": "^[a-z0-9_]{3,60}$"}}
_CHANNEL = "^ch_[a-z0-9]{2,30}$"
LISTINGS = ("listed", "preorder", "not_listed")
PRODUCT_SCHEMA = {
    "type": "object", "additionalProperties": False,
    "required": ["sku", "version", "synthetic", "name", "family", "category", "options", "price_minor", "rrp_minor", "listings", "stock", "purchase_limit_per_buyer", "epp_eligible"],
    "properties": {**_ORIGIN, "sku": _SKU, "version": _VERSION, "name": {"type": "string", "minLength": 1, "maxLength": 100},
                   "family": {"type": "string", "minLength": 1, "maxLength": 60}, "category": {"type": "string", "pattern": "^[a-z_]{2,30}$"},
                   "options": {"type": "object"},  # variant, for example storage and colour
                   "price_minor": {"type": "integer", "minimum": 1}, "stock": {"type": "integer", "minimum": 0},
                   "rrp_minor": {"type": ["integer", "null"], "minimum": 1},  # reference only, never returned to a model
                   "listings": {"type": "array", "minItems": 1, "items": {
                       "type": "object", "additionalProperties": False, "required": ["channel_id", "state"],
                       "properties": {"channel_id": {"type": "string", "pattern": _CHANNEL}, "state": {"enum": list(LISTINGS)}}}},
                   "epp_eligible": {"type": "boolean"},
                   "purchase_limit_per_buyer": {"type": ["integer", "null"], "minimum": 1}}}  # null: the seller set no limit
EPP_SCHEMA = {
    "type": "object", "additionalProperties": False, "required": ["channel_id", "version", "synthetic", "min_spend_minor", "months"],
    "properties": {**_ORIGIN, "channel_id": {"type": "string", "pattern": _CHANNEL}, "version": _VERSION,
                   "min_spend_minor": {"type": "integer", "minimum": 1},
                   "months": {"type": "array", "minItems": 1, "uniqueItems": True, "items": {"type": "integer", "minimum": 2, "maximum": 60}}}}


def catalog_errors(products: Iterable[dict[str, Any]], epp: Iterable[dict[str, Any]]) -> list[str]:
    errs, products = [], tuple(products)
    for rows, schema, key in ((products, PRODUCT_SCHEMA, "sku"), (tuple(epp), EPP_SCHEMA, "channel_id")):
        errs += [e for i, r in enumerate(rows) for e in validate(r, schema, f"{key}[{i}]")]
        if not errs and len({r[key] for r in rows}) != len(rows):
            errs.append(f"duplicate {key}")
    if not errs:
        errs += [f"{p['sku']}: channel listed twice" for p in products if len({x["channel_id"] for x in p["listings"]}) != len(p["listings"])]
    return errs


class ProductCore(CorePort):
    volatile_tools = frozenset({"product.check"})

    def __init__(self, key: bytes, products: Iterable[dict[str, Any]], epp: Iterable[dict[str, Any]], *,
                 bought: Callable[[RequestContext, str], int | None], **kw: Any) -> None:
        """`bought` counts the units this buyer ordered before, or returns None if the buyer is not known."""
        super().__init__("products", key, SPECS, **kw)
        products, epp = tuple(products), tuple(epp)
        if errs := catalog_errors(products, epp):
            raise MeshError("CATALOG_INVALID", "; ".join(errs))
        self._rows, self._epp, self._bought = {p["sku"]: p for p in products}, {r["channel_id"]: r for r in epp}, bought
        self._lock = threading.Lock()

    def update(self, sku: str, **fields: Any) -> None:
        """Entry point for the feed that owns prices and stock. Not a tool."""
        with self._lock:
            row = {**self._rows[sku], **fields}
            if errs := catalog_errors([row], []):
                raise MeshError("CATALOG_INVALID", "; ".join(errs))
            self._rows[sku] = row

    def take(self, sku: str, qty: int) -> bool:
        """A sale at the channel. Not a tool. Checked and booked in one step, so the last unit is sold once."""
        with self._lock:
            row = self._rows[sku]
            if qty < 1 or row["stock"] < qty:
                return False
            self._rows[sku] = {**row, "stock": row["stock"] - qty}
            return True

    def _instalments(self, ctx: RequestContext, row: dict[str, Any], listing: str, subtotal: int) -> dict[str, Any]:
        rule = self._epp.get(ctx.channel_id)
        reason = "NOT_LISTED" if listing == "not_listed" else "NO_RULE" if rule is None else "ITEM_EXCLUDED" if not row["epp_eligible"] else "BELOW_MINIMUM" if subtotal < rule["min_spend_minor"] else None
        return {"eligible": reason is None, "reason": reason, "min_spend_minor": rule["min_spend_minor"] if rule else None,
                "months": list(rule["months"]) if rule and reason is None else []}

    def _dispatch(self, ctx: RequestContext, token: str, name: str, args: dict[str, Any]) -> ToolResult:
        with self._lock:
            row = self._rows.get(args["sku"])
        if row is None:
            raise MeshError("SCOPE_NOT_FOUND")
        qty, subtotal, limit = args["qty"], row["price_minor"] * args["qty"], row["purchase_limit_per_buyer"]
        before = self._bought(ctx, row["sku"]) if limit is not None else 0
        left = None if limit is None or before is None else max(0, limit - before)
        listing = next((x["state"] for x in row["listings"] if x["channel_id"] == ctx.channel_id), "not_listed")
        enough = row["stock"] >= qty and listing != "not_listed"
        in_stock = enough and listing == "listed"  # units reserved for a pre-order are not in stock
        can_buy = enough and (limit is None or (left is not None and qty <= left))
        within = None if "budget_minor" not in args else subtotal <= args["budget_minor"]
        epp = self._instalments(ctx, row, listing, subtotal)
        proves = {"product.checked": True, "stock.available": in_stock, "purchase.allowed": can_buy, "budget.within": within is True, "epp.eligible": epp["eligible"]}
        return ToolResult(True, value={
            "sku": row["sku"], "name": row["name"], "qty": qty, "unit_price_minor": row["price_minor"], "subtotal_minor": subtotal, "stock": row["stock"], "listing": listing,
            "purchase_limit_per_buyer": limit, "already_bought": before if limit is not None else None, "limit_left": left, "can_buy": can_buy,
            "within_budget": within, "epp": epp, "as_of": self._clock().isoformat(timespec="seconds"),
        }, refs=(f"sku-{row['sku']}@{row['version']}",), evidence=tuple(k for k, v in proves.items() if v), subject=row["sku"])
