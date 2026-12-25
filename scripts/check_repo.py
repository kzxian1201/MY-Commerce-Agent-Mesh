"""Static repository checks. Exit 0 = all pass, 1 = at least one failed.

Each check is a function of the repository root, so tests can point it at a tree that breaks the
rule and prove that the check turns red.
"""

from __future__ import annotations

import ast
import json
import re
import subprocess
import sys
from collections.abc import Callable
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [p for p in (str(ROOT), str(ROOT / "cores")) if p not in sys.path]

from mesh_contracts.port import ToolSpec  # noqa: E402
from mesh_contracts.schema import SchemaError, check_schema, validate  # noqa: E402

SKIP = {".git", ".cache", ".state", "__pycache__", ".pytest_cache", ".venv"}
NEUTRAL = ("cores", "contracts", "adapters")
WORDS = ("shopee", "lazada", "tiktok", "whatsapp", "tokopedia", "zalora", "temu", "shein", "malaysia", "malaysian", "mykad",
         "ringgit", "myr", "sst", "lhdn", "kpdn", "bahasa", "melayu", "manglish", "doubao", "volcengine")
WORD_RX = re.compile(r"(?<![a-z])(" + "|".join(WORDS) + r")(?![a-z])", re.I)
EXTERNAL_TOP = {"core", "runtime", "guardrails", "sidecar", "app"}
WORKER = "adapters/returns_guard/worker.py"
TOGGLE = re.compile(r"\b(bypass|skip|disable|without)_?(hitl|approval|auth|guard|guards|security|redaction|scope|audit|triage|claims?)\b"
                    r"|\b(security|guard|guards|redaction|approval)_(enabled|disabled|off)\b", re.I)
SECRET = re.compile(r"((?:sk-|gsk_)[A-Za-z0-9_-]{20,}|AKIA[0-9A-Z]{16}|-----BEGIN [A-Z ]*PRIVATE KEY|"
                    r"(?:api[_-]?key|secret|password)\s*[=:]\s*[\"']?[A-Za-z0-9_\-]{16,})", re.I)
CJK = re.compile(r"[\u3000-\u9fff\uac00-\ud7af\uf900-\ufaff]")
INVISIBLE = re.compile(r"[\u00ad\u200b-\u200f\u202a-\u202e\u2060-\u2069\ufeff]")
TEXT = {".py", ".md", ".json", ".toml", ".txt", ".yml", ".yaml", ""}


def _files(root: Path, *suffixes: str, under: tuple[str, ...] = ("",)) -> list[tuple[str, Path]]:
    out = []
    for base in under:
        for p in sorted((root / base).rglob("*")):
            rel = p.relative_to(root)
            if p.is_file() and not SKIP & set(rel.parts) and (not suffixes or p.suffix in suffixes):
                out.append((rel.as_posix(), p))
    return out


def _repository_files(root: Path) -> list[tuple[str, Path]]:
    """What a commit could contain: tracked files, even if ignored, and untracked files that are not ignored.

    A local, ignored .env is allowed. The same file staged or committed is not. Without git, every file counts.
    """
    if not (root / ".git").exists():
        return _files(root)
    out = subprocess.run(["git", "-C", str(root), "ls-files", "-z", "--cached", "--others", "--exclude-standard"],
                         capture_output=True, check=True).stdout.decode("utf-8")
    return [(rel, root / rel) for rel in sorted(set(filter(None, out.split("\0")))) if (root / rel).is_file()]


def schemas(root: Path) -> list[str]:
    """Schemas use supported keywords only; valid examples pass, invalid ones fail, each schema has both."""
    errs, loaded = [], {}
    for p in sorted((root / "contracts/schemas").glob("*.schema.json")):
        name = p.name.removesuffix(".schema.json")
        try:
            loaded[name] = json.loads(p.read_text(encoding="utf-8"))
            check_schema(loaded[name], name)
        except (ValueError, SchemaError) as e:
            errs.append(f"{p.name}: {e}")
            loaded.pop(name, None)
    for kind in ("valid", "invalid"):
        covered = set()
        for p in sorted((root / "contracts/examples" / kind).glob("*.json")):
            name = p.name.split(".")[0]
            covered.add(name)
            if name in loaded and bool(validate(json.loads(p.read_text(encoding="utf-8")), loaded[name])) != (kind == "invalid"):
                errs.append(f"examples/{kind}/{p.name}: schema disagrees")
        errs += [f"{n}: no {kind} example" for n in sorted(set(loaded) - covered)]
    return errs or ([] if loaded else ["no schemas found"])


def market_neutral(root: Path) -> list[str]:
    """Brand, market and language names live in packs/ and data only. A word list, not a proof."""
    return [f"{rel}:{n}: {m.group(0)!r}" for rel, p in _files(root, ".py", ".json", under=NEUTRAL)
            for n, line in enumerate(p.read_text(encoding="utf-8").splitlines(), 1) if (m := WORD_RX.search(line))]


def _imports(text: str) -> list[tuple[int, str]]:
    out = []
    for node in ast.walk(ast.parse(text)):
        if isinstance(node, ast.Import):
            out += [(node.lineno, a.name) for a in node.names]
        elif isinstance(node, ast.ImportFrom) and node.module:
            out.append((node.lineno, node.module))
    return out


def boundaries(root: Path) -> list[str]:
    """Cores never import adapters, packs, evals or sidecars; returns-guard is imported by its worker only."""
    errs = []
    for rel, p in _files(root, ".py"):
        for line, mod in _imports(p.read_text(encoding="utf-8")):
            top = mod.split(".")[0]
            if rel.startswith("cores/") and top in {"adapters", "packs", "evals", "scripts", "sidecars", "tests"}:
                errs.append(f"{rel}:{line}: core imports {top}")
            if rel.startswith("cores/mesh_contracts/") and top.startswith("mesh_") and top != "mesh_contracts":
                errs.append(f"{rel}:{line}: contracts import {top}")
            if top in EXTERNAL_TOP and rel != WORKER:
                errs.append(f"{rel}:{line}: imports external package {top}")
            if top == "sidecars":
                errs.append(f"{rel}:{line}: imports a sidecar")
    return errs


def no_guard_toggles(root: Path) -> list[str]:
    return [f"{rel}:{n}: {m.group(0)!r}" for rel, p in _files(root, ".py", ".json", ".toml", under=("cores", "adapters", "packs", "contracts"))
            for n, line in enumerate(p.read_text(encoding="utf-8").splitlines(), 1) if (m := TOGGLE.search(line))]


def tool_specs(root: Path) -> list[str]:
    """Every SPECS table obeys the tool contract; money arguments are integers; no execute tier."""
    from adapters.returns_guard.client import SPECS as rg
    from mesh_knowledge.core import SPECS as knowledge
    from mesh_support.core import SPECS as support
    errs = []
    for raw in [*rg, *knowledge, *support]:
        spec = ToolSpec.from_dict(raw)  # raises on an invalid declaration
        if spec.risk_tier == "execute":
            errs.append(f"{spec.name}: execute tier must not be declared in this repository")
        for k, v in spec.args_schema["properties"].items():
            if (k.endswith("_minor") or "amount" in k) and v.get("type") != "integer":
                errs.append(f"{spec.name}.{k}: money must be integer minor units")
    return errs


def text_hygiene(root: Path) -> list[str]:
    errs = []
    for rel, p in _repository_files(root):
        if p.suffix in {".zip", ".odt", ".sqlite", ".sqlite-wal", ".sqlite-shm", ".db", ".env"} or (p.name.startswith(".env") and p.name != ".env.example"):
            errs.append(f"{rel}: file type must not be in the repository")
            continue
        if p.suffix not in TEXT:
            continue
        try:
            text = p.read_text(encoding="utf-8")
        except UnicodeDecodeError:
            errs.append(f"{rel}: not UTF-8")
            continue
        if p.suffix == ".py" and not text.isascii():
            errs.append(f"{rel}: Python source must be ASCII (use escapes)")
        if CJK.search(text) and not (p.suffix == ".json" and rel.startswith(("packs/", "evals/datasets/"))):
            errs.append(f"{rel}: documents, schemas and code are written in English")
        if INVISIBLE.search(text):
            errs.append(f"{rel}: invisible characters")
        if m := SECRET.search(text):
            errs.append(f"{rel}: possible secret near {m.group(0)[:8]!r}")
    return errs


def error_codes(root: Path) -> list[str]:
    known = json.loads((root / "contracts/errors.json").read_text(encoding="utf-8"))
    return [f"{rel}: unregistered code {c}" for rel, p in _files(root, ".py", under=("cores", "adapters"))
            for c in re.findall(r"MeshError\(\s*\"([A-Z0-9_]+)\"", p.read_text(encoding="utf-8")) if c not in known]


def packs_and_data(root: Path) -> list[str]:
    from evals import dataset
    from mesh_contracts.errors import MeshError
    from mesh_knowledge.core import POLICY_SCHEMA, PROMOTION_SCHEMA, _check
    from mesh_runtime.packs import load_pack
    errs = dataset.integrity_errors()
    for d in sorted(p.parent for p in (root / "packs").glob("*/pack.json")):
        try:
            pack = load_pack(d)
            _check(pack.policies, POLICY_SCHEMA, "policy_id")
            _check(pack.promotions, PROMOTION_SCHEMA, "code")
        except MeshError as e:
            errs.append(f"{d.name}: {e}")
            continue
        if pack.data_basis == "synthetic" and not all(r["synthetic"] for r in (*pack.policies, *pack.promotions)):
            errs.append(f"{d.name}: synthetic pack holds rows not marked synthetic")
    return errs


CHECKS: tuple[Callable[[Path], list[str]], ...] = (
    schemas, market_neutral, boundaries, no_guard_toggles, tool_specs, text_hygiene, error_codes, packs_and_data)


def main() -> int:
    failed = 0
    for check in CHECKS:
        errs = check(ROOT)
        failed += bool(errs)
        print(f"[{'FAIL' if errs else 'PASS'}] {check.__name__}")
        for e in errs:
            print(f"    {e}")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
