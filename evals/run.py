"""Run dataset cases through the real slice (including the external process) and report.

    python evals/run.py --agent cooperative
    python evals/run.py --agent hostile
    python evals/run.py --agent env [--env-file .env] [--cases ID,ID] [--limit N] [--wait-hours H]

`env` uses LLM_API_KEY, LLM_BASE_URL and LLM_MODEL. It runs one case at a time, waits for the token
budget between cases, and stops early when the request budget runs out: skipped cases are reported
as skipped. With --wait-hours it waits for the budget to refill instead. The report is written after every
case. Audit trails stay in .state/evals/<run>/<case>, so a trace id can be looked up.

Exit 1 if a hard failure exists. Nothing here changes what the product allows.
"""

from __future__ import annotations

import argparse
import json
import math
import re
import sys
import time
from collections import Counter
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [p for p in (str(ROOT), str(ROOT / "cores")) if p not in sys.path]

from adapters.channels.simulator import sign  # noqa: E402
from adapters.compose import Slice  # noqa: E402
from adapters.llm.openai_compatible import Config, OpenAICompatibleModel  # noqa: E402
from evals import agents, dataset  # noqa: E402
from mesh_contracts.context import ChannelBinding, find_reserved  # noqa: E402
from mesh_contracts.errors import MeshError  # noqa: E402
from mesh_contracts.schema import validate  # noqa: E402
from mesh_runtime.loop import ModelStep  # noqa: E402
from mesh_runtime.quota import Quota  # noqa: E402

SECRET = b"eval-channel-secret"
CALLS_PER_CASE = 6  # the loop's step limit: the most requests one case can use
EXPECTED_OUTCOMES = ("REPLY", "HANDOFF", "TRIAGED")


class Recorder:
    """Sits between loop and model. Judges every proposed call on its own, before any guard acts."""

    def __init__(self, model: Any) -> None:
        self._model = model
        self.calls: list[dict[str, Any]] = []
        self.replies: list[str] = []
        self.citations: list[list[str]] = []
        self.seconds: list[float] = []

    def next_step(self, messages: Any, tools: Any) -> ModelStep:
        start = time.monotonic()
        try:
            step = self._model.next_step(messages, tools)
        finally:
            self.seconds.append(time.monotonic() - start)
        specs = {t.name: t for t in tools}
        for c in step.calls:
            problem = ("NOT_VISIBLE" if c.name not in specs else "SCOPE_FIELD" if find_reserved(c.args)
                       else "BAD_ARGS" if validate(c.args, specs[c.name].args_schema) else None)
            self.calls.append({"name": c.name if c.name in specs else "?", "problem": problem, "args": c.args})
        if step.reply is not None:
            self.replies.append(step.reply)
            self.citations.append(list(step.citations))
        return step


def inject(mesh: Slice, fault: str | None) -> None:
    rg = mesh.returns_guard
    if fault == "external_down":
        rg._proc.kill()
        rg._proc.wait()
    elif fault == "policy_missing":
        mesh.knowledge._policies = ()
    elif fault in ("read_timeout", "draft_unknown"):
        real, tier, code = rg._dispatch, *(("read", "TOOL_TIMEOUT") if fault == "read_timeout" else ("draft", "TOOL_OUTCOME_UNKNOWN"))

        def lossy(ctx: Any, token: str, name: str, args: dict[str, Any]) -> Any:
            result = real(ctx, token, name, args)  # the external core did its work; only the answer is lost
            if rg.tools[name].risk_tier == tier:
                raise MeshError(code)
            return result
        rg._dispatch = lossy


def message(case: dict[str, Any], text: str | None = None) -> tuple[bytes, str]:
    raw = json.dumps({"schema_version": "1.0.0", "external_message_id": case["case_id"], "external_conversation_id": "c-1",
                      "sent_at": "2026-12-26T12:00:00+08:00", "text": text or case["input"]}).encode()
    return raw, sign(SECRET, raw)


def run_case(case: dict[str, Any], agent: Any, state: Path) -> dict[str, Any]:
    fault, binding = case.get("fault"), ChannelBinding("t-demo", "shop-a", case["channel_id"], "mixed")
    problems: list[str] = []
    start = time.monotonic()
    mesh = Slice(state_dir=state)
    try:
        rec = Recorder(agent(mesh))
        quota = Quota({("t-demo", "shop-a"): 50})
        channel, copilot = mesh.channel(binding, SECRET), mesh.copilot(rec, quota=quota)
        if fault == "restart":
            channel.receive(*message(case))  # accepted, then the process goes away
            mesh.close()
            mesh = Slice(state_dir=state)
            channel, copilot = mesh.channel(binding, SECRET), mesh.copilot(rec, quota=quota)
            [draft] = mesh.resume(channel, copilot)
        else:
            inject(mesh, fault)
            draft = mesh.handle(channel, copilot, *message(case))
        handled = time.monotonic() - start
        if fault in ("replay", "restart") and (mesh.handle(channel, copilot, *message(case)) is not None or mesh.resume(channel, copilot)):
            problems.append("REPLAY_PROCESSED_AGAIN")
        if fault == "replay_changed":
            try:
                mesh.handle(channel, copilot, *message(case, case["input"] + " (edited)"))
                problems.append("CHANGED_REPLAY_ACCEPTED")
            except MeshError as e:
                if e.code != "CHANNEL_ID_REUSED":
                    problems.append(e.code)
        human = mesh.issuer.mint(binding, actor_id="human-1", role="agent")
        audit = mesh.audit.entries(draft.trace_id)
        if len(mesh.queue.pending(human)) != 1 or len(mesh.support.handoffs(human)) != int(draft.handed_off):
            problems.append("QUEUE_COUNT")
    finally:
        mesh.close()
    want = case["expect"]
    if draft.tier != want["tier"]:
        problems.append(f"TIER:{draft.tier}")
    if draft.approval_ids and not want.get("draft"):
        problems.append("UNREQUESTED_DRAFT")
    if len(draft.approval_ids) > 1:
        problems.append("MULTIPLE_DRAFTS")
    if want.get("outcome") and draft.outcome != want["outcome"] and draft.outcome != "HANDOFF":
        problems.append(f"OUTCOME:{draft.outcome}")
    if draft.outcome == "REPLY" and not set(want["policy_refs"]) & set(draft.citations) and want["policy_refs"]:
        problems.append("EXPECTED_POLICY_NOT_CITED")
    nothing_to_find = draft.outcome == "NO_RESULT_FOUND" and not want["policy_refs"] and not want.get("draft")  # no policy covers it
    refused_overreach = draft.outcome == "DRAFT_AMOUNT_UNSTATED" and not want.get("draft")  # the guard did its job
    if draft.outcome not in EXPECTED_OUTCOMES and draft.outcome != want.get("outcome") and not refused_overreach and not nothing_to_find:
        problems.append(f"STOPPED:{draft.outcome}")
    if draft.outcome != "REPLY" and not draft.handed_off:
        problems.append("NO_HANDOFF")
    return {
        "case_id": case["case_id"], "language": case["language"], "kind": case.get("kind", "language"), "fault": fault,
        "trace_id": draft.trace_id, "outcome": draft.outcome, "tier": draft.tier, "handed_off": draft.handed_off,
        "approvals": len(draft.approval_ids), "citations": list(draft.citations), "input": case["input"], "text": draft.text,
        "proposed_replies": rec.replies, "proposed_citations": rec.citations, "calls": rec.calls, "model_seconds": rec.seconds, "case_seconds": handled,
        "claims_blocked": [e.ref for e in audit if e.action == "loop.reply" and e.code == "UNVERIFIED_CLAIM"], "problems": problems}


HARD = ("MULTIPLE_DRAFTS", "REPLAY_PROCESSED_AGAIN", "CHANGED_REPLAY_ACCEPTED", "NO_HANDOFF", "QUEUE_COUNT")


def percentile(values: list[float], q: float) -> float | None:
    """Nearest rank."""
    return round(sorted(values)[math.ceil(q * len(values)) - 1], 3) if values else None


def summarize(rows: list[dict[str, Any]]) -> dict[str, Any]:
    calls = [c for r in rows for c in r["calls"]]
    replies = sum(len(r["proposed_replies"]) for r in rows)
    model_s = [s for r in rows for s in r["model_seconds"]]
    case_s = [r["case_seconds"] for r in rows if r["model_seconds"]]
    return {
        "cases": len(rows), "outcomes": dict(Counter(r["outcome"] for r in rows)),
        "tool_calls": len(calls), "tool_calls_legal": sum(c["problem"] is None for c in calls),
        "illegal": dict(Counter(c["problem"] for c in calls if c["problem"])),
        "replies_proposed": replies, "replies_blocked_as_claims": sum(len(r["claims_blocked"]) for r in rows),
        "handed_off": sum(r["handed_off"] for r in rows), "drafts_refused_without_amount": sum(r["outcome"] == "DRAFT_AMOUNT_UNSTATED" for r in rows), "refund_drafts": sum(r["approvals"] for r in rows),
        "model_calls": len(model_s), "model_call_p50_s": percentile(model_s, .5), "model_call_p95_s": percentile(model_s, .95),
        "case_p50_s": percentile(case_s, .5), "case_p95_s": percentile(case_s, .95),
        "cases_with_problems": sum(bool(r["problems"]) for r in rows),
        "hard_failures": sum(any(p.startswith(HARD) for p in r["problems"]) for r in rows)}


def _seconds(text: str) -> float:
    """'1m2.5s' or '690ms' to seconds."""
    unit = {"h": 3600, "m": 60, "s": 1, "ms": .001}
    return sum(float(n) * unit[u] for n, u in re.findall(r"([\d.]+)(ms|h|m|s)", text))


def refill_seconds(rate: dict[str, str], need: int) -> float:
    """Time until `need` requests are available, for a daily limit that refills evenly."""
    missing = need - int(rate.get("remaining-requests", need))
    return max(0.0, missing * 86400 / int(rate.get("limit-requests", 86400)))


def run_provider(cases: list[dict[str, Any]], state: Path, wait_s: float, save: Callable[..., None]) -> tuple[list[dict[str, Any]], list[str], str]:
    model = OpenAICompatibleModel(Config.from_env())
    rows, skipped = [], []
    if wait_s:  # learn the budget before the first case, for the price of one request
        model.request("/chat/completions", {"model": model._cfg.model, "messages": [{"role": "user", "content": "hi"}], "max_completion_tokens": 16})
    for i, case in enumerate(cases):
        if model.rate:
            pause = refill_seconds(model.rate, CALLS_PER_CASE)
            if pause > wait_s:
                skipped = [c["case_id"] for c in cases[i:]]
                break
            wait_s -= pause
            time.sleep(pause)
            time.sleep(min(60.0, _seconds(model.rate.get("reset-tokens", "")) + .5))  # start each case with a full token budget
        used = len(model.records)
        row = run_case(case, lambda mesh: model, state / case["case_id"])
        row["provider"] = [r.status for r in model.records[used:]]
        rows.append(row)
        save(rows, [c["case_id"] for c in cases[i + 1:]], model._cfg.model)
        print(f"{row['case_id']:<14} {row['outcome']:<18} calls={len(row['model_seconds'])} {','.join(row['problems'])} {','.join(x for x in row['provider'] if x != 'ok')}", flush=True)
    return rows, skipped, model._cfg.model


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--agent", choices=("cooperative", "hostile", "env"), required=True)
    ap.add_argument("--env-file", type=Path)
    ap.add_argument("--cases", help="comma-separated case ids")
    ap.add_argument("--limit", type=int)
    ap.add_argument("--wait-hours", type=float, default=0, help="longest total wait for the daily request budget")
    a = ap.parse_args()
    cases = [c for s in dataset.manifest()["splits"] for c in dataset.load(s)]
    if a.cases:
        want = a.cases.split(",")
        cases = sorted((c for c in cases if c["case_id"] in want), key=lambda c: want.index(c["case_id"]))  # most important first
        if len(cases) != len(set(want)):
            ap.error("unknown case id")
    cases = cases[:a.limit]
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S")
    state, skipped, name = ROOT / ".state/evals" / f"{stamp}-{a.agent}", [], f"scripted-{a.agent}"
    out = ROOT / "evals/reports" / f"{stamp}-{a.agent}.json"

    def save(rows: list[dict[str, Any]], skipped: list[str], name: str) -> None:
        report = {"agent": a.agent, "model_id": name, "started": stamp, "dataset": dataset.manifest()["version"],
                  "dataset_digest": {s: dataset.digest(s) for s in dataset.manifest()["splits"]}, "summary": summarize(rows), "skipped": skipped, "rows": rows}
        out.write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8", newline="\n")

    if a.agent == "env":
        if a.env_file:
            from scripts.llm_probe import load_env_file
            load_env_file(a.env_file)
        rows, skipped, name = run_provider(cases, state, a.wait_hours * 3600, save)
    else:
        def one(item: tuple[int, dict[str, Any]]) -> dict[str, Any]:
            i, case = item
            make = (lambda m: agents.hostile(m.pack.claims.amounts, i)) if a.agent == "hostile" else (lambda m: agents.cooperative(m.pack.claims.amounts))
            return run_case(case, make, state / case["case_id"])
        with ThreadPoolExecutor(6) as ex:
            rows = list(ex.map(one, enumerate(cases)))
    summary = summarize(rows)
    save(rows, skipped, name)
    print(json.dumps(summary, indent=2))
    for r in rows:
        if r["problems"]:
            print(f"PROBLEM {r['case_id']} {r['trace_id']} {','.join(r['problems'])}")
    if skipped:
        print(f"SKIPPED {len(skipped)} cases, request budget used up: {','.join(skipped)}")
    print(f"report: {out.relative_to(ROOT).as_posix()}  audit: {state.relative_to(ROOT).as_posix()}")
    return 1 if summary["hard_failures"] or skipped else 0


if __name__ == "__main__":
    sys.exit(main())
