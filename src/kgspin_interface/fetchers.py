"""DocumentFetcher ABC — the fifth hub, parallel to the 4 plugin hubs.

Dual-method pattern + typed FetchConfig.

Each concrete fetcher declares a typed ``FetchConfig`` pydantic subclass
that lists its required identifier fields — whatever its upstream needs
to address one document (a registry symbol plus a form code, a study
accession, a URL). The
Protocol-level contract is ``fetch_by_id(identifier: dict | str)``,
which parses the compound identifier against the concrete fetcher's
``FetchConfig`` and delegates to the concrete class's typed
``fetch(...)`` method. Callers that hold a ``DocumentFetcher`` reference
get the wire-boundary method; callers that hold a concrete class
reference get the keyword-only typed method with compile-time typo
detection.

Rationale: the fetcher takes one "what am I fetching?" input. In
production that input arrives as a dict (from admin JSON / HTTP query
string). In an SDK context an author typing explicit kwargs wants
compile-time typo detection. The dual-method pattern lets both audiences
coexist without a single permissive ``**kwargs: Any`` signature.

Fetchers live in a consumer package (or wherever operator-owned source
adapters live); this module only holds the contract. Fetchers download
bytes from an external source, write them to an operator-chosen store
(local disk, S3), and return a ``FetchResult`` whose pointer is
registered with the registry service as a ``corpus_document`` resource.

``DocumentFetcher`` is distinct from ``GoldDataFetcher`` (in
[gold.py](gold.py)): this ABC operates at the **bytes/document
ingestion** layer, whereas ``GoldDataFetcher`` operates at the
**ground-truth/triples eval** layer. They coexist — not combined.

## Exception re-exports

``FetcherError`` and ``FetcherNotFoundError`` are canonically defined
in [exceptions.py](exceptions.py) (alongside the rest of the
``KGSpinInterfaceError`` hierarchy). Re-exported from this module so
the documented import paths keep working.
"""

from __future__ import annotations

from abc import abstractmethod
from typing import Any

from pydantic import BaseModel, ConfigDict

from kgspin_interface.exceptions import FetcherError, FetcherNotFoundError
from kgspin_interface.plugin import BasePlugin
from kgspin_interface.resources import Pointer

__all__ = [
    "DocumentFetcher",
    "FetchConfig",
    "FetchResult",
    "FetcherError",
    "FetcherNotFoundError",
]


class FetchConfig(BaseModel):
    """Typed-config base class every concrete fetcher subclasses.

    A fetcher's ``FetchConfig`` subclass declares the identifier fields
    it requires, their types, and any fetcher-specific runtime options
    (auth overrides, date ranges, output paths, etc.). ``extra="forbid"``
    on every subclass means a dict containing an unknown key raises
    ``pydantic.ValidationError`` at parse time — the hard-exception
    behavior that catches typos before they reach the network.

    Concrete subclasses override ``model_config`` only to add
    per-field aliases or to tighten validation; do not weaken to
    ``extra="allow"`` without a design decision.

    Example::

        class ExampleFetchConfig(FetchConfig):
            source_key: str
            doc_class: str = "default"
            output_root: Path | None = None
            date: str | None = None
    """

    model_config = ConfigDict(frozen=True, extra="forbid")


class FetchResult(BaseModel):
    """Return value of ``DocumentFetcher.fetch*()``.

    ``pointer`` is the registry-addressable location of the written
    bytes. ``metadata`` is merged into ``CorpusDocumentMetadata.source_extras``
    by admin at registration time. ``hash`` is the sha256 hex of the
    bytes at the pointer (if the fetcher computed it); if ``None``,
    admin computes it on register.
    """

    model_config = ConfigDict(frozen=True, extra="forbid")

    pointer: Pointer
    metadata: dict[str, Any]
    hash: str | None = None


class DocumentFetcher(BasePlugin):
    """Fetch a document identified by a ``FetchConfig``-typed identifier.

    Dual-method pattern:

    1. ``fetch_by_id(identifier: dict | str) -> FetchResult`` — the
       Protocol-level, wire-boundary method. Takes a compound dict or
       a URI string that parses to one. Parses against the concrete
       fetcher's ``FetchConfig`` (raises ``FetcherError`` on malformed
       input) and delegates to the typed ``fetch()`` method below.
       Callers that received a dict from admin / HTTP / JSON use this
       path.

    2. ``fetch(**typed_kwargs) -> FetchResult`` — the SDK, keyword-only
       method the concrete class exposes directly. Type-checked,
       IDE-completable, rejects typos at call time. Callers that know
       the concrete class (e.g. a script wiring up ``SecLander``
       directly) use this path.

    Concrete subclasses MUST:

    - Declare ``fetch_config_cls: ClassVar[type[FetchConfig]]`` pointing
      at their typed config subclass.
    - Implement the keyword-only ``fetch(**kwargs)`` method with
      explicit named parameters matching the ``FetchConfig`` fields.
    - Override ``_parse_identifier(identifier: dict | str) -> dict``
      if they accept URI-style strings (otherwise the base-class
      default handles the dict case).

    Fetchers never mutate existing stored bytes; they write new
    artifacts (idempotent where possible via upstream source
    versioning) and return the pointer.

    ## Required class attributes (BasePlugin convention)

    ::

        class ExampleLander(DocumentFetcher):
            name = "example_source"                               # BasePlugin
            version = "2.0.0"                                     # BasePlugin
            contract_version = DOCUMENT_FETCHER_CONTRACT_VERSION
            fetch_config_cls = ExampleFetchConfig

            def fetch(
                self, *,
                source_key: str,
                doc_class: str = "default",
                output_root: Path | None = None,
                date: str | None = None,
            ) -> FetchResult:
                ...

    ## Error contract

    Both ``fetch()`` and ``fetch_by_id()`` MUST raise one of
    ``FetcherError`` (generic / malformed-identifier) or
    ``FetcherNotFoundError`` (identifier resolves to nothing) on
    failure — never a bare ``Exception``. Both derive from
    ``KGSpinInterfaceError`` so downstream can catch uniformly.
    """

    # class attrs — subclass MUST override
    contract_version: str

    # Concrete subclasses MUST set this to their ``FetchConfig`` subclass.
    # Typed as ``type[FetchConfig]`` rather than a TypeVar so the base
    # class can default-implement ``fetch_by_id`` in terms of it.
    fetch_config_cls: type[FetchConfig]

    @abstractmethod
    def fetch(self, **kwargs: Any) -> FetchResult:
        """SDK entry point — typed keyword-only arguments.

        Concrete subclasses override with an explicit keyword-only
        signature that matches the fields of the class's
        ``fetch_config_cls``. Python enforces keyword-only discipline
        via ``def fetch(self, *, field1, field2, ...)``; that
        signature rejects positional args and unknown keyword args
        at call time (``TypeError: unexpected keyword argument ...``).

        Raises:
            FetcherError: unrecoverable upstream error.
            FetcherNotFoundError: identifier resolved to nothing.
        """

    def fetch_by_id(self, identifier: dict[str, Any] | str) -> FetchResult:
        """Protocol-level entry point — wire-format identifier.

        Accepts either a compound dict or a URI-style string that
        parses to one. Validates against ``self.fetch_config_cls``
        (raises ``FetcherError`` wrapping the underlying
        ``pydantic.ValidationError`` on malformed input), then
        delegates to ``self.fetch(**parsed.model_dump())``.

        Subclasses that need to accept URI-style strings should
        override ``_parse_identifier`` rather than override this
        method.
        """
        raw = self._parse_identifier(identifier)
        try:
            cfg = self.fetch_config_cls.model_validate(raw)
        except Exception as exc:
            raise FetcherError(
                f"{type(self).__name__}: identifier {raw!r} failed "
                f"{self.fetch_config_cls.__name__} validation: {exc}"
            ) from exc
        return self.fetch(**cfg.model_dump(exclude_none=True))

    def _parse_identifier(
        self, identifier: dict[str, Any] | str,
    ) -> dict[str, Any]:
        """Normalize a wire-format identifier to a dict.

        Default: passes dicts through unchanged; rejects strings with
        ``FetcherError`` (subclasses override to implement URI parsing
        for their source — e.g. ``"<source>:<key>=<value>,..."``).
        """
        if isinstance(identifier, dict):
            return dict(identifier)
        raise FetcherError(
            f"{type(self).__name__}: URI-style identifier "
            f"{identifier!r} is not supported by this fetcher "
            f"(override _parse_identifier to add support)."
        )
