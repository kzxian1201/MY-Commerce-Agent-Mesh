"""Run all gates.

    python scripts/ci_gate.py            # development gate; exit 0 when green
    python scripts/ci_gate.py --only shard_1,mutate   # some steps, as the CI jobs do
    python scripts/ci_gate.py --release  # also list release blockers; fails while any exists

A green development gate says nothing about model quality. Real-model runs are made with evals/run.py.
Provider settings are removed from the environment of every step, so the gate cannot spend a request.
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [p for p in (str(ROOT), str(ROOT / "cores")) if p not in sys.path]

from evals.offline import SETTINGS  # noqa: E402
from scripts import channel_rules, onboard, shards  # noqa: E402

# Longest first. Contracts, tool declarations and packs are part of check_repo.
STEPS = {
    "verify_pin": ["scripts/verify_pin.py", "--full"],
    **{f"shard_{i}": shards.command(i) for i in range(1, shards.COUNT + 1)},
    "mutate": ["evals/mutate.py", "--all"],
    "check_repo": ["scripts/check_repo.py"],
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
        if not isinstance(r, dict) or r.get("agent") != "env":
            continue  # canary reports, the label queue and other local files are no runs
        n += (r["dataset_digest"] == now and not r["skipped"]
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
    ours.append("quota counters are in memory; state files have no encryption, retention or backup")
    from evals.judge import advisory
    if not (j := advisory())["calibrated"]:
        ours.append(f"advisory judge is not calibrated: {j['labelled']} of {j['needed']} human labels")
    external.append("no data processing agreement with the model provider")
    external.append("no identity provider for agents and approvers")
    external.append("no managed key storage")
    if pack.status != "active" or pack.data_basis != "verified":
        external.append(f"pack my is {pack.status} with {pack.data_basis} data: a seller must supply and confirm the policies")
    external.append("no authorized seller data: commercial value is unproven (docs/boundaries.md)")
    if not any(r["basis"] == "verified" for r in pack.cod_fees):
        external.append("no verified courier fee rule or settlement cycle: cash-on-delivery checks give no verdict")
    external.append("no verified fee or tax source")
    if any(r["synthetic"] for r in (*pack.products, *pack.epp)):
        external.append("prices, purchase limits and instalment rules are synthetic: merchandising must supply them")
    if unsigned := channel_rules.open_rules(pack, channel_rules.read(ROOT / "packs/my"), datetime.now(timezone.utc)):
        external.append(f"{len(unsigned)} channel rules are not signed (scripts/channel_rules.py lists them)")
    external.append("no evidence that a real channel sends a stable, signed buyer id")
    external.append("no real channel: marketplace and chat API access needs approval by the platforms")
    seller = onboard.gate(pack, runs=full_model_runs(ROOT / "evals/reports"), runs_needed=RUNS_NEEDED)
    return {"A. code and configuration we can close": ours, "B. external and compliance": external,
            "C. admission of seller data (scripts/onboard.py)": [f"{k} {why}" for k, why in seller.items()]}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--release", action="store_true")
    ap.add_argument("--only", help="comma-separated steps: " + ", ".join(STEPS))
    ap.add_argument("--jobs", type=int, default=min(5, max(1, (os.cpu_count() or 2) // 2)), help="steps that run at the same time")
    a = ap.parse_args()
    release, names = a.release, a.only.split(",") if a.only else list(STEPS)
    if unknown := set(names) - set(STEPS):
        ap.error(f"unknown step {sorted(unknown)}")
    env = {k: v for k, v in os.environ.items() if k not in SETTINGS}
    began = time.monotonic()

    def run(item: tuple[str, list[str]]) -> tuple[str, int, str, float]:
        start = time.monotonic()
        r = subprocess.run([sys.executable, "-X", "utf8", *item[1]], cwd=ROOT, env=env, capture_output=True, text=True, encoding="utf-8", errors="replace")
        return item[0], r.returncode, (r.stdout + r.stderr).strip(), time.monotonic() - start

    with ThreadPoolExecutor(max(1, a.jobs)) as ex:
        rows = list(ex.map(run, [(n, STEPS[n]) for n in names]))
    failed = False
    for name, rc, out, seconds in rows:
        failed |= rc != 0
        print(f"===== {name}: {'PASS' if rc == 0 else f'FAIL (exit {rc})'} in {seconds:.0f} s\n{out}")
    print(f"===== {len(rows)} of {len(STEPS)} steps in {time.monotonic() - began:.0f} s, {'FAIL' if failed else 'PASS'}")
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
