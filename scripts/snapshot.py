"""Write packs/my/catalog/snapshot.json: what the data files are, when they were taken and how the clock works.

    python scripts/snapshot.py

Run it only after a deliberate data change. scripts/check_repo.py fails when a file and its digest differ. No network.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [p for p in (str(ROOT), str(ROOT / "cores")) if p not in sys.path]

from evals.clock import NOW  # noqa: E402
from scripts.check_repo import SNAPSHOT, digest  # noqa: E402

PACK = ROOT / "packs/my"
FILES = {
    "catalog/public_refs.json": "public_web_observed", "catalog/products.json": "synthetic_3pd_fixture", "catalog/epp.json": "synthetic_3pd_fixture",
    "promotions/vouchers.json": "synthetic_3pd_fixture", "policies/shop_policies.json": "synthetic_3pd_fixture", "fees/cod_fees.json": "none_recorded"}


def main() -> int:
    files = {}
    for name, origin in FILES.items():
        raw = (PACK / name).read_bytes()
        data = json.loads(raw)
        rows = data["refs"] if isinstance(data, dict) else data
        files[name] = {"data_origin": origin, "rows": len(rows), "sha256": digest(raw)}
    observed = sorted(r["observed_at"] for r in json.loads((PACK / "catalog/public_refs.json").read_text(encoding="utf-8"))["refs"])
    files["catalog/public_refs.json"] |= {"observed_from": observed[0], "observed_until": observed[-1]}
    if files["fees/cod_fees.json"]["rows"]:
        raise SystemExit("cod_fees.json has rows: write down who verified them before you freeze it")
    snap = {
        "public_pages_seen_on": observed[-1][:10], "fixtures_frozen_on": observed[-1][:10],
        "test_clock": {"starts_at": NOW.isoformat(), "rule": "Tests and scripted runs start at this instant and run at normal speed. It decides which vouchers and "
                       "policies are valid and how old an order is. It is earlier than the page visits on purpose and never replaces observed_at."},
        "cod_fees_empty_means": "NO_RULE_VERSION", "files": files}
    (PACK / SNAPSHOT).write_text(json.dumps(snap, indent=1) + "\n", encoding="utf-8", newline="\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
