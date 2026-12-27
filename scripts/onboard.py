"""Check what a seller hands over before real data may be used.

    python scripts/onboard.py packs/my/ingestion/bundle.template.json --dry-run
    python scripts/onboard.py D:/handover/bundle.json --dry-run   # check only
    python scripts/onboard.py D:/handover/bundle.json             # check and remember it for ci_gate.py --release
    python scripts/onboard.py D:/handover/bundle.json --sign      # print the signature for the issuer

The key is in MESH_ONBOARDING_KEY (at least 32 characters). A signature proves that somebody with this key issued exactly
this content. It does not prove that the content is true; that is why names, sources and settlements are checked too.

Nothing is ever copied into a pack, and no value is printed. After an item is closed, a person enters the data in the pack.
A real bundle must lie outside the repository. The release gate reads the bundle again each time; it trusts no stored result.

Exit 0: every item a seller can close is closed. Exit 1: valid, but items are open. Exit 2: refused.
"""

from __future__ import annotations

import argparse
import hashlib
import hmac
import json
import os
import re
import sys
from collections import defaultdict
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [p for p in (str(ROOT), str(ROOT / "cores")) if p not in sys.path]

from mesh_contracts.errors import MeshError  # noqa: E402
from mesh_contracts.schema import problems  # noqa: E402
from mesh_knowledge.core import effective_days  # noqa: E402
from mesh_recon.cod import BALANCED, reconcile, usable_rule  # noqa: E402
from mesh_runtime.packs import Pack, load_pack  # noqa: E402

KEY_ENV = "MESH_ONBOARDING_KEY"
ADMISSION = ROOT / ".state/onboarding/admission.json"
STRICT_DAYS, CHANNELS_NEEDED, MAX_BYTES = 7, 2, 50_000_000
FORBIDDEN = "01-data.sql"  # reference data that may hold real chats; it is no source for anything (B5)
_NOBODY = re.compile(r"\W*(?:|tbd|tba|todo|unknown|none|null|n/?a|anonymous|admin|system|test\w*|sample\b.*|example\b.*|<.*>)\W*", re.I)
TITLES = {"B1": "stable, signed buyer id", "B2": "cash on delivery fees and settlements", "B4": "prices, instalments and purchase limits",
          "B6": "vouchers", "TERMS": "return and warranty terms"}


@dataclass
class Assessment:
    refused: list[str] = field(default_factory=list)  # the bundle as a whole; nothing in it counts
    items: dict[str, list[str]] = field(default_factory=dict)  # item -> what is missing; an empty list is closed
    unverified: list[str] = field(default_factory=list)  # rows set to unverified
    return_days: dict[str, int] = field(default_factory=dict)  # channel -> days that count today

    @property
    def closed(self) -> bool:
        return not self.refused and bool(self.items) and not any(self.items.values())


def _at(text: str) -> datetime:
    return datetime.fromisoformat(text)


def named(who: str | None) -> bool:
    return bool(who) and not _NOBODY.fullmatch(who)


def _pairs(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    if len({k for k, _ in pairs}) != len(pairs):
        raise ValueError("a key occurs twice")
    return dict(pairs)


def _strings(v: Any) -> Iterator[str]:
    if isinstance(v, str):
        yield v
    elif isinstance(v, (dict, list)):
        for x in v.values() if isinstance(v, dict) else v:
            yield from _strings(x)


def signature(bundle: dict[str, Any], key: str) -> str:
    body = json.dumps({**bundle, "signature": None}, sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode()
    return hmac.new(key.encode(), body, hashlib.sha256).hexdigest()


def _refusals(b: dict[str, Any], pack: Pack, now: datetime, key: str) -> list[str]:
    out, who = [], b["issuer"]
    if b["sample"]:
        out.append("SAMPLE: invented content is never admitted")
    if len(key) < 32:
        out.append(f"NO_KEY: {KEY_ENV} is not set or too short, so the signature cannot be checked")
    elif not b["signature"]:
        out.append("UNSIGNED")
    elif not hmac.compare_digest(b["signature"]["value"], signature(b, key)):
        out.append("BAD_SIGNATURE")
    if not named(who["issued_by"]):
        out.append("ISSUER_NOT_NAMED")
    if not who["authorization_ref"]:
        out.append("NO_AUTHORIZATION: the seller's permission is missing")
    if not _at(who["issued_at"]) <= now < _at(who["expires_at"]):
        out.append("NOT_IN_FORCE: issued in the future or expired")
    scope = set(who["channel_scope"])
    if scope - pack.registry.channel_ids:
        out.append("UNKNOWN_CHANNEL")
    used = {r["channel_id"] for r in (*b["buyer_identity"], *b["settlements"])} | {c for r in (*b["offers"], *b["terms"]) for c in r["channel_scope"]}
    if used - scope:
        out.append("OUTSIDE_SCOPE: a row names a channel the issuer did not sign for")
    return out


def _buyer_ids(b: dict[str, Any]) -> list[str]:
    out = []
    rows = {r["channel_id"]: r for r in b["buyer_identity"]}
    if len(rows) != len(b["buyer_identity"]):
        out.append("a channel is listed twice")
    for ch in b["issuer"]["channel_scope"]:
        if ch not in rows:
            out.append(f"{ch}: no buyer id described")
            continue
        r = rows[ch]
        if r["id_kind"] != "platform_account_id":
            out.append(f"{ch}: {r['id_kind']} is not a stable account id")
        if not r["in_signed_message"]:
            out.append(f"{ch}: the id is not part of the signed message")
        if not r["evidence_ref"]:
            out.append(f"{ch}: no evidence")
        seen: dict[str, list[tuple[str, datetime]]] = defaultdict(list)
        for o in r["observations"]:
            seen[o["buyer_digest"]].append((o["conversation_digest"], _at(o["seen_at"])))
        # The same buyer, in two conversations, at least a day apart. A session id would have changed.
        if not any(c1 != c2 and abs(t1 - t2) >= timedelta(days=1) for v in seen.values() for c1, t1 in v for c2, t2 in v):
            out.append(f"{ch}: no buyer seen again in another conversation on another day")
        if any(o["buyer_digest"] == o["conversation_digest"] for o in r["observations"]):
            out.append(f"{ch}: the buyer id is the conversation id")
    return out


def _settlements(b: dict[str, Any], currency: str, now: datetime) -> list[str]:
    out, good = [], set()
    for i, s in enumerate(b["settlements"]):
        ch, start, end, why = s["channel_id"], _at(s["cycle_start"]), _at(s["cycle_end"]), []
        if not start < end <= now:
            why.append("the cycle is not over")
        if not s["statement_ref"]:
            why.append("no statement")
        if not s["orders"] or not s["remittances"]:
            why.append("no orders or no payouts")
        rules = [s["fee_rule"]] if s["fee_rule"] else []
        try:
            report = reconcile(s["orders"], s["remittances"], rules, currency=currency, at=end - timedelta(microseconds=1))
            if not all(usable_rule(rules, currency, t) for t in (start, now)):
                why.append("no verified fee rule in force during the cycle and today")
            elif not named(rules[0]["verified_by"]) or rules[0]["verified_by"].strip().lower() == b["issuer"]["issued_by"].strip().lower():
                why.append("the fee rule needs a named verifier who is not the issuer")
            if report.verdict != BALANCED:
                why.append(f"{report.verdict} {','.join(sorted({f.kind for f in report.findings}))}".strip())
            if sum(r["net_minor"] for r in s["remittances"]) != s["statement_net_minor"]:
                why.append("payouts do not add up to the statement, so rows are missing")
        except MeshError as e:
            why.append(e.code)
        out += [f"settlement {i} ({ch}): {w}" for w in why]
        good |= set() if why else {ch}
    if len(good) < CHANNELS_NEEDED:
        out.append(f"{len(good)} of {CHANNELS_NEEDED} channels have a complete, balanced cycle")
    return out


def _offer_problem(r: dict[str, Any], now: datetime) -> str:
    end = r["effective_to"]
    return ("no source" if not r["source_ref"] else "no named approver" if not named(r["approved_by"]) else "no end date" if not end
            else "not in force yet" if now < _at(r["effective_from"]) else "expired" if now >= _at(end)
            else "synthetic code" if r["subject"].startswith("SYN") else "")


def _offers(b: dict[str, Any], kinds: tuple[str, ...], now: datetime, unverified: list[str]) -> list[str]:
    out = []
    for kind in kinds:
        rows = [(i, r, _offer_problem(r, now)) for i, r in enumerate(b["offers"]) if r["kind"] == kind]
        bad = [f"offers[{i}] {kind}: {why}" for i, _, why in rows if why]
        unverified += bad
        out += bad or ([] if rows else [f"no {kind}"])
    return out


def _terms(b: dict[str, Any], now: datetime, days: dict[str, int]) -> list[str]:
    out = []
    for ch in b["issuer"]["channel_scope"]:
        for kind in ("return", "warranty"):
            rows = [r for r in b["terms"] if r["kind"] == kind and ch in r["channel_scope"]]
            ok = len(rows) == 1 and named(rows[0]["confirmed_by"]) and bool(rows[0]["source_ref"]) and bool(rows[0]["confirmed_at"]) and _at(rows[0]["confirmed_at"]) <= now
            if not ok:
                out.append(f"{ch}: {kind} terms " + ("missing" if not rows else "ambiguous" if len(rows) > 1 else "not confirmed by a named person with a source"))
            if kind == "return":
                shortest = min((r["window_days"] for r in rows), default=STRICT_DAYS)
                days[ch] = effective_days({"window_days": shortest, "strict_window_days": STRICT_DAYS, "terms_confirmed": ok}) or STRICT_DAYS
    return out


def assess(bundle: Any, pack: Pack, *, now: datetime, key: str = "") -> Assessment:
    a = Assessment()
    if errs := problems("seller-bundle", bundle):
        a.refused = [f"SCHEMA {e}" for e in errs]
        return a
    text = list(_strings(bundle))
    if kinds := sorted({k for s in text for k in pack.redactor(s).kinds}):
        a.refused = [f"PERSONAL_DATA: {', '.join(kinds)}. Digests only"]
        return a
    if any(FORBIDDEN in s.lower() for s in text):
        a.refused = ["FORBIDDEN_SOURCE: the reference SQL dump is no source"]
        return a
    a.refused = _refusals(bundle, pack, now, key)
    a.items = {"B1": _buyer_ids(bundle), "B2": _settlements(bundle, pack.currency, now), "B4": _offers(bundle, ("price", "epp", "purchase_limit"), now, a.unverified),
               "B6": _offers(bundle, ("voucher",), now, a.unverified), "TERMS": _terms(bundle, now, a.return_days)}
    return a


def read(path: Path) -> Any:
    if path.stat().st_size > MAX_BYTES:
        raise ValueError("file too large")
    return json.loads(path.read_text(encoding="utf-8"), object_pairs_hook=_pairs)


def misplaced(path: Path, bundle: Any) -> bool:
    """Real data inside the repository could be committed by mistake."""
    p = path.resolve()
    return p.is_relative_to(ROOT) and not (isinstance(bundle, dict) and bundle.get("sample") is True)


def check_file(path: Path, pack: Pack, now: datetime, key: str) -> Assessment:
    try:
        bundle = read(path)
    except (OSError, ValueError) as e:
        return Assessment([f"UNREADABLE: {type(e).__name__}"])
    if misplaced(path, bundle):
        return Assessment(["INSIDE_REPOSITORY: keep real data outside"])
    return assess(bundle, pack, now=now, key=key)


def gate(pack: Pack, *, runs: int, runs_needed: int, now: datetime | None = None, admission: Path = ADMISSION, env: Callable[[str, str], str] = os.environ.get) -> dict[str, str]:
    """B1 to B6 and the terms for ci_gate.py --release: item -> why it is open. A closed item is left out."""
    try:
        path = Path(json.loads(admission.read_text(encoding="utf-8"))["bundle"])
        a = check_file(path, pack, now or datetime.now(timezone.utc), env(KEY_ENV, ""))
        why = "; ".join(a.refused)
    except (OSError, ValueError, KeyError, TypeError):
        a, why = Assessment(), "no seller bundle has been checked"
    out = {k: f"{title}: {why or '; '.join(a.items[k])}" for k, title in TITLES.items() if why or a.items[k]}
    if runs < runs_needed:
        out["B3"] = f"complete real-model runs: {runs} of {runs_needed}"
    out["B5"] = "reference SQL dump: no proof of origin or permission; not read, not imported"
    return dict(sorted(out.items()))


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("bundle", type=Path)
    ap.add_argument("--pack", default="my")
    ap.add_argument("--dry-run", action="store_true", help="check only; write nothing")
    ap.add_argument("--sign", action="store_true", help="print the signature and stop")
    a = ap.parse_args()
    key = os.environ.get(KEY_ENV, "")
    if a.sign:
        if len(key) < 32:
            ap.error(f"{KEY_ENV} needs at least 32 characters")
        print(signature(read(a.bundle), key))
        return 0
    got = check_file(a.bundle, load_pack(ROOT / "packs" / a.pack), datetime.now(timezone.utc), key)
    for r in got.refused:
        print(f"[REFUSED] {r}")
    for k, why in got.items.items():
        print(f"[{'OPEN' if why else 'OK'}] {k} {TITLES[k]}")
        for w in why:
            print(f"         {w}")
    if got.return_days:
        print("return days that count: " + ", ".join(f"{c}={d}" for c, d in got.return_days.items()))
    print("B3 and B5 cannot be closed by a seller, see docs/release-gates.md")
    if got.refused:
        return 2
    if not a.dry_run:
        ADMISSION.parent.mkdir(parents=True, exist_ok=True)
        ADMISSION.write_text(json.dumps({"bundle": str(a.bundle.resolve()), "checked_at": datetime.now(timezone.utc).isoformat(timespec="seconds")}) + "\n", encoding="utf-8")
        print(f"remembered for the release gate: {ADMISSION.relative_to(ROOT).as_posix()}")
    return 0 if got.closed else 1


if __name__ == "__main__":
    sys.exit(main())
