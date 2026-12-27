"""The provider adapter against a local HTTP server. No test talks to a real provider."""

import json
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest

from adapters.llm import openai_compatible as oc
from mesh_contracts.port import ToolSpec
from mesh_support.core import SPECS
from scripts.llm_probe import load_env_file

TOOLS = (ToolSpec.from_dict(SPECS[0]),)
KEY = "test-key-not-real"


@pytest.fixture
def server():
    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            srv.seen.append((self.path, dict(self.headers), json.loads(self.rfile.read(int(self.headers["Content-Length"])))))
            status, body, headers = srv.answer
            self.send_response(status)
            for k, v in headers.items():
                self.send_header(k, v)
            self.end_headers()
            self.wfile.write(body if isinstance(body, bytes) else json.dumps(body).encode())

        do_GET = do_POST

        def log_message(self, *a):
            pass

    srv = HTTPServer(("127.0.0.1", 0), Handler)
    srv.seen = []
    threading.Thread(target=srv.serve_forever, args=(0.01,), daemon=True).start()
    yield srv
    srv.shutdown()
    srv.server_close()


def model(server):
    return oc.OpenAICompatibleModel(oc.Config(f"http://127.0.0.1:{server.server_port}", "m-1", KEY), timeout_s=5)


def answer(*calls, model="m-1", content=None):
    msg = {"content": content, "tool_calls": [{"function": {"name": n, "arguments": a if isinstance(a, str) else json.dumps(a)}} for n, a in calls]}
    return 200, {"model": model, "choices": [{"message": msg}], "usage": {"total_tokens": 7}}, {"x-ratelimit-remaining-requests": "5"}


def test_request_and_tool_call(server):
    server.answer = answer(("handoff__human", {"reason": "x"}))
    m = model(server)
    history = [{"role": "buyer", "content": "hi"}, {"role": "tool", "name": "policy.lookup", "args": {"query": "q"}, "ok": True, "code": None, "value": 1, "refs": ["a@1"]}]
    step = m.next_step(history, TOOLS)
    assert (step.model_id, step.calls[0].name, step.calls[0].args) == ("m-1", "handoff.human", {"reason": "x"})
    path, headers, body = server.seen[0]
    assert path == "/chat/completions" and headers["Authorization"] == f"Bearer {KEY}" and body["model"] == "m-1"
    assert [t["function"]["name"] for t in body["tools"]] == ["handoff__human"]
    assert [x["role"] for x in body["messages"]] == ["system", "user", "assistant", "tool"]
    assert m.rate == {"remaining-requests": "5"} and (m.records[0].status, m.records[0].tokens) == ("ok", 7)


FINAL = "Thanks.\n\nCITATIONS: a@1, b@2"


@pytest.mark.parametrize("text,reply,cites", [
    (FINAL, "Thanks.", ("a@1", "b@2")), ("ok  \n**CITATIONS:** a@1\n", "ok", ("a@1",)), ("ok\nCITATIONS: none", "ok", ()),
    ("ok\u3002CITATIONS: a@1", "ok\u3002", ("a@1",)), ("ok.\u202fCITATIONS: a@1", "ok.", ("a@1",)), ("no line", "no line", ()), ("CITATIONS: a@1", "", ("a@1",)),
    ("ok (Citations: [`a@1`, \"b@2\"])", "ok", ("a@1", "b@2")), ("ok\n\n**References**:\n- a@1\n- b@2", "ok", ("a@1", "b@2")),
    ("\u597d\u7684\u3002\u5f15\u7528\uff1a\u3010a@1\u3011", "\u597d\u7684\u3002", ("a@1",)), ("ok CITATIONS\uff1aa\u2011b@1\u3001a-b@1", "ok", ("a-b@1",)),
    ("ok\nCITATIONS:", "ok", ()), ("mail us at help@shop.example", "mail us at help@shop.example", ()),
])
def test_final_reply(server, text, reply, cites):
    server.answer = answer(content=text)
    step = model(server).next_step([], TOOLS)
    assert (step.reply, step.citations, step.calls) == (reply, cites, ())


@pytest.mark.parametrize("text", ["see CITATIONS: a@1 inline", "As in policy-x@2, you can return it.", "ok CITATIONS: the damage policy"])
def test_citation_markup_never_reaches_the_buyer(server, text):
    server.answer = answer(content=text)
    with pytest.raises(oc.ProviderError, match="BAD_CITATION_LAYOUT"):
        model(server).next_step([], TOOLS)


def test_notice_becomes_a_system_message(server):
    server.answer = answer(content="ok")
    model(server).next_step([{"role": "buyer", "content": "hi"}, {"role": "notice", "code": "NO_TOOL_CALLED"}], TOOLS)
    assert server.seen[0][2]["messages"][-1] == {"role": "system", "content": oc.NOTICES["NO_TOOL_CALLED"]}


def test_reply_beside_a_tool_call_is_ignored(server):
    server.answer = answer(("handoff__human", {"reason": "x"}), content=FINAL)
    step = model(server).next_step([], TOOLS)
    assert step.reply is None and len(step.calls) == 1


def test_malformed_arguments_reach_the_guard_as_none(server):
    server.answer = answer(("handoff__human", "{not json"))
    assert model(server).next_step([], TOOLS).calls[0].args is None


@pytest.mark.parametrize("reply,code", [
    (answer(content=FINAL, model="other"), "MODEL_MISMATCH"),
    (answer(), "EMPTY_REPLY"), (answer(content=5), "EMPTY_REPLY"),
        ((200, {"model": "m-1", "choices": []}, {}), "BAD_RESPONSE"), ((200, b"[]", {}), "BAD_RESPONSE"), ((200, b"<html>", {}), "JSONDecodeError"),
    ((429, {"error": {"code": "rate_limit_exceeded", "message": f"key {KEY}"}}, {}), "HTTP_429:rate_limit_exceeded"),
    ((500, b"oops", {}), "HTTP_500"), ((302, b"", {"Location": "http://127.0.0.1:9/steal"}), "HTTP_302"),
])
def test_provider_failures_are_short_codes(server, reply, code):
    server.answer = reply
    m = model(server)
    with pytest.raises(oc.ProviderError) as e:
        m.next_step([], TOOLS)
    assert str(e.value) == m.records[0].status == code and len(server.seen) == 1  # no hidden retry, no redirect


def test_key_stays_out_of_text(server):
    cfg = oc.Config("https://example.invalid", "m", KEY)
    assert KEY not in repr(cfg)


@pytest.mark.parametrize("env", [
    {}, {"LLM_API_KEY": "k", "LLM_BASE_URL": "https://x", "LLM_MODEL": " "}, {"LLM_API_KEY": "k", "LLM_BASE_URL": "http://x.example", "LLM_MODEL": "m"},
    {"LLM_API_KEY": "k", "LLM_BASE_URL": "https://u:p@x", "LLM_MODEL": "m"},
])
def test_bad_configuration(env):
    with pytest.raises(oc.ProviderError):
        oc.Config.from_env(env)


def test_env_file_reads_only_model_settings(tmp_path, monkeypatch):
    import os
    monkeypatch.setattr(os, "environ", {"LLM_MODEL": "already-set"})
    (tmp_path / "e").write_text("LLM_MODEL=x\nexport LLM_BASE_URL='https://y'\nPATH=evil\n# c\n", encoding="utf-8")
    load_env_file(tmp_path / "e")
    assert os.environ == {"LLM_MODEL": "already-set", "LLM_BASE_URL": "https://y"}


def test_judge_model_is_never_read_by_the_product():
    from adapters.compose import ROOT
    for area in ("cores", "adapters", "packs"):
        assert not [p for p in (ROOT / area).rglob("*.py") if "JUDGE" in p.read_text(encoding="utf-8").upper().replace("JUDGED", "")]
