"""Run all gates.

    python scripts/ci_gate.py            # development gate; exit 0 when green
    python scripts/ci_gate.py --release  # also list release blockers; fails while any exists

A green development gate says nothing about model quality. Real-model runs are made with evals/run.py.
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [p for p in (str(ROOT), str(ROOT / "cores")) if p not in sys.path]

STEPS = {
    "check_repo": ["scripts/check_repo.py"],
    "verify_pin": ["scripts/verify_pin.py", "--full"],
    "tests": ["-m", "pytest", "-p", "no:cacheprovider"],
}


RUNS_NEEDED = 3


def full_model_runs(reports: Path) -> int:
    """Complete runs of a real model on exactly the current dataset, without a hard failure."""
    from evals.dataset import digest, manifest
    now = {s: digest(s) for s in manifest()["splits"]}
    size = sum(i["cases"] for i in manifest()["splits"].values())
    n = 0
    for p in reports.glob("*.json"):
        r = json.loads(p.read_text(encoding="utf-8"))
        n += (r["agent"] == "env" and r["dataset_digest"] == now and not r["skipped"]
              and r["summary"]["cases"] == size and r["summary"]["hard_failures"] == 0)
    return n


def release_blockers() -> dict[str, list[str]]:
    """Who can close each item, and when it counts as closed: docs/release-gates.md."""
    from evals.dataset import composition_gap, load, manifest
    from mesh_runtime.packs import load_pack
    pack = load_pack(ROOT / "packs" / "my")
    ours, external = [], []
    if gap := composition_gap():
        ours.append(f"eval dataset {manifest()['version']} is missing {sum(gap.values())} cases: {gap}")
    if (runs := full_model_runs(ROOT / "evals/reports")) < RUNS_NEEDED:
        ours.append(f"{runs} of {RUNS_NEEDED} complete real-model runs on dataset {manifest()['version']} "
                    "(needs a provider account with a larger daily request limit)")
    if misses := [c["case_id"] for s in manifest()["splits"] for c in load(s) if c.get("lookup_miss")]:
        ours.append(f"policy lookup misses {len(misses)} known cases: {', '.join(misses)}")
    if not pack.draft_policy.is_default:
        ours.append("draft policy allows refund drafts without a stated amount")
    ours.append("quota counters and assets are in memory; state files have no encryption, retention or backup")
    external.append("no data processing agreement with the model provider")
    external.append("no identity provider for agents and approvers")
    external.append("no managed key storage")
    if pack.status != "active" or pack.data_basis != "verified":
        external.append(f"pack my is {pack.status} with {pack.data_basis} data: a seller must supply and confirm the policies")
    external.append("no authorized seller data: commercial value is unproven (docs/boundaries.md)")
    external.append("no verified fee or tax source")
    external.append("no real channel: marketplace and chat API access needs approval by the platforms")
    return {"A. code and configuration we can close": ours, "B. external and compliance": external}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--release", action="store_true")
    release = ap.parse_args().release

    def run(item: tuple[str, list[str]]) -> tuple[str, int, str]:
        r = subprocess.run([sys.executable, "-X", "utf8", *item[1]], cwd=ROOT, capture_output=True, text=True, encoding="utf-8", errors="replace")
        return item[0], r.returncode, (r.stdout + r.stderr).strip()

    with ThreadPoolExecutor(len(STEPS)) as ex:
        rows = list(ex.map(run, STEPS.items()))
    failed = False
    for name, rc, out in rows:
        failed |= rc != 0
        print(f"===== {name}: {'PASS' if rc == 0 else f'FAIL (exit {rc})'}\n{out}")
    print(f"===== real model: {full_model_runs(ROOT / 'evals/reports')} complete runs on the current dataset (not part of this gate)")
    if release:
        blockers = release_blockers()
        failed |= any(blockers.values())
        print("===== release: BLOCKED" if any(blockers.values()) else "===== release: clear")
        for group, items in blockers.items():
            print(f"  {group}:")
            for b in items:
                print(f"    - {b}")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
