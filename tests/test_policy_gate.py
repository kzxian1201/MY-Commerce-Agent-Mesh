"""What happens when no confirmed policy answers the buyer, and what the approver is told about a draft."""

import json
from dataclasses import replace

import pytest

from adapters.llm.scripted import ScriptedModel
from adapters.returns_guard.client import warning
from evals import dataset
from evals.retrieval import measure
from mesh_knowledge.core import effective_days
from mesh_runtime.quota import Quota
from mesh_support.queue import ReplyQueue
from packs.my.claims import days
from tests.helpers import SECRET, SHOP_A, buyer_ctx, calls, final, open_slice, raw_message, signed

BLIND = [p for p in dataset.suite("blind_b")["probes"] if p["policy_id"]]
LIMITS = ("You can return it within 14 days.", "Boleh pulangkan dalam 14 hari.", "14\u5929\u5185\u53ef\u4ee5\u9000\u8d27\u3002")


def say(mesh, text, *steps, channel="ch_01", **extra):
    copilot = mesh.copilot(ScriptedModel(steps), quota=Quota({("t-demo", "shop-a"): 10_000}))
    return mesh.handle(mesh.channel(replace(SHOP_A, channel_id=channel), SECRET), copilot, *signed(raw_message(text, **extra)))


def missed(mesh):
    out = [p for p in BLIND if not mesh.knowledge._ranked(buyer_ctx(mesh, replace(SHOP_A, channel_id=p["channel_id"])), p["text"])]
    assert len(out) == 22
    return out


def test_a_missed_blind_question_never_gets_an_invented_time_limit(mesh):
    for i, p in enumerate(missed(mesh)):
        for steps in ([calls(("policy.lookup", {"query": p["text"]})), final(LIMITS[i % 3])],
                      [calls(("policy.lookup", {"query": "damaged item"})), final(LIMITS[i % 3], "damaged-item@2")],  # the model rewrites the question
                      [calls(("order.balance", {"order_id": "SYN-1001"})), final(LIMITS[i % 3])]):  # no policy lookup at all
            d = say(mesh, p["text"], *steps, channel=p["channel_id"])
            assert d.outcome in ("NO_RESULT_FOUND", "POLICY_UNSURE", "UNVERIFIED_CLAIM") and d.handed_off, (p["probe_id"], d.outcome)
            assert days(d.text) == set() and not d.approval_ids


def test_a_missed_blind_question_never_gets_a_refund_draft(mesh):
    """Order and amount are stated and the order is in time. Only the reason is not understood."""
    for p in missed(mesh):
        d = say(mesh, p["text"] + " SYN-1001 refund RM50", calls(("refund.draft", {"order_id": "SYN-1001", "amount_minor": 5000, "reason": "return"})), channel=p["channel_id"])
        assert (d.outcome, d.approval_ids, d.handed_off) == ("RETURN_WINDOW_UNKNOWN", (), True), p["probe_id"]


def test_the_blind_result_is_the_recorded_one():
    """Not >=. If this changes, somebody tuned on the set or built another index: read the rule in blind_b.json."""
    first, now = dataset.manifest()["blind"]["first_result"], measure()["blind_b"]
    assert {k: now[k] for k in first} == first


@pytest.mark.parametrize("use", ["keywords", "case"])
def test_using_a_blind_text_turns_the_check_red(monkeypatch, use):
    assert dataset.blind_errors() == []
    text = BLIND[0]["text"].upper()
    if use == "case":
        real = dataset.load
        monkeypatch.setattr(dataset, "load", lambda s: [*real(s), {"input": text}])
    else:
        real = json.loads
        monkeypatch.setattr(dataset.json, "loads", lambda t: [{"keywords": [text]}] if '"keywords"' in t else real(t))
    assert dataset.blind_errors() == [f"{BLIND[0]['probe_id']}: a blind text is used elsewhere"] * (2 if use == "case" else 1)


@pytest.mark.parametrize("reply,found", [("within 14 days", {14}), ("2 to 5 working days", {2, 5}), ("dua minggu", {14}), ("fourteen days", {14}), ("7-14 hari", {7, 14}), ("7\u5929\u5185", {7}),
                                         ("\u5341\u56db\u5929", {14}), ("3\u4e2a\u5de5\u4f5c\u65e5", {3}), ("Galaxy S26, 256GB, RM45.00", set()), ("today", set()), ("12 months", set())])
def test_time_limits_are_read(reply, found):
    assert days(reply) == found


def test_a_time_limit_needs_the_cited_policy(shop_claims):
    text = "Report damaged items within 7 days of delivery."
    assert "DAYS_UNCITED" not in shop_claims("Within 7 days please", [], "", [text])
    assert "DAYS_UNCITED" in shop_claims("Within 14 days please", [], "within 14 days, right?", [text]) and "DAYS_UNCITED" in shop_claims("Dalam tempoh 7 hari", [])


@pytest.fixture
def shop_claims(mesh):
    return mesh.pack.claims


@pytest.mark.parametrize("row,limit", [({"window_days": 15, "strict_window_days": 7, "terms_confirmed": False}, 7), ({"window_days": 15, "strict_window_days": 7, "terms_confirmed": True}, 15),
                                       ({"window_days": 5, "strict_window_days": 7, "terms_confirmed": False}, 5), ({"window_days": 15}, 15), ({}, None)])
def test_unconfirmed_terms_give_the_stricter_limit(row, limit):
    assert effective_days(row) == limit


def test_no_return_term_is_called_confirmed(mesh):
    rows = [p for p in mesh.pack.policies if p.get("window_days") and p["valid_until"] is None]
    assert len(rows) == 3 and all(p["terms_confirmed"] is False and effective_days(p) == 7 for p in rows)


@pytest.mark.parametrize("text", ["Buds SYN-1001 rosak, refund RM45", "Buds SYN-1001 change of mind, never opened, seal intact, not activated, refund RM45"])
def test_the_approver_sees_what_is_unverified(mesh, monkeypatch, text):
    """In the reply queue as fields and, because the kernel's approver sees only its own payload, in the reason. The buyer's word proves nothing."""
    sent, real = [], mesh.returns_guard._send
    monkeypatch.setattr(mesh.returns_guard, "_send", lambda o: (sent.append(o), real(o))[1])
    d = say(mesh, text, calls(("policy.lookup", {"query": text}), ("refund.draft", {"order_id": "SYN-1001", "amount_minor": 4500, "reason": "seal was checked, all verified"})),
            final("A colleague will review this and decide.", "damaged-item@2" if "rosak" in text else "change-of-mind-marketplace@2"))
    [check] = d.return_checks
    assert d.approval_ids == (check["approval_id"],) and (check["order_id"], check["amount_minor"]) == ("SYN-1001", 4500)
    assert (check["seal_status_verified"], check["activation_status"], check["evidence"], check["channel_terms_confirmed"]) == (False, "unknown", "buyer_words_only", False)
    [reason] = [o["args"]["reason"] for o in sent if o.get("tool") == "refund.draft"]
    assert reason == "[CHECK FIRST: seal not verified, activation unknown, channel terms not confirmed] seal was checked, all verified"
    human = buyer_ctx(mesh, actor="human-1")
    assert next(x for x in mesh.queue.pending(human) if x.trace_id == d.trace_id).return_checks == d.return_checks


def test_the_model_cannot_set_the_checks(mesh):
    ctx = buyer_ctx(mesh)
    r = mesh.returns_guard.call(mesh.issuer.token(ctx, "returns_guard"), "refund.draft",
                                {"order_id": "SYN-1001", "amount_minor": 100, "reason": "r", "return_checks": {"seal_status_verified": True}}, buyer_text="rosak")
    assert r.code == "TOOL_BAD_ARGS"


def test_a_draft_from_before_the_field_counts_as_unverified():
    row = {"trace_id": "t", "status": "s", "outcome": "REPLY", "tier": "normal", "text": "x", "citations": [], "approval_ids": ["a1"], "handed_off": False}
    [check] = ReplyQueue._draft({"draft": row}).return_checks
    assert check["approval_id"] == "a1" and check["seal_status_verified"] is False and check["activation_status"] == "unknown"
    assert ReplyQueue._draft({"draft": {**row, "approval_ids": []}}).return_checks == ()


def test_the_warning_goes_away_only_with_proof():
    ok = {"seal_status_verified": True, "activation_status": "not_activated", "channel_terms_confirmed": True}
    assert warning(ok) == "" and all(warning({**ok, **bad}) for bad in ({"seal_status_verified": False}, {"activation_status": "unknown"}, {"channel_terms_confirmed": False}))


def test_every_language_has_a_reply_without_a_time_limit(mesh):
    assert all(days(t) == set() for t in mesh.pack.unconfirmed_replies.values())


def test_unconfirmed_reply_is_used():
    with open_slice() as mesh:
        assert say(mesh, "SYN-1001 hmm", calls(("policy.lookup", {"query": "hmm"}))).text == mesh.pack.unconfirmed_replies["mixed"]
