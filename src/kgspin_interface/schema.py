"""Schema-version gate for the V8 Control Plane.

`assert_schema_compatible` is the single entry point every consumer
calls when loading an archetype bundle. It raises
`ProtocolMismatchError` when the bundle declares a version other than
the expected one. No shim. No legacy fallback. V8 is a clean break.

`validate_pipeline_bundle` is a thin Admin-facing convenience wrapper
around `assert_schema_compatible` — reads a `bundle.json` file from
disk, extracts its `bundle_schema_version` header, and delegates to the
string-taking form. Intended for the Admin Navigator's pre-flight
check before dispatching a pipeline.

`assert_schema_version_archived` is the second half of the version
contract: a declared version must not merely be a string the
consumer recognises, it must NAME AN ARCHIVED ARTIFACT that says what it
means. The archive directory is an ARGUMENT, never a constant in this
package — kgspin-interface is the contract repo and must not carry any one
consumer's directory layout. kgspin-blueprint passes its own
`references/schemas/`; another adopter passes its own.
"""

from __future__ import annotations

import json
from pathlib import Path

from kgspin_interface.exceptions import (
    ProtocolMismatchError,
    UnknownSchemaVersionError,
)
from kgspin_interface.version import SCHEMA_V2

# Transition-window acceptance set. Consumers using the DEFAULT form
# (`expected=None` → "current contract version") additionally accept
# bundles stamped with a previous value so that pre-bump bundles
# continue to load while kgspin-blueprint recompiles them. Explicit
# `expected=...` calls are strict-equality — genuinely (N-1,
# 0.19.0): the allowance is keyed on the
# CALL FORM (sentinel default), not on the expected VALUE, so a caller
# who deliberately pins `expected="3.2"` no longer inherits the window.
#
# The computed member of this set is the current SCHEMA_V2. Earlier values
# that no artifact was ever stamped with (e.g. "3.2", which existed only inside
# this package) leave it when the constant moves. "3.1" stays for the reason
# stated below.
#
# "3.1" was added in 0.34.0 alongside
# the "3.1" → "3.2" bump. It is load-bearing, not ceremonial: every
# on-disk bundle in kgspin-blueprint's finance lineage — including the
# `financial-v0.2.4-schema-completion` revision that carries the
# `domain_ontology` block this bump advertises — is stamped "3.1" today.
# Dropping it here would reject the very artifact the bump exists for.
#
# "3.0" is kept because nothing has confirmed that no "3.0" bundles remain in
# use. Narrowing this set is a BREAKING change and needs a survey of consumers
# behind it, not an additive bump.
#
# REMOVAL TRIGGER:
#
#   PRECONDITION: a survey confirming no consumer holds a bundle stamped
#                 "3.0", PLUS a migration that restamps kgspin-blueprint's
#                 bundles off "3.1" (its on-disk lineage is entirely "3.1").
#   ACTION:    drop "3.0" here AND at kgspin-core's assert_schema_compatible
#              import site, in the same change. Both repos narrow together.
#
# An entry left here without a stated trigger is how a transition window
# becomes permanent.
# The matching widening lives in kgspin-core (`assert_schema_compatible`
# import site); both repos narrow together at the close of the window.
_TRANSITION_ACCEPTED_BUNDLE_SCHEMA_VERSIONS: frozenset[str] = frozenset(
    {"3.0", "3.1", SCHEMA_V2}
)


def assert_schema_compatible(
    bundle_schema_version: str | None,
    expected: str | None = None,
    artifact_path: str | None = None,
) -> None:
    """Assert a bundle's declared schema version matches `expected`.

    Args:
        bundle_schema_version: the value read from the bundle's
            `bundle_schema_version` field; pass `None` when the field
            is absent.
        expected: the version the consumer requires.
            `None` (the sentinel default) means "the current contract
            version (`SCHEMA_V2`), plus anything in
            `_TRANSITION_ACCEPTED_BUNDLE_SCHEMA_VERSIONS` during the
            current transition window".
            An explicit string means STRICT EQUALITY — no transition
            allowance, even when the value equals `SCHEMA_V2`. This is
            how a consumer expresses "3.1 only, no legacy".
        artifact_path: for error-message context; typically the
            bundle directory or YAML file path.

    Raises:
        ProtocolMismatchError: when `bundle_schema_version` does not
            match per the rules above (including the None/missing
            case).
    """
    if expected is None:
        if bundle_schema_version in _TRANSITION_ACCEPTED_BUNDLE_SCHEMA_VERSIONS:
            return
        raise ProtocolMismatchError(
            expected=SCHEMA_V2,
            got=bundle_schema_version,
            artifact_path=artifact_path,
        )
    if bundle_schema_version == expected:
        return
    raise ProtocolMismatchError(
        expected=expected,
        got=bundle_schema_version,
        artifact_path=artifact_path,
    )


def archived_schema_versions(archive_dir: Path) -> tuple[str, ...]:
    """Every schema version with an archived artifact in `archive_dir`.

    An archive entry is a file named `v<version>.yaml`. Returns them sorted
    as STRINGS — no attempt is made to order "3.10" against "3.9", because
    the archive is a set of named artifacts, not a number line.
    """
    if not archive_dir.is_dir():
        return ()
    return tuple(
        sorted(
            p.name[1:-5]
            for p in archive_dir.glob("v*.yaml")
            if p.is_file() and len(p.name) > 6
        )
    )


def assert_schema_version_archived(
    bundle_schema_version: str | None,
    archive_dir: Path,
    artifact_path: str | None = None,
) -> None:
    """Assert the declared version NAMES an archived schema artifact.

    This is a different question from `assert_schema_compatible`: a string
    comparison against a constant cannot notice that the version denotes
    nothing, so a version can be stamped on bundles while no document
    defines it.

    Args:
        bundle_schema_version: the value read from the bundle; `None` when
            the field is absent.
        archive_dir: directory holding the immutable schema archive — one
            `v<version>.yaml` per version. Passed in, never assumed: this
            package is the contract, not the archive.
        artifact_path: for error-message context.

    Raises:
        UnknownSchemaVersionError: when the version is missing, or names no
            file in `archive_dir`.
    """
    available = archived_schema_versions(archive_dir)
    if bundle_schema_version is not None and bundle_schema_version in available:
        return
    raise UnknownSchemaVersionError(
        declared=bundle_schema_version,
        archive_dir=str(archive_dir),
        available=available,
        artifact_path=artifact_path,
    )


def validate_pipeline_bundle(
    bundle_path: Path,
    schema_archive_dir: Path | None = None,
) -> None:
    """Admin-facing pre-flight: assert the bundle at `bundle_path`
    declares a `bundle_schema_version` matching `SCHEMA_V2`.

    **Scope limit:** this
    function is strictly a **schema-version gate**. It does NOT
    validate file-store layout, domain logic, bundle content, or
    anything else — those checks live in the lander, pipeline, and
    pydantic `Bundle` load path respectively. The interface layer's
    single responsibility here is protocol/schema compatibility.
    Do NOT extend this function into a general bundle validator.

    Args:
        bundle_path: path to a compiled `bundle.json` produced by the
            archetype build pipeline. The file must parse as JSON with
            an object at the top level.
        schema_archive_dir: OPTIONAL immutable schema archive. When given,
            the declared version must also NAME an artifact in it. Left
            `None` the archive check is skipped, so that consumers with no
            archive on hand keep the earlier behaviour rather than failing
            on a directory they do not have.

    Raises:
        FileNotFoundError: if `bundle_path` does not exist.
        json.JSONDecodeError: if the file is not valid JSON.
        ProtocolMismatchError: if the top-level JSON object's
            `bundle_schema_version` key is missing or does not equal
            `SCHEMA_V2`. Error message includes `bundle_path` for
            actionability.
        UnknownSchemaVersionError: if `schema_archive_dir` was given and the
            declared version names no artifact in it.
    """
    with bundle_path.open("r", encoding="utf-8") as f:
        data = json.load(f)
    declared = data.get("bundle_schema_version") if isinstance(data, dict) else None
    # Default (sentinel) form — the Admin pre-flight keeps the
    # transition-window allowance while kgspin-blueprint recompiles
    # "3.0" bundles. Passing expected=SCHEMA_V2 explicitly would now
    # mean strict "3.1"-only (N-1 fix) and reject in-window bundles.
    assert_schema_compatible(
        bundle_schema_version=declared,
        artifact_path=str(bundle_path),
    )
    if schema_archive_dir is not None:
        assert_schema_version_archived(
            bundle_schema_version=declared,
            archive_dir=schema_archive_dir,
            artifact_path=str(bundle_path),
        )
