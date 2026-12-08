"""Load-time validation tests for join-spec lens YAML.

Verifies the operator-facing contract: both valid lens fixtures parse
cleanly, malformed fixtures fail-fast with **localized** errors
(JSONPath + YAML line number), and the forward-compat
protocol holds (unknown guard key rejected unless under `extensions`).
"""

from __future__ import annotations

from pathlib import Path

import pytest

from kgspin_interface.exceptions import JoinSpecValidationError
from kgspin_interface.join_spec import (
    MAX_PREDICATE_DEPTH,
    JoinSpec,
    format_success,
    load_join_spec_yaml_text,
    validate_join_spec_yaml,
)

FIXTURES = Path(__file__).parent / "fixtures" / "join_spec"
VALID = ["ai_datacenter_lens.yaml", "healthcare_lens.yaml"]
MALFORMED = [
    "malformed_unknown_guard_key.yaml",
    "malformed_bad_hop_range.yaml",
    "malformed_missing_structural_join.yaml",
    "malformed_unknown_predicate_op.yaml",
    "malformed_empty_paths.yaml",
    "malformed_bad_yaml_syntax.yaml",
]


@pytest.mark.parametrize("name", VALID)
def test_valid_fixtures_parse(name):
    spec = validate_join_spec_yaml(FIXTURES / name)
    assert isinstance(spec, JoinSpec)
    assert spec.join_spec_version == "1.0"


@pytest.mark.parametrize("name", VALID)
def test_format_success_is_human_readable(name):
    spec = validate_join_spec_yaml(FIXTURES / name)
    msg = format_success(spec, source=name)
    assert msg.startswith("✓")
    assert "is valid" in msg
    assert spec.name in msg


@pytest.mark.parametrize("name", MALFORMED)
def test_malformed_fixtures_fail_fast(name):
    with pytest.raises(JoinSpecValidationError) as ei:
        validate_join_spec_yaml(FIXTURES / name)
    err = ei.value
    text = str(err)
    # No raw Python traceback leaks — message is the localized report.
    assert "Traceback" not in text
    # Structured problems carry a JSONPath for every failure.
    assert err.problems, "expected at least one structured problem"
    for p in err.problems:
        assert p["jsonpath"].startswith("$")


def test_unknown_guard_key_error_is_localized():
    with pytest.raises(JoinSpecValidationError) as ei:
        validate_join_spec_yaml(FIXTURES / "malformed_unknown_guard_key.yaml")
    err = ei.value
    prob = err.problems[0]
    assert prob["jsonpath"] == "$.structural_join.guards.fancy_guard"
    # The line number points at the offending key in the YAML source.
    assert prob["line"] is not None
    assert f"(line {prob['line']})" in str(err)


def test_bad_yaml_syntax_yields_line_not_traceback():
    with pytest.raises(JoinSpecValidationError) as ei:
        validate_join_spec_yaml(FIXTURES / "malformed_bad_yaml_syntax.yaml")
    text = str(ei.value)
    assert "could not be parsed" in text
    assert "line" in text


def test_forward_compat_extensions_protocol():
    base = (FIXTURES / "malformed_unknown_guard_key.yaml").read_text()
    # The exact same unknown key, relocated under `extensions`, validates.
    fixed = base.replace(
        "  guards:\n    fancy_guard: true",
        "  guards:\n    extensions:\n      fancy_guard: true",
    )
    spec = load_join_spec_yaml_text(fixed)
    assert spec.structural_join.guards.extensions["fancy_guard"] is True


def test_deep_predicate_fails_closed_without_recursionerror():
    def nest(n: int) -> str:
        lines = ["join_spec_version: '1.0'", "seed_retrieval:", "  predicate:"]
        indent = "    "
        for _ in range(n):
            lines.append(f"{indent}op: not")
            lines.append(f"{indent}operand:")
            indent += "  "
        lines.append(f"{indent}op: compare")
        lines.append(f"{indent}field: x")
        lines.append(f"{indent}operator: eq")
        lines.append(f"{indent}value: 1")
        lines.append("structural_join:")
        lines.append("  paths:")
        lines.append("    - hops:")
        lines.append("        - edge_type: rel")
        return "\n".join(lines)

    text = nest(MAX_PREDICATE_DEPTH + 10)
    with pytest.raises(JoinSpecValidationError) as ei:
        load_join_spec_yaml_text(text)
    assert "MAX_PREDICATE_DEPTH" in str(ei.value)


def test_missing_file_is_localized_error():
    with pytest.raises(JoinSpecValidationError) as ei:
        validate_join_spec_yaml(FIXTURES / "does_not_exist.yaml")
    assert "not found" in str(ei.value)
