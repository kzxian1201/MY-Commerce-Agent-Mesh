"""Server-side order directory: whose order it is, when it was delivered, what was in it.

The external ledger knows shop, order and amount only. Ownership is therefore checked here, before a
request is sent. A buyer is named by `buyer_ref`; the directory computes the same digest from the account ids
in its rows once the channel is connected. Until then nobody owns anything.
"""

from __future__ import annotations

from collections.abc import Iterable
from datetime import datetime
from typing import Any

from mesh_contracts.context import ChannelBinding, RequestContext, subject_ref
from mesh_contracts.errors import MeshError
from mesh_contracts.schema import validate

_ID = {"type": "string", "pattern": "^[A-Za-z0-9._:-]{1,64}$"}
ORDER_SCHEMA = {
    "type": "object", "additionalProperties": False,
    "required": ["tenant_id", "shop_id", "order_id", "captured_minor", "synthetic", "data_origin", "sold_on", "payment", "stage",
                 "placed_at", "delivered_at", "buyers", "lines"],
    "properties": {
        "tenant_id": _ID, "shop_id": _ID, "order_id": {"type": "string", "pattern": "^[A-Za-z0-9-]{1,64}$"},
        "captured_minor": {"type": "integer", "minimum": 1}, "synthetic": {"type": "boolean"},
        "data_origin": {"type": "string", "pattern": "^[a-z0-9_]{3,60}$"}, "sold_on": {"type": "string", "pattern": "^ch_[a-z0-9]{2,30}$"},
        "payment": {"enum": ["prepaid", "instalments", "cod"]}, "stage": {"enum": ["preorder", "shipped", "delivered"]},
        "placed_at": {"type": "string", "format": "date-time"}, "delivered_at": {"type": ["string", "null"], "format": "date-time"},
        "buyers": {"type": "array", "minItems": 1, "items": {
            "type": "object", "additionalProperties": False, "required": ["channel_id", "external_buyer_id"],
            "properties": {"channel_id": {"type": "string", "pattern": "^ch_[a-z0-9]{2,30}$"},
                           "external_buyer_id": {"type": "string", "pattern": "^[A-Za-z0-9._:-]{1,128}$"}}}},
        "lines": {"type": "array", "minItems": 1, "items": {
            "type": "object", "additionalProperties": False, "required": ["sku", "qty"],
            "properties": {"sku": {"type": "string", "pattern": "^[A-Z0-9-]{2,40}$"}, "qty": {"type": "integer", "minimum": 1}}}}}}


def order_errors(rows: Iterable[dict[str, Any]]) -> list[str]:
    errs, seen = [], set()
    for i, r in enumerate(rows):
        if bad := validate(r, ORDER_SCHEMA, f"order[{i}]"):
            errs += bad
            continue
        key = (r["tenant_id"], r["shop_id"], r["order_id"])
        if key in seen:
            errs.append(f"order[{i}]: duplicate order")
        seen.add(key)
        if len({b["channel_id"] for b in r["buyers"]}) != len(r["buyers"]):
            errs.append(f"order[{i}]: two buyers on one channel")
        if r["delivered_at"] and datetime.fromisoformat(r["delivered_at"]) < datetime.fromisoformat(r["placed_at"]):
            errs.append(f"order[{i}]: delivered before it was placed")
        if (r["stage"] == "delivered") != (r["delivered_at"] is not None):
            errs.append(f"order[{i}]: stage and delivery date disagree")
        if r["payment"] == "cod" and r["stage"] != "delivered":  # nothing was collected, so nothing can be refunded
            errs.append(f"order[{i}]: cash on delivery has no captured amount before delivery")
        if r["sold_on"] not in {b["channel_id"] for b in r["buyers"]}:
            errs.append(f"order[{i}]: no buyer on the channel it was sold on")
    return errs


class OrderDirectory:
    def __init__(self, rows: Iterable[dict[str, Any]]) -> None:
        self.rows = tuple(rows)
        if errs := order_errors(self.rows):
            raise MeshError("ORDERS_INVALID", "; ".join(errs))
        self._owned: dict[tuple[str, str, str], dict[str, tuple[dict[str, Any], ...]]] = {}  # channel -> buyer_ref -> orders

    def connect(self, binding: ChannelBinding, secret: bytes) -> None:
        """Called once a channel's secret is known. A changed secret replaces the old links."""
        owned: dict[str, tuple[dict[str, Any], ...]] = {}
        for r in self.rows:
            if (r["tenant_id"], r["shop_id"]) == (binding.tenant_id, binding.shop_id):
                for b in r["buyers"]:
                    if b["channel_id"] == binding.channel_id:
                        ref = subject_ref(secret, "br", binding, b["external_buyer_id"])
                        owned[ref] = (*owned.get(ref, ()), r)
        self._owned[binding.tenant_id, binding.shop_id, binding.channel_id] = owned

    def _of(self, ctx: RequestContext) -> tuple[dict[str, Any], ...]:
        if ctx.buyer_ref is None:
            return ()
        return self._owned.get((ctx.tenant_id, ctx.shop_id, ctx.channel_id), {}).get(ctx.buyer_ref, ())

    def owned(self, ctx: RequestContext, order_id: str) -> dict[str, Any]:
        """The order, if it belongs to the buyer in the context. Missing and foreign orders look the same."""
        for r in self._of(ctx):
            if r["order_id"] == order_id:
                return r
        raise MeshError("SCOPE_NOT_FOUND")

    def bought(self, ctx: RequestContext, sku: str) -> int | None:
        """Units of an article this buyer ordered before. None if the buyer is not known."""
        if ctx.buyer_ref is None:
            return None
        return sum(line["qty"] for r in self._of(ctx) for line in r["lines"] if line["sku"] == sku)
