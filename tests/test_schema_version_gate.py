"""Schema-version fail-fast gate.

Also covers the admin-facing `validate_pipeline_bundle`
convenience wrapper (scope-limited schema-version gate, reads bundle.json
from disk).

`SCHEMA_V2` value bumped from "2.0" to "3.0"
(value-only bump). The constant identifier `SCHEMA_V2` stays
for import stability across 11 sibling repos.

`SCHEMA_V2` value then bumped from "3.0" to
"3.1" (additive minor advertising the per-entry anchor `enabled`
toggles). The gate accepts both "3.0" and "3.1" during the transition
window while kgspin-blueprint recompiles bundles; tests below pin the
new default and verify the transition-window acceptance.

0.34.0 — `SCHEMA_V2` value bumped
from "3.1" to "3.2" (additive minor advertising the `domain_ontology`
block, `spacy_type_rubric`, and
`entity_constraints.corp_suffix_keep_pattern`). "3.1" JOINS the
transition window rather than leaving it: every on-disk bundle in
kgspin-blueprint's finance lineage — including the schema-completion
revision that carries the block this bump advertises — is stamped "3.1"
today, so dropping it would reject the artifact the bump exists for.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

import kgspin_interface.version as version_module
from kgspin_interface import (
    SCHEMA_V2,
    ProtocolMismatchError,
    assert_schema_compatible,
    validate_pipeline_bundle,
)
from kgspin_interface.schema import (
    _TRANSITION_ACCEPTED_BUNDLE_SCHEMA_VERSIONS,
)


def test_schema_v2_names_the_current_archived_schema() -> None:
    """`SCHEMA_V2` is `"4.2"` — the version kgspin-blueprint's CURRENT archived
    schema declares (`references/schemas/v4.2.yaml`).

    The value is pinned as a literal here because this package cannot see that
    archive; the check that the two agree is the drift triangle, which lives in
    the repo that owns the archive.

    **When this test fails after a bump, do not "fix" it by reading the new
    constant back into the assertion.** Ask which archived file the contract
    now IS. The rule is that the constant FOLLOWS
    THE ARCHIVED ARTIFACT, not its own increment history: `"4"` → `"4.1"`
    because blueprint issued v4.1.yaml, not because something was "additive".
    A value naming no file in that directory is not a schema version.

    The identifier intentionally retains the V2 name for import stability."""
    assert SCHEMA_V2 == "5.3"


def test_version_module_docstring_carries_naming_lie_marker() -> None:
    """`version.py`'s docstring MUST explicitly mark that ``SCHEMA_V2`` is a
    historical name for the current value."""
    docstring = version_module.__doc__ or ""
    assert "SCHEMA_V2" in docstring
    assert "historical name" in docstring


def test_version_module_docstring_documents_bump_policy() -> None:
    """The version bump policy MUST be transcribed verbatim
    into `version.py`'s docstring so the policy is the single source of
    truth in the codebase."""
    docstring = version_module.__doc__ or ""
    # Whitespace-normalize so wrapped policy lines still match.
    flattened = " ".join(docstring.split())
    assert "Bundle bump policy" in flattened
    assert "the version bump policy" in flattened
    assert "additive field changes bump minor" in flattened
    assert "breaking field changes bump major" in flattened


def test_matching_version_is_noop() -> None:
    assert_schema_compatible(SCHEMA_V2)
    assert_schema_compatible(SCHEMA_V2, expected=SCHEMA_V2)


def test_transition_window_accepts_current_plus_legacy_v3_values() -> None:
    """The default-`expected` form accepts SCHEMA_V2, "3.1" and "3.0".

    "3.1" is not legacy courtesy: it is what kgspin-blueprint's entire
    finance lineage is stamped with today, schema-completion revision
    included. Narrowing this set is a BREAKING change and belongs to a
    deliberate cleanup release, not to an additive bump."""
    # Current SCHEMA_V2.
    assert_schema_compatible(SCHEMA_V2)
    # The value every on-disk blueprint bundle carries.
    assert_schema_compatible("3.1")
    # Oldest in-window value.
    assert_schema_compatible("3.0")


def test_transition_window_is_exactly_the_two_legacy_values_plus_current() -> None:
    """THE invariant, written so it survives every future bump.

    The acceptance set is COMPUTED as {"3.0", "3.1", SCHEMA_V2}. Superseded
    values therefore leave it automatically — "3.2" left when the constant
    became "4", and "4" left when it became "4.1". Nothing regressed either
    time: no artifact in any repo was ever stamped with either value.

    Asserting the SET rather than enumerating today's members is what stops
    this test from decaying into a per-bump chore, which is how a guard ends up
    edited to match whatever the code now does."""
    assert frozenset(
        {"3.0", "3.1", SCHEMA_V2}
    ) == _TRANSITION_ACCEPTED_BUNDLE_SCHEMA_VERSIONS
    # Superseded values are genuinely refused, not merely absent from a set.
    for superseded in ("3.2", "4", "4.1", "4.2", "5", "5.1", "5.2"):
        if superseded == SCHEMA_V2:
            continue
        with pytest.raises(ProtocolMismatchError):
            assert_schema_compatible(superseded)


def test_transition_window_rejects_pre_v3_values() -> None:
    """Pre-V3 values (e.g., "2.0", "1.0") are NOT in the transition set
    — they still raise even when the caller uses the default `expected`."""
    with pytest.raises(ProtocolMismatchError):
        assert_schema_compatible("2.0")
    with pytest.raises(ProtocolMismatchError):
        assert_schema_compatible("1.0")


def test_explicit_expected_remains_strict_equality() -> None:
    """Callers passing `expected=` explicitly opt out of the transition
    window and get strict-equality semantics."""
    # Strict equality holds when expected matches.
    assert_schema_compatible("2.5", expected="2.5")
    # Mismatch under explicit expected (even within the transition set)
    # still raises, because the caller asked for strict equality.
    with pytest.raises(ProtocolMismatchError):
        assert_schema_compatible("3.1", expected="3.0")


def test_explicit_expected_current_version_rejects_transition_value() -> None:
    """N-1 (0.19.0): the transition
    allowance is keyed on the CALL FORM, not the expected VALUE. A
    caller who deliberately pins `expected=SCHEMA_V2` (string-equal to the
    current version) means "that version only, no legacy" — the
    "3.0"/"3.1" window must NOT leak in. Pre-fix, this call silently
    passed.

    Written against the SCHEMA_V2 CONSTANT rather than a literal: the
    original spelled the literal out and needed hand-editing at the next
    bump, which is a test that decays into a chore."""
    with pytest.raises(ProtocolMismatchError) as exc_info:
        assert_schema_compatible("3.0", expected=SCHEMA_V2)
    assert exc_info.value.expected == SCHEMA_V2
    assert exc_info.value.got == "3.0"
    # The in-window predecessor is equally refused under an explicit pin.
    with pytest.raises(ProtocolMismatchError):
        assert_schema_compatible("3.1", expected=SCHEMA_V2)
    # Same call via the SCHEMA_V2 constant — identical strictness.
    with pytest.raises(ProtocolMismatchError):
        assert_schema_compatible("3.0", expected=SCHEMA_V2)
    # The default (sentinel) form still honors the transition window.
    assert_schema_compatible("3.0")


def test_mismatch_raises_with_both_values_and_path() -> None:
    with pytest.raises(ProtocolMismatchError) as exc_info:
        assert_schema_compatible(
            "1.0",
            expected=SCHEMA_V2,
            artifact_path="/tmp/bundles/financial-v22d.yaml",
        )
    message = str(exc_info.value)
    assert "'1.0'" in message
    assert f"'{SCHEMA_V2}'" in message
    assert "/tmp/bundles/financial-v22d.yaml" in message
    assert exc_info.value.expected == SCHEMA_V2
    assert exc_info.value.got == "1.0"


def test_missing_header_raises_with_missing_sentinel() -> None:
    with pytest.raises(ProtocolMismatchError) as exc_info:
        assert_schema_compatible(None, expected=SCHEMA_V2, artifact_path="/tmp/b.yaml")
    message = str(exc_info.value)
    assert "'<missing>'" in message
    assert f"'{SCHEMA_V2}'" in message
    assert exc_info.value.got == "<missing>"


def test_error_message_includes_migration_doc_link() -> None:
    """The message MUST point at the
    migration spec so callers have a concrete next step."""
    with pytest.raises(ProtocolMismatchError) as exc_info:
        assert_schema_compatible("1.0", expected=SCHEMA_V2)
    assert ProtocolMismatchError.MIGRATION_DOC_PATH in str(exc_info.value)


def test_unknown_artifact_path_still_produces_actionable_message() -> None:
    with pytest.raises(ProtocolMismatchError) as exc_info:
        assert_schema_compatible("0.9", expected=SCHEMA_V2)
    assert ProtocolMismatchError.MIGRATION_DOC_PATH in str(exc_info.value)
    assert "'0.9'" in str(exc_info.value)


# --- Admin-facing validate_pipeline_bundle ---


def test_validate_pipeline_bundle_accepts_current_version(tmp_path: Path) -> None:
    bundle_path = tmp_path / "bundle.json"
    bundle_path.write_text(
        json.dumps(
            {
                "bundle_schema_version": SCHEMA_V2,
                "domain": "financial",
                "version": "v22d",
            }
        )
    )
    # No return value; absence of raise is success.
    validate_pipeline_bundle(bundle_path)


def test_validate_pipeline_bundle_accepts_transition_window_three_oh(
    tmp_path: Path,
) -> None:
    """Pre-bump bundles stamped with an earlier in-window value continue
    to load through the Admin pre-flight while kgspin-blueprint recompiles
    them to the current value."""
    bundle_path = tmp_path / "bundle.json"
    bundle_path.write_text(
        json.dumps(
            {
                "bundle_schema_version": "3.0",
                "domain": "financial",
                "version": "v22d",
            }
        )
    )
    validate_pipeline_bundle(bundle_path)


def test_validate_pipeline_bundle_missing_header_raises(tmp_path: Path) -> None:
    bundle_path = tmp_path / "bundle.json"
    bundle_path.write_text(json.dumps({"domain": "financial"}))
    with pytest.raises(ProtocolMismatchError) as exc_info:
        validate_pipeline_bundle(bundle_path)
    message = str(exc_info.value)
    assert "'<missing>'" in message
    assert str(bundle_path) in message


def test_validate_pipeline_bundle_wrong_version_raises(tmp_path: Path) -> None:
    bundle_path = tmp_path / "bundle.json"
    bundle_path.write_text(
        json.dumps(
            {
                "bundle_schema_version": "1.0",
                "domain": "financial",
            }
        )
    )
    with pytest.raises(ProtocolMismatchError) as exc_info:
        validate_pipeline_bundle(bundle_path)
    assert "'1.0'" in str(exc_info.value)
    assert str(bundle_path) in str(exc_info.value)


def test_validate_pipeline_bundle_missing_file_raises_filenotfound(
    tmp_path: Path,
) -> None:
    bundle_path = tmp_path / "does-not-exist.json"
    with pytest.raises(FileNotFoundError):
        validate_pipeline_bundle(bundle_path)


def test_validate_pipeline_bundle_malformed_json_raises_decode_error(
    tmp_path: Path,
) -> None:
    bundle_path = tmp_path / "bundle.json"
    bundle_path.write_text("not-valid-json{{{{")
    with pytest.raises(json.JSONDecodeError):
        validate_pipeline_bundle(bundle_path)


def test_validate_pipeline_bundle_non_dict_top_level_treated_as_missing(
    tmp_path: Path,
) -> None:
    """JSON list at top level has no `bundle_schema_version` key —
    treated as missing, consistent with `assert_schema_compatible(None)`."""
    bundle_path = tmp_path / "bundle.json"
    bundle_path.write_text(json.dumps(["not", "an", "object"]))
    with pytest.raises(ProtocolMismatchError) as exc_info:
        validate_pipeline_bundle(bundle_path)
    assert "'<missing>'" in str(exc_info.value)


# --- Pickle-safety ---
# Regression: ProtocolMismatchError raised in a ProcessPoolExecutor worker
# must survive pickling back to the parent with its expected/got/path intact,
# instead of re-raising TypeError("missing 'got'") and breaking the pool.

import pickle as _pickle


def test_protocol_mismatch_error_pickle_round_trips() -> None:
    e = ProtocolMismatchError(
        expected="3.1", got="CLASS_NOUN bad", artifact_path="/x/y",
    )
    r = _pickle.loads(_pickle.dumps(e))
    assert isinstance(r, ProtocolMismatchError)
    assert r.expected == "3.1"
    assert r.got == "CLASS_NOUN bad"
    assert r.artifact_path == "/x/y"
    assert str(r) == str(e)


def test_protocol_mismatch_error_pickle_preserves_missing_got() -> None:
    e = ProtocolMismatchError(expected="3.1", got=None)
    r = _pickle.loads(_pickle.dumps(e))
    assert r.got == "<missing>"
    assert r.artifact_path is None
