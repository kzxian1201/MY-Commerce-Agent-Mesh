from __future__ import annotations

import itertools
import json

from adapters.channels.simulator import sign
from adapters.compose import Slice
from evals.clock import NOW, frozen_date  # noqa: F401 - NOW is used by tests
from mesh_contracts.context import ChannelBinding
from mesh_runtime.loop import ModelStep, ToolCall

BUYER = "syn-buyer-1"
SECRET = b"channel-secret-for-tests"
SHOP_A = ChannelBinding("t-demo", "shop-a", "ch_01", "mixed")
SHOP_B = ChannelBinding("t-demo", "shop-b", "ch_01", "mixed")


_IDS = itertools.count(1)


def new_id() -> str:
    """The journal of the shared slice remembers ids, as a real channel would."""
    return f"m-{next(_IDS)}"


def open_slice(**kw) -> Slice:
    return Slice(**{"clock": frozen_date(), **kw})


def buyer_ctx(mesh, binding=SHOP_A, *, buyer=BUYER, conversation="c-1", actor="assistant", role="agent"):
    """A context as the channel would mint it for a message of this buyer."""
    return mesh.issuer.mint(binding, actor_id=actor, role=role, **mesh.channel(binding, SECRET).refs(buyer, conversation))


def raw_message(text="Hi kak, order SYN-1001 sampai rosak, boleh refund RM45 tak?", mid=None, **extra) -> bytes:
    """Every message is its own conversation unless a test names one."""
    mid = mid or new_id()
    return json.dumps({"schema_version": "1.1.0", "external_message_id": mid, "external_conversation_id": f"c-{mid}", "external_buyer_id": BUYER,
                       "sent_at": "2026-12-26T12:00:00+08:00", "text": text, **extra}).encode()


def signed(raw: bytes) -> tuple[bytes, str]:
    return raw, sign(SECRET, raw)


def calls(*items) -> ModelStep:
    return ModelStep("scripted-1", calls=tuple(ToolCall(n, a) for n, a in items))


def final(text, *citations) -> ModelStep:
    return ModelStep("scripted-1", reply=text, citations=tuple(citations))
