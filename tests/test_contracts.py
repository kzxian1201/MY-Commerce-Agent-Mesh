import json
from dataclasses import replace
from datetime import timedelta

import pytest

from mesh_contracts import context as c
from mesh_contracts.errors import CONTRACTS_DIR, MeshError
from mesh_contracts.release import check_release, check_transition
from mesh_contracts.schema import SchemaError, check_schema, problems, validate
from tests.helpers import NOW, SHOP_A

EXAMPLES = sorted((CONTRACTS_DIR / "examples").glob("*/*.json"))
MASTER = b"k" * 32
REG = c.ScopeRegistry("MY", frozenset({"ch_01"}), frozenset({"mixed"}))


def issuer(now=NOW):
    return c.ContextIssuer(MASTER, REG, clock=lambda: now)


def mint():
    return issuer().mint(SHOP_A, actor_id="assistant", role="agent")


@pytest.mark.parametrize("path", EXAMPLES, ids=lambda p: f"{p.parent.name}/{p.stem}")
def test_examples(path):
    errs = problems(path.name.split(".")[0], json.loads(path.read_text(encoding="utf-8")))
    assert bool(errs) == (path.parent.name == "invalid")


@pytest.mark.parametrize("path", EXAMPLES, ids=lambda p: f"{p.parent.name}/{p.stem}")
def test_our_validator_agrees_with_jsonschema(path):
    js = pytest.importorskip("jsonschema", reason="optional cross-check; jsonschema is not a dependency")
    if path.stem == "request-context.trailing-newline" or path.stem.endswith(".naive-time"):
        pytest.skip("we are stricter here: trailing newline and missing offset")
    schema = json.loads((CONTRACTS_DIR / "schemas" / f"{path.name.split('.')[0]}.schema.json").read_text(encoding="utf-8"))
    valid = js.Draft202012Validator(schema).is_valid(json.loads(path.read_text(encoding="utf-8")))
    assert valid == (path.parent.name == "valid")


@pytest.mark.parametrize("schema", [{"type": "number"}, {"oneOf": []}, {"format": "email"}, {"properties": {"a": {"minProperties": 1}}}])
def test_unsupported_schema_features_raise(schema):
    with pytest.raises(SchemaError):
        check_schema(schema)


def test_bool_is_not_an_integer():
    assert validate(True, {"type": "integer"}) and validate(True, {"const": 1})


def test_token_round_trip_keeps_trace_and_scope():
    ctx, iss = mint(), issuer()
    got = c.verify_token(iss.token(ctx, "knowledge"), c.derive_key(MASTER, "knowledge"), "knowledge", NOW)
    assert got == replace(ctx, audience="knowledge")
    assert got.market == "MY"


def _tamper(token):
    body, mac = token.split(".")
    data = json.loads(c._unb64(body))
    data["shop_id"] = "shop-b"
    return c._b64(json.dumps(data).encode()) + "." + mac


@pytest.mark.parametrize("make,aud,at,code", [
    (_tamper, "knowledge", NOW, "CONTEXT_BAD_SIGNATURE"),
    (lambda t: "garbage", "knowledge", NOW, "CONTEXT_INVALID"),
    (lambda t: None, "knowledge", NOW, "CONTEXT_INVALID"),
    (lambda t: t, "knowledge", NOW + timedelta(minutes=5), "CONTEXT_EXPIRED"),
    (lambda t: t, "knowledge", NOW - timedelta(seconds=1), "CONTEXT_EXPIRED"),
    (lambda t: t, "support", NOW, "CONTEXT_BAD_SIGNATURE"),
])
def test_bad_tokens(make, aud, at, code):
    token = make(issuer().token(mint(), "knowledge"))
    with pytest.raises(MeshError) as e:
        c.verify_token(token, c.derive_key(MASTER, aud), aud, at)
    assert e.value.code == code


def test_audience_is_checked_even_with_the_right_key():
    key = c.derive_key(MASTER, "knowledge")
    with pytest.raises(MeshError) as e:
        c.verify_token(issuer().token(mint(), "knowledge"), key, "support", NOW)
    assert e.value.code == "CONTEXT_WRONG_AUDIENCE"


@pytest.mark.parametrize("field,value,code", [("channel_id", "ch_99", "CONTEXT_UNKNOWN_CHANNEL"), ("locale", "fr-FR", "CONTEXT_UNKNOWN_LOCALE")])
def test_undeclared_channel_or_locale(field, value, code):
    with pytest.raises(MeshError) as e:
        issuer().mint(replace(SHOP_A, **{field: value}), actor_id="a", role="agent")
    assert e.value.code == code


@pytest.mark.parametrize("payload", [{"shop_id": 1}, {"a": [{"Tenant-ID": 1}]}, {"traceId": 1}, {"x": {"MARKET": 1}}, {"channel": 1}])
def test_reserved_keys_found_at_any_depth(payload):
    with pytest.raises(MeshError) as e:
        c.reject_reserved(payload)
    assert e.value.code == "SCOPE_CALLER_FIELD"


def test_phase_only_narrows():
    esc = c.narrow_phase(mint(), "escalated")
    with pytest.raises(MeshError) as e:
        c.narrow_phase(esc, "intake")
    assert e.value.code == "TOOL_PHASE_WIDEN"


def _release(**kw):
    base = json.loads((CONTRACTS_DIR / "examples/valid/config-release.active.json").read_text(encoding="utf-8"))
    return {**base, **kw}


@pytest.mark.parametrize("change", [
    {"approved_by": "u-1"},
    {"content_sha256": "0" * 64},
    {"target": "fee_rules", "provenance": {"source": "s", "verified_by": "v", "valid_until": "2026-01-01T00:00:00+00:00"}},
])
def test_release_rules_beyond_the_schema(change):
    with pytest.raises(MeshError):
        check_release(_release(**change), NOW)


def test_rollback_is_reactivation_of_an_approved_version():
    check_transition(_release(state="superseded"), _release(), NOW)
    with pytest.raises(MeshError):
        check_transition(_release(state="superseded"), _release(version="3"), NOW)  # edited content is a new release
    with pytest.raises(MeshError):
        check_transition(_release(state="rejected"), _release(), NOW)
