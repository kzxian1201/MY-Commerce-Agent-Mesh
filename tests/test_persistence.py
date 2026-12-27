"""State on disk: restart, crash in the middle of a message, replay, and single ownership."""

import subprocess
import sys
from pathlib import Path

import pytest

from adapters.compose import STATE_ENV
from adapters.llm.scripted import ScriptedModel
from adapters.store.sqlite import SqliteJournal
from mesh_contracts.errors import MeshError
from mesh_contracts.journal import MemoryJournal
from mesh_runtime.quota import Quota
from tests.crash_child import DRAFT, TEXT
from tests.helpers import SECRET, SHOP_A, SHOP_B, buyer_ctx, calls, final, raw_message, open_slice, signed

QUOTA = {("t-demo", "shop-a"): 100}
STEPS = [calls(("policy.lookup", {"query": "rosak"}), ("refund.draft", DRAFT)),
         final("Draf refund RM45 dah siap, rakan sekerja akan semak dulu.", "damaged-item@2")]
MESSAGE = signed(raw_message(TEXT, mid="crash-1"))


def parts(mesh, steps=STEPS):
    model = ScriptedModel(steps)
    return mesh.channel(SHOP_A, SECRET), mesh.copilot(model, quota=Quota(QUOTA)), model


def human(mesh, binding=SHOP_A, role="agent", actor="human-1"):
    return mesh.issuer.mint(binding, actor_id=actor, role=role)


def balance(mesh):
    token = mesh.issuer.token(buyer_ctx(mesh, actor="human-1"), "returns_guard")
    return mesh.returns_guard.call(token, "order.balance", {"order_id": "SYN-1001"}).value["refundable_minor"]


@pytest.fixture(params=["memory", "file"])
def journal(request, tmp_path):
    j = MemoryJournal() if request.param == "memory" else SqliteJournal(tmp_path / "j.sqlite")
    yield j
    if request.param == "file":
        j.close()


def test_both_journals_behave_the_same(journal):
    record = {"n": 1}
    assert journal.append("a", record, "k")
    record["n"] = 99  # later changes by the caller are not stored
    assert not journal.append("a", {"n": 2}, "k") and journal.append("b", {"n": 3}, "k")
    assert journal.append("a", {"n": 4}) and journal.append("a", {"n": 5})
    assert [r["n"] for r in journal.read("a")] == [1, 4, 5]
    assert journal.get("a", "k") == {"n": 1} and journal.get("a", "x") is None and journal.read("none") == []


def test_everything_is_back_after_a_normal_restart(tmp_path):
    with open_slice(state_dir=tmp_path) as mesh:
        channel, copilot, _ = parts(mesh)
        first = mesh.handle(channel, copilot, *MESSAGE)
        audit, left = mesh.audit.entries(), balance(mesh)
        audit = mesh.audit.entries()
    with open_slice(state_dir=tmp_path) as mesh:
        channel, copilot, model = parts(mesh, [])
        assert mesh.audit.entries() == audit and first.outcome == "REPLY"
        assert mesh.queue.pending(human(mesh)) == (first,) and len(first.approval_ids) == 1
        assert mesh.handle(channel, copilot, *MESSAGE) is None and mesh.resume(channel, copilot) == []
        assert model.seen == [] and balance(mesh) == left == 44900 - 4500
        with pytest.raises(MeshError) as e:
            mesh.handle(channel, copilot, *signed(raw_message("other", mid="crash-1")))
        assert e.value.code == "CHANNEL_ID_REUSED"


@pytest.mark.parametrize("point", ["before_model", "after_refund_draft", "after_draft_stored"])
@pytest.mark.parametrize("how", ["resume", "redelivery"])
def test_killed_process_loses_nothing_and_drafts_once(tmp_path, point, how):
    child = subprocess.run([sys.executable, "-X", "utf8", str(Path(__file__).with_name("crash_child.py")), point, str(tmp_path)], timeout=60)
    assert child.returncode == 9
    with open_slice(state_dir=tmp_path) as mesh:
        channel, copilot, model = parts(mesh)
        [trace] = {e.trace_id for e in mesh.audit.entries()}
        assert balance(mesh) == (40400 if point == "after_refund_draft" else 44900)
        if how == "resume":
            [draft] = mesh.resume(channel, copilot)
        else:
            draft = mesh.handle(channel, copilot, *MESSAGE)
        assert draft.trace_id == trace
        if point == "after_draft_stored":
            assert draft.outcome == "MODEL_ERROR" and model.seen == []  # the stored draft is returned, not redone
        else:
            assert draft.outcome == "REPLY" and len(draft.approval_ids) == 1 and balance(mesh) == 40400
        assert mesh.handle(channel, copilot, *MESSAGE) is None and mesh.resume(channel, copilot) == []
        assert mesh.queue.pending(human(mesh)) == (draft,)


def test_failed_processing_gives_the_message_back(tmp_path):
    with open_slice(state_dir=tmp_path) as mesh:
        channel, copilot, _ = parts(mesh)
        copilot.draft, real = (lambda *a: 1 / 0), copilot.draft
        with pytest.raises(ZeroDivisionError):
            mesh.handle(channel, copilot, *MESSAGE)
        copilot.draft = real
        assert [d.outcome for d in mesh.resume(channel, copilot)] == ["REPLY"]


def test_no_personal_data_or_plain_ids_on_disk(tmp_path):
    with open_slice(state_dir=tmp_path) as mesh:
        channel, copilot, _ = parts(mesh, [calls(("handoff.human", {"reason": "call 012-3456789"}))])
        mesh.handle(channel, copilot, *MESSAGE)
        assert mesh.support.handoffs(human(mesh))[0].reason == "call [PHONE]"
        assert mesh.journal.read("inbox")[0]["text"].endswith("call [PHONE]")
    data = b"".join(p.read_bytes() for p in tmp_path.rglob("*") if p.is_file())
    assert b"3456789" not in data and b"crash-1" not in data and MESSAGE[1].encode() not in data


def test_reply_queue_decisions(tmp_path):
    def code(ctx, trace, decision="handled"):
        with pytest.raises(MeshError) as e:
            mesh.queue.decide(ctx, trace, decision)
        return e.value.code

    with open_slice(state_dir=tmp_path) as mesh:
        channel, copilot, _ = parts(mesh)
        t = mesh.handle(channel, copilot, *MESSAGE).trace_id
        assert code(human(mesh, actor="assistant"), t) == "SCOPE_ROLE_DENIED"
        assert code(human(mesh, role="viewer"), t) == "SCOPE_ROLE_DENIED"
        assert code(human(mesh, SHOP_B), t) == code(human(mesh), "tr-none") == "SCOPE_NOT_FOUND"
        assert mesh.queue.pending(human(mesh, SHOP_B)) == () and code(human(mesh), t, "refund") == "QUEUE_BAD_DECISION"
        mesh.queue.decide(human(mesh), t, "handled")
    with open_slice(state_dir=tmp_path) as mesh:
        assert mesh.queue.pending(human(mesh)) == () and code(human(mesh), t, "discarded") == "QUEUE_ALREADY_DECIDED"


def test_same_id_in_another_shop_is_another_message(tmp_path):
    with open_slice(state_dir=tmp_path) as mesh:
        a, b = mesh.channel(SHOP_A, SECRET), mesh.channel(SHOP_B, SECRET)
        assert a.receive(*MESSAGE) and b.receive(*MESSAGE)


def test_state_has_one_owner_and_failures_are_loud(tmp_path):
    with open_slice(state_dir=tmp_path) as mesh:
        with pytest.raises(MeshError) as e:
            open_slice(state_dir=tmp_path)
        assert e.value.code == "STORE_UNAVAILABLE"
        mesh.journal.close()
        with pytest.raises(MeshError):
            mesh.audit.record(None, "x", "info")
    (tmp_path / "bad").mkdir()
    (tmp_path / "bad/mesh.sqlite").write_bytes(b"not a database" * 100)
    with pytest.raises(MeshError):
        open_slice(state_dir=tmp_path / "bad")


def test_state_dir_from_the_environment(tmp_path, monkeypatch):
    monkeypatch.setenv(STATE_ENV, str(tmp_path / "env"))
    with open_slice():
        assert (tmp_path / "env/mesh.sqlite").exists() and (tmp_path / "env/returns_guard.sqlite").exists()
