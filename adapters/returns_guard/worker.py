"""Child process that hosts the pinned returns-guard code.

Run by client.py as `python -I -B worker.py <checkout> <cores dir>`. It is the only file here that
may import returns-guard packages, whose top-level names (core, runtime, packs, ...) are generic.

Protocol: JSON lines. The first line in is the setup. After that there is one operation, "call",
limited to three assistant tools. There is no operation to approve, reject, submit or override:
decisions are made in returns-guard's own approver session, outside this process.
"""

from __future__ import annotations

import json
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

checkout, cores_dir = sys.argv[1], sys.argv[2]
sys.path[:0] = [checkout, cores_dir]
_out, sys.stdout = sys.stdout, sys.stderr  # stray prints must not corrupt the protocol

from core.approval import ApprovalStore  # noqa: E402
from core.audit import AuditLog  # noqa: E402
from core.errors import GuardError  # noqa: E402
from core.ledger import RefundLedger  # noqa: E402
from core.money import Money  # noqa: E402
from core.packs import load_pack  # noqa: E402
from core.session import Role, ServerSession  # noqa: E402
from core.storage import MemoryStore, SqliteStore  # noqa: E402
from core.trace import trace_scope  # noqa: E402
from core.workflow import RefundWorkflow  # noqa: E402
from mesh_contracts.context import verify_token  # noqa: E402
from mesh_contracts.errors import MeshError  # noqa: E402
from runtime.tools import ESCALATED, ToolCall, ToolGateway  # noqa: E402

ALLOWED = frozenset({"order.balance", "refund.status", "refund.draft"})
AUDIENCE = "returns_guard"


class NoExecution:
    """Refund gateway and coupon issuer that can only fail. Execution never happens here."""

    def _refuse(self, *a: object, **k: object) -> None:
        raise RuntimeError("execution is not available in the assistant worker")

    refund = lookup = issue = _refuse


def main() -> None:
    setup = json.loads(sys.stdin.readline())
    key, channel_map = bytes.fromhex(setup["key"]), setup["channel_map"]
    # Same clock as the parent, which signs the tokens anyway. Zero unless a test runs at a fixed date.
    offset = timedelta(seconds=setup["clock_offset_s"])
    pack = load_pack(Path(checkout) / "packs" / setup["pack"])
    currency = pack.manifest.currency
    store = SqliteStore(setup["store"]) if setup["store"] else MemoryStore()
    audit = AuditLog(store=store)
    ledger = RefundLedger(audit=audit, store=store)
    none = NoExecution()
    workflow = RefundWorkflow(ledger, ApprovalStore(audit=audit, store=store), none, none, audit, store=store)
    for o in setup["orders"]:
        try:
            ledger.open_order(o["tenant_id"], o["shop_id"], o["order_id"], Money(o["captured_minor"], currency))
        except GuardError as e:
            if e.code != "REFUND_ORDER_EXISTS":  # already seeded in an earlier run of this store
                raise

    def reply(obj: dict) -> None:
        _out.write(json.dumps(obj) + "\n")
        _out.flush()

    def call(req: dict) -> dict:
        ctx = verify_token(req["token"], key, AUDIENCE, datetime.now(timezone.utc) + offset)  # independent of the parent's check
        if req["tool"] not in ALLOWED:
            raise MeshError("TOOL_UNKNOWN")
        session = ServerSession(ctx.tenant_id, ctx.shop_id, Role(ctx.role), ctx.actor_id)
        with trace_scope(ctx.trace_id):
            if ctx.market != pack.manifest.country or ctx.channel_id not in channel_map:
                raise MeshError("CONTEXT_UNKNOWN_CHANNEL")
            rg_ctx = pack.channels.context(ctx.locale, channel_map[ctx.channel_id], audit=audit, session=session)
            gw = ToolGateway(session, workflow, ledger, lambda q: [], audit, currency, context=rg_ctx)
            if ctx.phase == "escalated":
                gw.narrow(ESCALATED, "mesh phase")
            r = gw.execute(ToolCall(req["tool"], req["args"]))
        return {"ok": r.ok, "code": r.code, "value": r.value}

    reply({"ready": True})
    for line in sys.stdin:
        req = json.loads(line)
        try:
            if req.get("op") != "call":
                raise MeshError("TOOL_UNKNOWN")
            out = call(req)
        except (MeshError, GuardError) as e:
            out = {"ok": False, "code": e.code, "value": None}
        except Exception as e:  # noqa: BLE001 - keep serving; details go to stderr only
            print(f"worker error: {type(e).__name__}", file=sys.stderr)
            out = {"ok": False, "code": "TOOL_FAILED", "value": None}
        reply({"id": req.get("id"), **out})


if __name__ == "__main__":
    main()
