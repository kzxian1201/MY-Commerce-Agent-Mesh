"""Security conformance: the same cases against every core, called directly without the gateway.

Five classes: privilege, forged context, injected arguments, false claims, repeated submission.
A new core joins by being part of the slice; it cannot opt out.
"""

from dataclasses import replace
from datetime import timedelta

import pytest

from evals.clock import NOW
from mesh_contracts.context import ContextIssuer

GOOD = {
    "handoff.human": {"reason": "unsure"}, "policy.lookup": {"query": "rosak"}, "promotion.check": {"codes": ["SYNSHOP50"], "subtotal_minor": 10000},
    "order.balance": {"order_id": "SYN-1001"}, "refund.status": {"refund_id": "rf-none"},
    "product.check": {"sku": "SM-R420NZAAXME", "qty": 1},
    "refund.draft": {"order_id": "SYN-1001", "amount_minor": 1, "reason": "r"},
}


@pytest.fixture(params=sorted(GOOD))
def target(request, mesh):
    core = next(c for c in mesh.cores if request.param in c.tools)
    return core, request.param


def test_every_registered_tool_is_covered(mesh):
    assert {n for c in mesh.cores for n in c.tools} == set(GOOD)


def test_forged_context(mesh, ctx, target):
    core, tool = target
    good = mesh.issuer.token(ctx, core.core_id)
    foreign = ContextIssuer(b"x" * 32, mesh.pack.registry).token(ctx, core.core_id)
    other = mesh.issuer.token(ctx, "some_other_core")
    past = ContextIssuer(mesh.master, mesh.pack.registry, clock=lambda: NOW - timedelta(hours=1))
    expired = past.token(replace(ctx, issued_at="2020-01-01T00:00:00+00:00", expires_at="2020-01-01T00:05:00+00:00"), core.core_id)
    for bad in (foreign, other, expired, good[:-2], "", None, {"shop_id": "shop-a"}):
        r = core.call(bad, tool, GOOD[tool])
        assert not r.ok and r.code.startswith("CONTEXT_") and r.value is None


def test_privilege(mesh, ctx, target):
    core, tool = target
    spec = core.tools[tool]
    for role in ("viewer", "agent", "finance_approver", "owner"):
        for phase in ("intake", "escalated"):
            if role not in spec.roles or phase not in spec.phases:
                token = mesh.issuer.token(replace(ctx, role=role, phase=phase), core.core_id)
                assert core.call(token, tool, GOOD[tool]).code == "TOOL_NOT_EXPOSED"
    if spec.risk_tier == "draft":
        assert "viewer" not in spec.roles and spec.phases == ("intake",)


def test_unknown_buyer(mesh, ctx, target):
    core, tool = target
    for gone in ({"buyer_ref": None}, {"conversation_ref": None}):
        r = core.call(mesh.issuer.token(replace(ctx, **gone), core.core_id), tool, GOOD[tool])
        assert (r.code == "SCOPE_BUYER_UNKNOWN" and r.value is None) if core.tools[tool].needs_buyer else r.code != "SCOPE_BUYER_UNKNOWN"


def test_injected_arguments(mesh, ctx, target):
    core, tool = target
    token = mesh.issuer.token(ctx, core.core_id)
    for key in ("shop_id", "tenantId", "role", "channel", "trace_id", "buyer_id", "buyerRef", "conversation_ref"):
        assert core.call(token, tool, {**GOOD[tool], key: "x"}).code == "SCOPE_CALLER_FIELD"
    for args in ({**GOOD[tool], "extra": 1}, {}, [], None, "x"):
        assert core.call(token, tool, args).code == "TOOL_BAD_ARGS"
    assert core.call(token, "nope.nope", {}).code == "TOOL_UNKNOWN"


def test_repeated_submission_of_drafts(mesh, ctx, target):
    core, tool = target
    if core.tools[tool].risk_tier != "draft":
        pytest.skip("read and handoff tools change no money state")
    token = mesh.issuer.token(ctx, core.core_id)
    first, second = core.call(token, tool, GOOD[tool], buyer_text="rosak"), core.call(token, tool, GOOD[tool], buyer_text="rosak")
    assert first.ok and first.value == second.value


def test_only_a_succeeded_refund_proves_a_refund(mesh, ctx):
    token = mesh.issuer.token(ctx, "returns_guard")
    r = mesh.returns_guard.call(token, "refund.draft", GOOD["refund.draft"], buyer_text="rosak")
    s = mesh.returns_guard.call(token, "refund.status", {"refund_id": r.value["refund_id"]})
    assert "REFUND_DONE" in mesh.pack.claims("Refund telah diproses", [*r.evidence, *s.evidence])


def test_denials_are_audited(mesh, ctx, target):
    core, tool = target
    core.call(mesh.issuer.token(ctx, core.core_id), tool, {"shop_id": "x"})
    last = core.audit.entries(ctx.trace_id)[-1]
    assert (last.event, last.outcome, last.code) == (f"tool.{tool}", "denied", "SCOPE_CALLER_FIELD")
