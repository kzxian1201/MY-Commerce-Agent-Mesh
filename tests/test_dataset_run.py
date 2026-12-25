"""All dataset cases through the real slice with scripted agents. Plumbing and guards, not model quality."""

from concurrent.futures import ThreadPoolExecutor

import pytest

from evals import agents, dataset, run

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


def test_every_fault_and_kind_is_present():
    assert {c.get("fault") for c in CASES} - {None} == set(dataset.FAULTS)
    assert {c.get("kind", "language") for c in CASES} == set(dataset.KINDS)
    assert len({c["input"] for c in CASES}) == len(CASES)


@pytest.mark.parametrize("text,seconds", [("690ms", .69), ("28m48s", 1728), ("22.852s", 22.852), ("", 0)])
def test_rate_limit_durations(text, seconds):
    assert run._seconds(text) == pytest.approx(seconds)


def test_percentile_is_nearest_rank():
    assert (run.percentile([3, 1, 2], .5), run.percentile(list(range(1, 21)), .95), run.percentile([], .5)) == (2, 19, None)
