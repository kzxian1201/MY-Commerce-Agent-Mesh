"""Block network access for scripted runs, so no gate can use up a provider's daily quota by mistake."""

from __future__ import annotations

import os
import socket

SETTINGS = ("LLM_API_KEY", "LLM_BASE_URL", "LLM_MODEL", "LLM_JUDGE_MODEL")


class NetworkForbidden(RuntimeError):
    pass


def forbid_network() -> None:
    """For the whole process: provider settings are dropped and only loopback connections work."""
    for name in SETTINGS:
        os.environ.pop(name, None)
    real = socket.socket.connect

    def connect(self: socket.socket, address: object) -> None:
        if isinstance(address, tuple) and address[0] not in ("127.0.0.1", "::1", "localhost"):
            raise NetworkForbidden("network access in an offline run")
        return real(self, address)
    if not getattr(real, "offline", False):
        connect.offline = True
        socket.socket.connect = connect
