"""Run one blocking call with a wall-clock limit.

Python cannot kill a thread. After a timeout the worker thread is abandoned (daemon), and its
late result is dropped. Callers must treat a timed-out state change as "unknown", not "failed".
"""

from __future__ import annotations

import threading
from collections.abc import Callable
from typing import Any


class BoundedTimeout(Exception):
    pass


def run_bounded(fn: Callable[[], Any], seconds: float) -> Any:
    box: dict[str, Any] = {}

    def work() -> None:
        try:
            box["value"] = fn()
        except BaseException as e:  # noqa: BLE001 - re-raised in the calling thread
            box["error"] = e

    t = threading.Thread(target=work, daemon=True)
    t.start()
    t.join(max(0.0, seconds))
    if t.is_alive():
        raise BoundedTimeout
    if "error" in box:
        raise box["error"]
    return box["value"]
