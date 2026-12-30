"""Every marketplace rule says who signed it. Today nobody did, so all of them block a release."""

import copy
from dataclasses import replace
from datetime import datetime, timezone

import pytest

from mesh_runtime.packs import load_pack
from scripts import channel_rules as cr
from scripts import ci_gate

DIR = cr.ROOT / "packs/my"
PACK, ROWS = load_pack(DIR), cr.read(DIR)
NOW = datetime(2026, 12, 27, 4, 0, tzinfo=timezone.utc)
SIGNED = {"basis": "verified", "source_ref": "rate card 1", "approved_by": "Invented Approver", "effective_from": "2026-12-01T00:00:00+08:00", "effective_to": "2027-02-01T00:00:00+08:00"}


def test_every_rule_of_the_pack_is_open():
    assert cr.errors(PACK, ROWS) == [] and len(cr.open_rules(PACK, ROWS, NOW)) == len(ROWS)
    assert all(r["approved_by"] is r["source_ref"] is None for r in ROWS)
    assert all(r["basis"] == "unverified" and r["pack_ref"] is None for r in ROWS if r["kind"] == "cod_fee")


def test_open_rules_block_the_release():
    assert any(f"{len(ROWS)} channel rules" in b for b in ci_gate.release_blockers()["B. external and compliance"])


def of(rows, rule_id):
    return next(r for r in rows if r["rule_id"] == rule_id)


@pytest.mark.parametrize("change,why", [
    (lambda b: b.remove(of(b, "opened-or-activated")), "ch_01: no opened_or_activated"), (lambda b: b.remove(of(b, "cod-fee-02")), "ch_02: no cod_fee"), (lambda b: b.remove(of(b, "voucher-synspee1212")), "SYNSPEE1212"),
    (lambda b: b.append(b[0]), "duplicate"), (lambda b: b[0].update(channel_ids=["ch_99"]), "unknown channel"), (lambda b: b[0].update(pack_ref="policy:none@1"), "names nothing"),
    (lambda b: of(b, "epp-01").update(channel_ids=["ch_02"]), "does not cover"), (lambda b: of(b, "voucher-synspee1212").update(effective_to=None), "dates differ"),
    (lambda b: b[0].update(approved_by="Somebody"), "must be verified"), (lambda b: b[0].update(SIGNED), "cannot hold a verified rule"),
    (lambda b: of(b, "cod-fee-01").update(effective_from="2026-12-01T00:00:00+08:00"), "no value and no dates"), (lambda b: b[0].update(rate_bps=200), "rate_bps"),
    *[(lambda b, k=k: b[0].pop(k), k) for k in ("basis", "effective_from", "effective_to", "source_ref", "approved_by")],
])
def test_a_wrong_row_turns_the_check_red(change, why):
    rows = copy.deepcopy(ROWS)
    change(rows)
    assert any(why in e for e in cr.errors(PACK, rows))
    assert cr.open_rules(PACK, rows, NOW)


@pytest.mark.parametrize("rows", [None, [], {}])
def test_a_missing_or_empty_file_never_counts_as_signed(rows):
    assert cr.open_rules(PACK, rows, NOW)


@pytest.mark.parametrize("change,why", [
    ({}, ""), ({"basis": "synthetic_fixture"}, "synthetic_fixture"), ({"basis": "unverified"}, "unverified"), ({"source_ref": " "}, "no source"), ({"approved_by": "TBD"}, "no named approver"),
    ({"approved_by": None}, "no named approver"), ({"effective_to": None}, "no start or end date"), ({"effective_from": None}, "no start or end date"),
    ({"effective_from": "2026-12-28T00:00:00+08:00"}, "not in force yet"), ({"effective_to": "2026-12-27T12:00:00+08:00"}, "expired"),
])
def test_only_a_complete_signature_in_force_counts(change, why):
    assert cr.why_open({**ROWS[0], **SIGNED, **change}, NOW) == why


def test_a_verified_pack_can_close_its_rules():
    """The way out exists: otherwise "blocked" would prove nothing."""
    ref = {"cod_fee": "policy:cod-available@1", "epp": "epp:ch_01@2"}
    rows = [{**r, **SIGNED, "pack_ref": r["pack_ref"] or ref[r["kind"]]} for r in ROWS if r["rule_id"] != "epp-02"]
    of(rows, "epp-01")["channel_ids"] = ["ch_01"]
    left = cr.open_rules(replace(PACK, data_basis="verified"), rows, NOW)
    assert left == ["ch_02: no epp rule"]
