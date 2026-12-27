"""Sentence vectors from a model that is served on this machine (OpenAI-compatible /v1/embeddings, for example Ollama).

Only a loopback address is accepted, because buyer text must not leave the machine through a search. Nothing is
downloaded and nothing is started here. If the server is away, the search proposes nothing and the keyword lookup stands.
"""

from __future__ import annotations

import json
import math
import urllib.request
from collections.abc import Sequence
from urllib.parse import urlsplit

from mesh_knowledge.semantic import Vector

MAX_BODY = 50_000_000


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a: object, **k: object) -> None:
        return None  # a redirect could lead away from this machine


class LoopbackEmbedder:
    def __init__(self, model: str, name: str, *, base_url: str = "http://127.0.0.1:11434/v1", timeout_s: float = 2.0) -> None:
        u = urlsplit(base_url)
        if u.scheme != "http" or u.hostname not in ("127.0.0.1", "::1") or u.username or u.query:
            raise ValueError("the embedding server must be on this machine")
        self.name, self._model, self._url, self._timeout = name, model, base_url.rstrip("/") + "/embeddings", timeout_s
        # No proxy: a proxy setting would send the text to another machine.
        self._open = urllib.request.build_opener(_NoRedirect, urllib.request.ProxyHandler({})).open

    def embed(self, texts: Sequence[str]) -> list[Vector]:
        body = json.dumps({"model": self._model, "input": list(texts)}).encode()
        with self._open(urllib.request.Request(self._url, body, {"Content-Type": "application/json"}), timeout=self._timeout) as r:
            rows = sorted(json.loads(r.read(MAX_BODY))["data"], key=lambda x: x["index"])
        if [r["index"] for r in rows] != list(range(len(texts))):
            raise ValueError("wrong number of vectors")
        out = [{i: float(x) for i, x in enumerate(r["embedding"])} for r in rows]
        if len({len(v) for v in out}) > 1 or not all(v and all(map(math.isfinite, v.values())) for v in out):
            raise ValueError("bad vector")
        return out
