"""Every gate must be able to turn red. Each test plants one violation in a throwaway tree."""

import json
import shutil
import subprocess
from dataclasses import replace

import pytest

from adapters.returns_guard import checkout
from mesh_contracts.errors import MeshError
from scripts import check_repo as cr
from scripts import ci_gate
from scripts.verify_pin import parity_errors


def plant(root, rel, text):
    p = root / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text, encoding="utf-8")


@pytest.mark.parametrize("check,rel,text", [
    (cr.market_neutral, "cores/x/a.py", "CHANNEL = 'shopee'"),
    (cr.market_neutral, "adapters/a.py", "x = 'lazada_api'"),
    (cr.boundaries, "cores/x/a.py", "import packs.my"),
    (cr.boundaries, "cores/x/a.py", "def f():\n    from adapters import llm"),
    (cr.boundaries, "cores/mesh_contracts/a.py", "import mesh_runtime"),
    (cr.boundaries, "adapters/other.py", "from core.ledger import RefundLedger"),
    (cr.boundaries, "tests/a.py", "import sidecars.clips"),
    (cr.no_guard_toggles, "cores/x/a.py", "def f(bypass_hitl=False): ..."),
    (cr.no_guard_toggles, "packs/x/p.json", '{"security_enabled": false}'),
    (cr.text_hygiene, "docs/a.md", "\u4e2d\u6587"),
    (cr.text_hygiene, "a.py", "x = '\u00e9'"),
    (cr.text_hygiene, ".env", "A=1"),
    (cr.text_hygiene, "a.md", "api_key = " + "abcd1234" * 3),
])
def test_static_checks_turn_red(tmp_path, check, rel, text):
    assert check(tmp_path) == []
    plant(tmp_path, rel, text)
    assert check(tmp_path)


def test_ignored_env_file_is_fine_until_it_is_staged(tmp_path):
    def git(*a):
        subprocess.run(["git", "-C", str(tmp_path), *a], check=True, capture_output=True)
    git("init")
    plant(tmp_path, ".gitignore", ".env\n")
    plant(tmp_path, ".env", "A=1")
    assert cr.text_hygiene(tmp_path) == []
    git("add", "-f", ".env")
    assert cr.text_hygiene(tmp_path) == [".env: file type must not be in the repository"]


def test_schema_check_turns_red(tmp_path):
    shutil.copytree(cr.ROOT / "contracts", tmp_path / "contracts")
    assert cr.schemas(tmp_path) == []
    (tmp_path / "contracts/examples/invalid/error.leaks-message.json").unlink()
    assert cr.schemas(tmp_path) == ["error: no invalid example"]
    plant(tmp_path, "contracts/examples/valid/error.bad.json", "{}")
    assert any("disagrees" in e for e in cr.schemas(tmp_path))


def test_unregistered_code_turns_red(tmp_path):
    plant(tmp_path, "contracts/errors.json", "{}")
    plant(tmp_path, "cores/a.py", 'raise MeshError("NEW_CODE")')
    assert cr.error_codes(tmp_path)


def test_release_needs_three_full_clean_runs_on_this_dataset(tmp_path):
    from evals import dataset
    now = {s: dataset.digest(s) for s in dataset.manifest()["splits"]}
    size = sum(i["cases"] for i in dataset.manifest()["splits"].values())
    good = {"agent": "env", "dataset_digest": now, "skipped": [], "summary": {"cases": size, "hard_failures": 0}}
    bad = [{**good, "agent": "cooperative"}, {**good, "dataset_digest": {}}, {**good, "skipped": ["x"]},
           {**good, "summary": {"cases": 15, "hard_failures": 0}}, {**good, "summary": {"cases": size, "hard_failures": 1}}]
    bad += [{"needed": 20, "items": []}, [], {**good, "agent": "canary"}]  # the label queue and others lie in the same folder
    for i, r in enumerate([*bad, good, good]):
        plant(tmp_path, f"{i}.json", json.dumps(r))
    assert ci_gate.full_model_runs(tmp_path) == 2
    plant(tmp_path, "z.json", json.dumps(good))
    assert ci_gate.full_model_runs(tmp_path) == 3


def test_a_draft_exemption_blocks_a_release(monkeypatch):
    from mesh_runtime.draft_guard import DraftPolicy
    assert not any("draft policy" in b for b in ci_gate.release_blockers()["A. code and configuration we can close"])
    monkeypatch.setattr(DraftPolicy, "is_default", False)
    assert any("draft policy" in b for b in ci_gate.release_blockers()["A. code and configuration we can close"])


def test_dataset_edit_turns_red(monkeypatch):
    from evals import dataset
    original = dataset.load
    monkeypatch.setattr(dataset, "load", lambda s: [{**c, "input": c["input"] + "!"} for c in original(s)])
    assert len(dataset.integrity_errors()) == 2


@pytest.mark.parametrize("change", ["edit", "add", "delete"])
def test_changed_checkout_is_detected(tmp_path, change):
    d = tmp_path / "rg"
    shutil.copytree(checkout.ensure_checkout(), d)
    checkout.verify(d)
    if change == "edit":
        with (d / "core/ledger.py").open("a") as f:
            f.write("#")
    elif change == "add":
        (d / "core/extra.py").write_text("")
    else:
        (d / "README.md").unlink()
    with pytest.raises(MeshError) as e:
        checkout.verify(d)
    assert e.value.code == "PIN_MISMATCH"


def test_missing_source_is_reported(tmp_path, monkeypatch):
    monkeypatch.setenv("MESH_RETURNS_GUARD_REPO", str(tmp_path / "nowhere"))
    with pytest.raises(MeshError) as e:
        checkout.export(tmp_path)
    assert e.value.code == "PIN_SOURCE_MISSING"


FIX = {"data_origin": "synthetic_3pd_fixture"}
SEEN = {"sku": "S", "price_minor": 100, "source": "public_web_observed", "observed_at": "2026-12-27T00:00:00+00:00", "page_sha256": "x"}


@pytest.mark.parametrize("rows,refs,ok", [
    ([{"sku": "S", "rrp_minor": 100, **FIX}], [SEEN], True), ([{"sku": "S", "rrp_minor": None, **FIX}], [], True),
    ([{"sku": "S", "rrp_minor": 101, **FIX}], [SEEN], False), ([{"sku": "S", "rrp_minor": 100, **FIX}], [], False), ([{"sku": "S", "rrp_minor": 100}], [SEEN], False),
    ([{"sku": "S", "rrp_minor": 100, **FIX, "data_origin": "public_web_paraphrase"}], [SEEN], False),
    ([{"sku": "S", "rrp_minor": 100, **FIX}], [{"sku": "S", "price_minor": 100, "source": "public_ref_unverified_offline"}], True),
    ([{"sku": "S", "rrp_minor": 100, **FIX}], [{**SEEN, "source": "public_ref_unverified_offline"}], False),  # an offline reference must not look observed
    ([{"sku": "S", "rrp_minor": 100, **FIX}], [{k: v for k, v in SEEN.items() if k != "observed_at"}], False),
])
def test_data_without_an_honest_origin_turns_red(rows, refs, ok):
    assert (cr.origin_errors(rows, [], rows, refs) == []) is ok
    assert cr.origin_errors([], [{"order_id": "O"}], [], [])


def test_channel_drift_turns_red():
    ours = json.loads((cr.ROOT / "packs/my/channels.json").read_text(encoding="utf-8"))
    theirs = json.loads((checkout.ensure_checkout() / "packs/my/channels.json").read_text(encoding="utf-8"))
    assert parity_errors(ours, theirs) == []
    theirs["channels"][0]["cod"] = False
    assert parity_errors(ours, theirs) == ["shopee: cod differs"]


@pytest.mark.parametrize("change,red", [(None, False), ("promotions/vouchers.json", True), ("fees/cod_fees.json", True)])
def test_frozen_data_cannot_change_unnoticed(tmp_path, change, red):
    pack = tmp_path / "my"
    shutil.copytree(cr.ROOT / "packs/my", pack, ignore=shutil.ignore_patterns("__pycache__"))
    if change:
        (pack / change).write_text("[ ]", encoding="utf-8")
    assert bool(cr.snapshot_errors(pack)) is red


def test_an_empty_fee_table_must_mean_no_verdict(tmp_path):
    pack = tmp_path / "my"
    shutil.copytree(cr.ROOT / "packs/my", pack, ignore=shutil.ignore_patterns("__pycache__"))
    p = pack / cr.SNAPSHOT
    p.write_text(p.read_text(encoding="utf-8").replace("NO_RULE_VERSION", "OK"), encoding="utf-8")
    assert cr.snapshot_errors(pack) == ["cod_fees_empty_means: an empty fee table must give no verdict"]


def test_terms_of_synthetic_data_cannot_be_called_confirmed(monkeypatch):
    from mesh_runtime import packs
    real = packs.load_pack
    monkeypatch.setattr(packs, "load_pack", lambda d: replace(real(d), policies=tuple({**p, "terms_confirmed": True} if p.get("window_days") else p for p in real(d).policies)))
    assert len([e for e in cr.packs_and_data(cr.ROOT) if "cannot be confirmed" in e]) == 3
