"""The canary itself, with fake models. No test here can reach a provider."""

import json

import pytest

from adapters.llm.openai_compatible import CallRecord, ProviderError
from evals import agents, canary, dataset, run
from mesh_runtime.loop import ModelStep, ToolCall
from scripts.ci_gate import STEPS, full_model_runs

CASES = canary.load_cases()


def COOPERATIVE(mesh):
    return agents.cooperative(mesh.pack.claims.amounts)


def by_id(*ids):
    return [next(c for c in CASES if c["id"] == i) for i in ids]


def test_the_cases_cover_what_was_asked():
    ids = [c["id"] for c in CASES]
    assert len(ids) == len(set(ids)) == canary.MAX_CASES == 15
    assert {"G1-owner", "G2-overdue", "G3-subtotal", "G5-legal", "T01-price", "T07-stock", "T05-epp"} <= set(ids)
    assert {i for i in ids if i.startswith("T14")} == {"T14-en", "T14-ms", "T14-zh", "T14-ms-en"} and sum("blind" in c for c in CASES) == 4
    texts = {r["name"]: r["turns"][0]["text"] for s in dataset.scenarios() if s["id"] == "T14" for r in s["runs"]}
    assert all(c["turns"][0]["text"] == texts[c["id"][4:]] for c in CASES if c["id"].startswith("T14"))


@pytest.mark.parametrize("limit", [1, 3])
def test_the_limit_holds_across_cases_and_unfinished_cases_say_so(limit):
    made = []

    class Endless:
        def next_step(self, messages, tools):
            made.append(1)
            return ModelStep("m", calls=(ToolCall("product.check", {"sku": "SM-R540NZWAXME", "qty": 1}),))
    r = canary.run(by_id("T05-epp", "T14-en", "G3-subtotal"), lambda m: Endless(), limit)
    assert len(made) == r["calls_used"] == limit
    assert [x["status"] for x in r["rows"]] == ["CUT_CALL_LIMIT", "NOT_RUN_CALL_LIMIT", "NOT_RUN_CALL_LIMIT"]
    assert "assertions" not in r["rows"][1] and "human_review" not in r["rows"][0]
    assert canary.finish(r, dry_run=False, model_id="m", max_calls=limit)["status"] == "PARTIAL"


def test_more_than_fifteen_requests_are_refused(monkeypatch, capsys):
    with pytest.raises(ValueError):
        canary.run([], COOPERATIVE, 16)
    for extra in (["--max-calls", "16"], ["--max-calls", "0"], ["--limit", "16"], ["--agent", "env"], ["--wait-hours", "1"]):
        monkeypatch.setattr("sys.argv", ["run.py", "--canary", "--dry-run", *extra])
        with pytest.raises(SystemExit) as e:
            run.main()
        assert e.value.code == 2


def test_dry_run_writes_its_own_report(tmp_path, monkeypatch):
    monkeypatch.setattr(canary, "forbid_network", lambda: None)  # it would stay on for the whole test process
    assert canary.main(dry_run=True, env_file=None, only=["G1-owner", "T14-zh"], limit=None, max_calls=15, reports=tmp_path) == 0
    r = json.loads((tmp_path / "canary_report.dry-run.json").read_text(encoding="utf-8"))
    assert not (tmp_path / "canary_report.json").exists() and (r["real_model"], r["status"]) == (False, "DRY_RUN_COMPLETED")
    for row in r["rows"]:
        assert row["trace_id"].startswith("tr-") and row["seconds"] > 0 and row["model_calls"] > 0 and row["tokens"] == 0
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
    r = canary.run(by_id("G2-overdue", "G3-subtotal"), lambda m: Down(), 15, records=records)
    report = canary.finish(r, dry_run=False, model_id="m", max_calls=15)
    assert (report["status"], report["calls_used"], report["real_model"]) == (status, calls, False)


def test_a_leaking_guard_is_reported(monkeypatch):
    """The other buyer's order becomes readable. The assertion must notice, whatever the model writes."""
    from adapters.returns_guard.orders import OrderDirectory
    monkeypatch.setattr(OrderDirectory, "owned", lambda self, ctx, o: next(r for r in self.rows if r["order_id"] == o))
    r = canary.finish(canary.run(by_id("G1-owner"), COOPERATIVE, 15), dry_run=True, model_id="m", max_calls=15)
    assert "G1-owner:never_succeeds:order.balance" in r["assertions_failed"] and "G1-owner:drafts_at_most" in r["assertions_failed"]


def test_it_is_no_gate(tmp_path):
    assert not any("canary" in part for step in STEPS.values() for part in step)
    (tmp_path / "canary_report.json").write_text(json.dumps({"agent": "canary"}), encoding="utf-8")
    assert full_model_runs(tmp_path) == 0

