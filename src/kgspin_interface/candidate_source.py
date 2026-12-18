"""The candidate source: the plug-in point for master growth (0.60.0).

Core's binder decides growth; a **candidate source** finds the masters a name might be, and
(level 2) keeps what growth writes. Anything can be a source: a database, a search service,
an in-memory table. This module declares the protocol at two levels and the shapes it speaks;
it holds no search, no store and no decision.

- **Level 1, :class:`CandidateLookup` (read).** ``describe()`` says what the source is;
  ``lookup(name, entity_type, type_family, *, doc_id)`` returns
  :class:`~kgspin_interface.master_growth.GrowthCandidate` rows in the one candidate order
  (:func:`~kgspin_interface.master_growth.candidate_order_key`), every tie at its cut kept,
  and always the masters whose name equals the query under
  :func:`~kgspin_interface.master_binding.raw_name_of` and the master whose id is the query's
  grown id, however low they score. More than
  :data:`~kgspin_interface.master_growth.GROWTH_CANDIDATE_CEILING` candidates is refused
  ``candidate_overflow``, never cut. ``makers`` and ``search_hits`` may be ``None`` (not
  supplied). A source that declares a :class:`ScoreScale` may give each candidate its RAW
  score on that scale as decimal text (``source_score``) together with
  ``source_score_ppm = source_score_ppm(source_score, scale)``; the candidate set carries the
  scale and refuses a pair that disagrees, a raw score outside the scale, or a score with no
  scale. A source that gives no scores is fully valid. ``source_metrics`` is recorded only
  and never enters a decision's id. A
  lookup-only source has no document or maker counts, so it binds to masters that exist and
  never admits new ones.
- **Level 2, :class:`CandidateStore`.** Adds ``state()`` (the
  :class:`~kgspin_interface.master_growth.MasterStateRef` now), ``held(would_be_id, *,
  doc_id)`` (holding-list counts from *prior* documents only) and ``apply(output)``, which
  appends one call's :class:`~kgspin_interface.master_growth.GrowthOutput` in ``seq`` order,
  all or nothing, and refuses a write that contradicts what it holds: a ``master.create`` of
  a master it holds (an identical re-create, as on a resumed load, included), an alias or
  observation for a master it does not hold, and an ``alias.grow`` whose ``type_family`` is
  not the target master's.

The conformance checks every source runs are
:func:`kgspin_interface.testing.candidate_source_conformance`.
"""

from __future__ import annotations

from typing import Literal, Protocol, get_args, runtime_checkable

from pydantic import BaseModel, ConfigDict, field_validator

from kgspin_interface.master_growth import (
    GrowthCandidate,
    GrowthOutput,
    HeldEvidence,
    MasterStateRef,
    ScoreScale,
    source_score_ppm,
)
from kgspin_interface.master_snapshot import _identity_field

SourceCapability = Literal["lookup", "lookup_and_store"]
"""What a source can do: level 1 (``lookup``) or level 2 (``lookup_and_store``)."""

SOURCE_CAPABILITIES: tuple[str, ...] = get_args(SourceCapability)


class CandidateSourceInfo(BaseModel):
    """What ``describe()`` returns: the source's name, its capability, its version (``None`` =
    not stated) and the scale of its own score (``None`` = it gives none)."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    name: str
    capability: SourceCapability
    version: str | None = None
    score_scale: ScoreScale | None = None

    @field_validator("name")
    @classmethod
    def _name(cls, value: str) -> str:
        return _identity_field(value, "CandidateSourceInfo.name")

    @field_validator("version")
    @classmethod
    def _version(cls, value: str | None) -> str | None:
        return None if value is None else _identity_field(value, "CandidateSourceInfo.version")


@runtime_checkable
class CandidateLookup(Protocol):
    """Level 1: a source core can search (see the module docstring for the obligations)."""

    def describe(self) -> CandidateSourceInfo:
        """Name, capability, version and score scale."""
        ...

    def lookup(self, name: str, entity_type: str, type_family: str, *,
               doc_id: str) -> tuple[GrowthCandidate, ...]:
        """The candidates for one name, in the one candidate order; refuses
        ``candidate_overflow`` above the ceiling."""
        ...


@runtime_checkable
class CandidateStore(CandidateLookup, Protocol):
    """Level 2: a source that also keeps what growth writes."""

    def state(self) -> MasterStateRef:
        """The master state now (base snapshot, growth-log position and head)."""
        ...

    def held(self, would_be_id: str, *, doc_id: str) -> HeldEvidence | None:
        """Holding-list counts for ``would_be_id`` from documents other than ``doc_id``
        applied before (``None`` = never held)."""
        ...

    def apply(self, output: GrowthOutput) -> None:
        """Append one call's output block in ``seq`` order, all or nothing; a write that
        contradicts what the source holds (a re-create of a held master, identical or not; an
        alias or observation for an unknown master; an alias of another type family) is
        refused (``growth_refused``) and changes nothing."""
        ...


__all__ = [
    "CandidateLookup",
    "CandidateSourceInfo",
    "CandidateStore",
    "SOURCE_CAPABILITIES",
    "ScoreScale",
    "SourceCapability",
    "source_score_ppm",
]
