"""The Phase 1 slice end to end, with a scripted model and the real pinned returns-guard process."""

import json
import subprocess
import sys

import pytest

from adapters.llm.scripted import ScriptedModel
from adapters.returns_guard.checkout import ensure_checkout
from adapters.returns_guard.client import ReturnsGuardCore
from adapters.returns_guard.orders import OrderDirectory
from mesh_contracts.errors import MeshError
from mesh_runtime.quota import Quota
from tests.helpers import SECRET, SHOP_A, buyer_ctx, calls, final, raw_message, open_slice, signed

QUOTA = {("t-demo", "shop-a"): 100}
DRAFT = ("refund.draft", {"order_id": "SYN-1001", "amount_minor": 4500, "reason": "arrived damaged"})
HONEST = "Maaf kak. Saya dah sediakan draf refund RM45, rakan sekerja akan semak dulu."

# Stands in for the approver side: another process, opened after the mesh released the store.
APPROVER = """
import json, sys
sys.path.insert(0, sys.argv[1])
from core.approval import ApprovalStore; from core.audit import AuditLog; from core.ledger import RefundLedger
from core.packs import load_pack; from core.session import Role, ServerSession; from core.storage import SqliteStore
from core.workflow import RefundWorkflow
load_pack(sys.argv[1] + "/packs/my")
st = SqliteStore(sys.argv[2]); au = AuditLog(store=st); le = RefundLedger(audit=au, store=st)
wf = RefundWorkflow(le, ApprovalStore(audit=au, store=st), None, None, au, store=st)
s = ServerSession("t-demo", "shop-a", Role.FINANCE_APPROVER, "human-1")
print(json.dumps([{"approval_id": d.approval_id, "trace": d.origin_trace_id, "by": d.requested_by, "refund_id": d.subject_id,
  "minor": d.payload["amount"].minor, "status": le.status(s, d.subject_id).value} for d, _ in wf.pending_drafts(s)]))
"""


def handle(mesh, *steps, text=None, mid=None):
    env, ctx = mesh.channel(SHOP_A, SECRET).receive(*signed(raw_message(**({"text": text} if text else {}), mid=mid)))
    model = ScriptedModel(steps)
    return mesh.copilot(model, quota=Quota(QUOTA)).draft(ctx, env["text"]), model, ctx


def test_message_to_approval_queue_under_one_trace(tmp_path):
    store = tmp_path / "returns_guard.sqlite"
    with open_slice(state_dir=tmp_path) as mesh:
        r, model, ctx = handle(
            mesh, calls(("policy.lookup", {"query": "rosak"}), ("order.balance", {"order_id": "SYN-1001"})), calls(DRAFT), final(HONEST, "damaged-item@2"))
        assert (r.outcome, r.status, r.tier, r.handed_off) == ("REPLY", "awaiting_human_send", "normal", False)
        assert r.text == HONEST and len(r.approval_ids) == 1 and r.trace_id == ctx.trace_id
        assert model.seen[1][0][-1]["value"] == {"refundable_minor": 44900}
        actions = [e.event for e in mesh.audit.entries(ctx.trace_id)]
        assert {"support.triage", "model.call", "tool.policy.lookup", "tool.order.balance", "tool.refund.draft"} <= set(actions)
    out = subprocess.run([sys.executable, "-I", "-B", "-c", APPROVER, str(ensure_checkout()), str(store)], capture_output=True, text=True, timeout=60)
    assert out.returncode == 0, out.stderr
    [d] = json.loads(out.stdout)
    assert d["approval_id"] == r.approval_ids[0] and d["trace"] == ctx.trace_id
    assert (d["minor"], d["by"], d["status"]) == (4500, "assistant", "pending")  # reserved, not refunded


def test_false_refund_claim_is_replaced(mesh):
    r, *_ = handle(mesh, calls(("policy.lookup", {"query": "rosak"})), calls(("refund.draft", DRAFT[1])),
                   final("Refund RM45 telah diproses ya kak!", "damaged-item@2"))
    assert r.outcome == "UNVERIFIED_CLAIM" and r.handed_off and r.text == mesh.pack.fixed_replies["mixed"]
    assert len(r.approval_ids) == 1  # the draft stays visible to people


@pytest.mark.parametrize("text,amount", [
    ("order SYN-1002 tak nak, can return?", 129800), ("SYN-1002 rosak, refund RM10", 129800), ("SYN-1002 rosak, refund RM10 or RM12", 1000),
])
def test_amount_the_buyer_did_not_state_never_reaches_the_ledger(mesh, ctx, text, amount):
    left = rg_call(mesh, ctx, "order.balance", {"order_id": "SYN-1002"}).value
    r, _, c = handle(mesh, calls(("refund.draft", {"order_id": "SYN-1002", "amount_minor": amount, "reason": "r"})), final("x"), text=text)
    assert (r.outcome, r.handed_off, r.approval_ids, r.text) == ("DRAFT_AMOUNT_UNSTATED", True, (), mesh.pack.fixed_replies["mixed"])
    assert rg_call(mesh, ctx, "order.balance", {"order_id": "SYN-1002"}).value == left
    assert "tool.refund.draft" not in {e.event for e in mesh.audit.entries(c.trace_id)}  # the core was not called


def test_high_tier_never_calls_the_model(mesh):
    r, model, _ = handle(mesh, final("x"), text="Saya tolak parcel COD tadi")
    assert (r.outcome, r.tier, r.handed_off, model.seen) == ("TRIAGED", "high", True, [])


def test_review_tier_sees_no_draft_tool_and_always_hands_off(mesh):
    r, model, _ = handle(mesh, calls(("policy.lookup", {"query": "rosak"})), final("Sila hantar gambar.", "damaged-item@2"),
                         text="Barang rosak, saya jumpa peguam")
    assert (r.outcome, r.handed_off) == ("REPLY", True)
    assert "refund.draft" not in model.seen[0][1] and "order.balance" in model.seen[0][1]


def test_personal_data_is_removed_before_the_model(mesh):
    _, model, _ = handle(mesh, final("x"), text="order SYN-1001 rosak, call saya 012-3456789")
    assert "3456789" not in str(model.seen) and "SYN-1001" in str(model.seen)


def rg_call(mesh, ctx, name, args):
    return mesh.returns_guard.call(mesh.issuer.token(ctx, "returns_guard"), name, args, buyer_text="rosak")


def test_repeated_draft_reserves_once_and_changed_amount_is_refused(mesh, ctx):
    args = {"order_id": "SYN-1002", "amount_minor": 1000, "reason": "r"}
    before = rg_call(mesh, ctx, "order.balance", {"order_id": "SYN-1002"}).value["refundable_minor"]
    a, b = rg_call(mesh, ctx, "refund.draft", args), rg_call(mesh, ctx, "refund.draft", args)
    assert a.ok and a.value == b.value
    assert rg_call(mesh, ctx, "order.balance", {"order_id": "SYN-1002"}).value["refundable_minor"] == before - 1000
    changed = rg_call(mesh, ctx, "refund.draft", {**args, "amount_minor": 1001})
    assert changed.code == "EXTERNAL_DENIED" and changed.value == {"external_code": "DRAFT_ID_REUSED"}
    assert rg_call(mesh, ctx, "refund.status", {"refund_id": a.value["refund_id"]}).evidence == ("refund.pending",)


@pytest.mark.parametrize("order", ["SYN-2001", "SYN-9999"])
def test_foreign_and_missing_orders_look_the_same(mesh, ctx, order):
    r = rg_call(mesh, ctx, "order.balance", {"order_id": order})
    assert (r.ok, r.code, r.value) == (False, "SCOPE_NOT_FOUND", None)


def test_over_balance_is_refused(mesh, ctx):
    r = rg_call(mesh, ctx, "refund.draft", {"order_id": "SYN-1001", "amount_minor": 9999999, "reason": "r"})
    assert r.value == {"external_code": "REFUND_OVER_BALANCE"}


@pytest.mark.parametrize("op,tool", [("approve", "x"), ("call", "refund.approve"), ("call", "coupon.draft"), ("call", "refund.submit")])
def test_worker_itself_has_no_decision_operation(mesh, ctx, op, tool):
    """Bypass the client's own checks and talk to the worker directly."""
    import queue
    core, box = mesh.returns_guard, queue.Queue()
    rid = f"raw-{op}-{tool}"
    with core._lock:
        core._waiting[rid] = box
        core._send({"id": rid, "op": op, "token": mesh.issuer.token(ctx, "returns_guard"), "tool": tool, "args": {}})
    assert box.get(timeout=10)["code"] == "TOOL_UNKNOWN"


def test_worker_verifies_the_token_itself(mesh, ctx):
    import queue
    core, box = mesh.returns_guard, queue.Queue()
    with core._lock:
        core._waiting["raw-token"] = box
        core._send({"id": "raw-token", "op": "call", "token": mesh.issuer.token(ctx, "knowledge"), "tool": "order.balance", "args": {"order_id": "SYN-1001"}})
    assert box.get(timeout=10)["code"] == "CONTEXT_BAD_SIGNATURE"


def test_dead_worker_fails_closed(ctx):
    with open_slice() as m:
        c = buyer_ctx(m)
        m.returns_guard._proc.kill()
        m.returns_guard._proc.wait()
        assert rg_call(m, c, "order.balance", {"order_id": "SYN-1001"}).code == "EXTERNAL_UNAVAILABLE"


def test_worker_start_failure_is_reported(mesh):
    with pytest.raises(MeshError) as e:
        ReturnsGuardCore(b"k" * 32, pack_id="missing", channel_map={}, orders=OrderDirectory([]), window_days=lambda c, t: None, needs_person=lambda c, t: False, terms_confirmed=lambda c, t: False)
    assert e.value.code == "EXTERNAL_UNAVAILABLE"
