import pytest

from mesh_contracts.errors import MeshError
from tests.helpers import SECRET, SHOP_A, new_id, raw_message, signed


@pytest.fixture
def channel(mesh):
    return mesh.channel(SHOP_A, SECRET)


def code_of(fn):
    with pytest.raises(MeshError) as e:
        fn()
    return e.value.code


def test_context_comes_from_the_binding(channel):
    env, ctx = channel.receive(*signed(raw_message(external_ref="tr-" + "f" * 32)))
    assert (ctx.shop_id, ctx.market, ctx.channel_id, ctx.role) == ("shop-a", "MY", "ch_01", "agent")
    assert ctx.trace_id != env["external_ref"]


def test_bad_signature_is_checked_first(channel):
    assert code_of(lambda: channel.receive(b"not json", "00")) == "CHANNEL_BAD_SIGNATURE"
    assert code_of(lambda: channel.receive(raw_message(), "\u00e9")) == "CHANNEL_BAD_SIGNATURE"


@pytest.mark.parametrize("raw,code", [
    (raw_message(shop_id="shop-b"), "SCOPE_CALLER_FIELD"),
    (raw_message(attachments=[{"media_type": "a", "ref": "b", "role": "owner"}]), "SCOPE_CALLER_FIELD"),
    (raw_message(extra=1), "ENVELOPE_INVALID"), (b"\xff", "ENVELOPE_INVALID"), (b"[]", "ENVELOPE_INVALID"),
])
def test_bad_messages(channel, raw, code):
    assert code_of(lambda: channel.receive(*signed(raw))) == code


def test_redelivery_is_accepted_once(channel):
    mid = new_id()
    assert channel.receive(*signed(raw_message(mid=mid))) is not None
    assert channel.receive(*signed(raw_message(mid=mid))) is None
    assert code_of(lambda: channel.receive(*signed(raw_message("other text", mid=mid)))) == "CHANNEL_ID_REUSED"


def test_out_of_order_messages_are_not_dropped(channel):
    assert channel.receive(*signed(raw_message(mid="z-2", sent_at="2026-12-26T12:05:00+08:00")))
    assert channel.receive(*signed(raw_message(mid="z-1", sent_at="2026-12-26T12:00:00+08:00")))
