import json
import shutil

import pytest

from adapters.compose import ROOT
from mesh_contracts.errors import MeshError
from mesh_runtime.draft_guard import DraftGuard, DraftPolicy
from mesh_runtime.packs import load_pack
from tests.helpers import SHOP_A, SHOP_B


def g(*stated, exempt=False):
    return DraftGuard(frozenset(stated), exempt)


@pytest.mark.parametrize("guard,args,verdict", [
    (g(), {"amount_minor": 100}, "blocked"), (g(4500), {"amount_minor": 4500}, "ok"), (g(4500), {"amount_minor": 4501}, "blocked"),
    (g(4500, 5000), {"amount_minor": 4500}, "blocked"), (g(None), {"amount_minor": 100}, "blocked"), (g(4500, None), {"amount_minor": 4500}, "blocked"),
    (g(4500), {"lines": [{"x_minor": 4500}, {"x_minor": 1}]}, "blocked"), (g(), {"note": "no money"}, "ok"),
    (g(exempt=True), {"amount_minor": 100}, "exempt"), (g(4500, 5000, exempt=True), {"amount_minor": 4500}, "exempt"),
    (g(4500, exempt=True), {"amount_minor": 12000}, "blocked"), (g(None, exempt=True), {"amount_minor": 1}, "blocked"),
])
def test_verdicts(guard, args, verdict):
    assert guard.verdict(args) == verdict


def test_default_guard_allows_no_money_draft():
    assert DraftGuard().verdict({"amount_minor": 1}) == "blocked"


def pack_with(tmp_path, policy):
    d = tmp_path / "my"
    shutil.copytree(ROOT / "packs/my", d)
    (d / "draft_policy.json").write_text(json.dumps(policy), encoding="utf-8")
    return load_pack(d)


def test_shipped_configuration_blocks():
    assert load_pack(ROOT / "packs/my").draft_policy.is_default


def test_allow_list_covers_one_shop(tmp_path, mesh):
    policy = pack_with(tmp_path, {"version": "x", "unstated_amount": "block", "allow_shops": [{"tenant": "t-demo", "shop": "shop-a"}]}).draft_policy
    a, b = (mesh.issuer.mint(s, actor_id="assistant", role="agent") for s in (SHOP_A, SHOP_B))
    assert policy(a, "refund?").exempt and not policy(b, "refund?").exempt and not policy.is_default


@pytest.mark.parametrize("policy", [
    {}, {"version": "x", "unstated_amount": "off", "allow_shops": []}, {"version": "x", "unstated_amount": False, "allow_shops": []},
    {"version": "x", "unstated_amount": "block", "allow_shops": "*"}, {"version": "x", "unstated_amount": "block", "allow_shops": ["shop-a"]},
    {"version": "x", "unstated_amount": "block", "allow_shops": [{"tenant": "", "shop": "a"}]},
    {"version": "x", "unstated_amount": "block", "allow_shops": [], "extra": 1},
])
def test_bad_configuration_refuses_to_load(tmp_path, policy):
    with pytest.raises(MeshError):
        pack_with(tmp_path, policy)


def test_exemption_is_audited_and_changes_nothing_else(tmp_path, mesh, monkeypatch):
    from adapters.llm.scripted import ScriptedModel
    from mesh_runtime.quota import Quota
    from tests.helpers import calls, final
    monkeypatch.setattr(mesh.pack.draft_policy, "allow_shops", frozenset({("t-demo", "shop-a")}))
    ctx = mesh.issuer.mint(SHOP_A, actor_id="assistant", role="agent")
    model = ScriptedModel([calls(("refund.draft", {"order_id": "SYN-1001", "amount_minor": 100, "reason": "r"})), final("A colleague will review it.")])
    r = mesh.copilot(model, quota=Quota({("t-demo", "shop-a"): 5})).draft(ctx, "SYN-1001 refund please")
    assert (r.outcome, len(r.approval_ids)) == ("REPLY", 1)
    assert [e.ref for e in mesh.audit.entries(ctx.trace_id) if e.action == "gateway.draft_exempt"] == ["refund.draft"]


def test_policy_mode_is_checked():
    with pytest.raises(ValueError):
        DraftPolicy("maybe", (), lambda t: set())
