import hashlib
from dataclasses import replace

import pytest

from mesh_assets.registry import AssetRegistry
from mesh_contracts.audit import AuditLog
from mesh_contracts.errors import MeshError


@pytest.fixture
def reg(mesh):
    return AssetRegistry(mesh.pack.redactor, AuditLog())


def add(reg, ctx, text="call 012-3456789, rosak", allowed=("eval",), basis="synthetic", **kw):
    return reg.register_text(ctx, text, kind="conversation", origin="synthetic", ref="t", basis=basis, allowed=allowed, **kw)


def denied(fn, code):
    with pytest.raises(MeshError) as e:
        fn()
    assert e.value.code == code


def test_only_redacted_bytes_are_stored(reg, ctx):
    r = add(reg, ctx)
    reg.approve(replace(ctx, role="owner"), r["asset_id"])
    body = reg.read_for(ctx, r["asset_id"], "eval")
    assert b"3456789" not in body and r["pii_status"] == "redacted"
    assert hashlib.sha256(body).hexdigest() == r["sha256"]


def test_short_messages_are_kept(reg, ctx):
    assert add(reg, ctx, "cod?")["byte_size"] == 4


def test_use_needs_approval_purpose_and_reviewer(reg, ctx):
    i = add(reg, ctx)["asset_id"]
    denied(lambda: reg.read_for(ctx, i, "eval"), "ASSET_USE_DENIED")
    denied(lambda: reg.approve(ctx, i), "SCOPE_ROLE_DENIED")
    reg.approve(replace(ctx, role="owner"), i)
    denied(lambda: reg.read_for(ctx, i, "tuning"), "ASSET_USE_DENIED")


def test_unknown_basis_allows_no_use(reg, ctx):
    denied(lambda: add(reg, ctx, basis="unknown"), "ASSET_INVALID")
    assert add(reg, ctx, basis="unknown", allowed=())["status"] == "pending"


def test_other_shop_sees_nothing(reg, ctx):
    i = add(reg, ctx)["asset_id"]
    other = replace(ctx, shop_id="shop-b", role="owner")
    for fn in (reg.approve, reg.erase, lambda c, a: reg.read_for(c, a, "eval")):
        denied(lambda: fn(other, i), "SCOPE_NOT_FOUND")


def test_erase_follows_lineage(reg, ctx):
    a = add(reg, ctx)["asset_id"]
    b = add(reg, ctx, derived_from=[a])["asset_id"]
    c = add(reg, ctx, derived_from=[b])["asset_id"]
    keep = add(reg, ctx)["asset_id"]
    assert set(reg.erase(ctx, a)) == {a, b, c}
    denied(lambda: reg.read_for(ctx, c, "eval"), "ASSET_USE_DENIED")
    assert keep in reg._bytes and not {a, b, c} & set(reg._bytes)


def test_derived_asset_cannot_widen_use(reg, ctx):
    a = add(reg, ctx)["asset_id"]
    denied(lambda: add(reg, ctx, derived_from=[a], allowed=("eval", "tuning")), "ASSET_USE_DENIED")
