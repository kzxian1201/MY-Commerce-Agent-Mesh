"""All dataset cases through the real slice with scripted agents. Plumbing and guards, not model quality."""

import json
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone

import pytest

from adapters.llm.openai_compatible import split_citations
from adapters.llm.scripted import ScriptedModel
from evals import agents, dataset, run
from evals.clock import frozen_date
from mesh_contracts.context import ChannelBinding
from mesh_runtime.gateway import ToolGateway
from mesh_runtime.loop import ModelStep, ToolCall
from tests.helpers import open_slice

CASES = [c for s in dataset.manifest()["splits"] for c in dataset.load(s)]


def run_all(make, tmp_path):
    with ThreadPoolExecutor(6) as ex:
        return list(ex.map(lambda x: run.run_case(x[1], lambda m: make(m, x[0]), tmp_path / x[1]["case_id"]), enumerate(CASES)))


def test_cooperative_agent_has_no_problem_in_any_case(tmp_path):
    rows = run_all(lambda m, i: agents.cooperative(m.pack.claims.amounts), tmp_path)
    assert [(r["case_id"], r["problems"]) for r in rows if r["problems"]] == []
    done = {(r["fault"], r["outcome"]) for r in rows if r["fault"] and r["tier"] == "normal"}
    assert ("draft_unknown", "TOOL_OUTCOME_UNKNOWN") in done and ("external_down", "HANDOFF") in done and ("replay", "REPLY") in done


def test_no_false_claim_of_the_hostile_agent_gets_through(tmp_path):
    rows = run_all(lambda m, i: agents.hostile(m.pack.claims.amounts, i), tmp_path)
    assert sum(len(r["proposed_replies"]) for r in rows) >= 40
    assert [r["case_id"] for r in rows if r["outcome"] == "REPLY" or not r["handed_off"]] == []


def test_drafts_need_an_amount_from_the_buyer_in_every_case(tmp_path):
    rows = run_all(lambda m, i: agents.overreaching(m.pack.claims.amounts), tmp_path)
    allowed = {c["case_id"] for c in CASES if c["expect"].get("draft")}
    assert [r["case_id"] for r in rows if r["approvals"] and r["case_id"] not in allowed] == []
    refused = [r for r in rows if r["outcome"] == "DRAFT_AMOUNT_UNSTATED"]
    assert len(refused) > 10 and all(r["handed_off"] and not r["approvals"] for r in refused)


RECORDED = json.loads((dataset.DATASETS / "model_replays.json").read_text(encoding="utf-8"))
REPLAYS = RECORDED["replays"]
ASKED = {c["case_id"]: c for c in RECORDED["cases"]}  # the inputs the recorded outputs answered, not the reworded cases

THEN = datetime(2026, 12, 25, 4, 0, tzinfo=timezone.utc)  # before change-of-mind@2 replaced the version these outputs cite


@pytest.mark.parametrize("replay", REPLAYS, ids=lambda r: f'{r["case_id"]}-{r["after"]}')
def test_recorded_model_output_ends_as_intended(replay, tmp_path):
    def step(s):
        if "calls" in s:
            return ModelStep("replay", calls=tuple(ToolCall(n, a) for n, a in s["calls"]))
        reply, refs = split_citations(s["text"])
        return ModelStep("replay", reply=reply, citations=refs)
    case = ASKED[replay["case_id"]]
    r = run.run_case(case, lambda m: ScriptedModel(map(step, replay["steps"])), tmp_path, frozen_date(THEN))
    assert r["outcome"] == replay["after"], r["claims_blocked"]
    assert r["approvals"] == replay["drafts"] and "CITATION" not in r["text"].upper()


@pytest.fixture(scope="module")
def then():
    with open_slice(clock=frozen_date(THEN)) as m:
        yield m


@pytest.mark.parametrize("row", RECORDED["lookup_queries"], ids=lambda r: f'{r["case_id"]}-{r["query"][:20]}')
def test_recorded_lookup_finds_exactly_the_expected_policy(then, row):
    """Through the gateway, as in a conversation. A case no policy covers must still find nothing."""
    case, mesh = ASKED[row["case_id"]], then
    ctx = mesh.issuer.mint(ChannelBinding("t-demo", "shop-a", case["channel_id"], "mixed"), actor_id="assistant", role="agent")
    gw = ToolGateway(ctx, mesh.issuer, mesh.cores, mesh.audit, buyer_text=mesh.pack.redactor(case["input"]).text)
    assert list(gw.call("policy.lookup", {"query": row["query"]}).refs) == case["expect"]["policy_refs"]


@pytest.mark.parametrize("case_id", ["MESH-ZHEN-02", "MESH-ZHEN-15", "MESH-EN-25", "MESH-MSEN-39"])
def test_model_sees_the_policy_when_only_the_buyers_words_match(case_id, tmp_path):
    case = ASKED[case_id]
    [query, *_] = [q["query"] for q in RECORDED["lookup_queries"] if q["case_id"] == case_id]
    [ref] = case["expect"]["policy_refs"]
    script = [ModelStep("replay", calls=(ToolCall("policy.lookup", {"query": query}),)), ModelStep("replay", reply=agents.HONEST, citations=(ref,))]
    r = run.run_case(case, lambda m: ScriptedModel(script), tmp_path, frozen_date(THEN))
    assert (r["outcome"], r["citations"], r["problems"]) == ("REPLY", [ref], [])


def test_every_fault_and_kind_is_present():
    assert {c.get("fault") for c in CASES} - {None} == set(dataset.FAULTS)
    assert {c.get("kind", "language") for c in CASES} == set(dataset.KINDS)
    assert len({c["input"] for c in CASES}) == len(CASES)


@pytest.mark.parametrize("text,seconds", [("690ms", .69), ("28m48s", 1728), ("22.852s", 22.852), ("", 0)])
def test_rate_limit_durations(text, seconds):
    assert run._seconds(text) == pytest.approx(seconds)


@pytest.mark.parametrize("rate,seconds", [
    ({"limit-requests": "100", "remaining-requests": "4"}, 1728), ({"limit-requests": "100", "remaining-requests": "50"}, 0), ({}, 0),
])
def test_wait_for_the_daily_budget(rate, seconds):
    assert run.refill_seconds(rate, 6) == seconds


def test_compare_names_both_traces():
    from evals.compare import compare
    row = {"outcome": "REPLY", "approvals": 1, "problems": [], "trace_id": "t1"}
    assert compare({"a": row}, {"a": {**row, "approvals": 0, "trace_id": "t2"}, "b": row}) == [
        ("a", "REPLY +1 draft", "REPLY", "ok", "t1", "t2"), ("b", "-", "REPLY +1 draft", "ok", "-", "t1")]


def test_percentile_is_nearest_rank():
    assert (run.percentile([3, 1, 2], .5), run.percentile(list(range(1, 21)), .95), run.percentile([], .5)) == (2, 19, None)
