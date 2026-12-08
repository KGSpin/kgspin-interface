"""Ground Truth and Gold Data contract types.

Both a scoring workflow and the registry service (persistence / HITL)
import from here; consumer fetchers inherit `GoldDataFetcher` and implement
`fetch_facts` against their upstream.

**Gold FILE schema (0.43.0).** This module is also
the one shared reader of gold files. A gold file is either schema 1 (a fact
carries its members only as strings: ``subject``/``object`` or
``subject_text``/``object_text``) or schema 2 (declared by a top-level
``"gold_schema": 2``). A schema-2 fact KEEPS those strings for schema-1
readers and adds the authority: the typed pair ``subject_member`` /
``object_member`` plus the stored display form ``compact``. The wire shape is
pinned to the gold generator. Every consumer reads through `read_gold` / `normalise_fact`,
which hand back the member pair whatever the file declared, so no scorer
branches on the shape. The contract is ``docs/contracts/gold-schema-v2.json``
and ``docs/contracts/gold-schema-v2.md``.

No network in this module. The only I/O is `read_gold(path)`.
"""

from __future__ import annotations

import copy
import json
import logging
import os
import re
from abc import ABC, abstractmethod
from collections.abc import Mapping, Sequence
from datetime import datetime
from pathlib import Path
from typing import Any, Literal

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    StrictBool,
    StrictStr,
    ValidationError,
    model_validator,
)

from kgspin_interface.exceptions import GoldSchemaError
from kgspin_interface.hashing import sha256_hex

logger = logging.getLogger(__name__)


# --- Gold file schema (gold_schema 1 | 2) ---

#: Every `gold_schema` value a gold file may declare. Absent (or JSON null) reads as 1.
GOLD_SCHEMA_VERSIONS: tuple[int, ...] = (1, 2)

#: The schema every reader hands back and every generator emits.
GOLD_SCHEMA_CURRENT: int = 2

#: The `type` a self-reference member carries, and the head of its compact form.
SELF_REF_TYPE: str = "SELF_REF"

#: The head of an untyped member's compact form (`["?", "Widget"]`).
UNTYPED_COMPACT: str = "?"

#: Keys an object-form gold file may carry its fact list under (exactly one).
FACT_CONTAINER_KEYS: tuple[str, ...] = ("facts", "relationship_facts")

# Per side: the string keys a fact may carry its text under, and its member key.
_STRING_KEYS: dict[str, tuple[str, str]] = {
    "subject": ("subject", "subject_text"),
    "object": ("object", "object_text"),
}
_MEMBER_KEYS: dict[str, str] = {"subject": "subject_member", "object": "object_member"}
_SCHEMA2_ONLY_KEYS = ("subject_member", "object_member", "compact")
_APOSTROPHES = "'’"


class GoldMember(BaseModel):
    """One side of a gold fact: the object stored under ``subject_member`` /
    ``object_member``.

    Two stored shapes, and only two:

    * plain: ``{"surface": str, "type": str | null}``
    * self-reference: ``{"surface": str, "type": "SELF_REF" | null,
      "self_ref": true, "resolved": str | null}``. ``surface`` is the token as
      printed in the evidence sentence ("the Company", "We"); ``resolved``
      names the entity it denotes when the document's main entity is known,
      else null. The generator always writes ``type``; a reader accepts a
      self-reference member without it.
    """

    model_config = ConfigDict(frozen=True, extra="forbid")

    surface: StrictStr = Field(min_length=1)
    type: StrictStr | None = None
    self_ref: StrictBool = False
    resolved: StrictStr | None = None

    @model_validator(mode="after")
    def _resolved_only_on_self_ref(self) -> GoldMember:
        if not self.self_ref and self.resolved is not None:
            raise ValueError("`resolved` is only meaningful on a self_ref member")
        return self

    def to_dict(self) -> dict[str, Any]:
        """The canonical stored form (the generator's key order)."""
        out: dict[str, Any] = {"surface": self.surface, "type": self.type}
        if self.self_ref:
            out.update({"self_ref": True, "resolved": self.resolved})
        return out

    @property
    def compact(self) -> list[str]:
        """``["SELF_REF", surface]`` for a self-reference, ``[type or "?", surface]`` otherwise."""
        head = SELF_REF_TYPE if self.self_ref else (self.type or UNTYPED_COMPACT)
        return [head, self.surface]


class GoldFact(BaseModel):
    """One gold fact in the schema-2 shape.

    ``subject_member`` / ``object_member`` are the authority. The member
    strings (``subject``/``object``, or ``subject_text``/``object_text`` kept
    as provenance) remain for schema-1 readers and are not required to equal
    the member surface. ``compact`` is ``[subject compact, predicate, object
    compact]`` — display only, but stored, and it must agree with the members.
    Keys other than the declared ones pass through as provenance. A fact is
    identified by ``fact_id`` or ``gold_id``; at least one is required.
    """

    model_config = ConfigDict(frozen=True, extra="allow")

    doc_id: StrictStr | None = None
    subject: StrictStr | None = None
    predicate: StrictStr = Field(min_length=1)
    object: StrictStr | None = None
    subject_member: GoldMember
    object_member: GoldMember
    compact: list[Any]
    evidence: StrictStr
    fact_id: StrictStr | None = None
    gold_id: StrictStr | None = None
    importance: Any = None
    admissible: StrictBool | None = None
    adjudication: Any = None

    @model_validator(mode="after")
    def _identity_and_compact(self) -> GoldFact:
        if self.fact_id is None and self.gold_id is None:
            raise ValueError("a gold fact needs `fact_id` or `gold_id`")
        if self.compact != self.expected_compact():
            raise ValueError(
                f"compact {self.compact!r} disagrees with the members; "
                f"expected {self.expected_compact()!r}"
            )
        return self

    def expected_compact(self) -> list[Any]:
        """The compact form the members and predicate determine."""
        return [self.subject_member.compact, self.predicate, self.object_member.compact]

    def to_dict(self) -> dict[str, Any]:
        """The schema-2 stored form: canonical members, unset optionals omitted."""
        out = self.model_dump(exclude_unset=True, mode="json")
        out["subject_member"] = self.subject_member.to_dict()
        out["object_member"] = self.object_member.to_dict()
        return out


class GoldDoc(BaseModel):
    """A gold file after reading: every fact in the schema-2 shape.

    ``gold_schema`` is the schema the FILE was written in (1 when it declared
    none — see ``schema_declared``); the facts are schema-2 regardless.
    ``facts_key`` is the container the facts came from (None for a top-level
    array). ``provenance`` carries every other top-level key, including
    ``self_reference_tokens``.
    """

    model_config = ConfigDict(frozen=True, extra="forbid")

    gold_schema: Literal[1, 2]
    schema_declared: bool
    facts_key: Literal["facts", "relationship_facts"] | None
    facts: list[GoldFact]
    provenance: dict[str, Any] = Field(default_factory=dict)

    @property
    def self_reference_tokens(self) -> tuple[str, ...]:
        """The file's declared ``self_reference_tokens`` (empty when undeclared)."""
        return tuple(self.provenance.get("self_reference_tokens") or ())

    def to_dict(self) -> dict[str, Any]:
        """The schema-2 file form: ``{"gold_schema": 2, **provenance, <facts_key>: [...]}``."""
        return {
            "gold_schema": GOLD_SCHEMA_CURRENT,
            **self.provenance,
            self.facts_key or "facts": [fact.to_dict() for fact in self.facts],
        }


def detect_schema(doc: Any) -> int:
    """Return the gold schema a parsed gold file is written in.

    A top-level array, an object with no ``gold_schema`` key, or
    ``"gold_schema": null`` is schema 1. An object declaring 1 or 2 is that
    schema. Anything else refuses with `GoldSchemaError` — an unknown schema is
    never guessed at.
    """
    if isinstance(doc, list):
        return 1
    if not isinstance(doc, Mapping):
        raise GoldSchemaError(
            "<root>",
            type(doc).__name__,
            "a gold file is a JSON array of facts (schema 1) or an object carrying facts",
        )
    value = doc.get("gold_schema")
    if value is None:
        return 1
    # bool is an int subclass: `true` must not read as schema 1.
    if isinstance(value, bool) or not isinstance(value, int) or value not in GOLD_SCHEMA_VERSIONS:
        raise GoldSchemaError(
            "gold_schema",
            value,
            f"known gold schemas are {list(GOLD_SCHEMA_VERSIONS)}",
        )
    return value


def normalise_fact(fact: Mapping[str, Any], schema: int) -> dict[str, Any]:
    """Return ``fact`` in the schema-2 shape.

    Schema 1: every key is carried verbatim, and the member pair is
    SYNTHESISED from the member strings — ``subject_member`` /
    ``object_member`` = ``{"surface": <str>, "type": null}`` — with the
    matching ``compact``. No self-reference is inferred here; that is
    `migrate_v1_fact`'s job. Schema 2: the fact is validated and returned
    unchanged (a deep copy). Refuses with `GoldSchemaError` on an unknown
    schema, member keys in a schema-1 fact, a missing or doubled member
    string, a malformed member, a ``compact`` that disagrees with the members,
    or an invalid fact.
    """
    return _normalise(fact, schema)[0]


def migrate_v1_fact(
    fact: Mapping[str, Any],
    main_entity: str,
    self_ref_tokens: Sequence[str],
) -> dict[str, Any]:
    """Migrate one schema-1 fact to schema 2, recovering self-references.

    The rule: a member whose string
    equals ``main_entity`` and is ABSENT from the fact's evidence sentence,
    while a declared self-reference token IS present in that sentence,
    becomes ``{"surface": <the token as printed>, "type": "SELF_REF",
    "self_ref": true, "resolved": main_entity}``. Every other member becomes
    ``{"surface": <str>, "type": null}``. Every existing key — ``gold_id`` /
    ``fact_id`` and the member strings included — is kept verbatim; the only
    keys added are ``subject_member``, ``object_member`` and ``compact``.

    Presence is case-insensitive at word boundaries, with ``'`` and ``’``
    interchangeable and any run of whitespace matching a space. When several
    tokens are present, the earliest in the sentence wins (ties: the longest).
    A fact that already carries members is validated and returned unchanged,
    so migrating a migrated fact changes nothing.
    """
    if not isinstance(main_entity, str) or not main_entity.strip():
        raise ValueError("main_entity must be a non-empty string")
    if isinstance(self_ref_tokens, str):
        raise TypeError("self_ref_tokens must be a sequence of tokens, not a single string")
    tokens = list(self_ref_tokens)
    if any(not isinstance(t, str) or not t.strip() for t in tokens):
        raise ValueError("every self-reference token must be a non-empty string")
    if not isinstance(fact, Mapping):
        raise GoldSchemaError("<fact>", type(fact).__name__, "a gold fact is a JSON object")
    if any(key in fact for key in _SCHEMA2_ONLY_KEYS):
        return _normalise(fact, 2)[0]

    where = _fact_where(fact)
    evidence = fact.get("evidence")
    if not isinstance(evidence, str):
        raise GoldSchemaError(where, evidence, "`evidence` must be a string")
    subject = _migrate_member(_member_string(fact, "subject", where), evidence, main_entity, tokens)
    obj = _migrate_member(_member_string(fact, "object", where), evidence, main_entity, tokens)
    return _with_members(copy.deepcopy(dict(fact)), subject, obj)[0]


def read_gold(path: str | os.PathLike[str]) -> GoldDoc:
    """Read a gold file and return it with every fact in the schema-2 shape.

    Accepts a top-level array of facts (schema 1) or an object carrying its
    facts under exactly one of ``facts`` / ``relationship_facts``. A file that
    declares no ``gold_schema`` is read as schema 1 and a WARNING is logged; it
    is never refused for that. An unknown ``gold_schema``, a missing or
    doubled fact container, a malformed ``self_reference_tokens``, or an
    invalid fact refuses with `GoldSchemaError` naming the file and the fact
    index.
    """
    p = Path(path)
    doc = json.loads(p.read_text(encoding="utf-8"))
    try:
        schema = detect_schema(doc)
    except GoldSchemaError as exc:
        raise GoldSchemaError(f"{p}: {exc.where}", exc.value, exc.reason) from exc
    declared = isinstance(doc, Mapping) and doc.get("gold_schema") is not None
    if not declared:
        logger.warning(
            "gold file %s declares no gold_schema; reading it as schema 1", p
        )

    facts_key: Any = None
    provenance: dict[str, Any] = {}
    if isinstance(doc, list):
        raw_facts: Any = doc
    else:
        keys = [key for key in FACT_CONTAINER_KEYS if key in doc]
        if len(keys) != 1 or not isinstance(doc[keys[0]], list):
            raise GoldSchemaError(
                f"{p}: {'/'.join(FACT_CONTAINER_KEYS)}",
                keys,
                "an object-form gold file carries its facts as a list under exactly "
                "one of facts / relationship_facts",
            )
        facts_key = keys[0]
        raw_facts = doc[facts_key]
        provenance = {k: v for k, v in doc.items() if k not in ("gold_schema", facts_key)}
        tokens = provenance.get("self_reference_tokens")
        if tokens is not None and (
            not isinstance(tokens, list) or not all(isinstance(t, str) and t for t in tokens)
        ):
            raise GoldSchemaError(
                f"{p}: self_reference_tokens", tokens, "must be a list of non-empty strings"
            )

    facts: list[GoldFact] = []
    for index, raw in enumerate(raw_facts):
        try:
            facts.append(_normalise(raw, schema)[1])
        except GoldSchemaError as exc:
            where = f"{p}: {facts_key or 'facts'}[{index}]: {exc.where}"
            raise GoldSchemaError(where, exc.value, exc.reason) from exc
    return GoldDoc(
        gold_schema=schema,  # type: ignore[arg-type]
        schema_declared=declared,
        facts_key=facts_key,
        facts=facts,
        provenance=provenance,
    )


def _normalise(fact: Any, schema: Any) -> tuple[dict[str, Any], GoldFact]:
    if isinstance(schema, bool) or schema not in GOLD_SCHEMA_VERSIONS:
        raise GoldSchemaError(
            "gold_schema", schema, f"known gold schemas are {list(GOLD_SCHEMA_VERSIONS)}"
        )
    if not isinstance(fact, Mapping):
        raise GoldSchemaError("<fact>", type(fact).__name__, "a gold fact is a JSON object")
    where = _fact_where(fact)

    if schema == 2:
        for side, member_key in _MEMBER_KEYS.items():
            _member_string(fact, side, where)
            member = fact.get(member_key)
            if not isinstance(member, Mapping):
                raise GoldSchemaError(
                    where,
                    member,
                    f"a schema-2 fact needs a typed {member_key}, not {type(member).__name__}",
                )
            _checked_member(member, where, member_key)
        out = copy.deepcopy(dict(fact))
        return out, _validate_fact(out)

    present = [key for key in _SCHEMA2_ONLY_KEYS if key in fact]
    if present:
        raise GoldSchemaError(
            where,
            present,
            "a fact with members or compact must be in a file that declares gold_schema: 2",
        )
    subject = GoldMember(surface=_member_string(fact, "subject", where), type=None)
    obj = GoldMember(surface=_member_string(fact, "object", where), type=None)
    return _with_members(copy.deepcopy(dict(fact)), subject, obj)


def _with_members(
    out: dict[str, Any], subject: GoldMember, obj: GoldMember
) -> tuple[dict[str, Any], GoldFact]:
    out["subject_member"] = subject.to_dict()
    out["object_member"] = obj.to_dict()
    out["compact"] = [subject.compact, out.get("predicate"), obj.compact]
    return out, _validate_fact(out)


def _member_string(fact: Mapping[str, Any], side: str, where: str) -> str:
    """The one string a fact carries its `side` text under (subject or subject_text)."""
    present = [key for key in _STRING_KEYS[side] if key in fact]
    if len(present) != 1:
        raise GoldSchemaError(
            where,
            present,
            f"a fact carries its {side} text under exactly one of {' / '.join(_STRING_KEYS[side])}",
        )
    value = fact[present[0]]
    if not isinstance(value, str) or not value:
        raise GoldSchemaError(
            where,
            value,
            f"{present[0]} must be a non-empty string "
            f"(typed members live under {_MEMBER_KEYS[side]} in a gold_schema: 2 file)",
        )
    return value


def _checked_member(member: Mapping[str, Any], where: str, key: str) -> None:
    """Validate a stored member, including the required-key rules."""
    if member.get("self_ref") is True:
        if "resolved" not in member:
            raise GoldSchemaError(
                where, key, "a self_ref member must carry `resolved` (null when unknown)"
            )
    elif "type" not in member:
        raise GoldSchemaError(where, key, "a typed member must carry `type` (null when unknown)")
    try:
        GoldMember.model_validate(dict(member))
    except ValidationError as exc:
        raise GoldSchemaError(where, key, _first_error(exc)) from exc


def _validate_fact(out: dict[str, Any]) -> GoldFact:
    try:
        return GoldFact.model_validate(out)
    except ValidationError as exc:
        raise GoldSchemaError(_fact_where(out), None, _first_error(exc)) from exc


def _migrate_member(
    surface: str, evidence: str, main_entity: str, tokens: list[str]
) -> GoldMember:
    if surface == main_entity and _surface_pattern(main_entity).search(evidence) is None:
        printed = _first_token(evidence, tokens)
        if printed is not None:
            return GoldMember(
                surface=printed, type=SELF_REF_TYPE, self_ref=True, resolved=main_entity
            )
    return GoldMember(surface=surface, type=None)


def _first_token(sentence: str, tokens: list[str]) -> str | None:
    best: re.Match[str] | None = None
    for token in tokens:
        match = _surface_pattern(token).search(sentence)
        if match is None:
            continue
        rank = (match.start(), -len(match.group(0)))
        if best is None or rank < (best.start(), -len(best.group(0))):
            best = match
    return None if best is None else best.group(0)


def _surface_pattern(surface: str) -> re.Pattern[str]:
    words = [
        "".join(f"[{_APOSTROPHES}]" if ch in _APOSTROPHES else re.escape(ch) for ch in word)
        for word in surface.split()
    ]
    return re.compile(r"(?<!\w)" + r"\s+".join(words) + r"(?!\w)", re.IGNORECASE)


def _fact_where(fact: Mapping[str, Any]) -> str:
    ident = fact.get("gold_id") or fact.get("fact_id")
    return f"fact {ident!r}" if ident else "fact"


def _first_error(exc: ValidationError) -> str:
    err = exc.errors()[0]
    loc = ".".join(str(part) for part in err["loc"])
    return f"{loc}: {err['msg']}" if loc else err["msg"]


# --- Fetcher wire schema ---


class TruePositive(BaseModel):
    """A verified, gold-standard relationship triple.

    `fetch_context_hash` is the SHA-256 hex digest of the canonical
    bytes of the `FetcherContext` that produced this triple. Compute
    via `kgspin_interface.hashing.sha256_hex(context)`. Downstream
    consumers (a scoring workflow, a review UI) rely on this to tie every fact
    back to its exact acquisition context — same entity-key + same
    fetch_timestamp = same hash. Required (no default) — fetcher
    implementations that forget to stamp it fail loudly at
    construction rather than silently losing provenance.

    `predicate` is an **open `str`** — the bare wire identifier of a
    relationship declared by the bundle that produced the triple. It is
    deliberately NOT an enum: a predicate is a domain VALUE, and this
    repo is the corpus-agnostic contract layer, so it must not freeze
    any bundle's vocabulary (0.32.0; the
    same rule `graph_store.py` already states for alias kinds and
    extraction-method labels). The vocabulary is declared and validated
    where it is owned — in the compiled bundle YAML — not here.

    The closed `Predicate` StrEnum that previously typed this field was
    removed in 0.32.0. Wire format is unchanged (bare string, e.g.
    ``"acquired"``); what changed is that out-of-vocabulary values are
    no longer rejected at this layer.

    ``use_enum_values=True`` is retained on the config: it is a
    model-wide serialization policy, and dropping it would silently
    change how any future enum-typed field on this model serializes.

    The flat ``subject``/``subject_type`` strings are the fetcher wire
    form; `to_fact` is the one bridge to the gold-file `GoldFact`, so the
    two shapes never fork.
    """

    model_config = ConfigDict(
        frozen=True, extra="forbid", use_enum_values=True
    )

    subject: str
    subject_type: str
    predicate: str
    object: str
    object_type: str
    source_url: str
    source_snippet: str
    fetch_context_hash: str
    verified_by: str | None = None
    verified_at: datetime | None = None

    def to_fact(self, doc_id: str | None = None) -> GoldFact:
        """This triple as a schema-2 `GoldFact`.

        ``subject``/``object`` keep the flat strings; the member pair is
        ``{"surface", "type"}`` from the strings and their types, with the
        matching ``compact``; ``source_snippet`` is the evidence. ``fact_id``
        is the SHA-256 of the acquired triple (members, predicate, source,
        context hash) — stable when the triple is later verified.
        ``source_url``, ``fetch_context_hash`` and any verification stamp
        ride along as provenance.
        """
        identity = [
            self.subject,
            self.subject_type,
            self.predicate,
            self.object,
            self.object_type,
            self.source_url,
            self.source_snippet,
            self.fetch_context_hash,
        ]
        provenance: dict[str, Any] = {
            "source_url": self.source_url,
            "fetch_context_hash": self.fetch_context_hash,
        }
        if self.verified_by is not None:
            provenance["verified_by"] = self.verified_by
        if self.verified_at is not None:
            provenance["verified_at"] = self.verified_at.isoformat()
        subject = GoldMember(surface=self.subject, type=self.subject_type)
        obj = GoldMember(surface=self.object, type=self.object_type)
        return GoldFact(
            doc_id=doc_id,
            subject=self.subject,
            predicate=self.predicate,
            object=self.object,
            subject_member=subject,
            object_member=obj,
            compact=[subject.compact, self.predicate, obj.compact],
            evidence=self.source_snippet,
            fact_id=sha256_hex(identity),
            **provenance,
        )


class GroundTruthSet(BaseModel):
    """A collection of gold data for a specific domain/document."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    domain: str
    document_id: str
    triples: list[TruePositive]
    metadata: dict[str, Any] = Field(default_factory=dict)


class FetcherContext(BaseModel):
    """Fetch-act metadata passed into every `GoldDataFetcher.fetch_facts`
    call.

    Carries ONLY metadata required for the act of fetching (domain,
    entity, idempotency timestamp, optional source hint). Business-
    specific fact schemas live in `TruePositive` / `GroundTruthSet`,
    not here.
    """

    model_config = ConfigDict(frozen=True, extra="forbid")

    domain: str
    entity_key: str
    fetch_timestamp: datetime
    source_hint: str | None = None


class GoldDataFetcher(ABC):
    """The contract for Fact-Fetchers hosted in the Demo repo.

    Implementations fetch "Hard Facts" from an operator-chosen
    authoritative upstream into the Admin-owned Gold Data store.
    Fetchers MUST raise one of
    `FetchTransientError` (retry) or `FetchPermanentError` (dead-letter)
    from `kgspin_interface.exceptions` on upstream failure — never a
    bare `Exception`.
    """

    @abstractmethod
    def fetch_facts(self, context: FetcherContext) -> list[TruePositive]:
        """Fetch ground-truth triples for the entity named in the
        context.

        Raises:
            FetchTransientError: upstream rate limit / transient failure.
            FetchPermanentError: upstream schema change / bad credentials
                / not-found on a known entity.
        """

    def fetch_facts_batch(
        self, contexts: list[FetcherContext]
    ) -> dict[str, list[TruePositive]]:
        """Fetch facts for multiple contexts in one call.

        Default implementation fans out per-context; subclasses may
        override when the upstream supports a true batch endpoint
        (a bulk lookup over many identifiers in one request).

        **Partial-failure contract:** the default implementation is
        **first-failure-aborts** — if any `fetch_facts(ctx)` call raises
        a `FetchError` (or any other exception), the batch aborts and
        the exception propagates to the caller. Results from earlier
        successful contexts in the iteration are NOT returned; the
        caller sees only the raised exception. Subclasses that want
        partial-results semantics (collect successes, report failures
        separately) MUST override this method explicitly.

        Returns a dict keyed by `context.entity_key`. Contexts within
        a single batch MUST have unique `entity_key` values — duplicate
        keys produce undefined merge behavior.
        """
        return {ctx.entity_key: self.fetch_facts(ctx) for ctx in contexts}
