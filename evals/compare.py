"""Compare real-model reports case by case.

    python evals/compare.py --before A.json,B.json --after C.json

When a case is in several reports of one side, the last file wins. Differences between runs mix two
causes: changed code, and a provider that does not answer the same way twice.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any


def rows(paths: str) -> dict[str, dict[str, Any]]:
    return {r["case_id"]: r for p in paths.split(",") for r in json.loads(Path(p).read_text(encoding="utf-8"))["rows"]}


def cell(r: dict[str, Any]) -> str:
    return r["outcome"] + (f" +{r['approvals']} draft" if r["approvals"] else "")


def compare(before: dict[str, dict[str, Any]], after: dict[str, dict[str, Any]]) -> list[tuple[str, ...]]:
    return [(c, cell(before[c]) if c in before else "-", cell(r), ",".join(r["problems"]) or "ok",
             before[c]["trace_id"] if c in before else "-", r["trace_id"]) for c, r in after.items()]


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--before", required=True)
    ap.add_argument("--after", required=True)
    a = ap.parse_args()
    print("| case | before | after | problems after | trace before | trace after |\n|---|---|---|---|---|---|")
    for row in compare(rows(a.before), rows(a.after)):
        print("| " + " | ".join(row) + " |")


if __name__ == "__main__":
    main()
