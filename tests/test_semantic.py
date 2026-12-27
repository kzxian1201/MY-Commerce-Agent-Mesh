"""The second policy search: it may propose, it never decides, and a failure changes nothing."""

import json
import threading
from dataclasses import replace
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest

from adapters import compose
from adapters.embeddings.loopback import LoopbackEmbedder
from adapters.llm.scripted import ScriptedModel
from evals import dataset
from evals.retrieval import measure
from mesh_contracts.errors import MeshError
from mesh_knowledge.semantic import DOWN, NOTHING, SURE, UNSURE, CharNgrams, ExemplarSearch, Proposal
from mesh_runtime.quota import Quota
from tests.helpers import SECRET, SHOP_A, buyer_ctx, calls, final, open_slice, raw_message, signed

ROWS = [{"id": "x1", "text": "parcel arrived broken", "policy_ids": ["damaged-item"]}, {"id": "x2", "text": "when will it arrive", "policy_ids": ["delivery-time"]},
        {"id": "x3", "text": "do you sell gift cards", "policy_ids": []}]
QUESTION = "qwertz zuiop"  # hits no keyword and no example


def search(with_=None, **kw):
    embedder = with_ or CharNgrams()
    return ExemplarSearch({"version": "1", "mode": "hybrid", "embedder": embedder.name, "min_score_bps": 5000, "min_margin_bps": 500, "exemplars": ROWS, **kw}, embedder)


@pytest.mark.parametrize("text,allowed,state", [
    ("the parcel arived broken", {"damaged-item"}, SURE), ("the parcel arived broken", {"delivery-time"}, UNSURE), ("something broken", {"damaged-item"}, UNSURE),
    ("do you sell gift cards?", {"damaged-item"}, NOTHING), ("12345", {"damaged-item"}, NOTHING)])
def test_states(text, allowed, state):
    assert search().propose(text, allowed, str).state == state


def test_two_close_answers_are_unsure():
    rows = [*ROWS, {"id": "x4", "text": "parcel arrived broken!", "policy_ids": ["other"]}]
    assert search(exemplars=rows).propose("parcel arrived broken", {"damaged-item", "other"}, str).state == UNSURE


def test_same_result_every_time():
    assert search().propose("parcel broken", {"damaged-item"}, str) == search().propose("parcel broken", {"damaged-item"}, str)


@pytest.mark.parametrize("bad", [{"min_score_bps": 0}, {"mode": "on"}, {"exemplars": []}, {"exemplars": [ROWS[0], ROWS[0]]}, {"embedder": "another"}])
def test_a_bad_configuration_refuses_to_load(bad):
    with pytest.raises(MeshError):
        search(**bad)


class Fixed:
    """Stands in for the search, so the test decides how sure it is."""
    def __init__(self, state, policy="damaged-item"):
        self.answer = Proposal(state, policy, 9000, 9000)

    def propose(self, text, allowed, normalize):
        return self.answer if self.answer.policy_id in set(allowed) else Proposal(UNSURE)


def say(mesh, monkeypatch, second, text, *steps):
    monkeypatch.setattr(mesh.knowledge, "_second", second)
    return mesh.handle(mesh.channel(SHOP_A, SECRET), mesh.copilot(ScriptedModel(steps), quota=Quota({("t-demo", "shop-a"): 100})), *signed(raw_message(text)))


LOOK = calls(("policy.lookup", {"query": QUESTION}))


@pytest.mark.parametrize("second,outcome", [(Fixed(UNSURE), "POLICY_UNSURE"), (Fixed(DOWN), "NO_RESULT_FOUND"), (Fixed(NOTHING), "NO_RESULT_FOUND"), (Fixed(SURE, "opened-or-activated"), "POLICY_UNSURE"),
                                            (Fixed(SURE, "change-of-mind"), "POLICY_UNSURE")])  # the last one belongs to another channel
def test_low_confidence_goes_to_a_person(mesh, monkeypatch, second, outcome):
    d = say(mesh, monkeypatch, second, QUESTION, LOOK, final("Within 14 days.", "damaged-item@2"))
    assert (d.outcome, d.handed_off, d.approval_ids, d.citations) == (outcome, True, (), ())


def test_a_sure_match_can_be_answered_but_never_opens_a_refund_draft(mesh, monkeypatch):
    d = say(mesh, monkeypatch, Fixed(SURE), QUESTION, LOOK, final("Please report it within 7 days of delivery.", "damaged-item@2"))
    assert (d.outcome, d.citations) == ("REPLY", ("damaged-item@2",))
    d = say(mesh, monkeypatch, Fixed(SURE), QUESTION + " SYN-1001 refund RM45", LOOK, calls(("refund.draft", {"order_id": "SYN-1001", "amount_minor": 4500, "reason": "x"})))
    assert (d.outcome, d.handed_off, d.approval_ids) == ("RETURN_WINDOW_UNKNOWN", True, ())


def test_keywords_win_and_the_search_is_not_asked(mesh, monkeypatch):
    class Never:
        def propose(self, *a):
            raise AssertionError
    monkeypatch.setattr(mesh.knowledge, "_second", Never())
    ctx = buyer_ctx(mesh)
    r = mesh.knowledge.call(mesh.issuer.token(ctx, "knowledge"), "policy.lookup", {"query": "x"}, buyer_text="barang rosak")
    assert r.value["match"] == "buyer_words" and "second_search" not in r.value


def test_the_pack_does_not_use_a_search_that_does_not_help():
    """The recorded result, not a target. Another search needs a new blind set and a new entry in the manifest."""
    want, got = dataset.manifest()["blind"]["second_search"], measure(hybrid=True)
    assert all(not c["false"] and not c["wrong"] for c in got.values())
    assert (got["blind_b"]["found"], got["holdout"]["found"]) == (want["found"], want["holdout_found"]) == (2, 14)
    with open_slice() as m:
        assert m.pack.search["mode"] == "keyword" and m.knowledge._second is None


def test_hybrid_mode_is_wired(monkeypatch):
    real = compose.load_pack
    monkeypatch.setattr(compose, "load_pack", lambda p: replace(real(p), search={**real(p).search, "mode": "hybrid"}))
    with open_slice() as m:
        assert m.knowledge._second.propose("barang rosak", {"damaged-item"}, str).state == SURE


@pytest.fixture
def server():
    answers = []

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            texts = json.loads(self.rfile.read(int(self.headers["Content-Length"])))["input"]
            body = json.dumps(answers[0](texts)).encode()
            self.send_response(200)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *a):
            pass
    s = HTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=s.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{s.server_port}/v1", answers
    s.shutdown()
    s.server_close()


def vectors(texts):  # out of order on purpose
    return {"data": [{"index": i, "embedding": [1.0, 0.0] if "arr" in t else [0.0, 1.0]} for i, t in reversed(list(enumerate(texts)))]}


def test_a_local_sentence_model_can_take_over(server):
    url, answers = server
    answers.append(vectors)
    s = search(LoopbackEmbedder("m", "local-m", base_url=url), exemplars=[ROWS[0], ROWS[2]])
    assert s.propose("arr", {"damaged-item"}, str).state == SURE


@pytest.mark.parametrize("answer", [lambda t: {"error": "x"}, lambda t: {"data": []}, lambda t: {"data": [{"index": i, "embedding": [float("nan")]} for i in range(len(t))]}])
def test_a_broken_model_falls_back(server, answer):
    url, answers = server
    answers.append(answer)
    assert search(LoopbackEmbedder("m", "local-m", base_url=url)).propose("arr", {"damaged-item"}, str).state == DOWN
    assert search(LoopbackEmbedder("m", "local-m", base_url="http://127.0.0.1:9/v1")).propose("arr", {"damaged-item"}, str).state == DOWN


@pytest.mark.parametrize("url", ["https://example.com/v1", "http://example.com/v1", "http://localhost.example.com/v1", "http://user@127.0.0.1/v1", "http://127.0.0.1/v1?x=1"])
def test_buyer_text_stays_on_this_machine(url):
    with pytest.raises(ValueError):
        LoopbackEmbedder("m", "m", base_url=url)
