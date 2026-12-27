"""Cash on delivery: facts without a rule, a verdict only with a verified one."""

from datetime import datetime

import pytest

from mesh_contracts.errors import MeshError
from mesh_recon.cod import BALANCED, DIFFERENCES, NO_RULE, reconcile
from tests.helpers import NOW

# A rule marked "verified" exists in this file only, to reach the verdict code. No real rate is known.
RULE = {"version": "t1", "basis": "verified", "source": "unit test", "verified_by": "unit test", "currency": "MYR", "fixed_minor": 100, "rate_bps": 150,
        "valid_from": "2026-01-01T00:00:00+08:00", "valid_until": "2027-01-01T00:00:00+08:00"}


def order(i="A", minor=5000, **kw):
    return {"order_id": i, "cod_minor": minor, "currency": "MYR", "delivered": True, **kw}


def paid(n="r1", i="A", collected=5000, fee=175, **kw):
    return {"remittance_id": n, "order_id": i, "collected_minor": collected, "fee_minor": fee, "net_minor": collected - fee, "currency": "MYR", **kw}


def run(orders, remittances, rules=(RULE,), at=NOW):
    r = reconcile(orders, remittances, rules, currency="MYR", at=at)
    return r.verdict, [(f.kind, f.difference_minor) for f in r.findings]


@pytest.mark.parametrize("orders,remittances,findings", [
    ([order()], [paid()], []), ([order()], [], [("MISSING_REMITTANCE", -5000)]), ([order(delivered=False)], [], []),
    ([order(delivered=False)], [paid()], [("REMITTED_BUT_NOT_DELIVERED", 5000)]), ([order()], [paid(), paid("r2")], [("DUPLICATE_REMITTANCE", 5000)]),
    ([], [paid()], [("ORPHAN_REMITTANCE", 5000)]), ([order(minor=5500)], [paid()], [("COLLECTED_MISMATCH", -500)]),
    ([order()], [paid(net_minor=4000)], [("NET_MISMATCH", -825)]), ([order()], [paid(currency="SGD")], [("CURRENCY_MISMATCH", None)]),
    ([order()], [paid(fee=176)], [("FEE_MISMATCH", 1)]),
])
def test_findings_and_verdict(orders, remittances, findings):
    assert run(orders, remittances) == (DIFFERENCES if findings else BALANCED, findings)
    without = [f for f in findings if f[0] != "FEE_MISMATCH"]
    assert run(orders, remittances, ()) == (NO_RULE, without)  # facts stay, the verdict goes


@pytest.mark.parametrize("change", [{"basis": "synthetic"}, {"source": " "}, {"verified_by": ""}, {"currency": "SGD"}, {"valid_from": "2026-12-27T00:00:00+08:00"}])
def test_an_unverified_or_inactive_rule_gives_no_verdict(change):
    assert run([order()], [paid()], [{**RULE, **change}]) == (NO_RULE, [])


def test_expired_or_ambiguous_rules_give_no_verdict():
    assert run([order()], [paid()], at=datetime.fromisoformat(RULE["valid_until"]))[0] == NO_RULE
    assert run([order()], [paid()], [RULE, {**RULE, "version": "t2"}])[0] == NO_RULE


@pytest.mark.parametrize("orders,remittances", [([order(minor=50.0)], []), ([order(), order()], []), ([], [paid(), paid()]), ([order(extra=1)], []), ([order(minor=0)], [])])
def test_malformed_input_is_refused(orders, remittances):
    with pytest.raises(MeshError) as e:
        run(orders, remittances)
    assert e.value.code == "RECON_INVALID"


def test_the_pack_ships_no_rule(mesh):
    assert mesh.pack.cod_fees == ()
