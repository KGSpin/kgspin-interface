"""Extraction-provenance contract — what gets stamped on every extraction's output.

This module defines the cross-repo Pydantic shape that pins the
``provenance`` block on every extraction output. Distinct from
``kgspin_interface.resources.Provenance`` (registry-side: who/when
registered a *resource*) and from
``kgspin_interface.installation.InstallationConfigVersion`` (registry-
side envelope around a stored ``InstallationConfig``).

Producers (notably ``kgspin-core``'s ``provenance.triple_hash``
module) marshal against this shape; consumers (registry export, application UIs,
workflow reproducibility checks) deserialize against it. The shape is the
contract — the producer/consumer code is out of scope for this repo.

## Field rename — 0.9.0

The earlier ``TripleHash.to_dict()`` wire-shape used three field
names that turned out to be ambiguous after the three-YAML config
architecture and the domain-model resolution design
landed:

| Old name | New canonical name | Rename rationale |
|---|---|---|
| ``pipeline_version_hash`` | ``core_code_hash`` | The "pipeline version" name conflated *engine code* with the *PIPELINE config YAML*. The new name names exactly one thing: the kgspin-core git commit. |
| ``bundle_version_hash`` | ``bundle_yaml_hash`` | Symmetry: hashes the BUNDLE YAML *content*, parallel to ``installation_yaml_hash``. |
| ``installation_version_hash`` | ``installation_yaml_hash`` | Symmetry: same as bundle. The registry-envelope field of the same name (in ``InstallationConfigVersion``) is intentionally different scope and stays unchanged. |

## Field additions — 0.9.0

| New field | Purpose |
|---|---|
| ``interface_code_hash`` | kgspin-interface git commit. Separate from ``core_code_hash`` because the two repos release on independent cadences; pinning both is the only way to reproduce. |
| ``pipeline_yaml_hash`` | The PIPELINE config YAML *content* hash, separate from ``core_code_hash`` (which is the engine code). |
| ``resolved_models`` | Tuple of ``ResolvedModelRef`` records — the domain models actually invoked for this extraction. Empty tuple when no models ran. |

The result: 6 explicit fields + 1 array (was 3 fields). Each field
names exactly one independently-versioned thing.

## Migration shim

For one release window, ``ExtractionProvenance``:

- Accepts on input either old name or new name (a ``model_validator(mode="before")``
  rewrites old → new before the field validator runs).
- Emits both old and new field names on serialization (for one release;
  see "Removal plan" below). Consumers reading the old name keep
  working; consumers reading the new name get the canonical value.
- Emits a ``DeprecationWarning`` at runtime when an old-name attribute
  is read (via ``__getattr__`` on the model).

The shim lets all sibling repos migrate independently within one
release window without a cluster-wide flag day.

## Removal plan

The next release after this one removes:

- The old-name attribute access path (``__getattr__`` shim).
- The old-name input acceptance (``model_validator(mode="before")``).
- The old-name fields from the serialized output.

Consumers migrate their reads to the new names ahead of the removal
release.

## Cross-references

- :mod:`kgspin_interface.models` — ``ResolvedModelRef`` shape.
- ``kgspin-core/src/kgspin_core/provenance/triple_hash.py`` — the
  producer-side dataclass that materializes this contract.
"""

from __future__ import annotations

import re
import warnings
from typing import Any

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    field_validator,
    model_serializer,
    model_validator,
)

from kgspin_interface.models import ResolvedModelRef

# ---------------------------------------------------------------------------
# ProvenanceTriple
# ---------------------------------------------------------------------------

# Sentinel discipline: an identity value is either
# RESOLVABLE or one of the two documented, non-colliding sentinel forms.
# It is NEVER a silent constant like "unknown": a silent constant can
# make two different builds look identical, so an A/B comparison tests
# nothing. Banned values are rejected
# by the validator below, case-insensitively.
PROVENANCE_UNRESOLVABLE_PREFIX: str = "unresolvable-"
"""Sanctioned sentinel form for an identity that could not be resolved
at stamp time: ``unresolvable-<scope>-rev`` (e.g.
``unresolvable-core-rev``). Producers MUST also emit an ERROR log when
stamping it."""

PROVENANCE_DIST_PREFIX: str = "dist-"
"""Sanctioned ``code_sha`` form for released (non-git-checkout)
artifacts: ``dist-<package-version>`` (e.g. ``dist-0.19.0``)."""

_BANNED_PROVENANCE_VALUES: frozenset[str] = frozenset(
    {"unknown", "none", "null", "nil", "n/a", "na", "-", "tbd", "?"}
)

# ---------------------------------------------------------------------------
# Master version (0.54.0)
# ---------------------------------------------------------------------------

MASTER_VERSION_CURRENT_POINTER: str = "@current"
"""The moving pointer to the newest master snapshot. Never a master version: an
artifact is built from a NAMED snapshot, never from ``@current``.
A pointer is resolved to its snapshot id before anything is stamped."""

_MASTER_VERSION_PATTERN = re.compile(r"[0-9a-f]{64}")


def master_version_problem(value: object) -> str | None:
    """Why ``value`` cannot be a master version, or ``None`` when it can.

    A master version is a :class:`~kgspin_interface.master_snapshot.MasterSnapshot`
    id: the full SHA-256, 64 lowercase hex characters. Refused: ``@current`` and
    any other ``@``-prefixed pointer, a banned silent constant (``"unknown"`` …, the
    :class:`ProvenanceTriple` sentinel discipline), and a non-hex, truncated or
    uppercase digest. This is the ONE master-version validator fleet-wide; every
    carrier (:class:`ExtractionProvenance`, ``ExtractDocument``, ``RunHeader``,
    ``MasterBinding``, ``LinkDecision.resolved_with``) calls it.
    """
    if not isinstance(value, str):
        return f"a master version is a snapshot id string, got {type(value).__name__}"
    stripped = value.strip()
    if stripped.startswith("@"):
        return (
            f"master version {value!r} is a pointer: an artifact is built from a named "
            f"snapshot, never from {MASTER_VERSION_CURRENT_POINTER!r}. "
            f"Resolve the pointer to its snapshot id first."
        )
    if not stripped or stripped.lower() in _BANNED_PROVENANCE_VALUES:
        return (
            f"master version {value!r} is a banned silent constant: stamp the named "
            f"snapshot id, or leave the field unset"
        )
    if not _MASTER_VERSION_PATTERN.fullmatch(value):
        return (
            f"master version {value!r} is not a snapshot id: the full SHA-256, 64 "
            f"lowercase hex characters, never truncated"
        )
    return None


def check_master_version(value: str | None) -> str | None:
    """Field-validator body shared by every carrier: ``None`` passes (unset), any
    other value must satisfy :func:`master_version_problem`."""
    if value is None:
        return None
    problem = master_version_problem(value)
    if problem:
        raise ValueError(problem)
    return value



class ProvenanceTriple(BaseModel):
    """The fleet-wide artifact-identity triple
    ``{code_sha, bundle_version, pipeline_version}``.

    Standing policy: every graph artifact MUST carry
    this triple, and comparisons MUST gate on matching triples — date
    timestamps lie.

    **Emitters stamp, consumers gate**: producers (core extraction
    outputs, blueprint compiled bundles, workflow run artifacts, application
    caches) stamp the triple at write time; any comparison / eval /
    cache-hit across two artifacts MUST refuse (fail-loud) on triple
    mismatch unless explicitly overridden with a logged flag.

    Field semantics:

    - ``code_sha`` — git SHA of the emitting repo, or
      ``dist-<version>`` for released artifacts
      (:data:`PROVENANCE_DIST_PREFIX`), or the unresolvable sentinel
      (:data:`PROVENANCE_UNRESOLVABLE_PREFIX`). Never "unknown".
    - ``bundle_version`` — the bundle content hash or registered
      bundle version the artifact was produced against.
    - ``pipeline_version`` — the pipeline-config version (or content
      hash) the artifact was produced with.

    All three fields are validator-enforced non-empty and may not be a
    silent constant (``"unknown"`` etc.) — sentinel discipline is the
    contract, not a convention.
    """

    model_config = ConfigDict(frozen=True, extra="forbid")

    code_sha: str
    bundle_version: str
    pipeline_version: str

    @field_validator("code_sha", "bundle_version", "pipeline_version")
    @classmethod
    def _enforce_sentinel_discipline(cls, value: str, info: Any) -> str:
        stripped = value.strip()
        if not stripped:
            raise ValueError(
                f"ProvenanceTriple.{info.field_name} must be non-empty. "
                f"An unresolvable identity uses the documented sentinel "
                f"form {PROVENANCE_UNRESOLVABLE_PREFIX!r}<scope>-rev "
                f"(plus an ERROR log) — never an empty string."
            )
        if stripped.lower() in _BANNED_PROVENANCE_VALUES:
            raise ValueError(
                f"ProvenanceTriple.{info.field_name}={value!r} is a "
                f"banned silent constant. Use the real identity, "
                f"{PROVENANCE_DIST_PREFIX!r}<version> for released "
                f"artifacts, or the documented sentinel "
                f"{PROVENANCE_UNRESOLVABLE_PREFIX!r}<scope>-rev (with an "
                f"ERROR log)."
            )
        return value

# Old-name → new-name rename map. Kept module-level so the migration
# shim removal in the next release is a single-file diff.
_OLD_TO_NEW_FIELD_NAMES: dict[str, str] = {
    "pipeline_version_hash": "core_code_hash",
    "bundle_version_hash": "bundle_yaml_hash",
    "installation_version_hash": "installation_yaml_hash",
}

_NEW_TO_OLD_FIELD_NAMES: dict[str, str] = {v: k for k, v in _OLD_TO_NEW_FIELD_NAMES.items()}


class ExtractionProvenance(BaseModel):
    """Provenance stamped on every extraction's output.

    Six explicit hash fields plus a tuple of ``ResolvedModelRef`` records
    capturing the domain-model invocations for this extraction. See the
    module docstring for the rename rationale and migration shim.

    Frozen + ``extra="forbid"`` because two extractions with the same
    six-tuple (plus identical resolved-models tuple) MUST produce
    identical output by definition; shadow-schema keys would silently
    break that invariant.
    """

    model_config = ConfigDict(frozen=True, extra="forbid")

    # --- Code hashes (one per repo on independent release cadences) -------

    core_code_hash: str = Field(
        description=(
            "kgspin-core git commit (short hash). Captures the engine "
            "code that ran. Renamed from ``pipeline_version_hash`` in "
            "0.9.0 — old name still "
            "accepted on input and emitted on output for one release "
            "window."
        ),
    )

    interface_code_hash: str = Field(
        description=(
            "kgspin-interface git commit (short hash). Captures the "
            "contract layer the engine ran against — separate from "
            "``core_code_hash`` because the two repos release on "
            "independent cadences. New in "
            "0.9.0."
        ),
    )

    # --- Config-YAML hashes (one per YAML layer in the three-YAML model) --

    bundle_yaml_hash: str = Field(
        description=(
            "Hash of the canonicalized compiled BUNDLE YAML content. "
            "Renamed from ``bundle_version_hash`` — old name still "
            "accepted on input and emitted on output for one release "
            "window."
        ),
    )

    pipeline_yaml_hash: str = Field(
        description=(
            "Hash of the canonicalized PIPELINE config YAML content. "
            "New in 0.9.0. Separate "
            "from ``core_code_hash`` because the PIPELINE YAML is "
            "operator-authored config, not engine code."
        ),
    )

    installation_yaml_hash: str = Field(
        description=(
            "Hash of the canonicalized INSTALLATION YAML content. "
            "Renamed from ``installation_version_hash`` — old name "
            "still accepted on input and emitted on output for one "
            "release window. Distinct from the registry-envelope "
            "``InstallationConfigVersion.installation_version_hash`` "
            "(which is the body-hash of an ``InstallationConfig`` "
            "stored in admin's registry)."
        ),
    )

    # --- Domain-model invocation record ------------------------------------

    resolved_models: tuple[ResolvedModelRef, ...] = Field(
        default=(),
        description=(
            "Tuple of ``ResolvedModelRef`` records for the domain "
            "models actually invoked during this extraction. Empty "
            "when no models ran (e.g. all ``PipelineFeatures`` flags "
            "false, or fallback path taken). New in "
            "0.9.0."
        ),
    )

    # --- Master version (0.54.0) -------------------------------------------

    master_version: str | None = Field(
        default=None,
        description=(
            "The MasterSnapshot id (64 lowercase hex) the extraction ran against: the "
            "fourth axis of the provenance quadruple. Never ``@current``. ``None`` = "
            "no master layer in play; omitted from the dump while ``None``, so a "
            "pre-0.54 block is byte-equal. New in 0.54.0."
        ),
    )

    @field_validator("master_version")
    @classmethod
    def _check_master_version(cls, value: str | None) -> str | None:
        return check_master_version(value)

    # --- Migration shim ---------------------------------------------------

    @model_validator(mode="before")
    @classmethod
    def _accept_legacy_field_names(cls, data: Any) -> Any:
        """Accept old field names on input and rewrite to new names.

        Allows downstream consumers to keep emitting the old wire-shape
        for one release window. Both names may appear in the same
        payload **iff their values are equal** — this supports the
        ``model_validate(model_dump())`` round-trip path (the
        serializer emits both names with the same value). Disagreeing
        values are rejected: silent precedence there would mask a
        producer bug.
        """
        if not isinstance(data, dict):
            return data
        rewritten = dict(data)
        for old_name, new_name in _OLD_TO_NEW_FIELD_NAMES.items():
            if old_name in rewritten:
                if new_name in rewritten:
                    if rewritten[old_name] != rewritten[new_name]:
                        raise ValueError(
                            f"ExtractionProvenance received both legacy "
                            f"{old_name!r}={rewritten[old_name]!r} and "
                            f"canonical {new_name!r}={rewritten[new_name]!r} "
                            f"with disagreeing values. The migration shim "
                            f"accepts both names only when their values agree."
                        )
                    rewritten.pop(old_name)
                else:
                    rewritten[new_name] = rewritten.pop(old_name)
        return rewritten

    @model_serializer(mode="wrap")
    def _emit_legacy_aliases(self, handler: Any) -> dict[str, Any]:
        """Emit both new and old field names on serialization.

        Migration-window output: every consumer reading either name
        gets a value. Removed in the next release alongside the
        ``__getattr__`` shim and the ``model_validator(mode="before")``
        above.
        """
        result = handler(self)
        for new_name, old_name in _NEW_TO_OLD_FIELD_NAMES.items():
            if new_name in result and old_name not in result:
                result[old_name] = result[new_name]
        # 0.54.0: an unset master version is absent, never null (byte parity).
        if "master_version" in result and result["master_version"] is None:
            del result["master_version"]
        return result

    def __getattr__(self, name: str) -> Any:
        """Read-side migration shim — fire ``DeprecationWarning`` and
        forward to the canonical name when an old name is accessed.

        Pydantic v2 models use ``__getattr__`` only for missing
        attributes (declared fields go through ``__getattribute__``);
        this hook fires only for the three legacy names that no longer
        exist as declared fields.
        """
        new_name = _OLD_TO_NEW_FIELD_NAMES.get(name)
        if new_name is None:
            raise AttributeError(name)
        warnings.warn(
            f"ExtractionProvenance.{name!r} is deprecated; read "
            f"{new_name!r} instead. The legacy name is removed in the "
            f"release after 0.9.0.",
            DeprecationWarning,
            stacklevel=2,
        )
        return getattr(self, new_name)


__all__ = [
    "PROVENANCE_DIST_PREFIX",
    "PROVENANCE_UNRESOLVABLE_PREFIX",
    "ExtractionProvenance",
    "ProvenanceTriple",
]
