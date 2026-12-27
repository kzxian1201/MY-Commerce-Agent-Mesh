"""A clock for tests and evals that starts at a fixed date and runs at normal speed.

Synthetic vouchers, delivery dates and return windows depend on the date. With the real clock the same
case would change its result on its own, for example on 2027-01-01 when the vouchers end.
"""

from __future__ import annotations

from datetime import datetime, timezone

from mesh_contracts.context import Clock, utc_now

NOW = datetime(2026, 12, 26, 4, 0, tzinfo=timezone.utc)


def frozen_date(start: datetime = NOW) -> Clock:
    # Shifted, not stopped: signed contexts must be able to expire, and the external process needs the same time.
    delta = start - utc_now()
    return lambda: utc_now() + delta
