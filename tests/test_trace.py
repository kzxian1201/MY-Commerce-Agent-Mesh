"""Trace events: time, duration, references only, and a message that can be rebuilt from them."""

import json
from datetime import datetime
from pathlib import Path

import pytest

from mesh_contracts.audit import AuditLog
from mesh_contracts.errors import MeshError
from mesh_contracts.journal import MemoryJournal
from mesh_contracts.schema import problems
from mesh_runtime.loop import ModelStep
from mesh_runtime.quota import Quota
from mesh_runtime.trace import replay
from tests.crash_child import TEXT
from tests.helpers import NOW, SECRET, SHOP_A, calls, final, open_slice, raw_message, signed

DRAFT = {"order_id": "SYN-1001", "amount_minor": 4500, "reason": "damaged"}
HONEST = "Draf refund RM45 dah siap, rakan sekerja akan semak dulu."


def run(mesh, *steps, text=TEXT):
    from adapters.llm.scripted import ScriptedModel
    return mesh.handle(mesh.channel(SHOP_A, SECRET), mesh.copilot(ScriptedModel(steps), quota=Quota({("t-demo", "shop-a"): 9})), *signed(raw_message(text)))


def matches(draft, r):
    return (r.trace_id, r.complete, r.tier, r.outcome, r.handed_off, r.citations, r.approval_ids) == (
        draft.trace_id, True, draft.tier, draft.outcome, draft.handed_off, draft.citations, draft.approval_ids)


@pytest.mark.parametrize("text,steps", [
    (TEXT, [calls(("policy.lookup", {"query": "rosak"}), ("refund.draft", DRAFT)), final(HONEST, "damaged-item@2")]),
    (TEXT, [calls(("policy.lookup", {"query": "rosak"})), final("Refund telah diproses", "damaged-item@2")]),
    ("SYN-1003 rosak, refund RM45", [calls(("refund.draft", {**DRAFT, "order_id": "SYN-1003"}))]),
    ("Saya tolak parcel COD tadi", []), ("Barang rosak, saya jumpa peguam", [calls(("policy.lookup", {"query": "rosak"})), final("Sila hantar gambar.", "damaged-item@2")]),
])
def test_a_message_is_rebuilt_from_its_trace_after_a_restart(tmp_path, text, steps):
    with open_slice(state_dir=tmp_path) as mesh:
        draft = run(mesh, *steps, text=text)
    with open_slice(state_dir=tmp_path) as mesh:
        r = replay(mesh.audit.entries(draft.trace_id))
    assert matches(draft, r) and r.attempts == 1


def test_every_entry_obeys_the_schema_and_holds_no_text(tmp_path):
    with open_slice(state_dir=tmp_path) as mesh:
        run(mesh, calls(("policy.lookup", {"query": "rosak"}), ("refund.draft", DRAFT)), final(HONEST, "damaged-item@2"))
        rows = mesh.journal.read("audit")
    assert rows and [problems("trace-event", r) for r in rows if problems("trace-event", r)] == []
    assert all(datetime.fromisoformat(r["at"]) >= NOW for r in rows)
    timed = [r for r in rows if r["event"].startswith(("tool.", "gateway.", "model."))]
    assert len(timed) == 6 and all(type(r["duration_ms"]) is int for r in timed)
    stored = json.dumps(rows)
    assert not [w for w in ("rosak", "damaged\"", "3456789", "Draf", "syn-buyer-1", "c-m-") if w in stored]


def test_a_crashed_attempt_is_marked_and_the_last_attempt_counts(tmp_path):
    import subprocess
    import sys
    subprocess.run([sys.executable, "-X", "utf8", str(Path(__file__).with_name("crash_child.py")), "after_refund_draft", str(tmp_path)], timeout=60)
    from adapters.llm.scripted import ScriptedModel
    with open_slice(state_dir=tmp_path) as mesh:
        [trace] = {e.trace_id for e in mesh.audit.entries()}
        before = replay(mesh.audit.entries(trace))
        assert (before.complete, before.outcome, len(before.approval_ids)) == (False, None, 1)
        model = ScriptedModel([calls(("policy.lookup", {"query": "rosak"}), ("refund.draft", DRAFT)), final(HONEST, "damaged-item@2")])
        [draft] = mesh.resume(mesh.channel(SHOP_A, SECRET), mesh.copilot(model, quota=Quota({("t-demo", "shop-a"): 9})))
        after = replay(mesh.audit.entries(trace))
    assert matches(draft, after) and after.attempts == 2 and after.approval_ids == before.approval_ids


@pytest.mark.parametrize("ref", ["the mug is broken", "\u7834\u4e86", "a" * 1001])
def test_free_text_cannot_be_audited(mesh, ctx, ref):
    with pytest.raises(MeshError) as e:
        AuditLog().record(ctx, "x.y", "info", None, ref)
    assert e.value.code == "AUDIT_INVALID"


def test_a_model_name_with_odd_characters_is_still_traced(mesh):
    d = run(mesh, ModelStep("provider model (beta)", calls=calls(("handoff.human", {"reason": "x"})).calls))
    assert [e.ref for e in mesh.audit.entries(d.trace_id) if e.event == "model.call"] == ["provider_model__beta_"]


def test_entries_from_before_the_schema_stay_readable_but_get_no_invented_time():
    j = MemoryJournal()
    j.append("audit", {"trace_id": "tr-1", "tenant_id": "t", "shop_id": "s", "actor_id": "a", "action": "support.triage", "outcome": "info", "code": None, "ref": "normal::1"})
    [e] = AuditLog(j).entries()
    assert (e.event, e.at, e.schema_version) == ("support.triage", None, "1.0.0")
    with pytest.raises(MeshError):
        replay([e])


def test_replay_refuses_mixed_shuffled_or_empty_input(mesh):
    a, b = (mesh.audit.entries(run(mesh, calls(("handoff.human", {"reason": "x"}))).trace_id) for _ in range(2))
    for bad in ((), a + b, a[::-1], a[1:]):
        with pytest.raises(MeshError):
            replay(bad)
