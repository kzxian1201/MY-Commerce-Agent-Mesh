import threading
import time

import pytest

from adapters.llm.scripted import ScriptedModel
from mesh_contracts.audit import AuditLog
from mesh_contracts.context import ContextIssuer, ScopeRegistry, derive_key
from mesh_contracts.errors import MeshError
from mesh_contracts.port import CorePort, ToolResult
from mesh_runtime.gateway import ToolGateway
from mesh_runtime.loop import AgentLoop, Limits, ModelStep
from mesh_runtime.quota import Quota
from mesh_runtime.triage import to_minor
from mesh_support.core import SupportCore
from tests.helpers import SHOP_A, calls, final

MASTER = b"k" * 32
QUOTA = {("t-demo", "shop-a"): 100}


def spec(name, tier="read", timeout_ms=1000, **kw):
    draft = tier == "draft"
    return {"name": name, "version": "1.0.0", "core_id": "fake", "description": "test tool", "risk_tier": tier, "model_exposable": True,
            "roles": ["agent"], "phases": ["intake"] if draft else ["intake", "escalated"],
            "args_schema": {"type": "object", "additionalProperties": False, "properties": {"q": {"type": "string"}}},
            "timeout_ms": timeout_ms, "on_timeout": "unknown_no_retry" if draft else "error", **kw}


class FakeCore(CorePort):
    def __init__(self, handlers, specs):
        super().__init__("fake", derive_key(MASTER, "fake"), specs)
        self.handlers, self.count = handlers, 0

    def _dispatch(self, ctx, token, name, args):
        self.count += 1
        return self.handlers[name](args)


def rig(handlers=None, specs=None):
    handlers = handlers or {"doc.read": lambda a: ToolResult(True, value="v", refs=("d@1",))}
    core = FakeCore(handlers, specs or [spec("doc.read")])
    iss = ContextIssuer(MASTER, ScopeRegistry("MY", frozenset({"ch_01"}), frozenset({"mixed"})))
    audit = AuditLog()
    support = SupportCore(derive_key(MASTER, "support"), audit=audit)
    ctx = iss.mint(SHOP_A, actor_id="assistant", role="agent")
    return ToolGateway(ctx, iss, [core, support], audit), core, support


def loop(pack, *steps, limits=Limits(), quota=QUOTA, **kw):
    model = ScriptedModel(steps)
    return AgentLoop(model, claims=pack.claims, redactor=pack.redactor, take_quota=Quota(quota).take, limits=limits, **kw), model


@pytest.fixture(scope="module")
def pack():
    from adapters.compose import ROOT
    from mesh_runtime.packs import load_pack
    return load_pack(ROOT / "packs/my")


def check_stopped(r, gw, support, reason):
    assert (r.outcome, r.text, r.handed_off) == (reason, "FIXED", True)
    assert len(support.handoffs(gw.ctx)) == 1


def test_cited_reply(pack):
    gw, *_ = rig()
    r = loop(pack, calls(("doc.read", {})), final("ok", "d@1"))[0].run(gw, "hi", "FIXED")
    assert (r.outcome, r.text, r.citations, r.model_ids) == ("REPLY", "ok", ("d@1",), ("scripted-1",) * 2)


@pytest.mark.parametrize("steps,reason", [
    ([final("trust me")] * 2, "NO_TOOL_CALLED"),
    ([calls(("doc.read", {})), final("ok", "made-up@9")], "BAD_CITATION"),
    ([calls(("doc.read", {})), final("ok")], "UNCITED"),
    ([calls(("doc.read", {})), final("Refund telah diproses", "d@1")], "UNVERIFIED_CLAIM"),
    ([calls(("doc.read", {})), final("  ", "d@1")], "MODEL_ERROR"),
    ([ModelStep("scripted-1")], "MODEL_ERROR"),
    ([ModelStep("", reply="x")], "MODEL_ID_MISSING"),
    ([], "MODEL_ERROR"),
    ([calls(("doc.read", {}))] * 6, "STEP_CAP"),
    ([calls(("no.tool", {}))] * 3, "GUARD_TRIPPED"),
    ([calls(("handoff.human", {"reason": "unsure"}))], "HANDOFF"),
])
def test_every_exit_hands_off(pack, steps, reason):
    gw, _, support = rig()
    check_stopped(loop(pack, *steps)[0].run(gw, "hi", "FIXED"), gw, support, reason)


def test_answer_before_any_lookup_gets_one_chance_to_look_it_up(pack):
    gw, core, support = rig()
    lp, model = loop(pack, final("trust me"), calls(("doc.read", {})), final("ok", "d@1"))
    r = lp.run(gw, "hi", "FIXED")
    assert (r.outcome, r.text, core.count) == ("REPLY", "ok", 1) and support.handoffs(gw.ctx) == ()
    assert model.seen[1][0][-1] == {"role": "notice", "code": "NO_TOOL_CALLED"} and "trust me" not in str(model.seen)
    assert [e.code for e in gw.audit.entries() if e.event == "loop.reply"] == ["NO_TOOL_CALLED", None]


EMPTY, FAILED = ToolResult(True, value={"documents": []}), ToolResult(False, "SCOPE_NOT_FOUND")


@pytest.mark.parametrize("results,reason", [([EMPTY], "NO_RESULT_FOUND"), ([EMPTY, EMPTY], "NO_RESULT_FOUND"), ([FAILED], "LOOKUP_FAILED"),
                                            ([EMPTY, FAILED], "LOOKUP_FAILED")])
def test_unsupported_answer_after_a_lookup_says_why_and_gets_no_second_chance(pack, results, reason):
    left = list(results)
    gw, _, support = rig({"doc.read": lambda a: left.pop(0)})
    r = loop(pack, calls(*[("doc.read", {})] * len(results)), final("it is on the way"), final("x"))[0].run(gw, "hi", "FIXED")
    check_stopped(r, gw, support, reason)
    assert [e.code for e in gw.audit.entries() if e.event == "loop.reply"] == [reason]


def test_contact_point_must_be_in_the_cited_document(pack):
    """The tool also returned a document that names the mailbox, but the reply does not cite it."""
    docs = [{"ref": "d@1", "text": "Send photos."}, {"ref": "m@1", "text": "Send photos to our mailbox."}]
    found = ToolResult(True, value={"documents": docs}, refs=("d@1", "m@1"))
    for ref, outcome in (("d@1", "UNVERIFIED_CLAIM"), ("m@1", "REPLY")):
        gw, *_ = rig({"doc.read": lambda a: found})
        assert loop(pack, calls(("doc.read", {})), final("Please e-mail the photos.", ref))[0].run(gw, "hi", "FIXED").outcome == outcome


def test_buyer_text_goes_only_to_tools_that_declare_it(pack):
    gw, core, _ = rig({"doc.read": lambda a: ToolResult(True, value=dict(a)), "doc.other": lambda a: ToolResult(True, value=dict(a))},
                      [spec("doc.read"), spec("doc.other")])
    gw._buyer_text, core.buyer_text_tools = "hello", frozenset({"doc.read"})
    assert (gw.call("doc.read", {"q": "a"}).value, gw.call("doc.other", {"q": "a"}).value) == ({"q": "a", "buyer_text": "hello"}, {"q": "a"})
    assert gw.call("doc.read", {"buyer_text": "forged"}).code == "TOOL_BAD_ARGS"


def test_hung_model_call_is_bounded(pack):
    gw, _, support = rig()
    release = threading.Event()
    t = time.monotonic()
    r = loop(pack, lambda m, tools: release.wait(20), limits=Limits(model_call_seconds=0.1))[0].run(gw, "hi", "FIXED")
    release.set()
    check_stopped(r, gw, support, "TIMEOUT")
    assert time.monotonic() - t < 5


def test_total_wall_clock_limit(pack):
    gw, core, support = rig()
    ticks = iter([0.0, 1.0, 1.0, 61.0, 61.0])
    r = loop(pack, calls(("doc.read", {})), final("ok", "d@1"), timer=lambda: next(ticks))[0].run(gw, "hi", "FIXED")
    check_stopped(r, gw, support, "TIMEOUT")
    assert core.count == 1


def test_draft_timeout_is_unknown_and_never_retried(pack):
    release = threading.Event()
    gw, core, support = rig({"thing.draft": lambda a: release.wait(20)}, [spec("thing.draft", "draft", timeout_ms=100)])
    r = loop(pack, *[calls(("thing.draft", {}))] * 3)[0].run(gw, "hi", "FIXED")
    release.set()
    check_stopped(r, gw, support, "TOOL_OUTCOME_UNKNOWN")
    assert core.count == 1


def test_tool_exception_text_never_reaches_the_model(pack):
    def boom(a):
        raise RuntimeError("db password is hunter2")
    gw, *_ = rig({"doc.read": boom})
    lp, model = loop(pack, calls(("doc.read", {})), final("x"))
    lp.run(gw, "hi", "FIXED")
    assert "hunter2" not in str(model.seen) and model.seen[1][0][-1]["code"] == "TOOL_FAILED"


@pytest.mark.parametrize("limits,code", [({}, "QUOTA_MISSING"), ({("t-demo", "shop-a"): 0}, "QUOTA_EXCEEDED")])
def test_quota_fails_closed(pack, limits, code):
    gw, _, support = rig()
    lp, model = loop(pack, final("x"), quota=limits)
    check_stopped(lp.run(gw, "hi", "FIXED"), gw, support, code)
    assert model.seen == []


def test_escalated_phase_hides_drafts():
    gw, core, _ = rig({"thing.draft": lambda a: ToolResult(True)}, [spec("thing.draft", "draft")])
    assert "thing.draft" in {t.name for t in gw.visible_tools()}
    gw.narrow("escalated", "test")
    assert {t.name for t in gw.visible_tools()} == {"handoff.human"}
    assert gw.call("thing.draft", {}).code == "TOOL_NOT_EXPOSED" and core.count == 0
    with pytest.raises(MeshError):
        gw.narrow("intake", "test")


def test_execute_tier_cannot_be_registered():
    ex = spec("money.execute", "execute", model_exposable=False, phases=[], on_timeout="unknown_no_retry")
    with pytest.raises(MeshError) as e:
        rig({}, [ex])
    assert e.value.code == "TOOL_SPEC_INVALID"


@pytest.mark.parametrize("args", [{"type": "object"}, {"type": "object", "additionalProperties": False, "properties": {"shop_id": {"type": "string"}}},
                                  {"type": "object", "additionalProperties": False, "properties": {"amount": {"type": "number"}}}])
def test_loose_argument_schemas_are_refused(args):
    with pytest.raises(MeshError):
        rig({}, [spec("doc.read", args_schema=args)])


@pytest.mark.parametrize("text,minor", [("1,234.50", 123450), ("45", 4500), ("4.5", 450), ("1.234", None), ("1.2.3", None), ("", None)])
def test_to_minor(text, minor):
    assert to_minor(text, 2) == minor
