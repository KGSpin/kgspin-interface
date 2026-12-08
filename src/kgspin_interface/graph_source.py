"""``GraphSource`` — the ONE read port for extraction records.

One read port, two backends, one return type.

- The **cache** backend (kgspin-core ``storage/``) serves one or more
  documents from the extraction cache — the Doc Extraction view.
- The **store** backend (the graph-store adapter) serves any scope from the
  world store — the World Graph.

Both return :class:`kgspin_interface.extraction_record.ExtractionRecord`.
No backend lives here; this module is the Protocol and its two plain-data
arguments, :class:`GraphScope` and :class:`SourceInfo`.

Like ``graph_store.py``, the port names no database engine and no query
language: a scope is a typed object, never a query string.

The argument models are call-time objects, not durable records, so they keep
the interface's ``extra="forbid"`` default; only the record family is
``extra="ignore"`` (see ``extraction_record``).
"""

from __future__ import annotations

from collections.abc import Iterable
from typing import Protocol, runtime_checkable

from pydantic import BaseModel, ConfigDict, Field, model_validator

from kgspin_interface.extraction_record import CacheKeyParts, ExtractionRecord

__all__ = ["GraphScope", "GraphSource", "SourceInfo"]


class GraphScope(BaseModel):
    """What :meth:`GraphSource.query` should return.

    Each axis narrows the result; the set axes combine with AND. An empty
    tuple leaves that axis unconstrained. At least one axis must be set — a
    whole-store read names its corpus explicitly rather than arriving by
    an empty scope.

    - ``doc_ids`` — records of these documents.
    - ``predicates`` — relationships with these predicates.
    - ``entity_ids`` — relationships touching these entity ids.
    - ``corpus`` — every document of this corpus.

    A backend narrows what a record contains to the scope (for example,
    only the relationships with a scoped predicate, and their endpoints);
    it never returns a relationship whose endpoints it omits.
    """

    model_config = ConfigDict(frozen=True, extra="forbid")

    doc_ids: tuple[str, ...] = ()
    predicates: tuple[str, ...] = ()
    entity_ids: tuple[str, ...] = ()
    corpus: str | None = Field(default=None, min_length=1)

    @model_validator(mode="after")
    def _at_least_one_axis(self) -> GraphScope:
        if not (self.doc_ids or self.predicates or self.entity_ids or self.corpus):
            raise ValueError(
                "GraphScope needs at least one axis (doc_ids, predicates, "
                "entity_ids or corpus); name the corpus for a whole-store read"
            )
        for axis in ("doc_ids", "predicates", "entity_ids"):
            if any(not value for value in getattr(self, axis)):
                raise ValueError(f"GraphScope.{axis} holds an empty string")
        return self


class SourceInfo(BaseModel):
    """What a :class:`GraphSource` is: its backend kind, its root, and the
    record format majors it serves."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    backend_kind: str = Field(
        min_length=1, description="An open string naming the backend kind."
    )
    root: str = Field(
        min_length=1, description="Where the backend reads from (a root URI or namespace)."
    )
    format_versions: tuple[int, ...] = Field(
        min_length=1, description="The ExtractionRecord format majors served."
    )


@runtime_checkable
class GraphSource(Protocol):
    """The read port. Every backend returns :class:`ExtractionRecord`."""

    def get(self, key: CacheKeyParts) -> ExtractionRecord | None:
        """The record for one document's extraction, or None on a miss."""
        ...

    def query(self, scope: GraphScope) -> Iterable[ExtractionRecord]:
        """The records within ``scope``, one per document."""
        ...

    def describe(self) -> SourceInfo:
        """This source's backend kind, root and served format majors."""
        ...
