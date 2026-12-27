"""A complete invented seller bundle, so that tests can break one thing at a time. Nobody and nothing in it is real."""

import copy
import json
from datetime import datetime, timezone
from pathlib import Path

from mesh_runtime.packs import load_pack
from scripts import onboard

ROOT = Path(__file__).resolve().parents[1]
NOW = datetime(2026, 12, 27, 4, 0, tzinfo=timezone.utc)
KEY = "k" * 32
TEMPLATE = ROOT / "packs/my/ingestion/bundle.template.json"


def complete(change=lambda b: None, *, sign=True):
    b = json.loads(TEMPLATE.read_text(encoding="utf-8"))
    b["sample"] = False
    b["issuer"].update(issued_by="Invented Issuer", authorization_ref="contract 1")
    for r in b["buyer_identity"]:
        r.update(in_signed_message=True, evidence_ref="interface document 1")
    for s in b["settlements"]:
        s["fee_rule"] = {"version": "1", "basis": "verified", "source": "rate card 1", "verified_by": "Invented Verifier", "currency": "MYR", "fixed_minor": 300,
                         "rate_bps": 200, "valid_from": "2026-11-01T00:00:00+08:00", "valid_until": "2027-11-01T00:00:00+08:00"}
    for o in b["offers"]:
        o.update(effective_to="2027-02-01T00:00:00+08:00", source_ref="price list 1", approved_by="Invented Approver")
    for t in b["terms"]:
        t.update(confirmed_by="Invented Manager", confirmed_at="2026-12-19T09:00:00+08:00", source_ref="terms 1")
    change(b)
    if sign:
        b["signature"] = {"alg": "hmac-sha256", "value": onboard.signature(b, KEY)}
    return copy.deepcopy(b)


def judge(b, *, key=KEY, now=NOW):
    return onboard.assess(b, load_pack(ROOT / "packs/my"), now=now, key=key)
