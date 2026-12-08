"""Master snapshot — the manifest that names one version of the master-data layer (0.54.0).

Master data is a versioned layer.
Provenance becomes a quadruple: code, bundle, pipeline and **master**. The fourth
axis is the id of a :class:`MasterSnapshot`, carried as ``master_version`` beside
the :class:`~kgspin_interface.provenance.ProvenanceTriple` (the triple itself is not
widened: link ids derive from it through ``scope_key``).

## What a snapshot is

A snapshot is a **view, not a copy**. The manifest records the identity
of the master content an artifact was built from: the content hash of the
canonical export, one :class:`MasterSourceRef` per fetcher export (its open-string
name, MasterSet ``kind``, export hash and entity count), the edit-log position, the
rule version, the parent snapshot, and the stoplist hash. The master entities
themselves stay where the exports and the store keep them.

## Rules this module keeps

- **The snapshot id is the ONLY master key fleet-wide**.
  Every master-axis comparison, cache key, run key, receipt and world assertion
  keys on :attr:`MasterSnapshot.snapshot_id` alone. No consumer builds a composite
  key from manifest parts (source hashes, the stoplist hash, …): the parts are
  evidence ABOUT a snapshot, never a key.
- **One derivation rule per id.** :func:`master_snapshot_id` is the only place a
  snapshot id is derived, and :func:`master_set_export_hash` the only place a
  MasterSet export hash is; the validator refuses a stated id that differs from the
  recomputed one. Digests are full SHA-256 through
  :func:`~kgspin_interface.hashing.sha256_hex`, never truncated.
- **The id is a pure function of master content.** A source's ``program`` (the
  producing program's name and code sha) is recorded but excluded from the id,
  so a program refactor that reproduces a byte-equal export keeps the same id.
  ``None`` fields are excluded too, so a later additive optional field does not
  re-key existing snapshots.
- **The stoplist is part of the id**: two snapshots that differ only
  in ``stoplist_hash`` are two snapshots, so a master round on a stoplist candidate
  can be told apart from its baseline.
- **Never ``@current``.** :data:`MASTER_VERSION_CURRENT_POINTER` is a moving
  pointer; :func:`master_version_problem` refuses it (and every other non-id) on
  every carrier.
- **Domain-agnostic.** Source names, kinds and domains are OPEN strings; this
  module names no fetcher, registry, authority or instance.
- **Frozen + ``extra="forbid"``**, like every wire shape in ``master_binding.py``.

## 0.55.0 additions

- ``sets`` (:class:`MasterSetRef`, set name → member source names) is **outside** the
  id, like each source's ``program``: membership is implied by the declared sources,
  whose export hashes are already in the id. Two groupings of the same exports share
  one id, so a regrouping without a rule-version change stays forbidden (adapter rule).
- ``edit_log_head`` (the edit log's chain-head SHA-256) is **inside** the id when
  present: ``edit_log_position`` alone does not identify log content.
- Both are omitted from the dump while ``None``, so every 0.54.0 manifest re-dumps
  byte-equal and keeps its id.
"""

from __future__ import annotations

import re
from typing import TYPE_CHECKING, Any

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    SerializerFunctionWrapHandler,
    field_validator,
    model_serializer,
    model_validator,
)

from kgspin_interface.exceptions import UnknownFormatVersion
from kgspin_interface.hashing import sha256_hex
from kgspin_interface.provenance import (
    _BANNED_PROVENANCE_VALUES,
    MASTER_VERSION_CURRENT_POINTER,
    PROVENANCE_UNRESOLVABLE_PREFIX,
    check_master_version,
    master_version_problem,
)

if TYPE_CHECKING:
    from kgspin_interface.ingest import MasterSet

MASTER_SNAPSHOT_FORMAT_VERSION = 1
"""The highest :attr:`MasterSnapshot.format_version` this reader knows."""

_HEX64 = re.compile(r"[0-9a-f]{64}")


def _hash_field(value: str, name: str) -> str:
    if not _HEX64.fullmatch(value):
        raise ValueError(f"{name} must be a full SHA-256 (64 lowercase hex), got {value!r}")
    return value


def _identity_field(value: str, name: str) -> str:
    stripped = value.strip()
    if not stripped:
        raise ValueError(f"{name} must be non-blank")
    if stripped.lower() in _BANNED_PROVENANCE_VALUES:
        raise ValueError(
            f"{name}={value!r} is a banned silent constant; use the real identity or "
            f"the documented sentinel {PROVENANCE_UNRESOLVABLE_PREFIX!r}<scope>-rev"
        )
    return value


class MasterSourceProgram(BaseModel):
    """The program that produced one source export: its name and code sha.

    Recorded on the manifest so the producer is visible there (the snapshot names a
    MasterSet only by its export hash), but **excluded from the snapshot id**. Both
    fields follow the :class:`~kgspin_interface.provenance.ProvenanceTriple` sentinel
    discipline: non-blank, never a silent constant like ``"unknown"``.
    """

    model_config = ConfigDict(frozen=True, extra="forbid")

    name: str = Field(description="The producing program's name; open string.")
    code_sha: str = Field(
        description="The program's git sha, `dist-<version>`, or the unresolvable sentinel."
    )

    @field_validator("name", "code_sha")
    @classmethod
    def _sentinels(cls, value: str, info: Any) -> str:
        return _identity_field(value, f"MasterSourceProgram.{info.field_name}")


class MasterSourceRef(BaseModel):
    """One fetcher export a snapshot is built from.

    ``name`` is the source's open-string name (unique within a snapshot), ``kind``
    the MasterSet ``kind`` it loads, ``export_hash`` its
    :func:`master_set_export_hash`, and ``entity_count`` the number of entities in
    it. ``program`` is evidence only and never part of the id.
    """

    model_config = ConfigDict(frozen=True, extra="forbid")

    name: str = Field(min_length=1, description="The source's name; open string.")
    kind: str = Field(min_length=1, description="The MasterSet kind; open string.")
    export_hash: str = Field(description="master_set_export_hash of the export (64 hex).")
    entity_count: int = Field(ge=0)
    program: MasterSourceProgram | None = Field(
        default=None, description="The producing program. Recorded; excluded from the id."
    )

    @field_validator("name", "kind")
    @classmethod
    def _non_blank(cls, value: str, info: Any) -> str:
        return _identity_field(value, f"MasterSourceRef.{info.field_name}")

    @field_validator("export_hash")
    @classmethod
    def _export_hash(cls, value: str) -> str:
        return _hash_field(value, "MasterSourceRef.export_hash")


class MasterSetRef(BaseModel):
    """One named set of a snapshot's sources (0.55.0).

    ``name`` is the set's open-string name; ``sources`` names the manifest's own
    :class:`MasterSourceRef` entries (stored sorted, unique, non-empty). Membership is
    evidence about the snapshot and is **excluded from the snapshot id**.
    """

    model_config = ConfigDict(frozen=True, extra="forbid")

    name: str = Field(description="The set's name; open string, unique within a manifest.")
    sources: tuple[str, ...] = Field(
        min_length=1, description="Member source names; stored sorted, unique."
    )

    @field_validator("name")
    @classmethod
    def _name(cls, value: str) -> str:
        return _identity_field(value, "MasterSetRef.name")

    @field_validator("sources")
    @classmethod
    def _members(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        for member in value:
            _identity_field(member, "MasterSetRef.sources[]")
        duplicates = sorted({m for m in value if value.count(m) > 1})
        if duplicates:
            raise ValueError(f"MasterSetRef repeats member source(s) {duplicates}")
        return tuple(sorted(value))


#: Optional manifest fields omitted from the dump while ``None`` (0.55.0; the None-omit
#: rule). ``parent_snapshot`` and
#: ``stoplist_hash`` shipped emitting ``null`` in 0.54.0 and keep doing so.
_MANIFEST_OMIT_WHEN_NONE: tuple[str, ...] = ("sets", "edit_log_head")

#: Manifest fields that never enter :func:`master_snapshot_id` (besides each source's
#: ``program``, :data:`SOURCE_ID_EXCLUDED_FIELDS`). Read by the drift kit.
SNAPSHOT_ID_EXCLUDED_FIELDS: tuple[str, ...] = ("snapshot_id", "sets")
SOURCE_ID_EXCLUDED_FIELDS: tuple[str, ...] = ("program",)


class _MasterSnapshotBody(BaseModel):
    """Every manifest field but the id. :meth:`MasterSnapshot.seal` validates one and
    derives the id from it; it is never a wire shape on its own."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    format_version: int = Field(default=MASTER_SNAPSHOT_FORMAT_VERSION, ge=1)
    domain: str = Field(min_length=1, description="The master domain; open string.")
    content_hash: str = Field(description="SHA-256 of the canonical export (64 hex).")
    sources: tuple[MasterSourceRef, ...] = Field(
        description="One per fetcher export; stored sorted by name, names unique."
    )
    edit_log_position: int = Field(
        default=0, ge=0, description="The edit-log position (0 when there is no edit log)."
    )
    rule_version: str = Field(description="The resolution-rule version; non-blank.")
    parent_snapshot: str | None = Field(
        default=None, description="The snapshot this one derives from (64 hex), or None."
    )
    stoplist_hash: str | None = Field(
        default=None,
        description="SHA-256 of the stoplist in force (64 hex), or None. Part of the id.",
    )
    sets: tuple[MasterSetRef, ...] | None = Field(
        default=None,
        description=(
            "Named-set membership (0.55.0): set name -> member source names. Stored "
            "sorted by name, names unique. EXCLUDED from the id. Omitted while None."
        ),
    )
    edit_log_head: str | None = Field(
        default=None,
        description=(
            "SHA-256 of the edit log's chain head (64 hex; 0.55.0). Set exactly "
            "when edit_log_position > 0. INSIDE the id when present. Omitted while None."
        ),
    )

    # No return annotation on purpose (the None-omit rule).
    @model_serializer(mode="wrap")
    def _omit_unset_additive_fields(self, handler: SerializerFunctionWrapHandler):  # type: ignore[no-untyped-def]
        """0.55.0: ``sets`` and ``edit_log_head`` are absent from the dump while unset."""
        data = handler(self)
        if isinstance(data, dict):
            for key in _MANIFEST_OMIT_WHEN_NONE:
                if key in data and data[key] is None:
                    del data[key]
        return data

    @model_validator(mode="before")
    @classmethod
    def _gate_format(cls, data: object) -> object:
        if isinstance(data, dict):
            version = data.get("format_version", MASTER_SNAPSHOT_FORMAT_VERSION)
            if (isinstance(version, int) and not isinstance(version, bool)
                    and version > MASTER_SNAPSHOT_FORMAT_VERSION):
                raise UnknownFormatVersion(version, MASTER_SNAPSHOT_FORMAT_VERSION)
        return data

    @field_validator("domain", "rule_version")
    @classmethod
    def _non_blank(cls, value: str, info: Any) -> str:
        return _identity_field(value, f"MasterSnapshot.{info.field_name}")

    @field_validator("content_hash")
    @classmethod
    def _content_hash(cls, value: str) -> str:
        return _hash_field(value, "MasterSnapshot.content_hash")

    @field_validator("parent_snapshot", "stoplist_hash", "edit_log_head")
    @classmethod
    def _optional_hash(cls, value: str | None, info: Any) -> str | None:
        return None if value is None else _hash_field(value, f"MasterSnapshot.{info.field_name}")

    @field_validator("sources")
    @classmethod
    def _sorted_unique(cls, value: tuple[MasterSourceRef, ...]) -> tuple[MasterSourceRef, ...]:
        names = [s.name for s in value]
        duplicates = sorted({n for n in names if names.count(n) > 1})
        if duplicates:
            raise ValueError(f"MasterSnapshot repeats source name(s) {duplicates}")
        return tuple(sorted(value, key=lambda s: s.name))

    @field_validator("sets")
    @classmethod
    def _sets_sorted_unique(
        cls, value: tuple[MasterSetRef, ...] | None
    ) -> tuple[MasterSetRef, ...] | None:
        if value is None:
            return None
        names = [s.name for s in value]
        duplicates = sorted({n for n in names if names.count(n) > 1})
        if duplicates:
            raise ValueError(f"MasterSnapshot.sets repeats set name(s) {duplicates}")
        return tuple(sorted(value, key=lambda s: s.name))

    @model_validator(mode="after")
    def _manifest_consistency(self) -> _MasterSnapshotBody:
        declared = {s.name for s in self.sources}
        for named_set in self.sets or ():
            unknown = sorted(set(named_set.sources) - declared)
            if unknown:
                raise ValueError(
                    f"MasterSnapshot.sets[{named_set.name!r}] names source(s) {unknown} the "
                    f"manifest does not declare"
                )
        if (self.edit_log_head is not None) != (self.edit_log_position > 0):
            raise ValueError(
                "MasterSnapshot.edit_log_head is set exactly when edit_log_position > 0 "
                f"(position {self.edit_log_position}, head "
                f"{'set' if self.edit_log_head else 'unset'})"
            )
        return self


class MasterSnapshot(_MasterSnapshotBody):
    """The manifest of one named master snapshot.

    ``snapshot_id`` is :func:`master_snapshot_id` of the rest of the manifest; a
    stated id that differs is refused. Build a new manifest with :meth:`seal`, which
    derives the id. The id is the only master key fleet-wide (module docstring).
    """

    snapshot_id: str = Field(description="master_snapshot_id of this manifest (64 hex).")

    @field_validator("snapshot_id")
    @classmethod
    def _id_shape(cls, value: str) -> str:
        return _hash_field(value, "MasterSnapshot.snapshot_id")

    @model_validator(mode="after")
    def _id_is_recomputed(self) -> MasterSnapshot:
        expected = master_snapshot_id(self)
        if self.snapshot_id != expected:
            raise ValueError(
                f"MasterSnapshot.snapshot_id {self.snapshot_id!r} is not the id of its "
                f"manifest ({expected!r}); the id is derived, never stated"
            )
        if self.parent_snapshot == self.snapshot_id:
            raise ValueError("MasterSnapshot.parent_snapshot names the snapshot itself")
        return self

    @classmethod
    def seal(cls, **fields: Any) -> MasterSnapshot:
        """Validate the manifest ``fields`` (everything but the id) and return the
        manifest with its derived :attr:`snapshot_id`."""
        if "snapshot_id" in fields:
            raise TypeError("MasterSnapshot.seal derives snapshot_id; do not pass one")
        body = _MasterSnapshotBody.model_validate(fields)
        return cls.model_validate(
            {**body.model_dump(mode="json"), "snapshot_id": master_snapshot_id(body)}
        )


def _id_payload(manifest: _MasterSnapshotBody) -> dict[str, Any]:
    data = manifest.model_dump(mode="json", exclude_none=True)
    for key in SNAPSHOT_ID_EXCLUDED_FIELDS:
        data.pop(key, None)
    for source in data["sources"]:
        for key in SOURCE_ID_EXCLUDED_FIELDS:
            source.pop(key, None)
    data["sources"] = sorted(data["sources"], key=lambda s: s["name"])
    return data


def master_snapshot_id(manifest: _MasterSnapshotBody) -> str:
    """The snapshot id: full SHA-256 of the canonical manifest without its own id,
    without ``sets`` and each source's ``program``, and without ``None``
    fields. ``edit_log_head`` is inside the id when present. The ONE rule."""
    return sha256_hex(_id_payload(manifest))


def master_set_export_hash(master_set: MasterSet) -> str:
    """The export hash of a :class:`~kgspin_interface.ingest.MasterSet`: full SHA-256
    of the set canonicalised with its entities sorted by ``entity_id`` (and ``None``
    fields dropped). Equal for two sets exactly when they hold the same content in
    any order. The ONE rule; the snapshot names a MasterSet by this hash only."""
    data = master_set.model_dump(mode="json", exclude_none=True)
    data["entities"] = sorted(data.get("entities", []), key=lambda e: e["entity_id"])
    return sha256_hex(data)


__all__ = [
    "MASTER_SNAPSHOT_FORMAT_VERSION",
    "MASTER_VERSION_CURRENT_POINTER",
    "SNAPSHOT_ID_EXCLUDED_FIELDS",
    "SOURCE_ID_EXCLUDED_FIELDS",
    "MasterSetRef",
    "MasterSnapshot",
    "MasterSourceProgram",
    "MasterSourceRef",
    "check_master_version",
    "master_set_export_hash",
    "master_snapshot_id",
    "master_version_problem",
]
