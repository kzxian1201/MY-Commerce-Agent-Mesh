"""Conversation memory: what is carried over, what is cut, and that a restriction stays."""

import pytest

from adapters.llm.scripted import ScriptedModel
from mesh_runtime.quota import Quota
from mesh_support.memory import TRIMMED, ConversationMemory
from tests.helpers import SECRET, SHOP_A, SHOP_B, buyer_ctx, calls, final, open_slice, raw_message, signed

QUOTA = {("t-demo", s): 99 for s in ("shop-a", "shop-b")}
LOOK = calls(("policy.lookup", {"query": "rosak"}))
PHOTO = final("Sila hantar gambar.", "damaged-item@2")
DRAFT = calls(("refund.draft", {"order_id": "SYN-1001", "amount_minor": 4500, "reason": "damaged"}))
PASS_ON = calls(("handoff.human", {"reason": "x"}))


def say(mesh, text, *steps, conversation="c-1", binding=SHOP_A, **kw):
    model = ScriptedModel(steps or [PASS_ON])
    raw = raw_message(text, external_conversation_id=conversation, **kw)
    return mesh.handle(mesh.channel(binding, SECRET), mesh.copilot(model, quota=Quota(QUOTA)), *signed(raw)), model


def contents(model):
    return [(m["role"], m.get("content", m.get("code"))) for m in model.seen[0][0]]


@pytest.fixture
def own(tmp_path):
    with open_slice(state_dir=tmp_path) as m:
        yield m


def test_buyer_words_come_back_but_tool_output_does_not(own):
    say(own, "SYN-1001 rosak, call 012-3456789", calls(("order.balance", {"order_id": "SYN-1001"}), ("policy.lookup", {"query": "rosak"})), PHOTO)
    _, model = say(own, "so how?")
    assert contents(model) == [("buyer", "SYN-1001 rosak, call [PHONE]"), ("buyer", "so how?")]
    assert not [w for w in ("refundable_minor", "44900", "damaged-item", "SYNTHETIC") if w in str(model.seen)]


def test_a_reply_is_history_only_after_a_person_handled_it(own):
    first, _ = say(own, "mug rosak", LOOK, PHOTO)
    second, model = say(own, "ok")
    assert contents(model) == [("buyer", "mug rosak"), ("buyer", "ok")]
    human = own.issuer.mint(SHOP_A, actor_id="human-1", role="agent")
    own.queue.decide(human, first.trace_id, "handled")
    own.queue.decide(human, second.trace_id, "discarded")
    _, model = say(own, "done")
    assert contents(model) == [("buyer", "mug rosak"), ("reply", "Sila hantar gambar."), ("buyer", "ok"), ("buyer", "done")]


def test_old_messages_leave_the_window_and_stay_in_the_journal(own):
    for i in range(9):
        _, model = say(own, f"message {i}")
    assert contents(model) == [("notice", "HISTORY_TRIMMED"), *[("buyer", f"message {i}") for i in range(2, 9)]]
    [ref] = {e.conversation_ref for e in own.audit.entries()}
    assert len(own.journal.read(f"conversation.{ref}")) == 9


@pytest.mark.parametrize("turns,chars,kept", [(6, 10, ["cccc", "dddd"]), (1, 100, ["dddd"]), (0, 100, []), (6, 3, []), (6, 100, ["aaaa", "bbbb", "cccc", "dddd"])])
def test_both_limits(mesh, turns, chars, kept):
    memory = ConversationMemory(max_turns=turns, max_chars=chars)
    for t in ("aaaa", "bbbb", "cccc", "dddd"):
        memory.remember(buyer_ctx(mesh), t)
    now = buyer_ctx(mesh)
    memory.remember(now, "now")
    memory.remember(buyer_ctx(mesh), "arrived later")
    got = memory.window(now)
    assert [m["content"] for m in got if m["role"] == "buyer"] == kept and (TRIMMED in got) == (len(kept) < 4)


def test_conversations_buyers_and_shops_do_not_mix(own):
    say(own, "first conversation")
    for kw in ({"conversation": "c-2"}, {"binding": SHOP_B}):
        _, model = say(own, "hello", **kw)
        assert contents(model) == [("buyer", "hello")]


@pytest.mark.parametrize("text", ["Barang rosak, saya jumpa peguam", "I will file a chargeback", "Saya tolak parcel COD tadi", "refund RM2,500 now"])
def test_a_restriction_lasts_for_the_conversation_and_a_restart(tmp_path, text):
    with open_slice(state_dir=tmp_path) as m:
        say(m, text, LOOK, PHOTO)
    with open_slice(state_dir=tmp_path) as m:
        r, model = say(m, "SYN-1001 rosak, refund RM45", DRAFT, LOOK, PHOTO)
        assert (r.tier, r.handed_off, r.approval_ids) == ("review", True, ()) and all("refund.draft" not in names for _, names in model.seen)
        r, model = say(m, "SYN-1001 rosak, refund RM45", DRAFT, final("Draf refund RM45 dah siap, rakan sekerja akan semak dulu."), conversation="c-other")
        assert (r.tier, len(r.approval_ids)) == ("normal", 1)


def test_a_restriction_from_a_parallel_message_stops_a_running_draft(own):
    def threat_arrives(messages, tools):
        assert "refund.draft" in {t.name for t in tools}
        own.memory.restrict(buyer_ctx(own), ["CHARGEBACK_OR_LEGAL"])
        return DRAFT
    r, _ = say(own, "SYN-1001 rosak, refund RM45", threat_arrives, PASS_ON)
    assert r.approval_ids == () and [e.code for e in own.audit.entries(r.trace_id) if e.event == "gateway.refund.draft"] == ["TOOL_NOT_EXPOSED"]


def test_an_amount_from_an_earlier_message_never_makes_a_draft(own):
    say(own, "SYN-1001 rosak, refund RM45?")
    r, _ = say(own, "yes please do it", DRAFT)
    assert (r.outcome, r.approval_ids) == ("DRAFT_AMOUNT_UNSTATED", ())


def test_an_earlier_question_about_money_still_binds_the_reply(own):
    say(own, "refund RM45?")
    r, _ = say(own, "so how, mug rosak", LOOK, final("All squared away, enjoy", "damaged-item@2"))
    assert r.outcome == "UNVERIFIED_CLAIM"


def test_no_model_is_called_to_shorten_the_history(own):
    for i in range(8):
        _, model = say(own, f"message {i} " + "x" * 900)
        assert len(model.seen) == 1


def test_a_resumed_message_sees_only_what_came_before_it(own):
    channel = own.channel(SHOP_A, SECRET)
    channel.receive(*signed(raw_message("first", external_conversation_id="c-1")))
    channel = own.channel(SHOP_A, SECRET)  # a new process: nothing is active
    model = ScriptedModel([PASS_ON])
    own.resume(channel, own.copilot(model, quota=Quota(QUOTA)))
    _, later = say(own, "second")
    assert contents(model) == [("buyer", "first")] and contents(later) == [("buyer", "first"), ("buyer", "second")]


def test_limits_cannot_be_negative():
    with pytest.raises(ValueError):
        ConversationMemory(max_turns=-1)
