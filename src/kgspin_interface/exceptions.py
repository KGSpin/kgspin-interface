"""Exceptions raised by the V8 Control Plane contract layer.

Hierarchy (the `FetcherError` family serves `DocumentFetcher`;
`InstallationConfigError` serves the INSTALLATION layer):

    Exception
      └── KGSpinInterfaceError
            ├── ProtocolMismatchError       # schema-version gate
            ├── FetchError                  # GoldDataFetcher failures (gold.py)
            │     ├── FetchTransientError   # caller should retry
            │     └── FetchPermanentError   # caller should NOT retry
            ├── FetcherError                # DocumentFetcher failures (fetchers.py)
            │     └── FetcherNotFoundError  # identifier resolved to nothing
            ├── InstallationConfigError     # malformed/missing/version-skew
            │                               # installation_config
            ├── JoinSpecValidationError     # malformed join-spec lens YAML
            ├── GoldSchemaError             # gold file/fact refused by the gold
            │                               # schema
            ├── SidecarMissing              # a payload_ref's file is absent
            ├── SidecarCorrupt              # a payload_ref's file fails its sha
            ├── ReplaceRetryExhausted       # replace_document spent its retries
            └── UnknownFormatVersion        # a source link / chunk row from a
                                            # newer writer (source_links.py)

Downstream consumers (core, the registry service, applications) can catch
`KGSpinInterfaceError` for any interface-layer failure without resorting
to a bare `except Exception`.

`ProtocolMismatchError` messages point at the bundle contract's version
rules: https://github.com/kgspin/kgspin-interface/blob/main/docs/versioning.md#bundle-contract--schema_v2.
"""

from __future__ import annotations

from typing import Any


class KGSpinInterfaceError(Exception):
    """Root for every exception defined by `kgspin-interface`.

    A single catch-all for cross-repo error handling. Do NOT add any
    constructor or attribute logic to this base — it exists purely as a
    type anchor.
    """


class ProtocolMismatchError(KGSpinInterfaceError):
    """Raised when a loaded artifact's `bundle_schema_version` does not
    match the version the consumer was built against.

    The exception message is the primary user-facing product of the
    V8 fail-fast schema gate in kgspin-core. It
    MUST include:
    - the expected version,
    - the got version (or "<missing>" if the header was absent),
    - the artifact path (if known),
    - a concrete call-to-action pointing at the migration spec.

    Downstream consumers catching and re-raising this exception MUST
    preserve the original message.
    """

    MIGRATION_DOC_PATH: str = "https://github.com/kgspin/kgspin-interface/blob/main/docs/versioning.md#bundle-contract--schema_v2"

    def __init__(
        self,
        expected: str,
        got: str | None,
        artifact_path: str | None = None,
    ) -> None:
        self.expected = expected
        self.got = got if got is not None else "<missing>"
        self.artifact_path = artifact_path

        path_desc = repr(artifact_path) if artifact_path else "<unknown>"
        message = (
            f"Bundle at {path_desc} declares bundle_schema_version="
            f"{self.got!r}, but kgspin-core requires {expected!r}. "
            f"Recompile the bundle with a kgspin-blueprint release that targets this kgspin-core; "
            f"see {self.MIGRATION_DOC_PATH}."
        )
        super().__init__(message)

    def __reduce__(self) -> tuple:
        """Pickle-safe reconstruction.

        ``BaseException``'s default ``__reduce__`` replays ``self.args``
        (the single formatted message) positionally through ``__init__``,
        which then raises ``TypeError: missing 'got'``. So when this
        exception is raised inside a ``ProcessPoolExecutor`` worker and
        pickled back to the parent, the REAL expected/got detail is lost
        and the pool dies (``BrokenProcessPool``) instead of surfacing the
        mismatch. Reconstruct from the structured fields so the real
        message survives the process boundary and the consumer fails
        gracefully with the actual detail.
        """
        return (
            self.__class__,
            (self.expected, self.got, self.artifact_path),
        )


class UnknownSchemaVersionError(KGSpinInterfaceError):
    """Raised when a bundle names a schema version that has no archive.

    Distinct from `ProtocolMismatchError` on purpose. A protocol mismatch
    means "this bundle declares a version I was not built against" — the
    version is real, the consumer is the wrong one. THIS error means "this
    bundle declares a version that never existed": no archived artifact says
    what it means, so no consumer can be right about it.

    Conflating the two is how `bundle_schema_version: '3.1'` survived for
    months on every bundle in the fleet with no document anywhere defining
    it — the version gate compared strings and had no notion that a version
    is supposed to NAME something.

    The message names the archive directory and lists the versions that DO
    exist, because "9.9 is not a schema version" is useless without "these
    are".
    """

    def __init__(
        self,
        declared: str | None,
        archive_dir: str,
        available: tuple[str, ...] = (),
        artifact_path: str | None = None,
    ) -> None:
        self.declared = declared if declared is not None else "<missing>"
        self.archive_dir = archive_dir
        self.available = tuple(available)
        self.artifact_path = artifact_path

        path_desc = repr(artifact_path) if artifact_path else "<unknown>"
        have = ", ".join(repr(v) for v in self.available) or "(none found)"
        message = (
            f"Bundle at {path_desc} declares bundle_schema_version="
            f"{self.declared!r}, which names no archived schema artifact. "
            f"Looked for {archive_dir}/v{self.declared}.yaml. "
            f"Archived versions available: {have}. "
            "A schema version must name an immutable archived artifact — "
            "adding a version means ADDING a file to that directory, never "
            "editing one."
        )
        super().__init__(message)

    def __reduce__(self) -> tuple:
        """Pickle-safe reconstruction — see ProtocolMismatchError.__reduce__.

        Same failure mode: raised inside a ProcessPoolExecutor worker, the
        default replay of ``self.args`` would lose every structured field and
        kill the pool instead of surfacing the mismatch.
        """
        return (
            self.__class__,
            (self.declared, self.archive_dir, self.available, self.artifact_path),
        )


class FetchError(KGSpinInterfaceError):
    """Base for every `GoldDataFetcher` failure.

    Prefer one of the two concrete subclasses (`FetchTransientError`,
    `FetchPermanentError`) — Admin's retry queue keys on the distinction.
    """


class FetchTransientError(FetchError):
    """Temporary failure — caller should retry.

    Typical causes: upstream rate limit, transient 5xx, network blip.
    Admin will re-enqueue the fetch with backoff.
    """


class FetchPermanentError(FetchError):
    """Permanent failure — caller should NOT retry.

    Typical causes: bad credentials, 404 on a known entity, upstream
    schema change that requires a fetcher code update. Admin will
    dead-letter the fetch and surface it for manual triage.
    """


class FetcherError(KGSpinInterfaceError):
    """Base for every `DocumentFetcher` failure.

    Distinct from the `FetchError` family (which is for
    `GoldDataFetcher` in `gold.py`). `DocumentFetcher` fetches raw
    document bytes; `GoldDataFetcher` fetches ground-truth triples —
    different pipeline layers, each with its own exception namespace
    to avoid conflating retry semantics across layers.
    """


class FetcherNotFoundError(FetcherError):
    """The identifier resolved to nothing at the upstream source.

    Distinct from `FetchPermanentError` (gold-data-level) — a document
    not existing is not necessarily a permanent failure; the upstream
    may just be eventually-consistent.
    """


class InstallationConfigError(KGSpinInterfaceError):
    """Raised by consumers when an `installation_config` is malformed,
    missing, or version-skew is detected (INSTALLATION layer).

    Mirrors the `PipelineConfigError` shape (in `pipelines.py`): consumer
    code (admin's loader, kgspin-core's orchestrator) raises this when an
    on-disk or registry-resolved installation config fails validation,
    when the registered `schema_version` does not match the canonical
    `INSTALLATION_CONFIG_SCHEMA_V1`, or when a referenced
    `installation_version_hash` does not resolve.
    """


class JoinSpecValidationError(KGSpinInterfaceError):
    """Raised when a join-spec lens YAML fails load-time validation.

    The message is the user-facing product: a *human-readable*,
    *localized* report — never a raw Python stack trace. Each failure
    carries its JSONPath (e.g. ``$.structural_join.paths[0].hops[1]``)
    and, when the source was YAML, the 1-based line number, so a
    non-technical operator sees *where* the error is, not just *what*.

    Attributes:
        problems: structured per-failure detail (``jsonpath``, ``line``,
            ``message``) for programmatic consumers (e.g. the Lens-UX
            front-end surfacing inline errors).
    """

    def __init__(
        self, message: str, problems: list[dict[str, Any]] | None = None
    ) -> None:
        self.problems: list[dict[str, Any]] = problems or []
        super().__init__(message)

    def __reduce__(self) -> tuple[Any, ...]:
        """Pickle-safe reconstruction (see `ProtocolMismatchError`).

        The custom multi-arg ``__init__`` means ``BaseException``'s
        default ``__reduce__`` (which replays ``self.args`` — just the
        formatted message) would silently drop ``problems`` across a
        process boundary. Reconstruct from the structured fields so the
        localized report survives a `ProcessPoolExecutor` round-trip.
        Asserted by ``tests/test_exception_pickle_property.py``.
        """
        message = self.args[0] if self.args else ""
        return (self.__class__, (message, self.problems))


class UndeclaredContractFieldError(KGSpinInterfaceError):
    """Raised at plugin load when a plugin reads a field the schema does not declare.

    Plugins declare what they read
    (``BasePlugin.reads``); every name is resolved against the plugin-facing
    tunables contract, which is derived from the domain-bundle dictionary of
    record. A name the dictionary does not declare — a field that died with
    the retired engine tunables dataclass, a typo, a tunable a consumer
    invented — fails the load.

    **It fails LOUDLY, at load, naming the field.** The alternative was live for
    three months and is the reason this class exists: the plugin loaded, the
    read returned the mirrored default, and a plugin whose whole behaviour was
    gated on a dead lever ran as a no-op that looked like a working plugin. A
    load that refuses is recoverable in one edit; a silent default is not
    discoverable at all.

    There is deliberately **no rename table** (no backwards
    compatibility). The message names the field and points at the
    dictionary; it does not guess a replacement. A guessed rename that lands on
    the wrong field is the silent-default failure again, wearing a helpful face.

    Attributes:
        plugin: the offending plugin's ``name`` (``"<unnamed>"`` when unset).
        fields: the undeclared field names, in the plugin's declared order —
            ALL of them, so one load-and-fix cycle clears the plugin.
        schema_version: the dictionary version they were resolved against.
    """

    def __init__(
        self,
        plugin: str,
        fields: tuple[str, ...],
        schema_version: str,
        known: tuple[str, ...] = (),
    ) -> None:
        self.plugin = plugin or "<unnamed>"
        self.fields = tuple(fields)
        self.schema_version = schema_version
        self.known = tuple(known)

        named = ", ".join(repr(f) for f in self.fields)
        message = (
            f"Plugin {self.plugin!r} declares reads of "
            f"{len(self.fields)} field(s) the domain-bundle schema "
            f"v{schema_version} does not declare: {named}. "
            f"The compiled artifact carries no such field, so the read could "
            f"only ever return a default the domain never chose. "
            f"Declared tunables: {', '.join(self.known) or '<none>'}."
        )
        super().__init__(message)

    def __reduce__(self) -> tuple[Any, ...]:
        """Pickle-safe reconstruction (see `ProtocolMismatchError`)."""
        return (
            self.__class__,
            (self.plugin, self.fields, self.schema_version, self.known),
        )


class MalformedArtifactError(KGSpinInterfaceError):
    """Raised when a compiled artifact cannot be read against the declared schema.

    Raised by
    ``kgspin_interface.bundle.CompiledArtifactReader`` when a value the
    dictionary declares as a closed enum carries something outside that
    vocabulary — ``span_completion: "off"``, ``self_loop: "deny"``.

    **It refuses; it never coerces.** ``bool("disabled")`` is ``True``, and the
    levers these enums arm REMOVE things: a domain that wrote ``disabled`` and
    got the lever armed would see more removed and have no way to find out,
    which reads as the engine working. The engine repo learned this the
    expensive way (kgspin-core AC-6b: two of three precision levers read armed
    on a spec-conformant artifact) and the contract layer does not repeat it.

    Attributes:
        where: the artifact key path the bad value sits at.
        value: the offending value, verbatim.
        expected: the declared vocabulary, sorted.
    """

    def __init__(self, where: str, value: Any, expected: tuple[str, ...]) -> None:
        self.where = where
        self.value = value
        self.expected = tuple(expected)
        message = (
            f"malformed compiled artifact: {where} is {value!r}; the domain-bundle "
            f"schema declares {list(self.expected)}. Coercing it would arm or "
            f"disarm a lever the domain did not choose."
        )
        super().__init__(message)

    def __reduce__(self) -> tuple[Any, ...]:
        """Pickle-safe reconstruction (see `ProtocolMismatchError`)."""
        return (self.__class__, (self.where, self.value, self.expected))


class GoldSchemaError(KGSpinInterfaceError):
    """Raised when a gold file or fact cannot be read against the gold schema.

    Raised by ``kgspin_interface.gold`` for an
    unknown ``gold_schema`` value, a typed member in a schema-1 fact, a bare
    string in a schema-2 fact, or a fact the schema refuses.

    **It refuses; it never guesses.** A reader that read a typed member as a
    string, or a string as a typed member, would score against the wrong
    surface and report it as a measurement.

    Attributes:
        where: the file / fact / key the problem sits at.
        value: the offending value, verbatim (None when not a single value).
        reason: what the schema requires.
    """

    def __init__(self, where: str, value: Any, reason: str) -> None:
        self.where = where
        self.value = value
        self.reason = reason
        super().__init__(f"gold schema: {where}: {reason} (got {value!r})")

    def __reduce__(self) -> tuple[Any, ...]:
        """Pickle-safe reconstruction (see `ProtocolMismatchError`)."""
        return (self.__class__, (self.where, self.value, self.reason))


class ExtractionRecordFormatError(KGSpinInterfaceError):
    """Raised when an extraction record declares a format major this reader
    does not know.

    Within a major a record
    evolves additively and a reader ignores fields it does not know. Across a
    major that tolerance would be a lie: a new major means the meaning of an
    EXISTING field changed, so a reader that parsed it anyway would render
    the new meaning under the old one. It refuses instead.

    Attributes:
        declared: the ``format_version`` the record carries, verbatim
            (None when the record carries none).
        supported: the majors this reader serves.
    """

    def __init__(self, declared: Any, supported: tuple[int, ...]) -> None:
        self.declared = declared
        self.supported = tuple(supported)
        super().__init__(
            f"extraction record declares format_version={declared!r}; this "
            f"reader serves {list(self.supported)}. An unknown major is "
            f"refused, never read as a known one."
        )

    def __reduce__(self) -> tuple[Any, ...]:
        """Pickle-safe reconstruction (see `ProtocolMismatchError`)."""
        return (self.__class__, (self.declared, self.supported))


class _SidecarError(KGSpinInterfaceError):
    """Shared shape of the two sidecar read failures.

    A row's ``payload_ref`` names a content-addressed file outside the store.
    The reader verifies the sha on read; when it cannot, the caller still gets
    the row's own fields, flagged ``payload_unavailable``, never an empty
    success.

    Attributes:
        key: the ``payload_ref.key`` (``sha256:<hex>``).
        kind: the ``payload_ref.kind``.
        row_id: the id of the row that holds the pointer.
    """

    _WHAT = "unreadable"

    def __init__(self, key: str, kind: str, row_id: str) -> None:
        self.key = key
        self.kind = kind
        self.row_id = row_id
        super().__init__(
            f"sidecar payload {self._WHAT}: key={key!r} kind={kind!r} "
            f"row_id={row_id!r}"
        )

    def __reduce__(self) -> tuple[Any, ...]:
        """Pickle-safe reconstruction (see `ProtocolMismatchError`)."""
        return (self.__class__, (self.key, self.kind, self.row_id))


class SidecarMissing(_SidecarError):
    """Raised when the file a ``payload_ref`` points at does not exist."""

    _WHAT = "missing"


class SidecarCorrupt(_SidecarError):
    """Raised when the file a ``payload_ref`` points at does not hash to its key."""

    _WHAT = "corrupt (sha mismatch)"


class ReplaceRetryExhausted(KGSpinInterfaceError):
    """Raised when ``SourceLinkStore.replace_document`` spent its retry budget.

    Two replaces that share a target conflict on it and the loser retries the
    whole replace. When the budget is spent the
    replace fails loudly, naming the document, which the caller can re-queue.
    Nothing of the failed replace is visible.

    Attributes:
        doc_id: the document whose replace failed.
        attempts: how many attempts were made.
    """

    def __init__(self, doc_id: str, attempts: int) -> None:
        self.doc_id = doc_id
        self.attempts = attempts
        super().__init__(
            f"replace_document({doc_id!r}) failed after {attempts} attempts; "
            f"the document is unchanged and can be re-queued"
        )

    def __reduce__(self) -> tuple[Any, ...]:
        """Pickle-safe reconstruction (see `ProtocolMismatchError`)."""
        return (self.__class__, (self.doc_id, self.attempts))


class UnknownFormatVersion(KGSpinInterfaceError):
    """Raised when a ``SourceLink`` or ``Chunk`` declares a ``format_version``
    above the one this reader knows.

    A newer writer may have changed what a field means. A reader that parsed
    the row anyway would read the new meaning under the old one, so it
    refuses: readers fail closed.

    Attributes:
        found: the ``format_version`` the row carries, verbatim.
        known: the highest version this reader knows.
    """

    def __init__(self, found: Any, known: int) -> None:
        self.found = found
        self.known = known
        super().__init__(
            f"row declares format_version={found!r}; this reader knows up to "
            f"{known}. A newer format is refused, never read as a known one."
        )

    def __reduce__(self) -> tuple[Any, ...]:
        """Pickle-safe reconstruction (see `ProtocolMismatchError`)."""
        return (self.__class__, (self.found, self.known))
