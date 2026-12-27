"""Money drafts need an amount that the buyer stated. Checked in the gateway, before any core is called.

The model cannot pick the amount: not the full balance, not the price of an order it looked up. A
person can still draft any amount in the tool that owns the money.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass
from typing import Any

from mesh_contracts.context import RequestContext

MODES = ("block", "allow")


def money_fields(args: Any) -> list[tuple[str, Any]]:
    """Name and value of every `*_minor` key at any depth."""
    if isinstance(args, Mapping):
        return [x for k, v in args.items() for x in ([(str(k), v)] if str(k).endswith("_minor") else money_fields(v))]
    if isinstance(args, (list, tuple)):
        return [x for v in args for x in money_fields(v)]
    return []


def money_args(args: Any) -> list[Any]:
    return [v for _, v in money_fields(args)]


@dataclass(frozen=True)
class DraftGuard:
    """What one buyer message allows. The default allows no money draft at all."""

    stated: frozenset[int | None] = frozenset()  # None stands for an amount that cannot be read exactly
    exempt: bool = False

    def verdict(self, args: Any) -> str:
        """'ok', 'exempt' (only the configuration allows it) or 'blocked'."""
        wanted = set(money_args(args))
        if not wanted or (len(self.stated) == 1 and None not in self.stated and wanted == self.stated):
            return "ok"
        # An exemption covers a missing or unclear amount. It never covers another amount than those stated.
        return "exempt" if self.exempt and (not self.stated or wanted <= self.stated - {None}) else "blocked"


class DraftPolicy:
    """Configuration hook: which shops may get drafts without a stated amount. None by default."""

    def __init__(self, mode: str, allow_shops: Iterable[tuple[str, str]], amounts: Callable[[str], set[int | None]]) -> None:
        if mode not in MODES:
            raise ValueError(mode)
        self.mode, self.allow_shops, self._amounts = mode, frozenset(allow_shops), amounts

    @property
    def is_default(self) -> bool:
        return self.mode == "block" and not self.allow_shops

    def __call__(self, ctx: RequestContext, text: str) -> DraftGuard:
        exempt = self.mode == "allow" or (ctx.tenant_id, ctx.shop_id) in self.allow_shops
        return DraftGuard(frozenset(self._amounts(text)), exempt)
