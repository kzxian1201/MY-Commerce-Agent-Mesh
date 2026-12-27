"""Which catalogue articles a text names.

The pack says what a model name, an article code and an option (storage, colour) look like. This module only maps
them to articles. A name that looks like a model but is not in the catalogue is reported too, as an empty set:
"unknown article" must never be read as "no article".
"""

from __future__ import annotations

import re
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True)
class ProductTerms:
    model: re.Pattern[str]  # a model name in running text
    model_key: Callable[[str], str]  # spelling variants of one model give one key
    code: re.Pattern[str]  # an article code, or the beginning of one
    options: Mapping[str, Callable[[str], set[str]]]  # dimension -> values that a text names
    plural: re.Pattern[str]  # "both", "all": the clause is about every article named
    contrast: re.Pattern[str]  # "but": starts a new statement within a clause


class SubjectIndex:
    def __init__(self, products: Iterable[Mapping[str, Any]], terms: ProductTerms) -> None:
        self.terms = terms
        self._options = {p["sku"]: p["options"] for p in products}
        self._models: dict[str, set[str]] = {}
        for p in products:
            if not (m := terms.model.search(p["family"])):
                raise ValueError(f"{p['sku']}: family is not recognised as a model name")
            self._models.setdefault(terms.model_key(m.group(0)), set()).add(p["sku"])

    def named(self, text: str) -> list[frozenset[str]]:
        """One set per mention: the articles it can mean. Empty if it means none of the catalogue."""
        out = [frozenset(s for s in self._options if s.startswith(m.group(0).upper())) for m in self.terms.code.finditer(text)]
        wanted = {k: found for k, find in self.terms.options.items() if (found := find(text))}
        for m in self.terms.model.finditer(text):
            skus = self._models.get(self.terms.model_key(m.group(0)), set())
            out.append(frozenset(s for s in skus if all(self._options[s].get(k) in (None, *found) for k, found in wanted.items())))
        return out
