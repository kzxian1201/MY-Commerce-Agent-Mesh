"""Policy and promotion lookup.

Validity, channel and arithmetic are exact and structured. Only the choice between several valid
policies is a lexical match. No balances, order or approval state are ever stored here.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Iterable
from datetime import datetime
from itertools import zip_longest
from typing import Any

from mesh_contracts.context import RequestContext
from mesh_contracts.errors import MeshError
from mesh_contracts.port import CorePort, ToolResult
from mesh_contracts.schema import validate
from mesh_knowledge.semantic import SURE, UNSURE, ExemplarSearch

_ALL_ROLES = ["viewer", "agent", "finance_approver", "owner"]
_READ = {"version": "1.0.0", "core_id": "knowledge", "risk_tier": "read", "model_exposable": True, "roles": _ALL_ROLES,
         "phases": ["intake", "escalated"], "timeout_ms": 2000, "on_timeout": "error"}
SPECS = [
    {**_READ, "name": "policy.lookup", "description": "Find shop policy that is valid now on this channel. Cite the returned refs.",
     "args_schema": {"type": "object", "additionalProperties": False, "required": ["query"],
                     "properties": {"query": {"type": "string", "minLength": 1, "maxLength": 500}}}},
    {**_READ, "name": "promotion.check",
     "description": "Check promotion codes against a subtotal in minor units. The subtotal must be an amount the buyer wrote "
                    "or one that a tool returned as subtotal_minor; never estimate it. Tax is not calculated.",
     "args_schema": {"type": "object", "additionalProperties": False, "required": ["codes", "subtotal_minor"],
                     "properties": {"codes": {"type": "array", "minItems": 1, "maxItems": 3, "uniqueItems": True,
                                              "items": {"type": "string", "pattern": "^[A-Z0-9]{2,32}$"}},
                                    "subtotal_minor": {"type": "integer", "minimum": 1, "maximum": 1000000000}}}},
]
_WINDOW = {"channel_ids": {"type": "array", "minItems": 1, "uniqueItems": True, "items": {"type": "string", "pattern": "^(\\*|ch_[a-z0-9]{2,30})$"}},
           "valid_from": {"type": "string", "format": "date-time"}, "valid_until": {"type": ["string", "null"], "format": "date-time"},
           "version": {"type": "string", "pattern": "^[0-9A-Za-z.-]{1,32}$"}, "synthetic": {"type": "boolean"}}
_ORIGIN = {"data_origin": {"type": "string", "pattern": "^[a-z0-9_]{3,60}$"}, "source_url": {"type": "string", "pattern": "^https://"},
           "observed_at": {"type": "string", "format": "date-time"}}  # optional: a fee table or test row may not have it
POLICY_SCHEMA = {
    "type": "object", "additionalProperties": False,
    "required": ["policy_id", "keywords", "text", *_WINDOW],
    "properties": {**_WINDOW, **_ORIGIN, "policy_id": {"type": "string", "pattern": "^[a-z0-9-]{2,64}$"},
                   "keywords": {"type": "array", "minItems": 1, "items": {"type": "string", "minLength": 1}},
                   "text": {"type": "string", "minLength": 1, "maxLength": 2000},
                   "window_days": {"type": ["integer", "null"], "minimum": 1, "maximum": 365},  # days after delivery; None: not a return policy
                   # False: nobody confirmed the terms of this channel, so the shorter of the two limits counts
                   "terms_confirmed": {"type": "boolean"}, "strict_window_days": {"type": "integer", "minimum": 1, "maximum": 365},
                   "person_only": {"type": "boolean"}}}  # a request that matches is not drafted, a person decides
PROMOTION_SCHEMA = {
    "type": "object", "additionalProperties": False,
    "required": ["code", "funded_by", "min_spend_minor", "fixed_minor", "rate_bps", "cap_minor", "stack_group", *_WINDOW],
    "properties": {**_WINDOW, **_ORIGIN, "code": {"type": "string", "pattern": "^[A-Z0-9]{2,32}$"}, "funded_by": {"enum": ["seller", "platform"]},
                   "min_spend_minor": {"type": "integer", "minimum": 0}, "fixed_minor": {"type": ["integer", "null"], "minimum": 1},
                   "rate_bps": {"type": ["integer", "null"], "minimum": 1, "maximum": 10000}, "cap_minor": {"type": ["integer", "null"], "minimum": 1},
                   "stack_group": {"type": ["string", "null"]}}}
_ASCII_WORD = re.compile(r"[\x00-\x7f]+")


def _dt(v: str | None) -> datetime | None:
    return datetime.fromisoformat(v) if v else None


def _check(rows: Iterable[dict[str, Any]], schema: dict[str, Any], key: str) -> tuple[dict[str, Any], ...]:
    rows = tuple(rows)
    for r in rows:
        errs = validate(r, schema)
        if errs:
            raise MeshError("KNOWLEDGE_INVALID", "; ".join(errs))
        if r["valid_until"] and _dt(r["valid_until"]) <= _dt(r["valid_from"]):
            raise MeshError("KNOWLEDGE_INVALID", f"{r[key]}: empty validity window")
        if key == "code" and (r["fixed_minor"] is None) == (r["rate_bps"] is None):
            raise MeshError("KNOWLEDGE_INVALID", f"{r[key]}: needs exactly one of fixed_minor and rate_bps")
    for i, a in enumerate(rows):
        for b in rows[:i]:
            if a[key] == b[key] and (a["version"] == b["version"] or _overlap(a, b)):
                raise MeshError("KNOWLEDGE_INVALID", f"{a[key]}: duplicate or overlapping versions")
    return rows


def _overlap(a: dict[str, Any], b: dict[str, Any]) -> bool:
    channels = "*" in a["channel_ids"] + b["channel_ids"] or set(a["channel_ids"]) & set(b["channel_ids"])
    a_end, b_end = _dt(a["valid_until"]), _dt(b["valid_until"])
    return bool(channels) and (b_end is None or _dt(a["valid_from"]) < b_end) and (a_end is None or _dt(b["valid_from"]) < a_end)


def _hit(keyword: str, query: str) -> bool:
    """A keyword is a word or phrase. "return + mistake" needs both parts anywhere, in any order; "!refund" must be
    absent; "deliver*" matches the beginning of a word."""
    def one(k: str) -> bool:
        if k.startswith("!"):
            return not one(k[1:])
        if _ASCII_WORD.fullmatch(k):
            tail = "" if k.endswith("*") else "(?![a-z0-9])"
            return re.search(rf"(?<![a-z0-9]){re.escape(k.rstrip('*'))}{tail}", query) is not None
        return k in query  # scripts written without spaces
    return all(one(k) for k in keyword.lower().split(" + "))


def effective_days(policy: dict[str, Any]) -> int | None:
    """The return window that counts. Unconfirmed terms never give more than the strict limit."""
    days = policy.get("window_days")
    return min(days, policy.get("strict_window_days", days)) if days and policy.get("terms_confirmed") is False else days


class KnowledgeCore(CorePort):
    buyer_text_tools = frozenset({"policy.lookup"})

    def __init__(self, key: bytes, policies: Iterable[dict[str, Any]], promotions: Iterable[dict[str, Any]], *,
                 normalize: Callable[[str], str], screen: Callable[[str], tuple[str, ...]], second: ExemplarSearch | None = None, **kw: Any) -> None:
        super().__init__("knowledge", key, SPECS, **kw)
        self._policies = _check(policies, POLICY_SCHEMA, "policy_id")
        self._promotions = _check(promotions, PROMOTION_SCHEMA, "code")
        self._normalize, self._screen, self._second = normalize, screen, second

    def _live(self, row: dict[str, Any], ctx: RequestContext) -> bool:
        end = _dt(row["valid_until"])
        return (("*" in row["channel_ids"] or ctx.channel_id in row["channel_ids"])
                and _dt(row["valid_from"]) <= self._clock() and (end is None or self._clock() < end))

    def _dispatch(self, ctx: RequestContext, token: str, name: str, args: dict[str, Any]) -> ToolResult:
        return self._lookup(ctx, args["query"], args["buyer_text"]) if name == "policy.lookup" else self._promotion(ctx, args)

    def _ranked(self, ctx: RequestContext, text: str) -> list[dict[str, Any]]:
        q = self._normalize(text).lower()
        scored = [(sum(_hit(k, q) for k in p["keywords"]), p) for p in self._policies if self._live(p, ctx)]
        return [p for s, p in sorted(scored, key=lambda x: (-x[0], x[1]["policy_id"])) if s]

    def needs_person(self, ctx: RequestContext, buyer_text: str) -> bool:
        """True if what the buyer wrote matches a policy that leaves the decision to a person. Not a tool."""
        return any(p.get("person_only") for p in self._ranked(ctx, buyer_text))

    def window_days(self, ctx: RequestContext, buyer_text: str) -> int | None:
        """Return window in days for what the buyer wrote. Not a tool: the model cannot ask for another one.

        The shortest window wins among the policies the text matches. If it matches no return policy, there is
        no window: a person decides, and nothing is guessed.
        """
        return min((d for p in self._ranked(ctx, buyer_text) if (d := effective_days(p))), default=None)

    def terms_confirmed(self, ctx: RequestContext, buyer_text: str) -> bool:
        """True only if every return policy that matches has terms a person confirmed. Not a tool."""
        rows = [p for p in self._ranked(ctx, buyer_text) if p.get("window_days")]
        return bool(rows) and all(p.get("terms_confirmed") is True for p in rows)

    def _lookup(self, ctx: RequestContext, query: str, buyer_text: str = "") -> ToolResult:
        """Search with the model's query and with the buyer's own words. A model tends to rewrite the question
        into words the index does not have. Results alternate, so neither side can crowd out the other.

        `match` says how sure the result is: "buyer_words", "second_search" (no keyword, but clearly close to a known
        question), "query_only" (only the model's wording led to it), "unsure" or "none". The loop answers from the first two.
        Return windows and refund drafts never use the second search: they need a keyword in the buyer's words.
        """
        own, state = self._ranked(ctx, buyer_text), None
        if not own and self._second and buyer_text:
            live = {p["policy_id"]: p for p in self._policies if self._live(p, ctx)}
            found = self._second.propose(buyer_text, live, self._normalize)
            state = UNSURE if found.state == SURE and live[found.policy_id].get("person_only") else found.state
            own = [live[found.policy_id]] if state == SURE else []
        both, sure = zip_longest(self._ranked(ctx, query), own), {f"{p['policy_id']}@{p['version']}" for p in own}
        hits = list({(p["policy_id"], p["version"]): p for pair in both for p in pair if p}.values())[:3]
        docs, refs, withheld = [], [], 0
        for p in hits:
            if self._screen(p["text"]):
                withheld += 1  # not returned, not citable, so it cannot count as evidence
                continue
            ref = f"{p['policy_id']}@{p['version']}"
            docs.append({"ref": ref, "text": p["text"], "synthetic": p["synthetic"]})
            refs.append(ref)
        match = (("second_search" if state == SURE else "buyer_words") if sure & set(refs) else "query_only" if refs
                 else "unsure" if state == UNSURE else "none")
        return ToolResult(True, value={"documents": docs, "withheld": withheld, "match": match, **({"second_search": state} if state else {})}, refs=tuple(refs))

    def _promotion(self, ctx: RequestContext, args: dict[str, Any]) -> ToolResult:
        rows = []
        for code in args["codes"]:
            row = next((p for p in self._promotions if p["code"] == code and self._live(p, ctx)), None)
            if row is None:
                raise MeshError("PROMOTION_NOT_APPLICABLE")
            rows.append(row)
        subtotal, groups = args["subtotal_minor"], [r["stack_group"] for r in rows]
        if len(rows) > 1 and (None in groups or len(set(groups)) != len(groups)):
            raise MeshError("PROMOTION_NOT_APPLICABLE", "codes cannot be combined")
        lines, total = [], 0
        for r in rows:
            ok = subtotal >= r["min_spend_minor"]
            # Every discount is computed on the original subtotal, rounded down to whole minor units.
            amount = 0 if not ok else r["fixed_minor"] if r["fixed_minor"] is not None else subtotal * r["rate_bps"] // 10_000
            if r["cap_minor"] is not None:
                amount = min(amount, r["cap_minor"])
            amount = min(amount, subtotal - total)
            total += amount
            lines.append({"code": r["code"], "eligible": ok, "discount_minor": amount, "funded_by": r["funded_by"]})
        refs = tuple(f"promo-{r['code']}@{r['version']}" for r in rows)
        return ToolResult(True, value={"lines": lines, "discount_minor": total, "tax": "not_calculated"}, refs=refs)
