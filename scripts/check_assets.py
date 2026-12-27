"""Check a state directory: no conversation may serve both retrieval and evaluation.

    python scripts/check_assets.py --state DIR

The registry refuses such an asset when it is registered. This finds what got in another way, for example through
an import or an older version. The mesh must not be running, because the state has one owner. Exit 1 on a conflict.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [p for p in (str(ROOT), str(ROOT / "cores")) if p not in sys.path]

from adapters.store.sqlite import SqliteJournal  # noqa: E402
from mesh_assets.registry import split_conflicts, stored_records  # noqa: E402


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--state", type=Path, required=True)
    file = ap.parse_args().state / "mesh.sqlite"
    if not file.is_file():
        ap.error(f"no state file at {file}")
    journal = SqliteJournal(file)
    try:
        records = stored_records(journal)
    finally:
        journal.close()
    conflicts = split_conflicts(records.values())
    for group in conflicts:
        print(f"[FAIL] retrieval and eval share: {', '.join(group)}")
    print(f"{len(records)} assets, {len(conflicts)} conflicts")
    return 1 if conflicts else 0


if __name__ == "__main__":
    sys.exit(main())
