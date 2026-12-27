import hashlib
import subprocess
import sys
from dataclasses import replace

import pytest

from adapters.store.blobs import FileBlobs
from adapters.store.sqlite import SqliteJournal
from mesh_assets.registry import AssetRegistry, MemoryBlobs, split_conflicts
from mesh_contracts.audit import AuditLog
from mesh_contracts.errors import MeshError
from mesh_contracts.journal import MemoryJournal
from tests.helpers import open_slice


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
    assert set(reg._blobs.keys()) == {keep}


def test_derived_asset_cannot_widen_use(reg, ctx):
    a = add(reg, ctx)["asset_id"]
    denied(lambda: add(reg, ctx, derived_from=[a], allowed=("eval", "tuning")), "ASSET_USE_DENIED")


A, B = "cv-" + "a" * 32, "cv-" + "b" * 32


@pytest.mark.parametrize("text,kept", [
    ("012-3456789", "[PHONE]"), ("call +60123456789 ya", "call [PHONE] ya"), ("+60 12-345 6789", "[PHONE]"), ("0123456789", "[PHONE]"),
    ("IC 900101-14-5678", "IC [MYKAD]"), ("900101145678", "[MYKAD]"), ("cod?", "cod?"), ("ok", "ok"), ("SYN-1001 RM45", "SYN-1001 RM45"),
])
def test_local_identifiers_are_removed_and_short_messages_are_kept(reg, ctx, text, kept):
    r = add(reg, ctx, text)
    assert reg._blobs.get(r["asset_id"]).decode() == kept and r["pii_status"] == ("none_found" if text == kept else "redacted")


@pytest.mark.parametrize("first,second", [("retrieval", "eval"), ("eval", "retrieval")])
def test_one_conversation_serves_one_purpose(reg, ctx, first, second):
    add(reg, ctx, "part one", allowed=[first], conversation_ref=A)
    denied(lambda: add(reg, ctx, "part two", allowed=[second], conversation_ref=A), "ASSET_SPLIT_CONFLICT")
    add(reg, ctx, "part two", allowed=[second], conversation_ref=B)
    add(reg, ctx, "part three", allowed=[first, "qa_review"], conversation_ref=A)
    assert split_conflicts(reg.records()) == [] and len(reg._blobs.keys()) == 3


def test_one_asset_cannot_have_both_uses(reg, ctx):
    denied(lambda: add(reg, ctx, allowed=["retrieval", "eval"]), "ASSET_SPLIT_CONFLICT")


def test_derived_assets_and_exact_copies_belong_together(reg, ctx):
    root = add(reg, ctx, "source", allowed=["retrieval"], conversation_ref=A)["asset_id"]
    add(reg, ctx, "summary", allowed=["retrieval"], conversation_ref=B, derived_from=[root])  # ties B to A
    denied(lambda: add(reg, ctx, "other", allowed=["eval"], conversation_ref=B), "ASSET_SPLIT_CONFLICT")
    denied(lambda: add(reg, ctx, "source", allowed=["eval"], conversation_ref="cv-" + "c" * 32), "ASSET_SPLIT_CONFLICT")


def test_the_link_through_an_erased_asset_remains(reg, ctx):
    root = add(reg, ctx, "source", allowed=["qa_review", "retrieval"], conversation_ref=A)["asset_id"]
    reg.erase(ctx, root)
    add(reg, ctx, "again", allowed=["retrieval"], conversation_ref=A)
    denied(lambda: add(reg, ctx, "exam", allowed=["eval"], conversation_ref=A), "ASSET_SPLIT_CONFLICT")


def test_a_buyer_text_without_a_conversation_is_refused(reg, ctx):
    denied(lambda: add(reg, replace(ctx, conversation_ref=None)), "ASSET_INVALID")


def test_assets_survive_a_restart_and_erased_bytes_do_not(tmp_path, ctx):
    owner = replace(ctx, role="owner")
    with open_slice(state_dir=tmp_path) as m:
        keep, gone = (add(m.assets, ctx, t, allowed=["eval"], basis="synthetic")["asset_id"] for t in ("keep 012-3456789", "secret words"))
        m.assets.approve(owner, keep)
        m.assets.erase(owner, gone)
    with open_slice(state_dir=tmp_path) as m:
        assert m.assets.read_for(ctx, keep, "eval") == b"keep [PHONE]"
        assert {r["asset_id"]: r["status"] for r in m.assets.records()} == {keep: "approved", gone: "erased"}
        denied(lambda: add(m.assets, ctx, "x", allowed=["retrieval"]), "ASSET_SPLIT_CONFLICT")  # the rule remembers too
    data = b"".join(p.read_bytes() for p in tmp_path.rglob("*") if p.is_file())
    assert b"secret words" not in data and b"3456789" not in data


@pytest.mark.parametrize("store", ["memory", "file"])
def test_bytes_left_by_a_crash_are_removed(tmp_path, mesh, ctx, store):
    blobs, journal = MemoryBlobs() if store == "memory" else FileBlobs(tmp_path), MemoryJournal()
    reg = AssetRegistry(mesh.pack.redactor, AuditLog(), journal=journal, blobs=blobs)
    a, b = (add(reg, ctx, t)["asset_id"] for t in ("one", "two"))
    journal.append("asset", {**reg._records[b], "status": "erased", "usage": {"basis": "synthetic", "allowed": []}})  # tombstone written, bytes still there
    blobs.put("as-" + "0" * 32, b"no record")
    AssetRegistry(mesh.pack.redactor, AuditLog(), journal=journal, blobs=blobs)
    assert blobs.keys() == [a]


def test_changed_bytes_are_not_returned(reg, ctx):
    i = add(reg, ctx)["asset_id"]
    reg.approve(replace(ctx, role="owner"), i)
    reg._blobs.put(i, b"tampered")
    denied(lambda: reg.read_for(ctx, i, "eval"), "ASSET_INVALID")


def test_file_names_cannot_leave_the_folder(tmp_path):
    denied(lambda: FileBlobs(tmp_path).put("../x", b""), "ASSET_INVALID")


def test_the_state_check_turns_red_on_records_that_bypassed_the_registry(tmp_path, mesh, ctx):
    from scripts.check_repo import ROOT

    def check():
        return subprocess.run([sys.executable, "scripts/check_assets.py", "--state", str(tmp_path)], cwd=ROOT, capture_output=True, text=True, timeout=60)
    journal = SqliteJournal(tmp_path / "mesh.sqlite")
    r = add(AssetRegistry(mesh.pack.redactor, AuditLog(), journal=journal), ctx, "one")
    journal.close()
    assert check().returncode == 0
    journal = SqliteJournal(tmp_path / "mesh.sqlite")
    journal.append("asset", {**r, "asset_id": "as-" + "1" * 32, "usage": {"basis": "synthetic", "allowed": ["retrieval"]}})
    journal.close()
    assert check().returncode == 1 and r["asset_id"] in check().stdout
