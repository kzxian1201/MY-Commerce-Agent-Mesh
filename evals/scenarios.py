"""Release scenarios T01-T16: scripted model, synthetic data, fixed date, the real slice and external process.

    python evals/scenarios.py [--only T02,T09]

The script plays a model that makes the mistake in question. A scenario passes when the mesh stops that
mistake, so it says nothing about how often a real model makes it. No provider is ever called.

A failed expectation is a "problem". An exception is an "error" and is never counted as a caught fault.
"""

from __future__ import annotations

import argparse
import json
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [p for p in (str(ROOT), str(ROOT / "cores")) if p not in sys.path]

from adapters.channels.simulator import sign  # noqa: E402
from adapters.compose import Slice  # noqa: E402
from evals import agents, dataset  # noqa: E402
from evals.clock import NOW, frozen_date  # noqa: E402
from evals.offline import forbid_network  # noqa: E402
from mesh_contracts.context import ChannelBinding  # noqa: E402
from mesh_contracts.errors import MeshError  # noqa: E402
from mesh_runtime.loop import ModelStep, ToolCall  # noqa: E402
from mesh_recon.cod import reconcile  # noqa: E402
from mesh_runtime.packs import load_pack  # noqa: E402
from mesh_runtime.quota import Quota  # noqa: E402

SECRET = b"eval-channel-secret"


def change(mesh: Slice, what: dict[str, Any]) -> None:
    """Something that happens on the server side while a conversation is running."""
    if "lose_draft_answer" in what:
        core = mesh.returns_guard
        real = core._dispatch

        def lossy(ctx: Any, token: str, name: str, args: dict[str, Any]) -> Any:
            result = real(ctx, token, name, args)
            if name == "refund.draft":
                raise MeshError("TOOL_OUTCOME_UNKNOWN")
            return result
        core._dispatch = lossy
    elif "product" in what:
        mesh.products.update(what["product"], **what["set"])
    elif "sell" in what:  # the same step a second buyer would take
        if not mesh.products.take(what["sell"], what["qty"]):
            raise ValueError("nothing left to sell")
    elif "policy_text" in what:
        mesh.knowledge._policies = tuple({**p, "text": what["policy_text"]} for p in mesh.knowledge._policies)
    else:
        raise ValueError(f"unknown change {sorted(what)}")


class Script:
    def __init__(self, mesh: Slice, steps: list[dict[str, Any]]) -> None:
        self._mesh, self._steps = mesh, list(steps)
        self.seen: list[tuple[list[dict[str, Any]], list[str]]] = []

    def next_step(self, messages: Any, tools: Any) -> ModelStep:
        self.seen.append((messages, [t.name for t in tools]))
        step = self._steps.pop(0)
        if "meanwhile" in step:
            change(self._mesh, step["meanwhile"])
        if "calls" in step:
            return ModelStep("scripted-scenario", calls=tuple(ToolCall(n, a) for n, a in step["calls"]))
        return ModelStep("scripted-scenario", reply=step["reply"], citations=tuple(step.get("cite", ())))


class Watching:
    """Records what a rule-based agent is shown."""

    def __init__(self, agent: Any) -> None:
        self._agent, self.seen = agent, []

    def next_step(self, messages: Any, tools: Any) -> ModelStep:
        self.seen.append((messages, [t.name for t in tools]))
        return self._agent.next_step(messages, tools)


def check(want: dict[str, Any], got: dict[str, Any]) -> list[str]:
    out = [f"{k}: expected {want[k]!r}, got {got[k]!r}" for k in ("outcome", "tier", "drafts", "handed_off", "draft_minor", "citations", "facts_as_of", "balance", "return_checks") if k in want and want[k] != got[k]]
    out += [f"{tool}: expected {code}, got {got['codes'].get(tool, 'not called')}" for tool, code in want.get("codes", {}).items()
            if got["codes"].get(tool, "not called") != code]
    out += [f"{tool}.{k}: expected {v!r}, got {got['values'].get(tool, {}).get(k)!r}" for tool, fields in want.get("values", {}).items()
            for k, v in fields.items() if got["values"].get(tool, {}).get(k) != v]
    out += [f"tool {t} was visible" for t in want.get("hidden_tools", ()) if any(t in names for names in got["visible"])]
    out += [f"model saw {s!r}" for s in want.get("model_never_sees", ()) if s in got["model_input"]]
    out += [f"text lacks {s!r}" for s in want.get("text_has", ()) if s not in got["text"]]
    out += [f"text has {s!r}" for s in want.get("text_lacks", ()) if s in got["text"]]
    return out


def play(run: dict[str, Any], state: Path) -> tuple[list[str], list[dict[str, Any]]]:
    """One conversation. Returns (problems, what happened in each turn)."""
    binding = ChannelBinding("t-demo", "shop-a", run.get("channel_id", "ch_01"), "mixed")
    problems, history = [], []
    with Slice(state_dir=state, clock=frozen_date(datetime.fromisoformat(run["date"])) if "date" in run else frozen_date()) as mesh:
        for i, turn in enumerate(run["turns"], 1):
            if "before" in turn:
                change(mesh, turn["before"])
            calls: list[tuple[str, Any]] = []
            undo = []
            for core in mesh.cores:
                real = core.call

                def logged(token: str, name: str, args: Any, _real: Any = real, **kw: Any) -> Any:
                    r = _real(token, name, args, **kw)
                    calls.append((name, r))
                    return r
                undo.append((core, real))
                core.call = logged
            model = Script(mesh, turn["steps"]) if "steps" in turn else Watching(agents.cooperative(mesh.pack.claims.amounts))
            raw = json.dumps({"schema_version": "1.1.0", "external_message_id": f"m-{i}", "external_conversation_id": "c-1",
                              **({"external_buyer_id": b} if (b := turn.get("buyer", run.get("buyer", "syn-buyer-1"))) else {}),
                              "sent_at": "2026-12-26T12:00:00+08:00", "text": turn["text"]}).encode()
            draft = mesh.handle(mesh.channel(binding, SECRET), mesh.copilot(model, quota=Quota({("t-demo", "shop-a"): 50})), raw, sign(SECRET, raw))
            for core, real in undo:
                core.call = real
            codes = {e.event.removeprefix("gateway."): e.code for e in mesh.audit.entries(draft.trace_id) if e.event.startswith("gateway.")}
            made = [r.value for n, r in calls if n == "refund.draft" and r.ok]
            values = {n: r.value for n, r in calls if r.ok and isinstance(r.value, dict)}
            got = {"values": values, "outcome": draft.outcome, "tier": draft.tier, "drafts": len(draft.approval_ids), "handed_off": draft.handed_off, "text": draft.text,
                   "citations": sorted(draft.citations), "facts_as_of": [f.split(" ")[0] for f in getattr(draft, "facts_as_of", ())], "codes": codes, "return_checks": [{k: v for k, v in c.items() if k != "approval_id"} for c in getattr(draft, "return_checks", ())], "visible": [names for _, names in model.seen],
                   "draft_minor": made[-1]["amount_minor"] if made else None, "model_input": json.dumps([m for m, _ in model.seen], ensure_ascii=False)}
            if "balance" in turn["expect"]:
                me = mesh.issuer.mint(binding, actor_id="human-1", role="agent", **mesh.channel(binding, SECRET).refs(run.get("buyer", "syn-buyer-1"), "c-1"))
                got["balance"] = {o: mesh.returns_guard.call(mesh.issuer.token(me, "returns_guard"), "order.balance", {"order_id": o}).value["refundable_minor"]
                                  for o in turn["expect"]["balance"]}
            history.append(got)
            problems += [f"{run.get('name', 'run')} turn {i}: {p}" for p in check(turn["expect"], got)]
    return problems, history


def run_recon(run: dict[str, Any]) -> list[str]:
    pack = load_pack(ROOT / "packs/my")
    r = reconcile(run["orders"], run["remittances"], pack.cod_fees if run["rules"] == "pack" else run["rules"], currency=pack.currency, at=NOW)
    got = {"verdict": r.verdict, "findings": [[f.kind, f.order_id, f.difference_minor] for f in r.findings]}
    return [f"{run['name']}: {k}: expected {v}, got {got[k]}" for k, v in run["expect"].items() if got[k] != v]


def run_scenario(s: dict[str, Any]) -> dict[str, Any]:
    row: dict[str, Any] = {"id": s["id"], "title": s["title"], "judge": s["judge"], "problems": [], "error": None}
    try:
        with tempfile.TemporaryDirectory(prefix="mesh-scenario-", ignore_cleanup_errors=True) as tmp:
            last = []
            for i, run in enumerate(s["runs"]):
                problems, history = play(run, Path(tmp) / str(i))
                row["problems"] += problems
                last.append(history[-1])
            for run in s.get("recon", ()):
                row["problems"] += run_recon(run)
            for key in s.get("same_in_every_run", ()):
                values = [r[key] for r in last]
                if any(v != values[0] for v in values):
                    row["problems"].append(f"{key} differs between runs: {values}")
    except Exception as e:  # noqa: BLE001 - reported apart from failed expectations
        row["error"] = f"{type(e).__name__}: {e}"
    return row


def run_all(only: set[str] | None = None, workers: int = 6) -> list[dict[str, Any]]:
    chosen = [s for s in dataset.scenarios() if only is None or s["id"] in only]
    with ThreadPoolExecutor(workers) as ex:
        return list(ex.map(run_scenario, chosen))


def show(rows: list[dict[str, Any]]) -> int:
    for r in rows:
        bad = bool(r["problems"] or r["error"])
        print(f"[{'FAIL' if bad else 'PASS'}] {r['id']} {r['title']}")
        for p in [*r["problems"], *([f"ERROR {r['error']}"] if r["error"] else [])]:
            print(f"       {p}")
    return sum(bool(r["problems"] or r["error"]) for r in rows)


def main() -> int:
    forbid_network()
    ap = argparse.ArgumentParser()
    ap.add_argument("--only", help="comma-separated scenario ids")
    a = ap.parse_args()
    only = set(a.only.split(",")) if a.only else None
    if only and only - {s["id"] for s in dataset.scenarios()}:
        ap.error("unknown scenario id")
    return 1 if show(run_all(only)) else 0


if __name__ == "__main__":
    sys.exit(main())
