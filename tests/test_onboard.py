"""The check of seller data: one thing broken at a time in a bundle that is otherwise complete."""

import json
from datetime import timedelta

import pytest

from evals import dataset
from mesh_contracts.schema import load_schema
from scripts import ci_gate, onboard
from tests.bundle import KEY, NOW, ROOT, TEMPLATE, complete, judge


def test_a_complete_bundle_closes_every_item():
    a = judge(complete())
    assert (a.refused, a.items, a.unverified) == ([], {k: [] for k in onboard.TITLES}, []) and a.closed
    assert a.return_days == {"ch_01": 15, "ch_02": 15}


def test_the_template_is_valid_but_never_admitted():
    a = judge(json.loads(TEMPLATE.read_text(encoding="utf-8")))
    assert not a.closed and not any("SCHEMA" in r for r in a.refused) and any("SAMPLE" in r for r in a.refused) and all(a.items.values())


@pytest.mark.parametrize("change,code", [
    (lambda b: b.update(sample=True), "SAMPLE"), (lambda b: b["issuer"].update(issued_by="<name>"), "ISSUER_NOT_NAMED"), (lambda b: b["issuer"].update(authorization_ref=None), "NO_AUTHORIZATION"),
    (lambda b: b["issuer"].update(expires_at="2026-12-21T00:00:00+08:00"), "NOT_IN_FORCE"), (lambda b: b["issuer"].update(channel_scope=["ch_01"]), "OUTSIDE_SCOPE"),
    (lambda b: b["issuer"].update(channel_scope=["ch_01", "ch_02", "ch_99"]), "UNKNOWN_CHANNEL"), (lambda b: b["terms"][0].update(source_ref="ask 012-345 6789"), "PERSONAL_DATA"),
    (lambda b: b["settlements"][0].update(statement_ref="docker/initdb/01-data.sql"), "FORBIDDEN_SOURCE"), (lambda b: b["buyer_identity"][0]["observations"][0].update(buyer_digest="buyer-7"), "SCHEMA"),
    (lambda b: b.update(note="x"), "SCHEMA"),
])
def test_a_bundle_is_refused(change, code):
    a = judge(complete(change))
    assert [r for r in a.refused if r.startswith(code)] and not a.closed


def test_the_signature_covers_every_value():
    b = complete()
    b["offers"][0]["value"] += 1
    assert judge(b).refused == ["BAD_SIGNATURE"] and judge(complete(sign=False)).refused == ["UNSIGNED"]
    assert judge(complete(), key="").refused[0].startswith("NO_KEY") and judge(complete(), key="x" * 32).refused == ["BAD_SIGNATURE"]


def _session_like(b):
    for i, o in enumerate(b["buyer_identity"][0]["observations"]):
        o["buyer_digest"] = str(i) * 64


@pytest.mark.parametrize("item,change", [
    ("B1", lambda b: b["buyer_identity"][0].update(id_kind="session_id")), ("B1", lambda b: b["buyer_identity"][0].update(in_signed_message=False)), ("B1", _session_like),
    ("B1", lambda b: b["buyer_identity"][0]["observations"][1].update(seen_at="2026-12-01T11:00:00+08:00")), ("B1", lambda b: b["buyer_identity"].pop()),
    ("B2", lambda b: b["settlements"].pop()), ("B2", lambda b: b["settlements"][1].update(channel_id="ch_01")), ("B2", lambda b: b["settlements"][0].update(fee_rule=None)),
    ("B2", lambda b: b["settlements"][0]["fee_rule"].update(basis="synthetic")), ("B2", lambda b: b["settlements"][0]["fee_rule"].update(verified_by="invented issuer")),
    ("B2", lambda b: b["settlements"][0]["fee_rule"].update(rate_bps=100)), ("B2", lambda b: b["settlements"][0]["fee_rule"].update(valid_until="2026-12-20T00:00:00+08:00")),
    ("B2", lambda b: b["settlements"][0].update(statement_net_minor=19000)), ("B2", lambda b: b["settlements"][0].update(cycle_end="2027-01-15T00:00:00+08:00")),
    ("B2", lambda b: b["settlements"][0]["remittances"].clear()), ("B2", lambda b: b["settlements"][0]["orders"][0].update(cod_minor="100")),
    ("B4", lambda b: b["offers"][0].update(source_ref=None)), ("B4", lambda b: b["offers"][1].update(effective_to="2026-12-26T00:00:00+08:00")), ("B4", lambda b: b["offers"].pop(2)),
    ("B6", lambda b: b["offers"][3].update(approved_by=" n/a ")), ("B6", lambda b: b["offers"][3].update(effective_to=None)), ("B6", lambda b: b["offers"][3].update(subject="SYNSHOP50")),
    ("TERMS", lambda b: b["terms"][0].update(confirmed_by=None)), ("TERMS", lambda b: b["terms"][0].update(channel_scope=["ch_01"])), ("TERMS", lambda b: b["terms"].pop()),
])
def test_one_gap_opens_one_item(item, change):
    a = judge(complete(change))
    assert not a.refused and {k for k, v in a.items.items() if v} == {item} and not a.closed


def test_an_expired_or_unsourced_offer_becomes_unverified_by_itself():
    assert judge(complete(), now=NOW + timedelta(days=60)).unverified == [f"offers[{i}] {k}: expired" for i, k in ((0, "price"), (1, "epp"), (2, "purchase_limit"), (3, "voucher"))]
    assert judge(complete(lambda b: b["offers"][0].update(source_ref=""))).unverified == ["offers[0] price: no source"]


@pytest.mark.parametrize("days,counts", [(15, 7), (5, 5)])
def test_unconfirmed_return_terms_never_give_more_than_seven_days(days, counts):
    a = judge(complete(lambda b: b["terms"][0].update(confirmed_by=None, window_days=days)))
    assert a.return_days == {"ch_01": counts, "ch_02": counts}


def _file(path, b):
    path.write_text(json.dumps(b), encoding="utf-8")
    return path


def test_real_data_inside_the_repository_is_refused(tmp_path, monkeypatch):
    pack = onboard.load_pack(ROOT / "packs/my")
    inside = _file(tmp_path / "bundle.json", complete())
    assert onboard.check_file(inside, pack, NOW, KEY).closed
    monkeypatch.setattr(onboard, "ROOT", tmp_path)
    assert onboard.check_file(inside, pack, NOW, KEY).refused[0].startswith("INSIDE_REPOSITORY")
    inside.write_text('{"sample": false, "sample": true}', encoding="utf-8")
    assert onboard.check_file(inside, pack, NOW, KEY).refused == ["UNREADABLE: ValueError"]


def test_the_command_writes_nothing_in_a_dry_run_and_prints_no_value(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(onboard, "ADMISSION", ROOT / ".state/onboarding/never-written-by-a-test.json")
    monkeypatch.setenv(onboard.KEY_ENV, KEY)
    path = _file(tmp_path / "b.json", complete(lambda b: b["issuer"].update(expires_at="2099-01-01T00:00:00+08:00")))
    monkeypatch.setattr("sys.argv", ["onboard.py", str(path), "--dry-run"])
    assert onboard.main() in (0, 1) and not onboard.ADMISSION.exists()  # 1 once the invented dates have passed
    out = capsys.readouterr().out
    assert "Invented" not in out and "9500" not in out and "price list 1" not in out


def test_the_release_gate_reads_the_bundle_again(tmp_path):
    pack, bundle = onboard.load_pack(ROOT / "packs/my"), _file(tmp_path / "b.json", complete())
    adm = _file(tmp_path / "adm.json", {"bundle": str(bundle), "B1": "closed"})

    def gate(**kw):
        return onboard.gate(pack, **{"runs": 0, "runs_needed": 3, "now": NOW, "admission": adm, "env": lambda k, d: KEY, **kw})
    assert set(gate()) == {"B3", "B5"} and set(gate(runs=3)) == {"B5"}
    assert set(gate(env=lambda k, d: d)) == set(gate(admission=tmp_path / "none.json")) == {"B1", "B2", "B3", "B4", "B5", "B6", "TERMS"}
    _file(bundle, {**complete(), "bundle_id": "sb-changed"})
    assert "BAD_SIGNATURE" in gate()["B1"]


def test_the_release_stays_blocked_and_no_fee_rule_is_in_the_pack(monkeypatch, tmp_path):
    monkeypatch.setattr(onboard.gate, "__kwdefaults__", {**onboard.gate.__kwdefaults__, "admission": tmp_path / "none.json"})
    rows = ci_gate.release_blockers()["C. admission of seller data (scripts/onboard.py)"]
    assert [r.split()[0] for r in rows] == ["B1", "B2", "B3", "B4", "B5", "B6", "TERMS"]
    assert onboard.load_pack(ROOT / "packs/my").cod_fees == () and dataset.integrity_errors() == []


ROWS_OF = {"buyer_identity": "B1", "settlements": "B2", "offers": "B4", "terms": "TERMS"}  # offers[3], the voucher, is B6
REQUIRED = [(part, k) for part in ROWS_OF for k in load_schema("seller-bundle")["properties"][part]["items"]["required"]]


@pytest.mark.parametrize("part,key", [*REQUIRED, *(("observations", k) for k in ("buyer_digest", "conversation_digest", "seen_at")), *(("voucher", k) for p, k in REQUIRED if p == "offers")])
def test_a_missing_field_refuses_the_bundle(part, key):
    """Left out is not the same as "unknown": null is allowed for some fields and opens the item, a gap never passes."""
    def drop(b):
        row = b["buyer_identity"][0]["observations"][0] if part == "observations" else b["offers"][3] if part == "voucher" else b[part][0]
        del row[key]
    a = judge(complete(drop))
    assert any(r.startswith("SCHEMA") and key in r for r in a.refused) and not a.closed


@pytest.mark.parametrize("part", ["issuer", "signature", *ROWS_OF])
def test_a_missing_part_refuses_the_bundle(part):
    b = complete()
    del b[part]
    assert any(r.startswith("SCHEMA") for r in judge(b).refused)


@pytest.mark.parametrize("part", ROWS_OF)
def test_an_empty_part_opens_its_item(part):
    a = judge(complete(lambda b: b[part].clear()))
    want = {"B4", "B6"} if part == "offers" else {ROWS_OF[part]}
    assert not a.refused and {k for k, v in a.items.items() if v} == want


@pytest.mark.parametrize("where", ["orders", "remittances", "fee_rule"])
def test_a_missing_settlement_field_opens_b2(where):
    """The schema leaves these rows to mesh_recon, so the refusal comes from there."""
    row = complete()["settlements"][0][where]
    for key in row if where == "fee_rule" else row[0]:
        def drop(b, key=key):
            target = b["settlements"][0][where]
            del (target if where == "fee_rule" else target[0])[key]
        a = judge(complete(drop))
        assert not a.refused and {k for k, v in a.items.items() if v} == {"B2"}, key
