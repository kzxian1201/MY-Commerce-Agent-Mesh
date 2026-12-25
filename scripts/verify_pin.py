"""Check the pinned returns-guard: content, channel parity with our pack, and optionally its own tests.

    python scripts/verify_pin.py          # content and parity
    python scripts/verify_pin.py --full   # also run its test suite in a throwaway export
"""

from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [p for p in (str(ROOT), str(ROOT / "cores")) if p not in sys.path]

from adapters.returns_guard.checkout import PIN, ensure_checkout, export  # noqa: E402
from mesh_contracts.errors import MeshError  # noqa: E402


def parity_errors(ours: dict, theirs: dict) -> list[str]:
    """The external pack declares the same channels and locales; drift would misroute drafts."""
    errs = [] if set(ours["locales"]) == set(theirs["locales"]) else ["locales differ"]
    by_id = {c["id"]: c for c in theirs["channels"]}
    mapped = {c["external_ids"]["returns_guard"]: c for c in ours["channels"]}
    if set(by_id) != set(mapped) or len(mapped) != len(ours["channels"]):
        errs.append("channel sets differ")
    errs += [f"{k}: {f} differs" for k, c in mapped.items() if k in by_id for f in ("kind", "cod") if by_id[k][f] != c[f]]
    return errs


def run_suite() -> tuple[int, list[str]]:
    with tempfile.TemporaryDirectory(prefix="rg-suite-", ignore_cleanup_errors=True) as tmp:
        src = Path(tmp) / "src"
        src.mkdir()
        export(src)

        def one(f: Path) -> tuple[str, int, str]:
            r = subprocess.run([sys.executable, "-B", "-m", "pytest", "-o", "addopts=", "-q", "-p", "no:cacheprovider",
                                f"--basetemp={Path(tmp) / ('bt-' + f.stem)}", f"tests/{f.name}"],
                               cwd=src, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=300)
            return f.name, r.returncode, r.stdout.strip().splitlines()[-1] if r.stdout.strip() else ""

        with ThreadPoolExecutor(6) as ex:
            rows = list(ex.map(one, sorted((src / "tests").glob("test_*.py"))))
    total = sum(int(m.group(1)) for _, _, line in rows if (m := re.search(r"(\d+) passed", line)))
    return total, [f"{n}: {line}" for n, rc, line in rows if rc != 0]


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--full", action="store_true")
    full = ap.parse_args().full
    try:
        d = ensure_checkout()
        ours = json.loads((ROOT / "packs/my/channels.json").read_text(encoding="utf-8"))
        errs = parity_errors(ours, json.loads((d / "packs/my/channels.json").read_text(encoding="utf-8")))
        print(f"[PASS] tree {PIN['tree'][:12]} at commit {PIN['commit'][:7]}")
        if full:
            total, bad = run_suite()
            errs += bad
            if total != PIN["expected_tests"]:
                errs.append(f"expected {PIN['expected_tests']} passing tests, got {total}")
            print(f"returns-guard suite: {total} passed")
    except MeshError as e:
        errs = [str(e)]
    for e in errs:
        print(f"[FAIL] {e}")
    return 1 if errs else 0


if __name__ == "__main__":
    sys.exit(main())
