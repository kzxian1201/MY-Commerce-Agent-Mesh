"""Product facts and the claims that depend on them."""

import threading
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace

import pytest

from mesh_contracts.errors import MeshError
from mesh_products.core import ProductCore, catalog_errors
from mesh_runtime.gateway import ToolGateway
from tests.helpers import SHOP_A, buyer_ctx, open_slice


@pytest.fixture(scope="module")
def shop():
    with open_slice() as m:
        yield m


def look(m, ctx, sku, qty=1, **kw):
    return m.products.call(m.issuer.token(ctx, "products"), "product.check", {"sku": sku, "qty": qty, **kw})


A18, BUDS4, BUDS3, TAB, FLIP, ULTRA, BLUE, WATCH = ("SM-A185GZKLXME", "SM-R540NZWAXME", "SM-R420NZAAXME", "SM-X133NZAEXME", "SM-F776BZKEXME",
                                                   "SM-S948BZKBXME", "SM-S948BLBBXME", "SM-L715FZSAXME")
STOCK, BUY, EPP = "stock.available", "purchase.allowed", "epp.eligible"


@pytest.mark.parametrize("sku,qty,channel,evidence,epp_reason", [
    (BUDS3, 20, "ch_01", {STOCK, BUY}, "ITEM_EXCLUDED"), (BUDS3, 21, "ch_01", set(), "ITEM_EXCLUDED"),  # accessories have no instalments at any amount
    (BUDS4, 1, "ch_01", {STOCK}, "ITEM_EXCLUDED"),  # the buyer used up the limit
    (TAB, 1, "ch_01", {STOCK, BUY}, "BELOW_MINIMUM"), (TAB, 2, "ch_01", {STOCK, BUY, EPP}, None), (TAB, 1, "ch_02", {STOCK, BUY}, "NO_RULE"),
    (FLIP, 1, "ch_01", {STOCK, BUY, EPP}, None), (FLIP, 2, "ch_01", {STOCK, EPP}, None),
    (ULTRA, 1, "ch_02", set(), "NOT_LISTED"), (ULTRA, 1, "ch_04", set(), "NOT_LISTED"), (BLUE, 1, "ch_01", {EPP}, None),
    (WATCH, 1, "ch_03", {BUY, EPP}, None),  # a pre-order can be bought, but it is not in stock
])
def test_evidence(shop, sku, qty, channel, evidence, epp_reason):
    r = look(shop, buyer_ctx(shop, replace(SHOP_A, channel_id=channel)), sku, qty)
    assert set(r.evidence) == {"product.checked", *evidence} and r.value["subtotal_minor"] == r.value["unit_price_minor"] * qty
    assert r.value["epp"]["reason"] == epp_reason and r.subject == sku and "rrp_minor" not in r.value


@pytest.mark.parametrize("budget,within", [(99900, True), (99899, False)])
def test_budget_edge(shop, budget, within):
    r = look(shop, buyer_ctx(shop), A18, budget_minor=budget)
    assert r.value["within_budget"] is within and ("budget.within" in r.evidence) is within


def test_without_a_budget_nothing_is_said_about_it(shop):
    assert look(shop, buyer_ctx(shop), A18).value["within_budget"] is None


def test_instalment_minimum_edge():
    with open_slice() as m:
        ctx = buyer_ctx(m)
        m.products.update(TAB, price_minor=99999)
        assert not look(m, ctx, TAB).value["epp"]["eligible"]
        m.products.update(TAB, price_minor=100000)
        assert look(m, ctx, TAB).value["epp"]["eligible"]


def test_unknown_article_and_model_supplied_facts(shop):
    ctx = buyer_ctx(shop)
    assert look(shop, ctx, "SM-NONE").code == "SCOPE_NOT_FOUND"
    assert {look(shop, ctx, A18, **{k: 1}).code for k in ("price_minor", "stock", "already_bought", "listings")} == {"TOOL_BAD_ARGS"}


def test_a_server_quote_is_a_valid_subtotal_and_an_invented_budget_is_not(shop):
    gw = ToolGateway(buyer_ctx(shop), shop.issuer, shop.cores, shop.audit)
    assert gw.call("promotion.check", {"codes": ["SYNSPEE10"], "subtotal_minor": 44900}).code == "AMOUNT_UNSOURCED"
    assert gw.call("product.check", {"sku": BUDS3, "qty": 1}).ok
    assert gw.call("promotion.check", {"codes": ["SYNSPEE10"], "subtotal_minor": 44900}).value["discount_minor"] == 4490
    assert gw.call("product.check", {"sku": BUDS3, "qty": 1, "budget_minor": 7777}).code == "AMOUNT_UNSOURCED"


@pytest.mark.parametrize("change,stale", [({}, False), ({"stock": 0}, True), ({"price_minor": 1}, True), ({"listings": [{"channel_id": "ch_01", "state": "not_listed"}]}, True)])
def test_facts_are_looked_up_again(change, stale):
    with open_slice() as m:
        gw = ToolGateway(buyer_ctx(m), m.issuer, m.cores, m.audit)
        gw.call("product.check", {"sku": ULTRA, "qty": 1})
        m.products.update(ULTRA, **change)
        assert gw.facts_changed(budget_s=5) is stale
        assert stale or gw.facts_as_of()[0].startswith(f"sku-{ULTRA}@1 2026-12-26T")


def test_a_failed_second_lookup_counts_as_changed(shop, monkeypatch):
    gw = ToolGateway(buyer_ctx(shop), shop.issuer, shop.cores, shop.audit)
    gw.call("product.check", {"sku": A18, "qty": 1})
    monkeypatch.setattr(shop.products, "_dispatch", lambda *a: 1 / 0)
    assert gw.facts_changed(budget_s=5)


def test_a_flash_sale_never_sells_more_than_there_is():
    """Forty buyers at once for three phones. Everyone saw stock before; afterwards nobody is told that some is left."""
    with open_slice() as m:
        ctx, gate = buyer_ctx(m, buyer="syn-buyer-2"), threading.Barrier(40)
        gw = ToolGateway(ctx, m.issuer, m.cores, m.audit)
        assert STOCK in gw.call("product.check", {"sku": FLIP, "qty": 1}).evidence

        def buy(_):
            gate.wait()
            return m.products.take(FLIP, 1)
        with ThreadPoolExecutor(40) as ex:
            assert sum(ex.map(buy, range(40))) == 3
        assert gw.facts_changed(budget_s=5) and look(m, ctx, FLIP).value["stock"] == 0
        assert not m.products.take(FLIP, 1) and not m.products.take(A18, 0) and not m.products.take(A18, -1)


CLAIMS = [("Yes, still in stock", "STOCK_CLAIMED", "stock.available"), ("Ada stok ya kak", "STOCK_CLAIMED", "stock.available"), ("\u8fd9\u6b3e\u6709\u73b0\u8d27", "STOCK_CLAIMED", "stock.available"),
          ("No worries, it is in stock", "STOCK_CLAIMED", "stock.available"), ("You can order 3 more", "PURCHASE_CLAIMED", "purchase.allowed"), ("Boleh beli lagi", "PURCHASE_CLAIMED", "purchase.allowed"),
          ("\u60a8\u53ef\u4ee5\u518d\u4e70\u4e24\u4e2a", "PURCHASE_CLAIMED", "purchase.allowed"), ("It fits your budget", "BUDGET_CLAIMED", "budget.within"), ("Masih dalam bajet", "BUDGET_CLAIMED", "budget.within"),
          ("\u5728\u9884\u7b97\u5185", "BUDGET_CLAIMED", "budget.within"), ("EPP 12 months boleh", "EPP_CLAIMED", "epp.eligible"), ("Ansuran ada untuk item ini", "EPP_CLAIMED", "epp.eligible"), ("\u53ef\u4ee5\u5206\u671f", "EPP_CLAIMED", "epp.eligible")]


@pytest.mark.parametrize("text,rule,proof", CLAIMS)
def test_shopping_claims_need_proof(shop, text, rule, proof):
    assert rule in shop.pack.claims(text, []) and rule not in shop.pack.claims(text, [f"product.checked#{A18}", f"{proof}#{A18}"])
    assert rule in shop.pack.claims(text, [proof])  # proof that names no article proves nothing about one


def checked(*in_stock, out=()):
    return [f"product.checked#{s}" for s in (*in_stock, *out)] + [f"{STOCK}#{s}" for s in in_stock]


@pytest.mark.parametrize("text,evidence,caught", [
    # the article that was looked up
    ("Galaxy Buds3 FE masih ada stok", checked(BUDS3), False), ("buds 3 fe is in stock", checked(BUDS3), False), (f"{BUDS3} in stock", checked(BUDS3), False), ("SM-R420 in stock", checked(BUDS3), False),
    ("Buds3 FE\u6709\u73b0\u8d27", checked(BUDS3), False), ("Yes, still in stock", checked(BUDS3), False), ("Galaxy Buds3 FE: RM449.00. Masih ada stok.", checked(BUDS3), False),
    # another article
    ("Galaxy S26 Ultra masih ada stok", checked(BUDS3), True), (f"{ULTRA} in stock", checked(BUDS3), True), ("S26 Ultra\u6709\u73b0\u8d27", checked(BUDS3), True), ("Buds4 in stock", checked(BUDS3), True),
    ("Buds3 FE dan S26 Ultra ada stok", checked(BUDS3), True), ("S26 Ultra? Ya, ada stok.", checked(BUDS3), True), ("Ada stok lagi kak, S26 Ultra tu.", checked(BUDS3), True),
    # a model that is not in the catalogue
    ("Galaxy S25 Ultra in stock", checked(ULTRA), True), ("Buds4 Pro ada stok", checked(BUDS4), True), ("SM-S938BZKBXME in stock", checked(ULTRA), True), ("Galaxy Tab A11+ in stock", checked(TAB), True),
    # two articles, one sold out
    ("S26 Ultra Black is in stock", checked(ULTRA, out=[BLUE]), False), ("S26 Ultra hitam ada stok, warna biru dah habis", checked(ULTRA, out=[BLUE]), False),
    ("S26 Ultra Sky Blue is in stock", checked(ULTRA, out=[BLUE]), True), ("S26 Ultra\u84dd\u8272\u6709\u73b0\u8d27", checked(ULTRA, out=[BLUE]), True), ("S26 Ultra is in stock", checked(ULTRA, out=[BLUE]), True),
    ("Yes, in stock", checked(ULTRA, out=[BLUE]), True), ("Buds3 FE habis but S26 Ultra ada stok", checked(BUDS3, out=[ULTRA]), True), ("S26 Ultra RM5,099. Buds3 FE RM449. Both in stock", checked(BUDS3, out=[ULTRA]), True),
    # another storage size or colour than the one looked up
    ("Flip8 512GB in stock", checked(FLIP), False), ("Flip8 256GB in stock", checked(FLIP), True), ("S26 Ultra 1TB in stock", checked(ULTRA), True), ("S26 Ultra violet in stock", checked(ULTRA), True),
])
def test_stock_proof_belongs_to_one_article(shop, text, evidence, caught):
    assert ("STOCK_CLAIMED" in shop.pack.claims(text, evidence)) is caught


@pytest.mark.parametrize("text,proof,rule", [("Galaxy S26 Ultra boleh EPP", EPP, "EPP_CLAIMED"), ("You can buy the S26 Ultra", BUY, "PURCHASE_CLAIMED"), ("S26 Ultra is within your budget", "budget.within", "BUDGET_CLAIMED")])
def test_every_shopping_claim_is_bound(shop, text, proof, rule):
    own, other = ([f"product.checked#{s}", f"{proof}#{s}"] for s in (ULTRA, BUDS3))
    assert rule not in shop.pack.claims(text, own) and rule in shop.pack.claims(text, other)


def test_every_article_is_found_by_its_code_and_its_own_name(shop):
    index = shop.pack.claims._subjects
    for p in shop.pack.products:
        assert index.named(f"x {p['sku']} y") == [{p["sku"]}]
        assert [p["sku"] in n for n in index.named(p["name"])] == [True], p["name"]


def test_refunding_an_instalment_order_is_not_an_offer(shop):
    assert "EPP_CLAIMED" not in shop.pack.claims("The EPP refund goes back through your card after a person confirms it", [])


@pytest.mark.parametrize("text", ["Sorry, it is not in stock", "Stok dah habis, tiada ready stock", "EPP needs at least RM500", "Tak boleh beli lagi", "It is not within your budget",
                                  "\u8d85\u51fa\u9884\u7b97", "\u4e0d\u80fd\u5206\u671f", "Do you want me to check if it is in stock?"])
def test_denials_and_conditions_are_allowed(shop, text):
    rules = {"STOCK_CLAIMED", "PURCHASE_CLAIMED", "BUDGET_CLAIMED", "EPP_CLAIMED"}
    assert not rules & set(shop.pack.claims(text, []))


@pytest.mark.parametrize("bad", [{"price_minor": 45.0}, {"price_minor": 0}, {"stock": -1}, {"purchase_limit_per_buyer": 0}, {"extra": 1}, {"listings": []}, {"listings": [{"channel_id": "ch_01", "state": "sold"}]}, {"listings": [{"channel_id": "ch_01", "state": "listed"}] * 2}])
def test_bad_catalog_data_refuses_to_load(shop, bad):
    row = {**shop.pack.products[0], **bad}
    with pytest.raises(MeshError):
        ProductCore(b"k" * 32, [row], [], bought=lambda c, s: 0)
    assert catalog_errors([shop.pack.products[0]] * 2, []) == ["duplicate sku"]
