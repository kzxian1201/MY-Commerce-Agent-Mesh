from __future__ import annotations

import itertools
import json
from datetime import datetime, timezone

from adapters.channels.simulator import sign
from mesh_contracts.context import ChannelBinding
from mesh_runtime.loop import ModelStep, ToolCall

NOW = datetime(2026, 12, 26, 4, 0, tzinfo=timezone.utc)
SECRET = b"channel-secret-for-tests"
SHOP_A = ChannelBinding("t-demo", "shop-a", "ch_01", "mixed")
SHOP_B = ChannelBinding("t-demo", "shop-b", "ch_01", "mixed")


_IDS = itertools.count(1)


def new_id() -> str:
    """The journal of the shared slice remembers ids, as a real channel would."""
    return f"m-{next(_IDS)}"


def raw_message(text="Hi kak, order SYN-1001 sampai rosak, boleh refund RM45 tak?", mid=None, **extra) -> bytes:
    return json.dumps({"schema_version": "1.0.0", "external_message_id": mid or new_id(), "external_conversation_id": "c-1",
                       "sent_at": "2026-12-26T12:00:00+08:00", "text": text, **extra}).encode()


def signed(raw: bytes) -> tuple[bytes, str]:
    return raw, sign(SECRET, raw)


def calls(*items) -> ModelStep:
    return ModelStep("scripted-1", calls=tuple(ToolCall(n, a) for n, a in items))


def final(text, *citations) -> ModelStep:
    return ModelStep("scripted-1", reply=text, citations=tuple(citations))
