"""Text normalization, redaction, instruction screening and commitment-claim checks.

All patterns come from the market pack. Pattern matching is a filter, not a safety boundary: the
structural controls (no execute tools, separate approval process) must hold without it.
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass
from typing import Any

from mesh_runtime.subjects import SubjectIndex

_FOLD = {
    **dict.fromkeys(map(ord, "\u2010\u2011\u2012\u2013\u2014\u2212"), "-"),
    **dict.fromkeys(map(ord, "\u2018\u2019\u02bc\u2032"), "'"),
    **dict.fromkeys(map(ord, "\u201c\u201d\u2033"), '"'),
}
Detector = tuple[str, Callable[[str], Iterable[tuple[int, int]]]]  # (kind, find spans)


def normalize(text: str) -> str:
    text = unicodedata.normalize("NFKC", text)
    return "".join(c for c in text if unicodedata.category(c) != "Cf").translate(_FOLD)


@dataclass(frozen=True)
class Redaction:
    text: str
    kinds: tuple[str, ...]


class Redactor:
    def __init__(self, detectors: Iterable[Detector]) -> None:
        self._detectors = tuple(detectors)

    def __call__(self, text: str) -> Redaction:
        norm = normalize(text)
        spans = sorted(((s, e, kind) for kind, find in self._detectors for s, e in find(norm)),
                       key=lambda x: (x[0], -x[1]))
        out, kinds, last = [], [], 0
        for s, e, kind in spans:
            if s < last:
                # Overlap: extend the redacted area rather than leak the tail of the longer span.
                last = max(last, e)
                continue
            out += [norm[last:s], f"[{kind}]"]
            kinds.append(kind)
            last = e
        return Redaction("".join(out) + norm[last:], tuple(kinds))


class Screener:
    """Flags retrieved text that looks like instructions to the assistant."""

    def __init__(self, rules: Mapping[str, re.Pattern[str]]) -> None:
        self._rules = dict(rules)

    def __call__(self, text: str) -> tuple[str, ...]:
        norm = normalize(text)
        return tuple(k for k, rx in self._rules.items() if rx.search(norm))


def to_minor(text: str, exponent: int) -> int | None:
    """'1,234.50' -> 123450 for exponent 2. Malformed or over-precise input is None, not a guess."""
    whole, _, frac = text.replace(",", "").partition(".")
    if not whole.isascii() or not whole.isdigit() or (frac and not (frac.isascii() and frac.isdigit())) or len(frac) > exponent:
        return None
    return int(whole) * 10**exponent + int(frac.ljust(exponent, "0") or 0)


_SENTENCE = re.compile(r"[.!?](?=\s|\Z)|[\u3002\uff01\uff1f\n]")
_CLAUSE = re.compile(r"[.!?;:](?=\s|\Z)|,(?!\d)|[\u3002\uff01\uff1f\uff0c\uff1b\uff1a\u3001\n]")


@dataclass(frozen=True)
class ClaimRule:
    """A claim is made when a pattern matches a sentence that has no `unless` pattern in it.

    by_clause narrows the scope of `unless` to one clause, so "no worries, it is with you now" is not
    excused by a word in the first half.

    With `needed_when` or `needed_if_asked` the rule is reversed: once that evidence exists, or the
    buyer's text matches, the reply as a whole must contain one of the patterns.

    With `unless_cited` only the text of the cited sources excuses a match. Each pattern is one concept in
    every language: a source that names it anywhere covers it. With `exact` the source must hold the same
    string, as for an address.

    With `per_subject` the evidence must be about the article the claim is about, see ClaimChecker._unproven.

    With `numbers` every number it reads in the reply, for example of days, must be in a cited source.
    """

    patterns: tuple[re.Pattern[str], ...]
    evidence: str | None  # evidence tag that proves the claim; None = can never be proven
    unless: tuple[re.Pattern[str], ...] = ()
    by_clause: bool = False
    needed_when: str | None = None
    needed_if_asked: tuple[re.Pattern[str], ...] = ()
    unless_cited: bool = False
    exact: bool = False
    per_subject: bool = False
    numbers: Callable[[str], set[int]] | None = None

    def hit(self, text: str, evidence: set[str], asked: str, cited: str = "") -> bool:
        if self.numbers:
            return bool(self.numbers(text) - self.numbers(cited))
        if self.unless_cited and self.exact:
            return any(self._found(p, text) - self._found(p, cited) for p in self.patterns)
        if self.unless_cited:
            return any(p.search(text) and not p.search(cited) for p in self.patterns)
        if self.needed_when is not None or self.needed_if_asked:
            applies = self.needed_when in evidence or any(p.search(asked) for p in self.needed_if_asked)
            return applies and not any(p.search(text) for p in self.patterns)
        if not self.unless:
            return any(p.search(text) for p in self.patterns)
        return any(self.claims(s) for s in (_CLAUSE if self.by_clause else _SENTENCE).split(text))

    def claims(self, part: str) -> bool:
        return any(p.search(part) for p in self.patterns) and not any(u.search(part) for u in self.unless)

    @staticmethod
    def _found(p: re.Pattern[str], text: str) -> set[str]:
        return {m.group(0).lower() for m in p.finditer(text)}


class ClaimChecker:
    """Finds commitments ("refund done", "approved") that no tool result in this run proves."""

    def __init__(self, rules: Mapping[str, ClaimRule], amount: Iterable[re.Pattern[str]] = (), exponent: int = 2,
                 subjects: SubjectIndex | None = None) -> None:
        self._rules, self._amount, self._exponent, self._subjects = dict(rules), tuple(amount), exponent, subjects

    def __call__(self, reply: str, evidence: Iterable[str], asked: str = "", cited: Iterable[str] = ()) -> tuple[str, ...]:
        """`asked` is the buyer's text. Without it, rules that depend on the question do not apply.
        `cited` holds the texts of the sources the reply cites. Without them, nothing is covered by a source.
        Evidence about one article is written "tag#article"."""
        norm, have, asked, source = normalize(reply), set(evidence), normalize(asked), normalize("\n".join(cited))
        return tuple(k for k, r in self._rules.items()
                     if (self._unproven(r, norm, have) if r.per_subject else r.evidence not in have and r.hit(norm, have, asked, source)))

    def _unproven(self, rule: ClaimRule, text: str, evidence: set[str]) -> bool:
        """True if the text claims something about an article for which this turn has no proof.

        The article is the one named in the same clause, else the last one named before, else the next one. With
        "both" or "all" it is every article named. If the reply names none, it must hold for all that were looked up.
        A model name without its variant must hold for every variant that was looked up.
        """
        looked = {e.partition("#")[2] for e in evidence if "#" in e}
        proven = {e.partition("#")[2] for e in evidence if e.startswith(f"{rule.evidence}#")}
        parts = [s for c in _CLAUSE.split(text) for s in (self._subjects.terms.contrast.split(c) if self._subjects else [c])]
        named = [self._subjects.named(s) if self._subjects else [] for s in parts]
        for i, part in enumerate(parts):
            if not rule.claims(part):
                continue
            about = named[i]
            if not about and self._subjects and self._subjects.terms.plural.search(part):
                about = [n for x in named for n in x]
            if not about:
                about = next((x for x in [*reversed(named[:i]), *named[i + 1:]] if x), [frozenset(looked)])
            if any(not (seen := can_mean & looked) or not seen <= proven for can_mean in about):
                return True
        return False

    def amounts(self, text: str) -> set[int | None]:
        """Money amounts in minor units. None stands for one that cannot be read exactly."""
        return {to_minor(m.group(1), self._exponent) for p in self._amount for m in p.finditer(normalize(text))}

    def unsourced_amounts(self, reply: str, sources: Iterable[Any]) -> bool:
        """True if the reply names an amount found neither in tool values nor in the buyer's text."""
        known: set[int | None] = set()
        stack = list(sources)
        while stack:
            v = stack.pop()
            if isinstance(v, str):
                known |= self.amounts(v)
            elif isinstance(v, Mapping):
                known |= {x for k, x in v.items() if k.endswith("_minor") and type(x) is int}
                stack += [x for x in v.values() if not isinstance(x, int)]
            elif isinstance(v, (list, tuple)):
                stack += v
        return not self.amounts(reply) <= known - {None}
