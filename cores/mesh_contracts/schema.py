"""Small JSON Schema validator for the keyword subset used in contracts/.

The repository has no runtime dependencies. An unsupported keyword raises when the schema is
checked, so a constraint can never be silently ignored.
"""

from __future__ import annotations

import functools
import json
import re
from datetime import datetime
from typing import Any

from mesh_contracts.errors import CONTRACTS_DIR

_ANNOTATIONS = {"$schema", "$id", "title", "description"}
_KEYWORDS = _ANNOTATIONS | {
    "type", "const", "enum", "pattern", "minLength", "maxLength", "minimum", "maximum", "format",
    "required", "properties", "additionalProperties", "items", "uniqueItems", "minItems", "maxItems",
    "allOf", "if", "then",
}
# "number" is left out on purpose: money and counts are integers in every contract.
_TYPES = {
    "object": lambda v: isinstance(v, dict),
    "array": lambda v: isinstance(v, list),
    "string": lambda v: isinstance(v, str),
    "integer": lambda v: type(v) is int,
    "boolean": lambda v: isinstance(v, bool),
    "null": lambda v: v is None,
}


class SchemaError(ValueError):
    """The schema itself is unusable."""


def check_schema(schema: Any, path: str = "$") -> None:
    if not isinstance(schema, dict):
        raise SchemaError(f"{path}: schema must be an object")
    unknown = set(schema) - _KEYWORDS
    if unknown:
        raise SchemaError(f"{path}: unsupported keywords {sorted(unknown)}")
    types = schema.get("type", [])
    for t in [types] if isinstance(types, str) else types:
        if t not in _TYPES:
            raise SchemaError(f"{path}: unsupported type {t!r}")
    if schema.get("format", "date-time") != "date-time":
        raise SchemaError(f"{path}: unsupported format {schema['format']!r}")
    if not isinstance(schema.get("additionalProperties", True), bool):
        raise SchemaError(f"{path}: additionalProperties must be a boolean")
    if "then" in schema and "if" not in schema:
        raise SchemaError(f"{path}: then without if")
    if "pattern" in schema:
        _regex(schema["pattern"])
    for k, sub in schema.get("properties", {}).items():
        check_schema(sub, f"{path}.{k}")
    for k in ("items", "if", "then"):
        if k in schema:
            check_schema(schema[k], f"{path}/{k}")
    for i, sub in enumerate(schema.get("allOf", [])):
        check_schema(sub, f"{path}/allOf[{i}]")


@functools.lru_cache(maxsize=512)
def _regex(pattern: str) -> re.Pattern[str]:
    # Python's "$" also matches before a trailing newline; JSON Schema's does not.
    return re.compile(pattern[:-1] + r"\Z" if pattern.endswith("$") and not pattern.endswith(r"\$") else pattern)


def _same(a: Any, b: Any) -> bool:
    return type(a) is type(b) and a == b


def _is_datetime(v: str) -> bool:
    try:
        return datetime.fromisoformat(v).tzinfo is not None
    except ValueError:
        return False


def validate(value: Any, schema: dict[str, Any], path: str = "$") -> list[str]:
    """Return a list of problems. Empty means valid. Messages name paths, not values."""
    errs: list[str] = []
    if "type" in schema:
        types = [schema["type"]] if isinstance(schema["type"], str) else schema["type"]
        if not any(_TYPES[t](value) for t in types):
            return [f"{path}: wrong type"]
    if "const" in schema and not _same(value, schema["const"]):
        errs.append(f"{path}: const")
    if "enum" in schema and not any(_same(value, e) for e in schema["enum"]):
        errs.append(f"{path}: enum")
    if isinstance(value, str):
        if "pattern" in schema and not _regex(schema["pattern"]).search(value):
            errs.append(f"{path}: pattern")
        if len(value) < schema.get("minLength", 0) or len(value) > schema.get("maxLength", len(value)):
            errs.append(f"{path}: length")
        if "format" in schema and not _is_datetime(value):
            errs.append(f"{path}: date-time with offset required")
    if type(value) is int:
        if value < schema.get("minimum", value) or value > schema.get("maximum", value):
            errs.append(f"{path}: range")
    if isinstance(value, dict):
        props = schema.get("properties", {})
        errs += [f"{path}.{k}: required" for k in schema.get("required", []) if k not in value]
        if schema.get("additionalProperties") is False:
            errs += [f"{path}.{k}: not allowed" for k in value if k not in props]
        for k, sub in props.items():
            if k in value:
                errs += validate(value[k], sub, f"{path}.{k}")
    if isinstance(value, list):
        if len(value) < schema.get("minItems", 0) or len(value) > schema.get("maxItems", len(value)):
            errs.append(f"{path}: item count")
        if schema.get("uniqueItems") and any(_same(a, b) for i, a in enumerate(value) for b in value[:i]):
            errs.append(f"{path}: duplicate items")
        if "items" in schema:
            for i, item in enumerate(value):
                errs += validate(item, schema["items"], f"{path}[{i}]")
    for sub in schema.get("allOf", []):
        errs += validate(value, sub, path)
    if "if" in schema and "then" in schema and not validate(value, schema["if"], path):
        errs += validate(value, schema["then"], path)
    return errs


@functools.lru_cache(maxsize=None)
def load_schema(name: str) -> dict[str, Any]:
    schema = json.loads((CONTRACTS_DIR / "schemas" / f"{name}.schema.json").read_text(encoding="utf-8"))
    check_schema(schema, name)
    return schema


def problems(name: str, value: Any) -> list[str]:
    return validate(value, load_schema(name))
