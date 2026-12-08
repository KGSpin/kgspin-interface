"""The master diff and its document impact (0.55.0).

Two snapshots diff into a change list (:class:`MasterDiff`, emitted by the adapter's
``masterdata diff <a> <b>``). Joined to the ledgers' identity events, the list yields
the documents a master change affects (:class:`MasterDiffImpact`, emitted by core's
join over the per-document ledger header). Two producers, so two models,
joined by one id: :attr:`MasterDiff.diff_id`.

Rules:

- **One derivation rule per id.** :func:`master_alias_change_id` and
  :func:`master_diff_id` are the only places those ids are derived: full SHA-256 of
  the canonical model without its own id and without ``None`` fields, through
  :func:`~kgspin_interface.hashing.sha256_hex`. A stated id that differs is refused.
- **The vocabulary is closed and versioned** (``MasterAliasChange.change``): the four
  alias/merge kinds plus ``alias_stoplisted`` / ``alias_unstoplisted``, so a
  pair of snapshots that differ only in the stoplist diffs to a non-empty list. A new
  kind is a minor bump; the drift kit records the members. 0.58.0: a grown
  snapshot diffs to ``alias_grown`` (an alias of kind
  :data:`~kgspin_interface.master_growth.GROWN_ALIAS_KIND` grown at ingest) and
  ``master_created`` (a master created at ingest; ``surface`` is its canonical name).
- **The denominator stays honest.** :attr:`MasterDiffImpact.documents_without_master_version`
  lists the scanned documents whose ledger header carries no master version (pre-0.54
  extracts), and :attr:`MasterDiffImpact.documents_scanned` the total scanned.
- ``re_extract`` may be served by replay from the first master step. That is core's
  mechanism, not a third ``action`` value.
- **Domain-agnostic.** Surfaces, alias kinds, sources and master ids are open strings.
- Frozen + ``extra="forbid"`` throughout.
"""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from kgspin_interface.exceptions import UnknownFormatVersion
from kgspin_interface.hashing import sha256_hex
from kgspin_interface.master_growth import GROWN_ALIAS_KIND
from kgspin_interface.master_snapshot import _hash_field, _identity_field
from kgspin_interface.provenance import check_master_version

MASTER_DIFF_FORMAT_VERSION = 1
"""The highest :attr:`MasterDiff.format_version` / :attr:`MasterDiffImpact.format_version`
this reader knows."""

ChangeKind = Literal[
    "alias_added",
    "alias_dropped",
    "alias_kind_changed",
    "masters_merged",
    "alias_stoplisted",
    "alias_unstoplisted",
    "alias_grown",
    "master_created",
]
ImpactAction = Literal["re_resolve", "re_extract"]

_STOPLIST_KINDS = frozenset({"alias_stoplisted", "alias_unstoplisted"})

#: Fields that never enter their model's id. Read by the drift kit.
CHANGE_ID_EXCLUDED_FIELDS: tuple[str, ...] = ("change_id",)
DIFF_ID_EXCLUDED_FIELDS: tuple[str, ...] = ("diff_id",)


def _gate(data: object) -> object:
    if isinstance(data, dict):
        version = data.get("format_version", MASTER_DIFF_FORMAT_VERSION)
        if (isinstance(version, int) and not isinstance(version, bool)
                and version > MASTER_DIFF_FORMAT_VERSION):
            raise UnknownFormatVersion(version, MASTER_DIFF_FORMAT_VERSION)
    return data


def _id_payload(model: BaseModel, excluded: tuple[str, ...]) -> dict[str, Any]:
    """The object a derived id hashes (the known-answer vectors print it)."""
    data = model.model_dump(mode="json", exclude_none=True)
    for key in excluded:
        data.pop(key, None)
    return data


def _derived_id(model: BaseModel, excluded: tuple[str, ...]) -> str:
    return sha256_hex(_id_payload(model, excluded))


def _sorted_unique(value: tuple[str, ...], name: str) -> tuple[str, ...]:
    for item in value:
        _identity_field(item, f"{name}[]")
    duplicates = sorted({v for v in value if value.count(v) > 1})
    if duplicates:
        raise ValueError(f"{name} repeats {duplicates}")
    return tuple(sorted(value))


class _MasterAliasChangeBody(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    change: ChangeKind = Field(description="The kind of change.")
    master_id: str | None = Field(
        default=None,
        description="The master the change is on. Required except for the stoplist kinds "
        "(stoplist entries are scoped by alias kind and domain).",
    )
    surface: str = Field(description="The alias surface; open string.")
    alias_kind_before: str | None = Field(default=None, description="Alias kind before.")
    alias_kind_after: str | None = Field(default=None, description="Alias kind after.")
    merged_into: str | None = Field(
        default=None, description="The surviving master; set exactly for masters_merged."
    )
    source: str | None = Field(default=None, description="The source the change came from.")

    @field_validator("surface")
    @classmethod
    def _surface(cls, value: str) -> str:
        return _identity_field(value, "MasterAliasChange.surface")

    @field_validator("master_id", "alias_kind_before", "alias_kind_after", "merged_into",
                     "source")
    @classmethod
    def _optional(cls, value: str | None, info: Any) -> str | None:
        return None if value is None else _identity_field(
            value, f"MasterAliasChange.{info.field_name}")

    @model_validator(mode="after")
    def _per_kind(self) -> _MasterAliasChangeBody:
        kind = self.change
        problems: list[str] = []

        def need(name: str) -> None:
            if getattr(self, name) is None:
                problems.append(f"{name} is required")

        def forbid(name: str) -> None:
            if getattr(self, name) is not None:
                problems.append(f"{name} must be unset")

        if kind not in _STOPLIST_KINDS:
            need("master_id")
        if kind == "masters_merged":
            need("merged_into")
            if self.merged_into is not None and self.merged_into == self.master_id:
                problems.append("merged_into names master_id itself")
        else:
            forbid("merged_into")
        if kind == "alias_added":
            need("alias_kind_after")
            forbid("alias_kind_before")
        elif kind == "alias_dropped":
            need("alias_kind_before")
            forbid("alias_kind_after")
        elif kind == "alias_kind_changed":
            need("alias_kind_before")
            need("alias_kind_after")
            if (self.alias_kind_before is not None
                    and self.alias_kind_before == self.alias_kind_after):
                problems.append("alias_kind_before equals alias_kind_after")
        elif kind == "alias_grown":
            need("alias_kind_after")
            forbid("alias_kind_before")
            if self.alias_kind_after not in (None, GROWN_ALIAS_KIND):
                problems.append(f"a grown alias has alias kind {GROWN_ALIAS_KIND!r}")
        elif kind == "master_created":
            forbid("alias_kind_before")
            forbid("alias_kind_after")
        elif kind in _STOPLIST_KINDS:
            need("alias_kind_after")
            if self.alias_kind_before not in (None, self.alias_kind_after):
                problems.append("a stoplist change does not change the alias kind "
                                "(alias_kind_before is unset or equals alias_kind_after)")
        if problems:
            raise ValueError(f"MasterAliasChange ({kind}): " + "; ".join(problems))
        return self


class MasterAliasChange(_MasterAliasChangeBody):
    """One change between two snapshots. ``change_id`` is
    :func:`master_alias_change_id`; build one with :meth:`seal`."""

    change_id: str = Field(description="master_alias_change_id of this change (64 hex).")

    @field_validator("change_id")
    @classmethod
    def _id_shape(cls, value: str) -> str:
        return _hash_field(value, "MasterAliasChange.change_id")

    @model_validator(mode="after")
    def _id_is_recomputed(self) -> MasterAliasChange:
        expected = master_alias_change_id(self)
        if self.change_id != expected:
            raise ValueError(
                f"MasterAliasChange.change_id {self.change_id!r} is not the id of its change "
                f"({expected!r}); the id is derived, never stated"
            )
        return self

    @classmethod
    def seal(cls, **fields: Any) -> MasterAliasChange:
        if "change_id" in fields:
            raise TypeError("MasterAliasChange.seal derives change_id; do not pass one")
        body = _MasterAliasChangeBody.model_validate(fields)
        return cls.model_validate(
            {**body.model_dump(mode="json"), "change_id": master_alias_change_id(body)})


def master_alias_change_id(change: _MasterAliasChangeBody) -> str:
    """The change id: full SHA-256 of the canonical change without its own id and
    without ``None`` fields. The ONE rule."""
    return _derived_id(change, CHANGE_ID_EXCLUDED_FIELDS)


class _MasterDiffBody(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    format_version: int = Field(default=MASTER_DIFF_FORMAT_VERSION, ge=1)
    domain: str = Field(description="The master domain; open string.")
    from_snapshot: str = Field(description="The older snapshot id (64 hex).")
    to_snapshot: str = Field(description="The newer snapshot id (64 hex); != from_snapshot.")
    changes: tuple[MasterAliasChange, ...] = Field(
        description="The change list; stored sorted by change_id, unique."
    )

    @model_validator(mode="before")
    @classmethod
    def _gate_format(cls, data: object) -> object:
        return _gate(data)

    @field_validator("domain")
    @classmethod
    def _domain(cls, value: str) -> str:
        return _identity_field(value, "MasterDiff.domain")

    @field_validator("from_snapshot", "to_snapshot")
    @classmethod
    def _snapshots(cls, value: str, info: Any) -> str:
        return _hash_field(value, f"MasterDiff.{info.field_name}")

    @field_validator("changes")
    @classmethod
    def _changes(cls, value: tuple[MasterAliasChange, ...]) -> tuple[MasterAliasChange, ...]:
        ids = [c.change_id for c in value]
        duplicates = sorted({i for i in ids if ids.count(i) > 1})
        if duplicates:
            raise ValueError(f"MasterDiff.changes repeats change(s) {duplicates}")
        return tuple(sorted(value, key=lambda c: c.change_id))

    @model_validator(mode="after")
    def _distinct(self) -> _MasterDiffBody:
        if self.from_snapshot == self.to_snapshot:
            raise ValueError("MasterDiff.from_snapshot equals to_snapshot; a snapshot does "
                             "not diff against itself")
        return self


class MasterDiff(_MasterDiffBody):
    """The change list between two snapshots. ``diff_id`` is
    :func:`master_diff_id`; build one with :meth:`seal`."""

    diff_id: str = Field(description="master_diff_id of this diff (64 hex).")

    @field_validator("diff_id")
    @classmethod
    def _id_shape(cls, value: str) -> str:
        return _hash_field(value, "MasterDiff.diff_id")

    @model_validator(mode="after")
    def _id_is_recomputed(self) -> MasterDiff:
        expected = master_diff_id(self)
        if self.diff_id != expected:
            raise ValueError(
                f"MasterDiff.diff_id {self.diff_id!r} is not the id of its diff "
                f"({expected!r}); the id is derived, never stated"
            )
        return self

    @classmethod
    def seal(cls, **fields: Any) -> MasterDiff:
        if "diff_id" in fields:
            raise TypeError("MasterDiff.seal derives diff_id; do not pass one")
        body = _MasterDiffBody.model_validate(fields)
        return cls.model_validate({**body.model_dump(mode="json"), "diff_id": master_diff_id(body)})


def master_diff_id(diff: _MasterDiffBody) -> str:
    """The diff id: full SHA-256 of the canonical diff without its own id and without
    ``None`` fields. The ONE rule."""
    return _derived_id(diff, DIFF_ID_EXCLUDED_FIELDS)


class AffectedDocument(BaseModel):
    """One document a diff affects: what it was extracted with, which
    changes reach it, and what it needs."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    doc_id: str = Field(description="The document id; open string.")
    extracted_with: str = Field(description="The ledger header's master version (64 hex).")
    change_ids: tuple[str, ...] = Field(
        min_length=1, description="The diff's change ids that reach it; stored sorted, unique."
    )
    action: ImpactAction = Field(description="'re_resolve' or 're_extract'.")

    @field_validator("doc_id")
    @classmethod
    def _doc(cls, value: str) -> str:
        return _identity_field(value, "AffectedDocument.doc_id")

    @field_validator("extracted_with")
    @classmethod
    def _version(cls, value: str) -> str:
        check_master_version(value)
        return value

    @field_validator("change_ids")
    @classmethod
    def _change_ids(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        for item in value:
            _hash_field(item, "AffectedDocument.change_ids[]")
        return _sorted_unique(value, "AffectedDocument.change_ids")


class MasterDiffImpact(BaseModel):
    """The documents a :class:`MasterDiff` affects, from core's identity-event join over
    the per-document ledger header. Joined to its diff by ``diff_id``."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    format_version: int = Field(default=MASTER_DIFF_FORMAT_VERSION, ge=1)
    diff_id: str = Field(description="The MasterDiff this impact is of (64 hex).")
    documents: tuple[AffectedDocument, ...] = Field(
        description="Affected documents; stored sorted by doc_id, unique."
    )
    documents_without_master_version: tuple[str, ...] = Field(
        default=(),
        description="Scanned documents whose ledger header has no master version (pre-0.54 "
        "extracts); stored sorted, unique. Keeps the denominator honest.",
    )
    documents_scanned: int = Field(
        ge=0, description="Documents the join scanned (affected + unaffected + unversioned)."
    )

    @model_validator(mode="before")
    @classmethod
    def _gate_format(cls, data: object) -> object:
        return _gate(data)

    @field_validator("diff_id")
    @classmethod
    def _diff_id(cls, value: str) -> str:
        return _hash_field(value, "MasterDiffImpact.diff_id")

    @field_validator("documents")
    @classmethod
    def _documents(cls, value: tuple[AffectedDocument, ...]) -> tuple[AffectedDocument, ...]:
        ids = [d.doc_id for d in value]
        duplicates = sorted({i for i in ids if ids.count(i) > 1})
        if duplicates:
            raise ValueError(f"MasterDiffImpact.documents repeats doc_id(s) {duplicates}")
        return tuple(sorted(value, key=lambda d: d.doc_id))

    @field_validator("documents_without_master_version")
    @classmethod
    def _unversioned(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        return _sorted_unique(value, "MasterDiffImpact.documents_without_master_version")

    @model_validator(mode="after")
    def _denominator(self) -> MasterDiffImpact:
        both = sorted({d.doc_id for d in self.documents}
                      & set(self.documents_without_master_version))
        if both:
            raise ValueError(
                f"MasterDiffImpact: {both} are both affected and without a master version")
        counted = len(self.documents) + len(self.documents_without_master_version)
        if self.documents_scanned < counted:
            raise ValueError(
                f"MasterDiffImpact.documents_scanned {self.documents_scanned} is below the "
                f"{counted} documents it lists"
            )
        return self

    @property
    def documents_without_master_version_count(self) -> int:
        return len(self.documents_without_master_version)


def check_impact_against_diff(impact: MasterDiffImpact, diff: MasterDiff) -> str | None:
    """Why ``impact`` is not an impact of ``diff``, or ``None`` when it is: its
    ``diff_id`` must be the diff's, and every change id it names must be in the diff."""
    if impact.diff_id != diff.diff_id:
        return (f"impact is of diff {impact.diff_id!r}, not {diff.diff_id!r}")
    known = {c.change_id for c in diff.changes}
    unknown = sorted({cid for d in impact.documents for cid in d.change_ids} - known)
    if unknown:
        return f"impact names change id(s) absent from the diff: {unknown}"
    return None


__all__ = [
    "CHANGE_ID_EXCLUDED_FIELDS",
    "DIFF_ID_EXCLUDED_FIELDS",
    "MASTER_DIFF_FORMAT_VERSION",
    "AffectedDocument",
    "MasterAliasChange",
    "MasterDiff",
    "MasterDiffImpact",
    "check_impact_against_diff",
    "master_alias_change_id",
    "master_diff_id",
]
