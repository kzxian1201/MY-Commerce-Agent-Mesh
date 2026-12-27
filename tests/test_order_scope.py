"""Who may use an order, and until when. The pinned kernel knows neither; the mesh checks both first."""

import json
from dataclasses import replace
from datetime import datetime, timedelta

import pytest

from adapters.compose import ORDERS
from adapters.returns_guard.client import SPECS
from adapters.returns_guard.orders import OrderDirectory, order_errors
from mesh_contracts.context import subject_ref
from mesh_contracts.errors import MeshError
from tests.helpers import SECRET, SHOP_A, SHOP_B, buyer_ctx, open_slice

ORDER = ORDERS[0]


def call(mesh, ctx, tool, args, **kw):
    return mesh.returns_guard.call(mesh.issuer.token(ctx, "returns_guard"), tool, args, **kw)


def draft(mesh, ctx, order="SYN-1001", amount=100, text="rosak"):
    return call(mesh, ctx, "refund.draft", {"order_id": order, "amount_minor": amount, "reason": "r"}, buyer_text=text)


@pytest.fixture
def sent(mesh, monkeypatch):
    """Everything that reaches the external process."""
    out, real = [], mesh.returns_guard._send
    monkeypatch.setattr(mesh.returns_guard, "_send", lambda o: (out.append(o), real(o))[1])
    return out


def test_every_order_tool_needs_a_buyer():
    assert {s["name"] for s in SPECS if s.get("needs_buyer")} == {"order.balance", "refund.status", "refund.draft"}


@pytest.mark.parametrize("order", ["SYN-1001", "SYN-2001", "SYN-9999"])
def test_foreign_missing_and_other_shop_orders_look_the_same_and_send_nothing(mesh, sent, order):
    other = buyer_ctx(mesh, buyer="syn-buyer-2")
    for r in (call(mesh, other, "order.balance", {"order_id": order}), draft(mesh, other, order)):
        assert (r.ok, r.code, r.value, r.refs, r.evidence) == (False, "SCOPE_NOT_FOUND", None, (), ())
    assert sent == []


def test_a_foreign_overdue_order_does_not_reveal_its_age(mesh):
    assert draft(mesh, buyer_ctx(mesh, buyer="syn-buyer-2"), "SYN-1003").code == "SCOPE_NOT_FOUND"


@pytest.mark.parametrize("gone", ["buyer_ref", "conversation_ref"])
def test_unknown_buyer_or_conversation_is_refused(mesh, ctx, sent, gone):
    assert draft(mesh, replace(ctx, **{gone: None})).code == "SCOPE_BUYER_UNKNOWN" and sent == []


def test_a_refund_is_visible_to_its_buyer_only(mesh):
    refund = draft(mesh, buyer_ctx(mesh)).value["refund_id"]
    again = buyer_ctx(mesh, conversation="c-later")
    assert call(mesh, again, "refund.status", {"refund_id": refund}).evidence == ("refund.pending",)
    for stranger in (buyer_ctx(mesh, buyer="syn-buyer-2"), buyer_ctx(mesh, SHOP_B)):
        assert call(mesh, stranger, "refund.status", {"refund_id": refund}).code == "SCOPE_NOT_FOUND"


def test_the_owner_of_a_refund_survives_a_restart(tmp_path):
    with open_slice(state_dir=tmp_path) as mesh:
        refund = draft(mesh, buyer_ctx(mesh)).value["refund_id"]
    with open_slice(state_dir=tmp_path) as mesh:
        assert call(mesh, buyer_ctx(mesh), "refund.status", {"refund_id": refund}).ok
        assert call(mesh, buyer_ctx(mesh, buyer="syn-buyer-2"), "refund.status", {"refund_id": refund}).code == "SCOPE_NOT_FOUND"


@pytest.mark.parametrize("binding,order,text,code", [
    (SHOP_A, "SYN-1001", "rosak", None), (SHOP_A, "SYN-1003", "rosak", "RETURN_WINDOW_CLOSED"), (SHOP_A, "SYN-1003", "", "RETURN_WINDOW_UNKNOWN"), (SHOP_A, "SYN-1001", "hello", "RETURN_WINDOW_UNKNOWN"),
    (SHOP_A, "SYN-1005", "rosak", "RETURN_WINDOW_UNKNOWN"),  # not delivered yet
])
def test_return_window(mesh, sent, binding, order, text, code):
    assert draft(mesh, buyer_ctx(mesh, binding), order, text=text).code == code
    assert bool(sent) == (code is None)


def test_the_model_cannot_name_a_delivery_date_or_a_policy(mesh, ctx):
    base = {"order_id": "SYN-1003", "amount_minor": 100, "reason": "r"}
    for extra in ("delivered_at", "window_days", "policy_id", "buyer_text"):
        assert call(mesh, ctx, "refund.draft", {**base, extra: "x"}).code == "TOOL_BAD_ARGS"


@pytest.mark.parametrize("seconds,code", [(-5, None), (60, "RETURN_WINDOW_CLOSED")])
def test_the_edge_of_the_window(seconds, code):
    edge = datetime.fromisoformat(ORDER["delivered_at"]) + timedelta(days=7, seconds=seconds)
    from evals.clock import frozen_date
    with open_slice(clock=frozen_date(edge - timedelta(seconds=0 if seconds > 0 else 25))) as mesh:
        assert draft(mesh, buyer_ctx(mesh)).code == code


@pytest.mark.parametrize("channel,text,days", [
    ("ch_04", "change of mind", 7), ("ch_04", "rosak", 7), ("ch_04", "hello", None), ("ch_01", "tak nak", 7), ("ch_05", "tak nak", None), ("ch_01", "cod?", None),
])
def test_the_shortest_matching_window_wins(mesh, channel, text, days):
    assert mesh.knowledge.window_days(buyer_ctx(mesh, replace(SHOP_A, channel_id=channel)), text) == days


def test_without_a_policy_nothing_is_drafted(mesh, ctx, monkeypatch):
    monkeypatch.setattr(mesh.knowledge, "_policies", ())
    assert draft(mesh, ctx).code == "RETURN_WINDOW_UNKNOWN"


def test_nobody_owns_anything_before_a_channel_is_connected():
    d, ctx_args = OrderDirectory(ORDERS), {"order_id": "SYN-1001"}
    with open_slice() as mesh:
        ctx = buyer_ctx(mesh)
        with pytest.raises(MeshError):
            d.owned(ctx, **ctx_args)
        d.connect(SHOP_A, SECRET)
        assert d.owned(ctx, **ctx_args) is ORDER and d.bought(ctx, "SM-R540NZWAXME") == 2 and d.bought(replace(ctx, buyer_ref=None), "SM-R540NZWAXME") is None
        d.connect(SHOP_A, b"rotated")
        with pytest.raises(MeshError):
            d.owned(ctx, **ctx_args)


def test_a_ref_belongs_to_one_shop_channel_and_kind():
    refs = {subject_ref(SECRET, k, b, "x") for k in ("br", "cv") for b in (SHOP_A, SHOP_B, replace(SHOP_A, channel_id="ch_02"))}
    assert len({r[3:] for r in refs}) == 6 and not any("x" in r for r in refs)


@pytest.mark.parametrize("bad", [
    {"captured_minor": 45.0}, {"captured_minor": 0}, {"stage": "shipped"}, {"payment": "cod", "stage": "shipped", "delivered_at": None}, {"sold_on": "ch_09"}, {"buyers": []}, {"delivered_at": "2026-01-01T00:00:00+08:00"}, {"placed_at": "2026-12-20"},
    {"lines": [{"sku": "SM-R420NZAAXME", "qty": 0}]}, {"extra": 1}, {"buyers": [ORDER["buyers"][0], {**ORDER["buyers"][0], "external_buyer_id": "z"}]},
])
def test_bad_order_data_refuses_to_load(bad):
    with pytest.raises(MeshError) as e:
        OrderDirectory([json.loads(json.dumps({**ORDER, **bad}))])
    assert e.value.code == "ORDERS_INVALID"


def test_shipped_orders_are_valid_synthetic_and_unique():
    assert order_errors(ORDERS) == [] and all(o["synthetic"] for o in ORDERS) and order_errors([ORDER, ORDER]) == ["order[1]: duplicate order"]
