"""Compare the reference prices in the catalogue with the public product pages. Needs the network; no gate runs this.

    python scripts/catalog_refs.py            # report differences, exit 1 if there are any
    python scripts/catalog_refs.py --write    # also store what the pages say now, with the time of the request

It reads the structured data (schema.org Product) of each page. The price there is the listed online price at that
moment. It can already contain a promotion, and it says nothing about the price at a marketplace.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

REFS = Path(__file__).resolve().parents[1] / "packs/my/catalog/public_refs.json"
FIELDS = ("name", "price_minor")
_BLOCK = re.compile(r"<script[^>]*ld\+json[^>]*>(.*?)</script>", re.S)


def offers(html: str) -> dict[str, dict[str, Any]]:
    """sku -> name and price, for every product or variant on the page that has a price."""
    found = {}
    for block in _BLOCK.findall(html):
        try:
            data = json.loads(block)
        except ValueError:
            continue
        for item in data if isinstance(data, list) else [data]:
            for p in [item, *item.get("hasVariant", [])]:
                offer = p.get("offers")
                if p.get("sku") and isinstance(offer, dict) and offer.get("priceCurrency") == "MYR" and re.fullmatch(r"\d+(\.\d{1,2})?", str(offer.get("price"))):
                    whole, _, frac = str(offer["price"]).partition(".")
                    found[p["sku"]] = {"name": p["name"], "price_minor": int(whole) * 100 + int(frac.ljust(2, "0"))}
    return found


def look(row: dict[str, Any]) -> dict[str, Any]:
    at = datetime.now(timezone.utc).isoformat(timespec="seconds")
    request = urllib.request.Request(row["url"], headers={"User-Agent": "Mozilla/5.0"})
    try:
        with urllib.request.urlopen(request, timeout=40) as r:
            body = r.read()
    except OSError as e:
        return {**row, "error": type(e).__name__}
    now = offers(body.decode("utf-8", "replace")).get(row["sku"])
    if now is None:
        return {**row, "error": "no price on the page"}
    return {"sku": row["sku"], "url": row["url"], "source": "public_web_observed", "observed_at": at, **now, "page_sha256": hashlib.sha256(body).hexdigest()}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--write", action="store_true")
    write = ap.parse_args().write
    old = json.loads(REFS.read_text(encoding="utf-8"))
    with ThreadPoolExecutor(4) as ex:
        new = list(ex.map(look, old["refs"]))
    different = 0
    for a, b in zip(old["refs"], new):
        changes = [f"{k}: {a.get(k)!r} -> {b[k]!r}" for k in FIELDS if "error" not in b and a.get(k) != b[k]]
        if b.get("error") or changes:
            different += 1
            print(f"{a['sku']}: {b.get('error') or '; '.join(changes)}")
    print(f"{len(new)} pages, {different} different")
    if write and not any("error" in b for b in new):
        REFS.write_text(json.dumps({**old, "refs": new}, indent=1, ensure_ascii=False) + "\n", encoding="utf-8", newline="\n")
    return 1 if different else 0


if __name__ == "__main__":
    sys.exit(main())
