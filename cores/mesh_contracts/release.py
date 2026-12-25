"""Evolution rules that JSON Schema cannot express (ADR 0005).

Phase 1 freezes the rules only. The proposal store and activation log are Phase 2.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any

from mesh_contracts.errors import MeshError
from mesh_contracts.schema import problems

TRANSITIONS = {
    "proposed": {"eval_passed", "eval_failed", "rejected"},
    "eval_passed": {"approved", "rejected"},
    "approved": {"active", "rejected"},
    "active": {"superseded"},
    "superseded": {"active"},  # rollback: activate an earlier approved version again
    "eval_failed": set(),
    "rejected": set(),
}
_IDENTITY = ("release_id", "target", "version", "content_sha256", "origin", "proposed_by")


def check_release(release: dict[str, Any], now: datetime) -> None:
    errs = problems("config-release", release)
    if errs:
        raise MeshError("RELEASE_INVALID", "; ".join(errs))
    if "eval" in release and release["eval"]["content_sha256"] != release["content_sha256"]:
        raise MeshError("RELEASE_INVALID", "evaluated content differs from released content")
    if release.get("approved_by") == release["proposed_by"]:
        raise MeshError("RELEASE_INVALID", "proposer cannot approve")
    if release["state"] == "active" and "provenance" in release:
        if datetime.fromisoformat(release["provenance"]["valid_until"]) <= now:
            raise MeshError("RELEASE_INVALID", "provenance expired")


def check_transition(old: dict[str, Any], new: dict[str, Any], now: datetime) -> None:
    check_release(new, now)
    if any(old[k] != new[k] for k in _IDENTITY):
        raise MeshError("RELEASE_INVALID", "a release is immutable; propose a new version instead")
    if new["state"] not in TRANSITIONS[old["state"]]:
        raise MeshError("RELEASE_INVALID", f"{old['state']}->{new['state']}")
