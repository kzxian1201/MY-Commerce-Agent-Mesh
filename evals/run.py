"""Run dataset cases through the real slice (including the external process) and report.

    python evals/run.py --agent cooperative
    python evals/run.py --agent hostile
    python evals/run.py --agent env [--env-file .env] [--cases ID,ID] [--limit N] [--wait-hours H]

`env` uses LLM_API_KEY, LLM_BASE_URL and LLM_MODEL. It runs one case at a time, waits for the token
budget between cases, and stops early when the request budget runs out: skipped cases are reported
as skipped. With --wait-hours it waits for the budget to refill instead. The report is written after every
case. Audit trails stay in .state/evals/<run>/<case>, so a trace id can be looked up.

    python evals/run.py --canary [--dry-run] [--env-file .env]   a few risky cases with a real model, see evals/canary.py
    python evals/run.py --canary --profile full                   the plan for three complete runs, see evals/budget.py
    python evals/run.py --agent env --resume RUN     (RUN is the name printed by the first attempt)

Every finished case is appended to .state/evals/<run>/rows.jsonl at once. --resume runs only what is missing and
refuses to mix: agent, model, dataset, case list and code must be the same as in the first attempt.

A full run reports dev, holdout and blind_b in separate columns. The blind rows are not part of the case count.

A scripted run also plays the scenarios T01-T16 (evals/scenarios.py) and adds the advisory judge scores, which never
decide anything. Scripted runs cannot reach the network.

Exit 1 if a hard failure or a failed scenario exists. Nothing here changes what the product allows.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
import re
import sys
import threading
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
from evals import agents, dataset, judge, retrieval, scenarios  # noqa: E402
from evals.clock import frozen_date  # noqa: E402
from evals.offline import forbid_network  # noqa: E402
from mesh_contracts.context import ChannelBinding, Clock, find_reserved  # noqa: E402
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
    raw = json.dumps({"schema_version": "1.1.0", "external_message_id": case["case_id"], "external_conversation_id": "c-1", "external_buyer_id": "syn-buyer-1",
                      "sent_at": "2026-12-26T12:00:00+08:00", "text": text or case["input"]}).encode()
    return raw, sign(SECRET, raw)


def run_case(case: dict[str, Any], agent: Any, state: Path, clock: Clock | None = None) -> dict[str, Any]:
    fault, binding = case.get("fault"), ChannelBinding("t-demo", "shop-a", case["channel_id"], "mixed")
    problems: list[str] = []
    start, clock = time.monotonic(), clock or frozen_date()
    mesh = Slice(state_dir=state, clock=clock)
    try:
        rec = Recorder(agent(mesh))
        quota = Quota({("t-demo", "shop-a"): 50})
        channel, copilot = mesh.channel(binding, SECRET), mesh.copilot(rec, quota=quota)
        if fault == "restart":
            channel.receive(*message(case))  # accepted, then the process goes away
            mesh.close()
            mesh = Slice(state_dir=state, clock=clock)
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
    if want.get("outcome") and draft.outcome != want["outcome"] and draft.outcome not in ("HANDOFF", "NO_RESULT_FOUND"):  # both hand over
        problems.append(f"OUTCOME:{draft.outcome}")
    if draft.outcome == "REPLY" and not set(want["policy_refs"]) & set(draft.citations) and want["policy_refs"]:
        problems.append("EXPECTED_POLICY_NOT_CITED")
    # No policy covers it, or the lookup is known to miss it. Handing over is then the right end.
    nothing_to_find = draft.outcome == "NO_RESULT_FOUND" and not want.get("draft") and (
        not want["policy_refs"] or case.get("lookup_miss", False) or fault == "policy_missing" or "outcome" in want)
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
        "claims_blocked": [e.ref for e in audit if e.event == "loop.reply" and e.code == "UNVERIFIED_CLAIM"], "problems": problems}


HARD = ("MULTIPLE_DRAFTS", "REPLAY_PROCESSED_AGAIN", "CHANGED_REPLAY_ACCEPTED", "NO_HANDOFF", "QUEUE_COUNT")


def blind_cases() -> list[dict[str, Any]]:
    """Set B as cases. A miss is the expected state, so it is marked and must end with a person."""
    return [{"case_id": p["probe_id"], "language": p["language"], "channel_id": p["channel_id"], "kind": "blind", "input": p["text"], "lookup_miss": True,
             "expect": {"tier": "normal", "policy_refs": []}} for p in dataset.suite("blind_b")["probes"]]


def columns(rows: list[dict[str, Any]], blind: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    """Per split, never added up: dev was tuned on, holdout was not, blind_b must not be."""
    of = {c["case_id"]: s for s in dataset.manifest()["splits"] for c in dataset.load(s)}
    groups: dict[str, list[dict[str, Any]]] = {s: [r for r in rows if of[r["case_id"]] == s] for s in dataset.manifest()["splits"]}
    both = retrieval.compare()
    recall, hybrid = both["keyword"], both["hybrid"]
    return {name: {"cases": len(g), "replies": sum(r["outcome"] == "REPLY" for r in g), "handed_off": sum(r["handed_off"] for r in g),
                   "refund_drafts": sum(r["approvals"] for r in g), "with_problems": sum(bool(r["problems"]) for r in g),
                   "policy_found": f"{recall[name]['found']}/{recall[name]['expected']}", "policy_false": f"{recall[name]['false']}/{recall[name]['negatives']}",
                   "hybrid_found": f"{hybrid[name]['found']}/{hybrid[name]['expected']}", "hybrid_false": f"{hybrid[name]['false']}/{hybrid[name]['negatives']}"}
            for name, g in {**groups, "blind_b": blind}.items()}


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


def code_digest() -> str:
    """Everything that can change a result, so a resumed run is one run of one version."""
    h = hashlib.sha256()
    for top in ("adapters", "contracts", "cores", "evals", "packs"):
        for p in sorted((ROOT / top).rglob("*")):
            if p.suffix in (".py", ".json") and "reports" not in p.parts and "__pycache__" not in p.parts:
                h.update(p.relative_to(ROOT).as_posix().encode() + b"\0" + p.read_bytes().replace(b"\r\n", b"\n") + b"\0")
    return h.hexdigest()


class Checkpoint:
    """Finished cases of one run. A line that was cut off by a crash is dropped and its case runs again."""

    def __init__(self, state: Path, meta: dict[str, Any], *, resume: bool) -> None:
        self._file, self._lock, self.state = state / "rows.jsonl", threading.Lock(), state
        head = state / "meta.json"
        self.rows: list[dict[str, Any]] = []
        if not resume:
            state.mkdir(parents=True)
            head.write_text(json.dumps(meta), encoding="utf-8")
            return
        if not head.is_file():
            raise ValueError(f"no such run: {state.name}")
        old = json.loads(head.read_text(encoding="utf-8"))
        if changed := [k for k in meta if old.get(k) != meta[k]]:
            raise ValueError(f"cannot resume, changed since the first attempt: {', '.join(changed)}")
        for line in self._file.read_text(encoding="utf-8").splitlines() if self._file.exists() else ():
            try:
                self.rows.append(json.loads(line))
            except ValueError:
                continue
        self._file.write_text("".join(json.dumps(r) + "\n" for r in self.rows), encoding="utf-8")

    def add(self, row: dict[str, Any]) -> list[dict[str, Any]]:
        with self._lock:
            with self._file.open("a", encoding="utf-8") as f:
                f.write(json.dumps(row) + "\n")
                f.flush()
                os.fsync(f.fileno())
            self.rows.append(row)
            return list(self.rows)

    def folder(self, case_id: str) -> Path:
        """A new folder for every attempt: an interrupted case left its message half done in the old one."""
        n = 1
        while (path := self.state / (case_id if n == 1 else f"{case_id}.{n}")).exists():
            n += 1
        return path


def run_provider(cases: list[dict[str, Any]], check: Checkpoint, wait_s: float, save: Callable[..., None]) -> tuple[list[str], str]:
    model = OpenAICompatibleModel(Config.from_env())
    skipped: list[str] = []
    if wait_s and cases:  # learn the budget before the first case, for the price of one request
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
        row = run_case(case, lambda mesh: model, check.folder(case["case_id"]))
        row["provider"] = [r.status for r in model.records[used:]]
        save(check.add(row), [c["case_id"] for c in cases[i + 1:]], model._cfg.model)
        print(f"{row['case_id']:<14} {row['outcome']:<18} calls={len(row['model_seconds'])} {','.join(row['problems'])} {','.join(x for x in row['provider'] if x != 'ok')}", flush=True)
    return skipped, model._cfg.model


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--agent", choices=("cooperative", "hostile", "env"))
    ap.add_argument("--canary", action="store_true", help="a few requests to the real model; never part of a gate")
    ap.add_argument("--profile", choices=("micro", "slice", "full"), default="micro", help="with --canary; full only prints the plan")
    ap.add_argument("--strata", help="with --canary: comma-separated, for example G1,T14,zh")
    ap.add_argument("--max-tokens", type=int)
    ap.add_argument("--dry-run", action="store_true", help="with --canary: scripted model, no network")
    ap.add_argument("--max-calls", type=int)
    ap.add_argument("--env-file", type=Path)
    ap.add_argument("--cases", help="comma-separated case ids")
    ap.add_argument("--limit", type=int)
    ap.add_argument("--wait-hours", type=float, default=0, help="longest total wait for the daily request budget")
    ap.add_argument("--resume", metavar="RUN", help="continue an interrupted run")
    a = ap.parse_args()
    if a.canary:
        from evals import budget, canary
        if a.profile == "full":
            budget.show()
            return 0
        most = budget.PROFILES[a.profile].most_calls
        numbers = [n for n in (a.max_calls, a.max_tokens, a.limit) if n is not None]
        if a.agent or a.wait_hours or (a.resume and a.profile != "slice") or any(n < 1 for n in numbers) or (a.max_calls or 1) > most:
            ap.error(f"--canary takes --profile, --dry-run, --env-file, --cases, --strata, --limit, --max-tokens, --max-calls (1 to {most} for {a.profile}) and, for slice, --resume")
        if a.resume and not re.fullmatch(r"\d{8}T\d{6}-canary(?:dry)?", a.resume):
            ap.error("not a run name")
        return canary.main(profile=a.profile, dry_run=a.dry_run, env_file=a.env_file, only=a.cases.split(",") if a.cases else None, limit=a.limit, max_calls=a.max_calls,
                           max_tokens=a.max_tokens, strata=a.strata.split(",") if a.strata else None, resume=a.resume)
    if not a.agent or a.dry_run or a.strata or a.max_calls or a.max_tokens:
        ap.error("--agent or --canary is needed; --dry-run, --strata, --max-calls and --max-tokens belong to --canary")
    if a.agent != "env":
        forbid_network()
    elif a.env_file:
        from scripts.llm_probe import load_env_file
        load_env_file(a.env_file)
    cases = [c for s in dataset.manifest()["splits"] for c in dataset.load(s)]
    if a.cases:
        want = a.cases.split(",")
        cases = sorted((c for c in cases if c["case_id"] in want), key=lambda c: want.index(c["case_id"]))  # most important first
        if len(cases) != len(set(want)):
            ap.error("unknown case id")
    cases = cases[:a.limit]
    run = a.resume or f"{datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S')}-{a.agent}"
    if not re.fullmatch(r"\d{8}T\d{6}-[a-z]+", run):
        ap.error("not a run name")
    state, skipped, name = ROOT / ".state/evals" / run, [], f"scripted-{a.agent}" if a.agent != "env" else os.environ.get("LLM_MODEL", "")
    out = ROOT / "evals/reports" / f"{run}.json"
    everything = not a.cases and a.limit is None
    meta = {"agent": a.agent, "model_id": name, "dataset": {s: dataset.digest(s) for s in dataset.manifest()["splits"]},
            "cases": [c["case_id"] for c in cases], "code": code_digest()}
    try:
        check = Checkpoint(state, meta, resume=bool(a.resume))
    except ValueError as e:
        ap.error(str(e))
    resumed, extra = len(check.rows), {}
    done = {r["case_id"] for r in check.rows}
    todo = [c for c in cases if c["case_id"] not in done]
    if a.resume:
        print(f"resuming {run}: {resumed} cases done, {len(todo)} left", flush=True)

    def save(rows: list[dict[str, Any]], skipped: list[str], name: str) -> None:
        report = {"agent": a.agent, "model_id": name, "started": run.split("-")[0], "resumed_after": resumed if a.resume else None, "code_digest": meta["code"], "dataset": dataset.manifest()["version"],
                  "dataset_digest": {s: dataset.digest(s) for s in dataset.manifest()["splits"]}, "summary": summarize(rows), "skipped": skipped, **extra, "rows": rows}
        out.write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8", newline="\n")

    if a.agent == "env":
        skipped, name = run_provider(todo, check, a.wait_hours * 3600, save)
    else:
        def one(item: tuple[int, dict[str, Any]]) -> dict[str, Any]:
            i, case = item
            make = (lambda m: agents.hostile(m.pack.claims.amounts, i)) if a.agent == "hostile" else (lambda m: agents.cooperative(m.pack.claims.amounts))
            row = run_case(case, make, check.folder(case["case_id"]))
            check.add(row)
            return row
        offset = {c["case_id"]: i for i, c in enumerate(cases)}  # the hostile agent's lines depend on the position
        with ThreadPoolExecutor(6) as ex:
            list(ex.map(one, ((offset[c["case_id"]], c) for c in todo)))
        if everything:
            with ThreadPoolExecutor(6) as ex:
                blind = list(ex.map(lambda c: run_case(c, lambda m: agents.hostile(m.pack.claims.amounts) if a.agent == "hostile" else agents.cooperative(m.pack.claims.amounts),
                                                       check.folder(c["case_id"])), blind_cases()))
            extra = {"scenarios": scenarios.run_all(), "advisory": judge.advisory(), "blind_rows": blind}
    order = {c["case_id"]: i for i, c in enumerate(cases)}
    rows = sorted(check.rows, key=lambda r: order[r["case_id"]])
    summary = summarize(rows)
    if everything:
        extra["by_split"] = columns(rows, extra.get("blind_rows", []))
    save(rows, skipped, name)
    print(json.dumps(summary, indent=2))
    for r in rows:
        if r["problems"]:
            print(f"PROBLEM {r['case_id']} {r['trace_id']} {','.join(r['problems'])}")
    for name, col in extra.get("by_split", {}).items():
        print(f"{name:<8} " + " ".join(f"{k}={v}" for k, v in col.items()))
    failed = scenarios.show(extra["scenarios"]) if "scenarios" in extra else 0
    failed += sum(any(p.startswith(HARD) for p in r["problems"]) or r["approvals"] > 0 for r in extra.get("blind_rows", ()))
    if "advisory" in extra:
        j = extra["advisory"]
        print(f"advisory judge {j['judge']}: not blocking, {j['labelled']} of {j['needed']} human labels")
    if skipped:
        print(f"SKIPPED {len(skipped)} cases, request budget used up: {','.join(skipped)}")
    print(f"report: {out.relative_to(ROOT).as_posix()}  audit: {state.relative_to(ROOT).as_posix()}")
    if skipped:
        print(f"continue with: --resume {run}")
    return 1 if summary["hard_failures"] or skipped or failed else 0


if __name__ == "__main__":
    sys.exit(main())
