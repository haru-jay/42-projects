import json

import pytest

from crewloom_core.api.access import DomainError
from crewloom_core.redactor import MASK, redact_json, redact_text, scan_text


def test_model_payload_masks_structured_and_embedded_secrets():
    clean = redact_json({"config": {"api_key": "test-value"}, "command": "Authorization: Bearer example-token"})
    assert "test-value" not in str(clean) and "example-token" not in str(clean)
    assert redact_text("정상 명세") == "정상 명세"


def test_private_key_is_quarantined_before_exposure():
    with pytest.raises(DomainError, match="review"):
        redact_text("-----BEGIN PRIVATE KEY-----\nexample")


def test_structured_json_preserves_shape_and_masks_entire_secret_values():
    raw = '{"outer": {"api\\u005fkey":\n{"part":"fragment", "nested":["other"]}}, "safe":42}'
    safe, counts = scan_text(raw)
    assert json.loads(safe) == {"outer": {"api_key": MASK}, "safe": 42}
    assert counts["secret_field"] == 1


@pytest.mark.parametrize("source, secret", [
    ('API_KEY="escaped \\"separator\\" and\nsecond line"\nSAFE=ok', "second line"),
    ("config:\n  password: |-\n    first fragment\n    second fragment\n  safe: ok", "fragment"),
    ("config:\n  password: plain words\n    continued part\n  safe: ok", "continued"),
    ("DATABASE_URL=postgresql://name:low-value@example.test/path", "low-value"),
    ("https://credential@example.test/path", "credential"),
    ("//name:partial@rest@example.test/path", "rest"),
    ("Authorization: Bearer foo.bar.baz", "foo.bar.baz"),
])
def test_text_credentials_are_masked(source, secret):
    result, counts = scan_text(source)
    assert secret not in result and MASK in result and sum(counts.values()) >= 1
    if "safe: ok" in source:
        assert "safe: ok" in result
    assert scan_text(result) == (result, {})


def test_masks_opaque_text_at_punctuation_and_preserves_content_identifiers():
    opaque = "aB7cD9eF1gH3iJ5kL6mN8pQ0rS2tU4vW"
    assert opaque not in redact_text(f"copy {opaque}.")
    digest = "af0123456789bcde" * 4
    oid = "ab01234567" * 4
    identity = "9169c838-9b72-437a-abb6-98ef52cba5a0"
    assert redact_text(f"{digest}, {oid} {identity}") == f"{digest}, {oid} {identity}"
    assert digest not in redact_text("access_token=" + digest)


@pytest.mark.parametrize("value", [
    'PASSWORD="unclosed text\nhidden continuation',
    "PASSWORD=left\\\nright",
    {"private_key": "-----BEGIN OPENSSH PRIVATE KEY-----\nconfidential"},
    (r'log message source: {\"password\":\"hidden continuation\"}'),
])
def test_ambiguous_or_unsafe_inputs_fail_closed_without_sensitive_errors(value):
    with pytest.raises(DomainError) as denied:
        redact_json(value)
    assert denied.value.code == "SECRET_REVIEW_REQUIRED"
    assert "confidential" not in str(denied.value) and "continuation" not in str(denied.value)


def test_bulk_source_is_scanned_through_its_last_line():
    body = "normal_identifier_without_a_separator_" * 28_000 + "\nsecret=final confidential field"
    safe, counts = scan_text(body)
    assert safe.endswith("\nsecret=" + MASK) and counts == {"secret_field": 1}
