from datetime import datetime, timedelta

import pytest

from mesh_contracts.context import ContextIssuer, ScopeRegistry, derive_key
from mesh_contracts.errors import MeshError
from mesh_knowledge.core import KnowledgeCore
from tests.helpers import SHOP_A

MASTER = b"k" * 32
T0, T1 = "2026-12-01T00:00:00+08:00", "2027-01-01T00:00:00+08:00"
START, END = datetime.fromisoformat(T0), datetime.fromisoformat(T1)
ROW = {"version": "1", "synthetic": True, "channel_ids": ["*"], "valid_from": T0, "valid_until": T1}


def policy(**kw):
    return {**ROW, "policy_id": "ret", "keywords": ["refund"], "text": "SYNTHETIC text", **kw}


def promo(**kw):
    return {**ROW, "code": "A5", "funded_by": "seller", "min_spend_minor": 1000, "fixed_minor": 500, "rate_bps": None, "cap_minor": None,
            "stack_group": "shop", **kw}


def ask(name, args, *, policies=(), promos=(), at=START, screen=lambda t: (), buyer_text=""):
    clock = lambda: at  # noqa: E731
    iss = ContextIssuer(MASTER, ScopeRegistry("MY", frozenset({"ch_01"}), frozenset({"mixed"})), clock=clock)
    core = KnowledgeCore(derive_key(MASTER, "knowledge"), policies, promos, normalize=str, screen=screen, clock=clock)
    ctx = iss.mint(SHOP_A, actor_id="assistant", role="agent")
    return core.call(iss.token(ctx, "knowledge"), name, args, buyer_text=buyer_text)


ABC = [policy(policy_id=i, keywords=[i]) for i in ("aa", "bb", "cc", "dd")]


@pytest.mark.parametrize("query,buyer,refs", [
    ("return policy", "aa please", ["aa@1"]), ("aa", "", ["aa@1"]), ("aa", "aa", ["aa@1"]), ("bb", "aa bb", ["bb@1", "aa@1"]),
    ("aa bb cc", "dd", ["aa@1", "dd@1", "bb@1"]), ("dd", "aa bb cc", ["dd@1", "aa@1", "bb@1"]), ("x", "y", []),
])
def test_lookup_merges_the_query_and_the_buyers_words(query, buyer, refs):
    r = ask("policy.lookup", {"query": query}, policies=ABC, buyer_text=buyer)
    assert list(r.refs) == refs == [d["ref"] for d in r.value["documents"]]


def test_model_cannot_supply_the_buyers_words():
    assert ask("policy.lookup", {"query": "x", "buyer_text": "aa"}, policies=ABC).code == "TOOL_BAD_ARGS"


@pytest.mark.parametrize("at,found", [(START - timedelta(seconds=1), False), (START, True), (END - timedelta(seconds=1), True), (END, False)])
def test_validity_edges(at, found):
    assert bool(ask("policy.lookup", {"query": "refund"}, policies=[policy()], at=at).refs) is found
    assert ask("promotion.check", {"codes": ["A5"], "subtotal_minor": 5000}, promos=[promo()], at=at).ok is found


def test_other_channel_is_not_returned():
    assert ask("policy.lookup", {"query": "refund"}, policies=[policy(channel_ids=["ch_02"])]).refs == ()


def test_flagged_text_is_withheld_and_not_citable():
    r = ask("policy.lookup", {"query": "refund"}, policies=[policy()], screen=lambda t: ("x",))
    assert r.refs == () and r.value == {"documents": [], "withheld": 1}


def test_keyword_needs_a_word_boundary():
    assert ask("policy.lookup", {"query": "what is the code"}, policies=[policy(keywords=["cod"])]).refs == ()


@pytest.mark.parametrize("rows", [
    [policy(), policy(version="2")], [policy(), policy()], [policy(valid_until=T0)], [policy(valid_from="2026-12-01T00:00:00")], [policy(extra=1)],
])
def test_bad_policy_data_refuses_to_load(rows):
    with pytest.raises(MeshError):
        ask("policy.lookup", {"query": "x"}, policies=rows)


PCT = promo(code="P10", fixed_minor=None, rate_bps=1000, cap_minor=800, stack_group="platform", funded_by="platform", min_spend_minor=0)


@pytest.mark.parametrize("codes,subtotal,total", [
    (["A5"], 999, 0), (["A5"], 1000, 500), (["P10"], 1999, 199), (["P10"], 8000, 800), (["P10"], 100000, 800), (["A5", "P10"], 5000, 1000),
])
def test_discounts_in_minor_units(codes, subtotal, total):
    r = ask("promotion.check", {"codes": codes, "subtotal_minor": subtotal}, promos=[promo(), PCT])
    assert r.value["discount_minor"] == total and r.value["tax"] == "not_calculated"


def test_discount_never_exceeds_subtotal():
    r = ask("promotion.check", {"codes": ["A5"], "subtotal_minor": 300}, promos=[promo(min_spend_minor=0)])
    assert r.value["discount_minor"] == 300


def test_codes_of_one_group_do_not_stack():
    r = ask("promotion.check", {"codes": ["A5", "B5"], "subtotal_minor": 5000}, promos=[promo(), promo(code="B5")])
    assert r.code == "PROMOTION_NOT_APPLICABLE"


def test_float_subtotal_is_refused():
    assert ask("promotion.check", {"codes": ["A5"], "subtotal_minor": 50.0}, promos=[promo()]).code == "TOOL_BAD_ARGS"
