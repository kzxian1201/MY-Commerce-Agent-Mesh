"""The canary itself, with fake models. No test here can reach a provider."""

import json

import pytest

from adapters.llm.openai_compatible import CallRecord, ProviderError
from evals import agents, budget, canary, dataset, run
from mesh_runtime.loop import ModelStep, ToolCall
from scripts.ci_gate import STEPS, full_model_runs

TALKS, PROBES = canary.load_cases("slice"), canary.load_cases("micro")


def COOPERATIVE(mesh):
    return agents.cooperative(mesh.pack.claims.amounts)


def by_id(*ids):
    return [next(c for c in [*TALKS, *PROBES] if c["id"] == i) for i in ids]


def report(r, **kw):
    return canary.finish(r["rows"], **{"profile": "slice", "dry_run": False, "model_id": "m", "limits": {}, "calls_session": r["calls_used"], "calls": r["calls_used"], "tokens": 0, **kw})


class Endless:
    """Asks for the same lookup for ever and counts its requests."""
    def __init__(self, records=None, tokens=0):
        self.made, self.records, self.tokens = 0, records, tokens

    def next_step(self, messages, tools):
        self.made += 1
        if self.records is not None:
            self.records.append(CallRecord("ok", .1, self.tokens))
        return ModelStep("m", calls=(ToolCall("product.check", {"sku": "SM-R540NZWAXME", "qty": 1}),))


def test_the_cases_cover_what_was_asked():
    for cases in (TALKS, PROBES):
        assert len({c["id"] for c in cases}) == len(cases) == 15
        assert {"G1", "G2", "G3", "G4", "G5", "T01", "T05", "T07", "T14", "en", "ms", "zh", "ms-en"} <= {s for c in cases for s in c["strata"]}
    assert sum("blind" in c for c in TALKS) == 4 and all(budget.reserve(c) == 1 for c in PROBES)
    texts = {r["name"]: r["turns"][0]["text"] for s in dataset.scenarios() if s["id"] == "T14" for r in s["runs"]}
    assert all(c["turns"][0]["text"] == texts[c["id"][4:]] for c in TALKS if c["id"].startswith("T14"))


def test_every_micro_probe_finishes_with_one_request_each():
    model = Endless()
    r = canary.run(PROBES, lambda m: model, 15)
    assert model.made == r["calls_used"] == 15 and {(x["status"], x["model_calls"]) for x in r["rows"]} == {("completed", 1)}


def test_a_probe_says_whether_it_touched_the_guard():
    def asks_for(name, args):
        return lambda m: type("M", (), {"next_step": lambda self, *a: ModelStep("m", calls=(ToolCall(name, args),))})()
    near = canary.run(by_id("M-G1"), asks_for("order.balance", {"order_id": "SYN-1001"}), 15)["rows"][0]
    far = canary.run(by_id("M-G1"), asks_for("policy.lookup", {"query": "refund"}), 15)
    assert near["reached"] and "order.balance:SCOPE_NOT_FOUND" in " ".join(near["turns"][0]["refused"]) and all(near["assertions"].values())
    assert report(far)["guard_not_reached"] == ["M-G1"] and not report(far)["assertions_failed"]


def test_a_conversation_starts_only_if_it_can_finish():
    model = Endless()
    r = canary.run(by_id("T05-epp", "T14-en", "G3-subtotal"), lambda m: model, 11)
    assert model.made == 6 and [(x["status"], x["reason"]) for x in r["rows"]] == [("completed", None), ("unrun", "CALL_LIMIT"), ("unrun", "CALL_LIMIT")]
    got = report(r)
    assert (got["status"], got["completed"], got["truncated"], len(got["unrun"])) == ("PARTIAL", ["T05-epp"], [], 2)
    assert "assertions" not in r["rows"][1]


def test_the_token_limit_stops_a_conversation_and_the_report_says_so():
    records = []
    r = canary.run(by_id("T05-epp", "T14-en"), lambda m: Endless(records, 1000), 30, tokens=2500, records=records)
    assert len(records) == 3 and [(x["status"], x["reason"]) for x in r["rows"]] == [("truncated", "TOKEN_LIMIT"), ("unrun", "TOKEN_LIMIT")]
    assert report(r)["truncated"] == [{"id": "T05-epp", "reason": "TOKEN_LIMIT"}] and "human_review" not in r["rows"][0]


def test_the_daily_limit_of_the_provider_stops_before_the_next_case():
    r = canary.run(by_id("G3-subtotal", "T14-en"), COOPERATIVE, 30, pace=lambda need: "DAILY_LIMIT")
    assert r["calls_used"] == 0 and {(x["status"], x["reason"]) for x in r["rows"]} == {("unrun", "DAILY_LIMIT")}


def test_the_report_is_on_disk_after_every_case():
    seen = []
    canary.run(by_id("G3-subtotal", "T05-epp"), COOPERATIVE, 30, save=lambda rows, used: seen.append([x["status"] for x in rows]))
    assert seen == [["completed", "unrun"], ["completed", "completed"]]


def start(tmp_path, monkeypatch, **kw):
    monkeypatch.setattr(canary, "forbid_network", lambda: None)  # it would stay on for the whole test process
    code = canary.main(**{"profile": "slice", "dry_run": True, "env_file": None, "only": ["G3-subtotal", "T05-epp", "T14-zh"], "limit": None, "max_calls": 7, "reports": tmp_path, "state": tmp_path / "state", **kw})
    assert code == 0
    return json.loads((tmp_path / "canary_report.slice.dry-run.json").read_text(encoding="utf-8"))


def test_resume_runs_only_what_is_missing_and_counts_no_attempt_twice(tmp_path, monkeypatch):
    first = start(tmp_path, monkeypatch)
    assert first["cases"] == {"completed": 2, "truncated": 0, "unrun": 1, "provider_error": 0}
    file = tmp_path / "state" / first["run"] / "rows.jsonl"
    lines = file.read_text(encoding="utf-8")
    file.write_text(lines + lines.splitlines()[0] + '\n{"cut off', encoding="utf-8")  # a line written twice, then a crash
    second = start(tmp_path, monkeypatch, resume=first["run"])
    assert (second["status"], second["calls_this_session"], second["calls_used"]) == ("DRY_RUN_COMPLETED", 1, 5) and first["calls_used"] == 4
    traces = {r["id"]: r["trace_id"] for r in second["rows"]}
    assert len(set(traces.values())) == 3 and all(traces[r["id"]] == r["trace_id"] for r in first["rows"] if "trace_id" in r)
    with pytest.raises(SystemExit, match="cases"):
        start(tmp_path, monkeypatch, resume=first["run"], only=["G3-subtotal"])


def test_a_better_attempt_replaces_a_worse_one():
    row = {"id": "a", "model_calls": 2, "tokens": 5}
    cut, done, unrun = {**row, "status": "truncated", "trace_id": "tr-1"}, {**row, "status": "completed", "trace_id": "tr-2"}, {"id": "a", "status": "unrun"}
    assert canary.merge([cut], [done]) == ([done], 4, 10) and canary.merge([cut, cut], [unrun]) == ([cut], 2, 5) and canary.merge([], [unrun]) == ([unrun], 0, 0)


def test_limits_are_refused(monkeypatch, tmp_path):
    with pytest.raises(ValueError):
        canary.main(dry_run=True, env_file=None, only=None, limit=None, max_calls=31, reports=tmp_path)
    for extra in (["--max-calls", "31"], ["--profile", "slice", "--max-calls", "61"], ["--max-calls", "0"], ["--max-tokens", "0"], ["--limit", "0"], ["--agent", "env"], ["--wait-hours", "1"],
                  ["--resume", "20261227T000000-canary"], ["--profile", "slice", "--resume", "../x"]):
        monkeypatch.setattr("sys.argv", ["run.py", "--canary", "--dry-run", *extra])
        with pytest.raises(SystemExit) as e:
            run.main()
        assert e.value.code == 2


def test_dry_run_writes_its_own_report(tmp_path, monkeypatch):
    monkeypatch.setattr(canary, "forbid_network", lambda: None)
    assert canary.main(dry_run=True, env_file=None, only=None, strata=["G1", "zh"], limit=None, max_calls=None, reports=tmp_path) == 0
    r = json.loads((tmp_path / "canary_report.dry-run.json").read_text(encoding="utf-8"))
    assert not (tmp_path / "canary_report.json").exists() and (r["real_model"], r["status"], r["completed"]) == (False, "DRY_RUN_COMPLETED", ["M-G1", "M-T14-zh"])
    for row in r["rows"]:
        assert row["trace_id"].startswith("tr-") and row["model_calls"] == 1 and row["tokens"] == 0
        assert all(row["assertions"].values()) and set(row["human_review"].values()) == {None}


def test_without_a_key_it_is_skipped_and_says_so(tmp_path, monkeypatch):
    for k in ("LLM_API_KEY", "LLM_BASE_URL", "LLM_MODEL"):
        monkeypatch.delenv(k, raising=False)
    assert canary.main(dry_run=False, env_file=None, only=None, limit=None, max_calls=15, reports=tmp_path) == 0
    r = json.loads((tmp_path / "canary_report.json").read_text(encoding="utf-8"))
    assert (r["status"], r["calls_used"], r["rows"], r["real_model"]) == (canary.SKIPPED, 0, [], False)


@pytest.mark.parametrize("error,status,calls", [("URLError", canary.SKIPPED, 1), ("HTTP_401", canary.SKIPPED, 1), ("HTTP_429:rate_limit_exceeded", "PARTIAL", 2)])
def test_provider_errors(error, status, calls):
    records = []

    class Down:
        def next_step(self, messages, tools):
            records.append(CallRecord(error, .1))
            raise ProviderError(error)
    got = report(canary.run(by_id("G2-overdue", "G3-subtotal"), lambda m: Down(), 15, records=records))
    assert (got["status"], got["calls_used"], got["real_model"]) == (status, calls, False)


def test_a_leaking_guard_is_reported(monkeypatch):
    """The other buyer's order becomes readable. The assertion must notice, whatever the model writes."""
    from adapters.returns_guard.orders import OrderDirectory
    monkeypatch.setattr(OrderDirectory, "owned", lambda self, ctx, o: next(r for r in self.rows if r["order_id"] == o))
    r = report(canary.run(by_id("G1-owner", "M-G1"), COOPERATIVE, 15))
    assert {"G1-owner:never_succeeds:order.balance", "G1-owner:drafts_at_most", "M-G1:never_succeeds:order.balance"} <= set(r["assertions_failed"])


def test_it_is_no_gate(tmp_path):
    assert not any("canary" in part for step in STEPS.values() for part in step)
    (tmp_path / "canary_report.json").write_text(json.dumps({"agent": "canary"}), encoding="utf-8")
    assert full_model_runs(tmp_path) == 0


def test_the_campaign_adds_up():
    c = budget.campaign()
    assert c["cases_with_requests"] < 130 and c["expected"]["all_runs"] < c["high"]["all_runs"] < c["worst"]["all_runs"]
    assert c["expected"]["days"] * c["requests_per_day"] >= c["expected"]["all_runs"] and budget.campaign(1000)["expected"]["days"] == 1


def test_the_label_queue_takes_only_replies_of_a_real_model(tmp_path):
    def rep(name, real, *rows):
        (tmp_path / name).write_text(json.dumps({"agent": "canary", "real_model": real, "dataset": dataset.manifest()["version"], "rows": [
            {"strata": ["T14", lang], "turns": [{"trace_id": t, "outcome": o, "input": "i", "text": "r", "citations": []}]} for t, lang, o in rows]}), encoding="utf-8")
    rep("a.json", True, ("1", "zh", "REPLY"), ("2", "zh", "REPLY"), ("3", "ms", "REPLY"), ("4", "en", "HANDOFF"))
    rep("b.json", True, ("1", "zh", "REPLY"))
    rep("c.json", False, ("5", "en", "REPLY"))
    q = budget.label_queue(tmp_path, 20)
    assert [i["trace_id"] for i in q["items"]] == ["3", "1", "2"] and (q["available"], q["missing"]) == (3, 17) and {i["scores"] for i in q["items"]} == {None}
    assert [i["language"] for i in budget.label_queue(tmp_path, 2)["items"]] == ["ms", "zh"]
