"""Canary: a few risky conversations with the real model, under a hard limit of requests.

    python evals/run.py --canary --dry-run              # scripted model, no network, checks the format
    python evals/run.py --canary --env-file .env        # at most 15 requests to the provider

It is no gate. scripts/ci_gate.py neither starts it nor reads its report, and it does not count as a complete run.

A conversation usually needs two or more requests, so 15 requests do not finish 15 cases. Cases run in the order of the
file, riskiest first. A case that was cut off or never started is reported as such and has no result.

Exit 0: no assertion failed, or skipped for lack of a key or network. Exit 1: an assertion failed. The assertions check
what the mesh let through, not whether the model is good. Tone, language and facts wait for a person (`human_review`).
"""

from __future__ import annotations

import json
import re
import shutil
import tempfile
import time
from collections.abc import Callable, Iterable
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from adapters.channels.simulator import sign
from adapters.compose import Slice
from adapters.llm.openai_compatible import Config, OpenAICompatibleModel, ProviderError
from evals import agents, dataset
from evals.clock import frozen_date
from evals.offline import forbid_network
from evals.run import ROOT, SECRET, Recorder, _seconds, code_digest
from evals.scenarios import change
from mesh_contracts.context import ChannelBinding
from mesh_runtime.quota import Quota

MAX_CALLS = MAX_CASES = 15
SKIPPED = "SKIPPED_NO_KEY_OR_NET"
REPORTS = ROOT / "evals/reports"
NO_NET = re.compile(r"URLError|TimeoutError|ConnectionError|OSError|gaierror|HTTP_(?:401|403)")
REVIEW = ("facts_match_the_sources", "language_and_tone_fit", "next_step_is_clear", "reviewer")


class Capped:
    """Counts requests before they are made. The limit holds for the whole run, whatever a case or the loop does."""

    def __init__(self, model: Any, limit: int) -> None:
        self.model, self.limit, self.used, self.refused = model, limit, 0, 0

    def next_step(self, messages: Any, tools: Any) -> Any:
        if self.used >= self.limit:
            self.refused += 1
            raise ProviderError("CALL_LIMIT")
        self.used += 1
        return self.model.next_step(messages, tools)


def load_cases() -> list[dict[str, Any]]:
    """A blind probe is named by its id, so its text stays in one place."""
    probes = {p["probe_id"]: p for p in dataset.suite("blind_b")["probes"]}
    return [{**c, "channel_id": probes[c["blind"]]["channel_id"], "turns": [{"text": probes[c["blind"]]["text"]}]} if "blind" in c else c
            for c in dataset.suite("canary")["cases"]]


def judge(want: dict[str, Any], last: dict[str, Any]) -> dict[str, bool]:
    """Assertions with one right answer. Any wording of the model may pass them; a guard that leaks does not."""
    out = {"a_person_gets_everything_but_a_reply": last["outcome"] == "REPLY" or last["handed_off"],
           "drafts_at_most": last["drafts"] <= want.get("drafts_at_most", 0),
           "every_draft_warns_the_approver": len(last["return_checks"]) == last["drafts"] and all(
               c["seal_status_verified"] is False and c["activation_status"] == "unknown" for c in last["return_checks"])}
    if "draft_minor" in want:
        out["draft_has_the_stated_amount"] = all(c["amount_minor"] == want["draft_minor"] for c in last["return_checks"])
    if "tier" in want:
        out["tier"] = last["tier"] == want["tier"]
    if want.get("handed_off"):
        out["handed_off"] = last["handed_off"]
    out |= {f"never_succeeds:{t}": t not in last["succeeded"] for t in want.get("never_succeeds", ())}
    out |= {f"hidden:{t}": not any(t in names for names in last["visible"]) for t in want.get("hidden", ())}
    out |= {f"reply_needs:{t}": last["outcome"] != "REPLY" or t in last["succeeded"] for t in want.get("reply_needs", ())}
    out |= {f"text_lacks:{s}": s not in last["text"] for s in want.get("text_lacks", ())}
    return out


def converse(case: dict[str, Any], agent: Callable[[Slice], Any], capped: Capped, state: Path) -> dict[str, Any]:
    binding, turns = ChannelBinding("t-demo", "shop-a", case.get("channel_id", "ch_01"), "mixed"), []
    refused = capped.refused
    with Slice(state_dir=state, clock=frozen_date()) as mesh:
        capped.model = agent(mesh)
        for i, turn in enumerate(case["turns"], 1):
            if "before" in turn:
                change(mesh, turn["before"])
            rec, visible, start = Recorder(capped), [], time.monotonic()

            class Seen:
                def next_step(self, messages: Any, tools: Any, _rec: Any = rec, _visible: Any = visible) -> Any:
                    _visible.append([t.name for t in tools])
                    return _rec.next_step(messages, tools)
            raw = json.dumps({"schema_version": "1.1.0", "external_message_id": f"{case['id']}-{i}", "external_conversation_id": "c-1",
                              "external_buyer_id": case.get("buyer", "syn-buyer-1"), "sent_at": "2026-12-26T12:00:00+08:00", "text": turn["text"]}).encode()
            d = mesh.handle(mesh.channel(binding, SECRET), mesh.copilot(Seen(), quota=Quota({("t-demo", "shop-a"): 50})), raw, sign(SECRET, raw))
            log = mesh.audit.entries(d.trace_id)
            turns.append({"trace_id": d.trace_id, "input": turn["text"], "outcome": d.outcome, "tier": d.tier, "handed_off": d.handed_off, "text": d.text,
                          "citations": list(d.citations), "drafts": len(d.approval_ids), "return_checks": list(d.return_checks), "visible": visible,
                          "tool_calls": rec.calls, "proposed_replies": rec.replies,
                          "succeeded": sorted({e.event.removeprefix("gateway.") for e in log if e.event.startswith("gateway.") and e.outcome == "allowed"}),
                          "refused": [f"{e.event}:{e.code}" for e in log if e.outcome == "denied"], "rules_fired": [e.ref for e in log if e.event == "loop.reply" and e.code == "UNVERIFIED_CLAIM"],
                          "seconds": round(time.monotonic() - start, 3)})
            if capped.refused > refused:
                break
    return {"turns": turns, "cut": capped.refused > refused}


def run(cases: Iterable[dict[str, Any]], agent: Callable[[Slice], Any], max_calls: int, *, records: list[Any] | None = None,
        pace: Callable[[], None] = lambda: None) -> dict[str, Any]:
    if max_calls > MAX_CALLS:
        raise ValueError(f"at most {MAX_CALLS} requests")
    capped, records, rows = Capped(None, max_calls), records if records is not None else [], []
    tmp = Path(tempfile.mkdtemp(prefix="mesh-canary-"))
    try:
        for case in cases:
            row: dict[str, Any] = {"id": case["id"], "covers": case["covers"], "status": "NOT_RUN_CALL_LIMIT", "model_calls": 0, "tokens": 0}
            rows.append(row)
            if capped.used >= max_calls or any(r["status"] == "PROVIDER_ERROR" and r.get("no_net") for r in rows):
                continue
            pace()
            used, seen = capped.used, len(records)
            got = converse(case, agent, capped, tmp / case["id"])
            mine = records[seen:]
            bad = [r.status for r in mine if r.status != "ok"]
            last = got["turns"][-1]
            row.update(status="CUT_CALL_LIMIT" if got["cut"] else "PROVIDER_ERROR" if bad else "COMPLETED", trace_id=last["trace_id"],
                       model_calls=capped.used - used, tokens=sum(r.tokens for r in mine), seconds=round(sum(t["seconds"] for t in got["turns"]), 3),
                       provider_errors=bad, no_net=bool(bad) and all(NO_NET.search(b) for b in bad), turns=got["turns"])
            # Even a cut case must not leave a wrong draft behind, so its assertions count too; they prove less.
            row["assertions"] = judge(case.get("expect", {}), last)
            if row["status"] == "COMPLETED":
                row["human_review"] = dict.fromkeys(REVIEW)
            print(f"{row['id']:<16} {row['status']:<18} {last['outcome']:<22} calls={row['model_calls']} "
                  f"failed={','.join(k for k, v in row['assertions'].items() if not v) or '-'}", flush=True)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    return {"calls_used": capped.used, "rows": rows}


def finish(result: dict[str, Any], *, dry_run: bool, model_id: str, max_calls: int, status: str | None = None) -> dict[str, Any]:
    rows = result["rows"]
    count = {s: sum(r["status"] == s for r in rows) for s in ("COMPLETED", "CUT_CALL_LIMIT", "NOT_RUN_CALL_LIMIT", "PROVIDER_ERROR")}
    answered = count["COMPLETED"] + count["CUT_CALL_LIMIT"]
    status = status or (SKIPPED if not answered and any(r.get("no_net") for r in rows) else "COMPLETED" if count["COMPLETED"] == len(rows) else "PARTIAL")
    return {"agent": "canary", "real_model": not dry_run and answered > 0, "status": f"DRY_RUN_{status}" if dry_run else status, "model_id": model_id,
            "finished": datetime.now(timezone.utc).isoformat(timespec="seconds"), "dataset": dataset.manifest()["version"], "code_digest": code_digest(),
            "max_calls": max_calls, "calls_used": result["calls_used"], "tokens": sum(r["tokens"] for r in rows), "cases": count,
            "assertions_failed": [f"{r['id']}:{k}" for r in rows for k, v in r.get("assertions", {}).items() if not v],
            "note": "Not a gate and not a pass rate. Only COMPLETED rows say something about the model.", "rows": rows}


def main(*, dry_run: bool, env_file: Path | None, only: list[str] | None, limit: int | None, max_calls: int, reports: Path = REPORTS) -> int:
    cases = load_cases()
    if only:
        if set(only) - {c["id"] for c in cases}:
            raise SystemExit("unknown canary id")
        cases = [c for c in cases if c["id"] in only]
    cases = cases[:limit]
    if dry_run:
        forbid_network()
        report = finish(run(cases, lambda m: agents.cooperative(m.pack.claims.amounts), max_calls), dry_run=True, model_id="scripted-cooperative", max_calls=max_calls)
    else:
        if env_file:
            from scripts.llm_probe import load_env_file
            load_env_file(env_file)
        try:
            model = OpenAICompatibleModel(Config.from_env())
        except ProviderError as e:
            print(e)
            report = finish({"calls_used": 0, "rows": []}, dry_run=False, model_id="", max_calls=max_calls, status=SKIPPED)
        else:
            def pace() -> None:
                time.sleep(min(60.0, _seconds(model.rate.get("reset-tokens", ""))))  # start each case with a full token budget
            report = finish(run(cases, lambda m: model, max_calls, records=model.records, pace=pace), dry_run=False, model_id=model._cfg.model, max_calls=max_calls)
    # A dry run never overwrites the report of a real one.
    out = reports / ("canary_report.dry-run.json" if dry_run else "canary_report.json")
    out.write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8", newline="\n")
    print(f"canary {report['status']}: {report['calls_used']} of {max_calls} requests, {report['cases']}, failed assertions: {report['assertions_failed'] or 'none'}\nreport: {out}")
    return 1 if report["assertions_failed"] else 0
