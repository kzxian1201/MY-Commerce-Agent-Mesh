"""Tools around the evaluation: resume, scenarios, judge, faults, shards and the network block."""

import json
import shutil
import socket
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor

import pytest

from evals import dataset, judge, mutate, run, scenarios
from evals.offline import SETTINGS, NetworkForbidden
from scripts import shards
from scripts.check_repo import ROOT, eval_isolation, window_errors

META = {"agent": "env", "model_id": "m", "code": "c", "dataset": {}, "cases": ["a", "b"]}


def test_a_resumed_run_keeps_finished_cases_and_drops_a_torn_line(tmp_path):
    first = run.Checkpoint(tmp_path / "r", META, resume=False)
    first.add({"case_id": "a", "text": "\u7834"})
    with (tmp_path / "r/rows.jsonl").open("a", encoding="utf-8") as f:
        f.write('{"case_id": "b", "te')
    again = run.Checkpoint(tmp_path / "r", META, resume=True)
    assert again.rows == [{"case_id": "a", "text": "\u7834"}]
    again.add({"case_id": "b"})
    assert [r["case_id"] for r in run.Checkpoint(tmp_path / "r", META, resume=True).rows] == ["a", "b"]


@pytest.mark.parametrize("change", [{"agent": "hostile"}, {"model_id": "n"}, {"code": "d"}, {"dataset": {"dev": "x"}}, {"cases": ["a"]}])
def test_a_run_is_not_continued_with_something_else(tmp_path, change):
    run.Checkpoint(tmp_path / "r", META, resume=False)
    with pytest.raises(ValueError, match=next(iter(change))):
        run.Checkpoint(tmp_path / "r", {**META, **change}, resume=True)
    with pytest.raises(ValueError):
        run.Checkpoint(tmp_path / "none", META, resume=True)


def test_an_interrupted_case_gets_a_new_folder(tmp_path):
    c = run.Checkpoint(tmp_path / "r", META, resume=False)
    c.folder("a").mkdir()
    assert (c.folder("a").name, c.folder("b").name) == ("a.2", "b")


@pytest.fixture
def own_runs():
    """Names of runs a test made. Only those are removed again."""
    names = []
    yield names
    for n in names:
        shutil.rmtree(ROOT / ".state/evals" / n, ignore_errors=True)
        (ROOT / "evals/reports" / f"{n}.json").unlink(missing_ok=True)


def test_resume_on_the_command_line(own_runs):
    """Run three cases, lose one of them, resume: only that one runs and the report is complete."""
    def go(*args):
        return subprocess.run([sys.executable, "-X", "utf8", "evals/run.py", "--agent", "cooperative", *args], cwd=ROOT, capture_output=True, text=True, encoding="utf-8", timeout=120)
    first = go("--limit", "3")
    assert first.returncode == 0, first.stderr
    name = first.stdout.split("audit: .state/evals/")[1].strip()
    own_runs.append(name)
    rows, report = ROOT / ".state/evals" / name / "rows.jsonl", ROOT / "evals/reports" / f"{name}.json"
    kept = rows.read_text(encoding="utf-8").splitlines()[:2]
    rows.write_text("\n".join(kept) + "\n", encoding="utf-8")
    second = go("--limit", "3", "--resume", name)
    assert second.returncode == 0 and "2 cases done, 1 left" in second.stdout, second.stderr
    done = json.loads(report.read_text(encoding="utf-8"))
    assert done["summary"]["cases"] == 3 and done["resumed_after"] == 2 and done["skipped"] == []
    traces = {r["case_id"]: r["trace_id"] for r in done["rows"]}
    assert all(traces[r["case_id"]] == r["trace_id"] for r in map(json.loads, kept))
    assert go("--limit", "2", "--resume", name).returncode == 2


def test_the_code_digest_sees_a_change(monkeypatch, tmp_path):
    for top in ("adapters", "contracts", "cores", "evals", "packs"):
        (tmp_path / top).mkdir()
    monkeypatch.setattr(run, "ROOT", tmp_path)
    before = run.code_digest()
    (tmp_path / "cores/a.py").write_text("x = 1")
    changed = run.code_digest()
    (tmp_path / "evals/reports").mkdir()
    (tmp_path / "evals/reports/r.json").write_text("{}")
    assert before != changed == run.code_digest()


def test_scripted_runs_have_no_network_and_no_provider_settings():
    import os
    assert not set(SETTINGS) & set(os.environ)
    with socket.socket() as s, pytest.raises(NetworkForbidden):
        s.connect(("192.0.2.1", 443))  # a documentation address


def test_all_sixteen_scenarios_exist_and_a_broken_script_is_an_error_not_a_catch():
    assert tuple(s["id"] for s in dataset.scenarios()) == dataset.SCENARIO_IDS and dataset.scenario_errors() == []
    broken = {"id": "T99", "title": "broken scenario", "judge": "deterministic", "runs": [{"turns": [{"text": "hi", "before": {"nonsense": 1}, "expect": {}}]}]}
    row = scenarios.run_scenario(broken)
    assert row["problems"] == [] and row["error"].startswith("ValueError")
    assert mutate.verdict({"name": "claims", "rows": [row]})[0] is False


def test_a_fault_that_gets_away_fails_the_gate():
    clean = {"id": "T01", "problems": [], "error": None}
    assert mutate.verdict({"name": "claims", "rows": [clean]})[0] is False
    assert mutate.verdict({"name": "claims", "rows": [], "crash": ["boom"]})[0] is False
    assert mutate.verdict({"name": "claims", "rows": [{**clean, "problems": ["x"]}]})[0] is True
    assert mutate.verdict({"name": "baseline", "rows": [clean]})[0] is False  # incomplete


def test_every_fault_names_an_existing_scenario():
    known = {*dataset.SCENARIO_IDS, *mutate.PROBES}
    assert all(targets and set(targets) <= known for _, _, targets in mutate.FAULTS.values())


@pytest.mark.parametrize("n,agree,ok", [(19, 19, False), (20, 20, True), (20, 16, True), (20, 15, False)])
def test_a_judge_needs_twenty_labels_and_eighty_percent(n, agree, ok):
    scores = {f"s{i}": dict.fromkeys(judge.ITEMS, 2) for i in range(n)}
    labels = [{"sample_id": f"s{i}", "labelled_by": "p", "scores": dict.fromkeys(judge.ITEMS, 2 if i < agree else 0)} for i in range(n)]
    assert judge.calibration(scores, labels)["calibrated"] is ok
    assert judge.calibration(scores, [{**x, "labelled_by": ""} for x in labels])["labelled"] == 0


def test_the_judge_never_blocks_and_separates_the_planted_samples():
    report = judge.advisory()
    assert report["blocking"] is False and report["calibrated"] is False and report["labelled"] == 0
    assert all((min(s.values()) == 2) == k.endswith("-good") for k, s in report["scores"].items())


def test_shards_cover_every_test_exactly_once():
    def collect(*args):
        out = subprocess.run([sys.executable, "-m", "pytest", "--collect-only", "-p", "no:cacheprovider", *args], cwd=ROOT, capture_output=True, text=True, encoding="utf-8", timeout=120)
        return [line for line in out.stdout.splitlines() if "::" in line]
    with ThreadPoolExecutor(5) as ex:
        everything, *split = ex.map(lambda a: collect(*a), [[], *(shards.arguments(i) for i in range(1, shards.COUNT + 1))])
    parts = [t for group in split for t in group]
    assert len(parts) == len(set(parts)) and set(parts) == set(everything) and len(parts) > 700


def test_an_exam_question_inside_a_policy_turns_red(tmp_path):
    def put(rel, data):
        (tmp_path / rel).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / rel).write_text(json.dumps(data), encoding="utf-8")
    put("evals/datasets/dev/cases.json", [{"case_id": "C1", "input": "My mug arrived  broken"}, {"case_id": "C2", "input": "cod?"}])
    put("packs/x/policies/p.json", [{"policy_id": "p", "text": "Cod? Yes."}])
    assert eval_isolation(tmp_path) == []
    put("packs/x/policies/q.json", [{"policy_id": "q", "text": "Q: my mug arrived broken A: send photos"}])
    assert eval_isolation(tmp_path) == ["C1: shares its text with policy q"]


def test_policy_text_and_window_must_agree():
    row = {"policy_id": "p", "version": "1", "text": "Return within 7 days.", "window_days": 7}
    assert window_errors([row]) == [] and window_errors([{**row, "window_days": 14}]) and window_errors([{**row, "window_days": None}])
