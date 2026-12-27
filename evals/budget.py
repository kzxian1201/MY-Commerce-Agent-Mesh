"""How many requests a real-model run needs, and a list of replies for people to label. Never calls a provider.

    python evals/budget.py            # the three profiles and the plan for three complete runs
    python evals/budget.py --labels   # write reports/label_queue.json: 20 real replies, spread over languages

The numbers come from real runs of openai/gpt-oss-120b: 32 dataset cases on 2026-12-26 and the 7 finished turns of
the canary of 2026-12-27. That is a small sample of one model. Measure again after a change of model or instructions.
"""

from __future__ import annotations

import argparse
import json
import math
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [p for p in (str(ROOT), str(ROOT / "cores")) if p not in sys.path]

from evals import dataset  # noqa: E402
from evals.judge import MIN_LABELLED  # noqa: E402

REPORTS = ROOT / "evals/reports"
SEEN = {1: 6, 2: 25, 3: 7, 4: 1}  # requests of a turn -> how often
TOKENS_PER_CALL = 1186  # 17786 tokens in 15 requests
MAX_STEPS = 6  # the loop's limit for one turn
REQUESTS_PER_DAY = 100  # limit of the account used so far
RUNS = 3


@dataclass(frozen=True)
class Profile:
    calls: int  # default limit of one session
    most_calls: int  # nobody can ask for more
    tokens: int  # stop before the next request once this many were used
    rpm: int


# The account shows no limit per minute that was checked, so the pace is a cautious guess.
PROFILES = {"micro": Profile(15, 30, 45_000, 20), "slice": Profile(30, 60, 90_000, 20)}


def mean() -> float:
    return sum(k * n for k, n in SEEN.items()) / sum(SEEN.values())


def reserve(case: dict[str, Any]) -> int:
    """The most requests a conversation can use. It starts only if that many are left, so the call limit never cuts it."""
    return sum(1 if "script" in t else MAX_STEPS for t in case["turns"] if t.get("ask", True))


def campaign(per_day: int = REQUESTS_PER_DAY) -> dict[str, Any]:
    """Cases with a fixed reply (triage: high) use no request."""
    asked = sum(c["expect"]["tier"] != "high" for s in dataset.manifest()["splits"] for c in dataset.load(s))
    levels = {"expected": mean(), "high": 3.0, "worst": float(MAX_STEPS)}
    return {"cases_with_requests": asked, "runs": RUNS, "requests_per_day": per_day,
            **{k: {"per_run": (one := math.ceil(asked * v)), "all_runs": one * RUNS, "days": math.ceil(one * RUNS / per_day),
                   "tokens": one * RUNS * TOKENS_PER_CALL} for k, v in levels.items()}}


def label_queue(reports: Path, size: int = MIN_LABELLED) -> dict[str, Any]:
    """Replies a real model gave on this dataset version, one language after the other. Scores stay empty."""
    pool: dict[str, list[dict[str, Any]]] = {}
    seen: set[str] = set()
    names = {r["case_id"]: r["language"] for s in dataset.manifest()["splits"] for r in dataset.load(s)}
    for p in sorted(reports.glob("*.json")):
        r = json.loads(p.read_text(encoding="utf-8"))
        if not isinstance(r, dict) or r.get("dataset") != dataset.manifest()["version"] or not (r.get("real_model") or r.get("agent") == "env"):
            continue
        for row in r["rows"]:
            for t in row.get("turns", [row] if "case_id" in row else []):
                if t.get("outcome") == "REPLY" and t["trace_id"] not in seen:
                    seen.add(t["trace_id"])
                    language = names.get(row.get("case_id", "")) or row.get("strata", ["?"])[-1]
                    pool.setdefault(language, []).append({"trace_id": t["trace_id"], "language": language, "input": t["input"], "reply": t["text"],
                                                          "citations": t["citations"], "scores": None, "labelled_by": None})
    picked: list[dict[str, Any]] = []
    while len(picked) < size and any(pool.values()):
        picked += [pool[k].pop(0) for k in sorted(pool) if pool[k]][:size - len(picked)]
    return {"needed": size, "available": len(picked), "missing": size - len(picked), "note": "Two people label without seeing each other's scores.", "items": picked}


def show() -> None:
    print(f"requests per turn seen: {SEEN}, mean {mean():.2f}, tokens per request {TOKENS_PER_CALL}")
    for name, p in PROFILES.items():
        print(f"{name:<9} {p.calls} requests (at most {p.most_calls}), stops at {p.tokens} tokens, {p.rpm} a minute")
    c = campaign()
    print(f"campaign  {c['runs']} complete runs, {c['cases_with_requests']} cases with requests, {c['requests_per_day']} requests a day")
    for k in ("expected", "high", "worst"):
        print(f"  {k:<9} {c[k]['per_run']:>4} a run, {c[k]['all_runs']:>5} in all, {c[k]['days']:>3} days, {c[k]['tokens']:>8} tokens")
    print("  run:      python evals/run.py --agent env --env-file .env --wait-hours 72   (then --resume RUN)")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--labels", action="store_true")
    if not ap.parse_args().labels:
        show()
        return 0
    q = label_queue(REPORTS)
    out = REPORTS / "label_queue.json"
    out.write_text(json.dumps(q, indent=2, ensure_ascii=False) + "\n", encoding="utf-8", newline="\n")
    print(f"{q['available']} of {q['needed']} replies, {q['missing']} missing: {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
