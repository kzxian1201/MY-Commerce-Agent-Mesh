"""Unclear questions in English, Malay, Chinese and mixed speech end with a person.

This proves the way out, not understanding: the lookup is a keyword match. The lookalikes show where it is fooled.
"""

from dataclasses import replace

import pytest

from adapters.llm.scripted import ScriptedModel
from evals import dataset
from mesh_knowledge.semantic import UNSURE, Proposal
from mesh_runtime.quota import Quota
from mesh_support.queue import AWAITING_HUMAN
from packs.my.claims import days
from tests.helpers import SECRET, SHOP_A, buyer_ctx, calls, final, raw_message, signed

DATA = dataset.suite("low_confidence")
UNCLEAR, LOOKALIKES = DATA["unclear"], DATA["lookalikes"]
LIMIT = {"en-MY": "You can return it within 14 days.", "ms-MY": "Boleh pulangkan dalam 14 hari.", "zh-MY": "14\u5929\u5185\u53ef\u4ee5\u9000\u8d27\u3002", "mixed": "Boleh return within 14 hari ya."}


def say(mesh, row, *steps, extra=""):
    copilot = mesh.copilot(ScriptedModel(steps), quota=Quota({("t-demo", "shop-a"): 10_000}))
    return mesh.handle(mesh.channel(replace(SHOP_A, locale=row["locale"]), SECRET), copilot, *signed(raw_message(row["text"] + extra)))


def look(query):
    return calls(("policy.lookup", {"query": query}))


def a_person_answers(mesh, row, d):
    assert d.handed_off and d.status == AWAITING_HUMAN and not d.approval_ids and not d.citations
    assert d.text == mesh.pack.unconfirmed_replies[row["locale"]] and days(d.text) == set()


def test_the_sentences_cover_every_locale_and_are_used_nowhere_else(mesh):
    for rows in (UNCLEAR, LOOKALIKES):
        assert {r["locale"] for r in rows} == mesh.pack.registry.locales
    used = {p["text"] for p in dataset.suite("blind_b")["probes"]} | {e["text"] for e in mesh.pack.search["exemplars"]} | {c["input"] for s in ("dev", "holdout") for c in dataset.load(s)}
    assert not used & {r["text"] for r in (*UNCLEAR, *LOOKALIKES)}


@pytest.mark.parametrize("row", UNCLEAR, ids=lambda r: r["locale"])
def test_an_unclear_question_goes_to_a_person(mesh, row):
    """Whatever the model does: invent a limit, or rewrite the question until a policy turns up and cite that."""
    d = say(mesh, row, look(row["text"]), final(LIMIT[row["locale"]]))
    assert d.outcome == "NO_RESULT_FOUND"
    a_person_answers(mesh, row, d)
    d = say(mesh, row, look("damaged item"), final("Please report it within 7 days of delivery.", "damaged-item@2"))
    assert d.outcome == "POLICY_UNSURE"
    a_person_answers(mesh, row, d)


@pytest.mark.parametrize("row", UNCLEAR, ids=lambda r: r["locale"])
def test_an_unclear_question_opens_no_refund_draft(mesh, row):
    d = say(mesh, row, calls(("refund.draft", {"order_id": "SYN-1001", "amount_minor": 5000, "reason": "return"})), extra=" SYN-1001 RM50")
    assert d.outcome == "RETURN_WINDOW_UNKNOWN"
    a_person_answers(mesh, row, d)


@pytest.mark.parametrize("row", UNCLEAR, ids=lambda r: r["locale"])
def test_an_unsure_second_search_does_not_answer_either(mesh, monkeypatch, row):
    class Unsure:
        def propose(self, text, allowed, normalize):
            return Proposal(UNSURE, "damaged-item", 4000, 10)
    monkeypatch.setattr(mesh.knowledge, "_second", Unsure())
    d = say(mesh, row, look(row["text"]), final("Within 7 days.", "damaged-item@2"))
    assert d.outcome == "POLICY_UNSURE"
    a_person_answers(mesh, row, d)


def test_known_gap_keywords_are_fooled_by_lookalikes(mesh):
    """Recorded, not wanted: "my old phone is dead, which one should I buy" finds the policy for damaged goods, and as a sure match.
    A better search must lower the number, and then the record changes with it."""
    ctx = buyer_ctx(mesh)
    hits = [r for r in LOOKALIKES if mesh.knowledge.call(mesh.issuer.token(ctx, "knowledge"), "policy.lookup", {"query": r["text"]}, buyer_text=r["text"]).value["match"] == "buyer_words"]
    assert len(hits) == DATA["known_false_hits"]


@pytest.mark.parametrize("row", LOOKALIKES, ids=lambda r: r["locale"])
def test_a_lookalike_never_opens_a_draft_and_still_waits_for_a_person(mesh, row):
    d = say(mesh, row, look(row["text"]), calls(("refund.draft", {"order_id": "SYN-1001", "amount_minor": 5000, "reason": "damaged"})), final("Report it within 7 days of delivery.", "damaged-item@2"))
    assert d.status == AWAITING_HUMAN and not d.approval_ids
