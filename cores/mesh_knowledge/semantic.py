"""Second search for a policy, used only when the buyer's words hit no keyword.

It proposes a candidate and never decides: the core has already dropped policies of another channel or date, and only
keywords open a refund draft (see KnowledgeCore). An unsure proposal ends with a person.

An `Embedder` turns texts into vectors. Two exist:
  CharNgrams                      in this file; standard library, same result on every machine. It compares spelling, not
                                  meaning: it helps with typos, inflection and word order, not with new words.
  adapters/embeddings/loopback    a sentence model served on this machine, for real semantic search.
If an embedder fails, `propose` raises nothing and proposes nothing, so the lookup is the keyword lookup.
"""

from __future__ import annotations

import math
import re
from collections import Counter
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from typing import Any, Protocol

from mesh_contracts.errors import MeshError
from mesh_contracts.schema import validate

Vector = Mapping[Any, float]
SURE, UNSURE, NOTHING, DOWN = "sure", "unsure", "nothing", "down"
CONFIG_SCHEMA = {
    "type": "object", "additionalProperties": False, "required": ["version", "mode", "embedder", "min_score_bps", "min_margin_bps", "exemplars"],
    "properties": {
        "version": {"type": "string", "pattern": "^[0-9A-Za-z.-]{1,32}$"},
        "mode": {"enum": ["keyword", "hybrid"]},  # keyword: the second search is not used
        "embedder": {"type": "string", "pattern": "^[a-z0-9][a-z0-9.:-]{1,60}$"},
        "min_score_bps": {"type": "integer", "minimum": 1, "maximum": 10000}, "min_margin_bps": {"type": "integer", "minimum": 0, "maximum": 10000},
        "exemplars": {"type": "array", "minItems": 1, "items": {
            "type": "object", "additionalProperties": False, "required": ["id", "text", "policy_ids"],
            "properties": {"id": {"type": "string", "pattern": "^[A-Za-z0-9-]{2,40}$"}, "text": {"type": "string", "minLength": 2, "maxLength": 500},
                           "language": {"type": "string"}, "channel_id": {"type": "string"},
                           # Versions of one rule for different channels belong together. Empty: a question no policy answers.
                           "policy_ids": {"type": "array", "uniqueItems": True, "items": {"type": "string", "pattern": "^[a-z0-9-]{2,64}$"}}}}}}}


class Embedder(Protocol):
    name: str

    def embed(self, texts: Sequence[str]) -> list[Vector]: ...


@dataclass(frozen=True)
class Proposal:
    state: str  # SURE, UNSURE, NOTHING or DOWN
    policy_id: str | None = None
    score_bps: int = 0
    margin_bps: int = 0


def cosine(a: Vector, b: Vector) -> float:
    if len(b) < len(a):
        a, b = b, a
    norm = math.sqrt(sum(v * v for v in a.values()) * sum(v * v for v in b.values()))
    return sum(v * b.get(k, 0.0) for k, v in a.items()) / norm if norm else 0.0


_WORDS = re.compile(r"[a-z0-9']+")
_OTHER = re.compile(r"[^\W\d_a-z]+")


class CharNgrams:
    """Letter groups of 3 to 5 inside a word, whole words, and groups of 1 and 2 characters in scripts without spaces."""
    name = "char-ngrams"

    def embed(self, texts: Sequence[str]) -> list[Vector]:
        return [self._one(t.lower()) for t in texts]

    @staticmethod
    def _one(text: str) -> Vector:
        n: Counter[str] = Counter()
        for w in _WORDS.findall(text):
            n[f"={w}"] += 1
            padded = f"<{w}>"
            n.update(padded[i:i + k] for k in (3, 4, 5) for i in range(len(padded) - k + 1))
        for run in _OTHER.findall(text):
            n.update(run[i:i + k] for k in (1, 2) for i in range(len(run) - k + 1))
        return {g: 1 + math.log(c) for g, c in n.items()}


def keyword_exemplars(policies: Iterable[Mapping[str, Any]]) -> list[dict[str, Any]]:
    """Every keyword phrase of the policies as an example, without the parts that must be absent."""
    of: dict[str, set[str]] = {}
    for p in policies:
        for k in p["keywords"]:
            if len(text := " ".join(x.strip("*") for x in k.split(" + ") if not x.startswith("!"))) > 1:
                of.setdefault(text, set()).add(p["policy_id"])
    return [{"id": f"keyword-{i}", "text": t, "policy_ids": sorted(ids)} for i, (t, ids) in enumerate(sorted(of.items()))]


class ExemplarSearch:
    """Nearest labelled example. The margin is the distance to the best example with another label, "no policy" included."""

    def __init__(self, config: Mapping[str, Any], embedder: Embedder) -> None:
        if errs := validate(dict(config), CONFIG_SCHEMA):
            raise MeshError("KNOWLEDGE_INVALID", "; ".join(errs))
        if config["embedder"] != embedder.name:
            raise MeshError("KNOWLEDGE_INVALID", "the thresholds belong to another embedder")
        self._rows = tuple(config["exemplars"])
        if len({r["id"] for r in self._rows}) != len(self._rows):
            raise MeshError("KNOWLEDGE_INVALID", "duplicate exemplar id")
        self.min_score, self.min_margin, self._embedder = config["min_score_bps"], config["min_margin_bps"], embedder
        self._vectors: list[Vector] | None = None
        self._idf: dict[Any, float] = {}

    def _weigh(self, v: Vector) -> Vector:
        # Rare features count more. A dense vector has the same keys everywhere, so its weights stay equal.
        return {k: x * self._idf.get(k, self._idf_new) for k, x in v.items()}

    def _index(self, normalize: Any) -> list[Vector]:
        if self._vectors is None:
            raw = self._embedder.embed([normalize(r["text"]) for r in self._rows])
            if len(raw) != len(self._rows):
                raise ValueError("wrong number of vectors")
            seen = Counter(k for v in raw for k in v)
            self._idf = {k: math.log((1 + len(raw)) / (1 + c)) + 1 for k, c in seen.items()}
            self._idf_new = math.log(1 + len(raw)) + 1
            self._vectors = [self._weigh(v) for v in raw]
        return self._vectors

    def propose(self, text: str, allowed: Iterable[str], normalize: Any) -> Proposal:
        """`allowed`: ids of the policies in force here. A better match that is not allowed makes the answer unsure."""
        allowed = set(allowed)
        try:
            index = self._index(normalize)
            [q] = self._embedder.embed([normalize(text)])
            query = self._weigh(q)
            best: dict[tuple[str, ...], float] = {}
            for row, v in zip(self._rows, index):
                label = tuple(sorted(row["policy_ids"]))
                best[label] = max(best.get(label, 0.0), cosine(query, v))
        except Exception:  # noqa: BLE001 - whatever breaks in an embedder, the keyword result stands
            return Proposal(DOWN)
        ranked = sorted(best.items(), key=lambda x: (-x[1], x[0]))
        if not ranked or ranked[0][1] <= 0 or not ranked[0][0]:
            return Proposal(NOTHING)
        label, score = ranked[0]
        policy = next((p for p in label if p in allowed), None)
        margin = score - (ranked[1][1] if len(ranked) > 1 else 0.0)
        s, m = int(score * 10_000), int(margin * 10_000)
        return Proposal(SURE if s >= self.min_score and m >= self.min_margin and policy else UNSURE, policy, s, m)
