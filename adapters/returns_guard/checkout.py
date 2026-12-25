"""Materialize the pinned commit in .cache/ and prove its content.

The source repository is only read (`git archive`). The export is verified by recomputing the git
tree hash from the files, so an edited, missing or extra file is detected on every start.
"""

from __future__ import annotations

import hashlib
import io
import json
import os
import subprocess
import tarfile
import tempfile
from pathlib import Path

from mesh_contracts.errors import MeshError

ROOT = Path(__file__).resolve().parents[2]
PIN = json.loads((Path(__file__).parent / "pin.json").read_text(encoding="utf-8"))


def _obj(kind: bytes, body: bytes) -> bytes:
    return hashlib.sha1(kind + b" " + str(len(body)).encode() + b"\0" + body).digest()  # noqa: S324 - git's own format


def tree_hash(d: Path) -> bytes:
    """Git tree id of a directory of plain files. The pinned tree has only mode 100644."""
    entries = []
    for p in d.iterdir():
        if p.is_symlink():
            raise MeshError("PIN_MISMATCH", "symlink in checkout")
        if p.is_dir():
            entries.append((p.name.encode() + b"/", b"40000 " + p.name.encode() + b"\0" + tree_hash(p)))
        else:
            entries.append((p.name.encode(), b"100644 " + p.name.encode() + b"\0" + _obj(b"blob", p.read_bytes())))
    return _obj(b"tree", b"".join(e for _, e in sorted(entries)))


def verify(d: Path) -> None:
    if tree_hash(d).hex() != PIN["tree"]:
        raise MeshError("PIN_MISMATCH", str(d))


def export(target: Path) -> None:
    repo = Path(os.environ.get("MESH_RETURNS_GUARD_REPO") or ROOT / PIN["repo"])
    try:
        r = subprocess.run(["git", "-C", str(repo), "-c", "core.autocrlf=false", "archive", "--format=tar", PIN["commit"]],
                           capture_output=True, timeout=60)
    except (OSError, subprocess.SubprocessError):
        raise MeshError("PIN_SOURCE_MISSING", str(repo)) from None
    if r.returncode != 0:
        raise MeshError("PIN_SOURCE_MISSING", str(repo))
    with tarfile.open(fileobj=io.BytesIO(r.stdout)) as t:
        t.extractall(target, filter="data")
    verify(target)


def ensure_checkout() -> Path:
    final = ROOT / ".cache" / "returns-guard" / PIN["commit"]
    if not final.exists():
        final.parent.mkdir(parents=True, exist_ok=True)
        tmp = Path(tempfile.mkdtemp(dir=final.parent, prefix="tmp-"))
        export(tmp)
        try:
            os.replace(tmp, final)
        except OSError:
            if not final.exists():  # otherwise another process finished first
                raise
    verify(final)  # a changed checkout is reported, never repaired or deleted silently
    return final
