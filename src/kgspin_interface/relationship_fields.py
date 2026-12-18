"""Relationship fields and the mentions record: experimental contract shapes (0.60.0).

**Experimental.** These shapes live on the ``experimental`` branch and may change or be
removed without notice. Both schema names end in ``-v0-experimental`` so a stored record
says so itself.

A relationship field is a value a sentence states about a relationship: when it held, its
tense, a version, a money amount, a position title. This module declares how such values are
written and checked; it fills none of them and decides no edge.

- **The field entry** (:class:`RelationshipFieldEntry`): ``{field, value, raw, span, status,
  by, experimental}``. ``raw`` is the exact text the value was read from and ``span`` its
  document-absolute ``[char_start, char_end)`` in the prepared text, so a reader can check the
  value against the sentence. ``status`` is ``parsed`` (``value`` holds the normalised value)
  or ``unparsed`` (no ``value``; the raw text is kept). ``by`` names the producer.
  ``experimental`` is a plain flag the producer copies from the bundle, however the bundle
  marks a field experimental.
- **The five value shapes** (:data:`FIELD_VALUE_SHAPES`): ``when`` is a :class:`WhenValue`
  (``on``, or a ``start`` / ``end`` range, each a ``YYYY``, ``YYYY-MM`` or ``YYYY-MM-DD``
  date); ``tense`` is ``past``, ``present`` or ``future``; ``version`` and ``title`` are text as
  written; ``amount`` is an :class:`AmountValue` (decimal text, a three-letter currency code,
  an ``approximate`` flag).
- **Per sentence** (:class:`AssertionFields`): the entries one stating sentence carries, held
  in :attr:`~kgspin_interface.graph_store.FactAssertion.typed_metadata`.
- **The roll-up** (:class:`FactFieldsRollup`): the copy on the fact
  (:attr:`~kgspin_interface.graph_store.RelationshipDetail.typed_metadata`), built only from
  its assertions by :func:`build_fact_rollup`. One row per distinct ``(field, value, by)``,
  with the assertion numbers that state it, so two producers that disagree show as two rows.
  Nothing picks a winner. The light
  :attr:`~kgspin_interface.graph_store.Relationship.typed_metadata` may carry the same
  container as a projection of the fact's roll-up; its shape is checked there
  (:func:`check_rollup_container`), and a reader holding the detail can compare the two.
- **Absent and unchecked.** An empty slot is left out of an ``exclude_none`` dump and is
  ``None`` in a plain dump. Pydantic's ``model_copy(update=...)`` skips validation: re-validate
  (``model_validate(copy.model_dump())``) before trusting a copied record.
- **The mentions record** (:class:`MentionsRecord`): the labelled spans a detector found in a
  document, kept or not, plus the verb of each sentence that carries an edge. It is raw
  material, never graph data: it has its own schema name (:data:`MENTIONS_SCHEMA_REF`), it is
  its own record and not part of any graph or extract shape, and a producer writes it only
  when its bundle switches it on (off by default).

## Rules this module keeps

- **A field not stated has no entry.** No null, no ``unknown``, no guess.
- **Dates are values, never entities.** A ``when`` value and a dated mention are text spans.
- **The raw text is in the sentence.** An assertion's entries must slice back out of its own
  located sentence; an assertion with no located sentence carries no fields.
- **The roll-up is derived.** A fact's roll-up must equal :func:`build_fact_rollup` of its
  assertions; it is never edited on its own.
- **Same inputs, same bytes.** Every tuple is held in a declared order (a record out of order
  is refused, never re-sorted silently); an amount is decimal text, never a float; a container
  payload is the JSON-mode dump with absent values left out, and any other form is refused.
- **Domain-agnostic.** Relationship types, producers and detector labels are open strings.
"""

from __future__ import annotations

import datetime as _dt
import json
import re
from collections.abc import Collection, Iterable, Mapping, Sequence
from typing import Annotated, Any, Final, Literal, get_args

from pydantic import (
    AfterValidator,
    BaseModel,
    ConfigDict,
    Field,
    SerializerFunctionWrapHandler,
    StrictBool,
    StrictInt,
    StrictStr,
    TypeAdapter,
    ValidationError,
    field_validator,
    model_serializer,
    model_validator,
)

from kgspin_interface.extraction_batch.metadata import JsonMetadataContainer
from kgspin_interface.graph_store import (
    EvidenceProvenance,
    FactAssertion,
    RelationshipDetail,
    SourceSpan,
    SpanStatus,
)

__all__ = [
    "FIELD_NAMES",
    "FIELD_STATUSES",
    "FIELD_VALUE_SHAPES",
    "MAX_AMOUNT_DIGITS",
    "MAX_AUXILIARIES",
    "MAX_EDGE_IDS",
    "MAX_EDGE_VERBS",
    "MAX_ID_LENGTH",
    "MAX_LABELS",
    "MAX_MENTIONS",
    "MENTIONS_SCHEMA_REF",
    "PUBLISHED_MODELS",
    "REL_FIELDS_SCHEMA_REF",
    "TENSES",
    "AmountValue",
    "AssertionFields",
    "EdgeVerb",
    "FactFieldsRollup",
    "FieldName",
    "FieldStatus",
    "LabelledMention",
    "MentionsRecord",
    "RelationshipFieldEntry",
    "RollupRow",
    "Tense",
    "TextPiece",
    "WhenValue",
    "assertion_fields",
    "assertion_fields_container",
    "build_fact_rollup",
    "check_assertion_fields",
    "check_rollup_container",
    "check_declared_fields",
    "check_fact_fields",
    "check_mentions_text",
    "known_answer_vectors",
    "load_mentions_record",
    "render_relationship_fields_json",
]

REL_FIELDS_SCHEMA_REF: Final[str] = "kgspin.rel_fields.v0-experimental"
"""The ``schema_ref`` of every relationship-fields container (per sentence and roll-up)."""

MENTIONS_SCHEMA_REF: Final[str] = "kgspin.mentions.v0-experimental"
"""The ``schema_ref`` of a :class:`MentionsRecord`; never the name of a graph shape."""

FieldName = Literal["when", "tense", "version", "amount", "title"]
"""A relationship field (closed set). A name outside it is refused."""

FIELD_NAMES: tuple[str, ...] = get_args(FieldName)
"""The field names in their declared order (the order entries and roll-up rows sort by)."""

FieldStatus = Literal["parsed", "unparsed"]
"""``parsed``: ``value`` holds the normalised value. ``unparsed``: no ``value``; ``raw`` is
kept (a relative or year-less date, an amount with no stated currency)."""

FIELD_STATUSES: tuple[str, ...] = get_args(FieldStatus)

Tense = Literal["past", "present", "future"]
"""Past, present or future, relative to when the document was written."""

TENSES: tuple[str, ...] = get_args(Tense)

_MAX_TEXT: Final[int] = 512
_MAX_NAME: Final[int] = 128

MAX_AMOUNT_DIGITS: Final[int] = 40
"""The longest amount text (digits and the decimal point)."""

# Caps on one mentions record. The design estimates several thousand to about ten thousand
# spans for a long annual report and one verb line per edge sentence; the caps leave about
# five times that headroom. A record over a cap is refused, never cut.
MAX_MENTIONS: Final[int] = 50_000
"""The most labelled mentions one record may hold."""
MAX_EDGE_VERBS: Final[int] = 20_000
"""The most edge-verb lines one record may hold."""
MAX_LABELS: Final[int] = 64
"""The most detector labels one record may keep."""
MAX_EDGE_IDS: Final[int] = 256
"""The most edge ids one edge-verb line may name."""
MAX_AUXILIARIES: Final[int] = 16
"""The most auxiliaries one edge-verb line may hold."""
MAX_ID_LENGTH: Final[int] = 256
"""The longest ``doc_id`` or ``linked`` entity id."""
_PARTIAL_DATE = re.compile(r"[0-9]{4}(-[0-9]{2}(-[0-9]{2})?)?")
_AMOUNT_TEXT = re.compile(r"(0|[1-9][0-9]*)(\.[0-9]*[1-9])?")
_CURRENCY = re.compile(r"[A-Z]{3}")
_SHA256 = re.compile(r"sha256:[0-9a-f]{64}")

_FROZEN = ConfigDict(frozen=True, extra="forbid")


# ---------------------------------------------------------------------------
# Value shapes
# ---------------------------------------------------------------------------


def _date_parts(value: str, where: str) -> tuple[int, ...]:
    """The ``(year[, month[, day]])`` of a partial date, refusing a shape or a calendar error."""
    if not _PARTIAL_DATE.fullmatch(value):
        raise ValueError(f"{where} {value!r} is not YYYY, YYYY-MM or YYYY-MM-DD")
    parts = tuple(int(p) for p in value.split("-"))
    try:
        _dt.date(parts[0], parts[1] if len(parts) > 1 else 1, parts[2] if len(parts) > 2 else 1)
    except ValueError as exc:
        raise ValueError(f"{where} {value!r} is not a calendar date") from exc
    return parts


class WhenValue(BaseModel):
    """A ``when`` value: one date (``on``) or a range (``start``, ``end``; either end may be
    open, never both). Each date is ``YYYY``, ``YYYY-MM`` or ``YYYY-MM-DD`` at the precision
    the sentence states; nothing is filled in. A range may not end before it starts (compared
    at the coarser of the two precisions)."""

    model_config = _FROZEN

    on: StrictStr | None = None
    start: StrictStr | None = None
    end: StrictStr | None = None

    @model_validator(mode="after")
    def _one_form(self) -> WhenValue:
        if self.on is not None:
            if self.start is not None or self.end is not None:
                raise ValueError("a `when` value is `on` or a `start`/`end` range, not both")
            _date_parts(self.on, "when.on")
            return self
        if self.start is None and self.end is None:
            raise ValueError("a `when` value needs `on`, `start` or `end`")
        start = _date_parts(self.start, "when.start") if self.start is not None else None
        end = _date_parts(self.end, "when.end") if self.end is not None else None
        if start is not None and end is not None:
            common = min(len(start), len(end))
            if start[:common] > end[:common]:
                raise ValueError(f"when range ends before it starts ({self.start} .. {self.end})")
            if start == end:
                raise ValueError(f"a range from {self.start} to itself is written `on`")
        return self

    @model_serializer(mode="wrap")
    def _without_absent_ends(self, handler: SerializerFunctionWrapHandler) -> dict[str, Any]:
        dumped: dict[str, Any] = handler(self)
        return {key: value for key, value in dumped.items() if value is not None}


class AmountValue(BaseModel):
    """An ``amount`` value: ``value`` is a non-negative amount as decimal text with no
    exponent, no leading zeros and no trailing fractional zeros (``"47600000"``, ``"0.5"``;
    an int is read as its digits, a float is refused), ``currency`` a three-letter upper-case
    code, ``approximate`` true when the sentence hedges ("about", "roughly")."""

    model_config = _FROZEN

    value: StrictStr
    currency: StrictStr
    approximate: StrictBool = False

    @field_validator("value", mode="before")
    @classmethod
    def _int_as_text(cls, value: object) -> object:
        if isinstance(value, int) and not isinstance(value, bool):
            return str(value)
        return value

    @field_validator("value")
    @classmethod
    def _decimal_text(cls, value: str) -> str:
        if len(value) > MAX_AMOUNT_DIGITS:
            raise ValueError(f"amount value is longer than {MAX_AMOUNT_DIGITS} characters")
        if not _AMOUNT_TEXT.fullmatch(value):
            raise ValueError(f"amount value {value!r} is not plain non-negative decimal text "
                             "(no sign, exponent, leading zeros or trailing fractional zeros)")
        return value

    @field_validator("currency")
    @classmethod
    def _currency_code(cls, value: str) -> str:
        if not _CURRENCY.fullmatch(value):
            raise ValueError(f"currency {value!r} is not a three-letter upper-case code")
        return value


def _written(value: str) -> str:
    if not value.strip():
        raise ValueError("a value as written may not be empty or whitespace only")
    return value


_AS_WRITTEN = TypeAdapter(Annotated[StrictStr, Field(min_length=1, max_length=_MAX_TEXT),
                                    AfterValidator(_written)])

FIELD_VALUE_SHAPES: Final[Mapping[str, TypeAdapter[Any]]] = {
    "when": TypeAdapter(WhenValue),
    "tense": TypeAdapter(Tense),
    "version": _AS_WRITTEN,
    "amount": TypeAdapter(AmountValue),
    "title": _AS_WRITTEN,
}
"""Field name -> the adapter its ``value`` must pass. ``version`` and ``title`` are text as
written and must occur inside the entry's ``raw``."""

_WRITTEN_FIELDS: Final[frozenset[str]] = frozenset({"version", "title"})

FieldValue = WhenValue | AmountValue | StrictStr


def _value_of(field: object, value: object) -> object:
    """``value`` validated against ``field``'s shape (a wrong shape is refused)."""
    if value is None or not isinstance(field, str) or field not in FIELD_VALUE_SHAPES:
        return value
    try:
        return FIELD_VALUE_SHAPES[field].validate_python(value)
    except ValidationError as exc:
        raise ValueError(f"`{field}` value {value!r} has the wrong shape: "
                         f"{exc.errors()[0]['msg']}") from exc


def _value_key(value: object) -> str:
    """Canonical JSON of a value, the sort and grouping key of the roll-up."""
    if isinstance(value, BaseModel):
        value = value.model_dump(mode="json")
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


# ---------------------------------------------------------------------------
# The field entry, per sentence
# ---------------------------------------------------------------------------


class RelationshipFieldEntry(BaseModel):
    """One relationship field read from one sentence. See the module docstring.

    Refused: an unknown ``field``; a ``value`` of the wrong shape; ``parsed`` without a
    ``value`` or ``unparsed`` with one; a ``span`` whose length is not ``len(raw)``; a
    ``version`` or ``title`` value that does not occur in ``raw``. That ``raw`` lies in the
    stating sentence is checked where the sentence is known, by :func:`check_assertion_fields`.
    """

    model_config = _FROZEN

    field: FieldName
    value: FieldValue | None = None
    raw: StrictStr = Field(min_length=1, max_length=_MAX_TEXT)
    span: SourceSpan
    status: FieldStatus
    by: StrictStr = Field(min_length=1, max_length=_MAX_NAME,
                          description="The producer that read the value (a model or rule set "
                                      "id with its version).")
    experimental: StrictBool = Field(description="True while the bundle marks this field "
                                                 "experimental, however it marks it.")

    @model_validator(mode="before")
    @classmethod
    def _shape_by_field(cls, data: Any) -> Any:
        if isinstance(data, Mapping) and data.get("value") is not None:
            data = {**data, "value": _value_of(data.get("field"), data["value"])}
        return data

    @model_validator(mode="after")
    def _consistent(self) -> RelationshipFieldEntry:
        if (self.status == "parsed") != (self.value is not None):
            raise ValueError(f"`{self.field}` entry: `parsed` needs a value and `unparsed` has "
                             "none")
        if self.span.char_end - self.span.char_start != len(self.raw):
            raise ValueError(f"`{self.field}` entry: span length "
                             f"{self.span.char_end - self.span.char_start} is not len(raw) "
                             f"{len(self.raw)}")
        if (self.field in _WRITTEN_FIELDS and isinstance(self.value, str)
                and self.value not in self.raw):
            raise ValueError(f"`{self.field}` value {self.value!r} is not written in raw "
                             f"{self.raw!r}")
        return self

    def sort_key(self) -> tuple[int, int, int, str, str]:
        """The declared order: field order, span start, span end, producer, value."""
        return (FIELD_NAMES.index(self.field), self.span.char_start, self.span.char_end,
                self.by, _value_key(self.value))


class AssertionFields(BaseModel):
    """The payload of one assertion's fields container: its entries in :meth:`sort_key
    <RelationshipFieldEntry.sort_key>` order, none repeated. Two entries of one field are
    allowed (two dates for one edge in one sentence; two producers on one sentence)."""

    model_config = _FROZEN

    fields: tuple[RelationshipFieldEntry, ...] = Field(min_length=1)

    @model_validator(mode="after")
    def _ordered(self) -> AssertionFields:
        keys = [entry.sort_key() for entry in self.fields]
        if keys != sorted(keys):
            raise ValueError("assertion fields are not in the declared order (field, span, by)")
        if len(set(keys)) != len(keys):
            raise ValueError("assertion fields repeat an entry")
        return self


def assertion_fields(container: JsonMetadataContainer | None) -> AssertionFields | None:
    """The typed :class:`AssertionFields` held by an assertion's container (``None`` for no
    container). A container with another ``schema_ref`` is refused."""
    if container is None:
        return None
    if container.schema_ref != REL_FIELDS_SCHEMA_REF:
        raise ValueError(f"an assertion's typed_metadata holds relationship fields only "
                         f"(schema_ref {REL_FIELDS_SCHEMA_REF!r}), got {container.schema_ref!r}")
    fields = AssertionFields.model_validate(container.payload)
    if _dump(fields) != container.payload:
        raise ValueError("an assertion's fields payload is not in its canonical form (dump it "
                         "with assertion_fields_container)")
    return fields


def _dump(model: BaseModel) -> Any:
    """The canonical payload form: JSON mode, absent values left out."""
    return model.model_dump(mode="json", exclude_none=True)


def assertion_fields_container(type_name: str,
                               entries: Iterable[RelationshipFieldEntry]
                               ) -> JsonMetadataContainer:
    """The container an assertion carries: ``entries`` put in the declared order under
    :data:`REL_FIELDS_SCHEMA_REF`. ``type_name`` is the relationship's predicate."""
    ordered = tuple(sorted(entries, key=RelationshipFieldEntry.sort_key))
    payload = _dump(AssertionFields(fields=ordered))
    return JsonMetadataContainer(type_name=type_name, schema_ref=REL_FIELDS_SCHEMA_REF,
                                 payload=payload)


def check_assertion_fields(assertion: FactAssertion) -> AssertionFields | None:
    """Refuse an assertion whose fields are not read from its own sentence.

    The sentence must be located (``located`` or ``ambiguous``; an unlocated or legacy span
    carries no fields), ``source_sentence`` must be as long as ``source_span``, and every
    entry's ``span`` must lie inside the sentence and slice ``raw`` back out of it. Returns the
    typed fields (``None`` when the assertion has none). Called by
    :class:`~kgspin_interface.graph_store.FactAssertion`'s own validation."""
    fields = assertion_fields(assertion.typed_metadata)
    if fields is None:
        return None
    evidence: EvidenceProvenance | None = assertion.provenance
    if evidence is None or evidence.span_status not in (SpanStatus.LOCATED,
                                                        SpanStatus.AMBIGUOUS):
        raise ValueError("an assertion with fields needs a located sentence (span_status "
                         "`located` or `ambiguous`)")
    s0, s1 = evidence.source_span.char_start, evidence.source_span.char_end
    sentence = evidence.source_sentence
    if s1 - s0 != len(sentence):
        raise ValueError("the assertion's source_sentence is not as long as its source_span; "
                         "field spans cannot be checked")
    for entry in fields.fields:
        a, b = entry.span.char_start, entry.span.char_end
        if a < s0 or b > s1:
            raise ValueError(f"`{entry.field}` span [{a}, {b}) is outside the sentence "
                             f"[{s0}, {s1})")
        if sentence[a - s0:b - s0] != entry.raw:
            raise ValueError(f"`{entry.field}` raw {entry.raw!r} is not the sentence text at "
                             f"[{a}, {b}) ({sentence[a - s0:b - s0]!r})")
    return fields


# ---------------------------------------------------------------------------
# The roll-up on the fact
# ---------------------------------------------------------------------------


class RollupRow(BaseModel):
    """One distinct ``(field, value, by)`` across a fact's assertions, with the zero-based
    assertion numbers that state it (ascending). Unparsed entries are not rolled up; they
    stay on their sentence."""

    model_config = _FROZEN

    field: FieldName
    value: FieldValue
    by: StrictStr = Field(min_length=1, max_length=_MAX_NAME)
    assertions: tuple[StrictInt, ...] = Field(min_length=1)
    experimental: StrictBool

    @model_validator(mode="before")
    @classmethod
    def _shape_by_field(cls, data: Any) -> Any:
        if isinstance(data, Mapping) and data.get("value") is not None:
            data = {**data, "value": _value_of(data.get("field"), data["value"])}
        return data

    @field_validator("assertions")
    @classmethod
    def _ascending(cls, value: tuple[int, ...]) -> tuple[int, ...]:
        if any(i < 0 for i in value) or list(value) != sorted(set(value)):
            raise ValueError("roll-up assertion numbers must be distinct, non-negative and "
                             "ascending")
        return value

    def sort_key(self) -> tuple[int, str, str]:
        return (FIELD_NAMES.index(self.field), _value_key(self.value), self.by)


class FactFieldsRollup(BaseModel):
    """The payload of a fact's roll-up container: rows in ``(field order, canonical value,
    by)`` order, none repeated."""

    model_config = _FROZEN

    rollup: tuple[RollupRow, ...] = Field(min_length=1)

    @model_validator(mode="after")
    def _ordered(self) -> FactFieldsRollup:
        keys = [row.sort_key() for row in self.rollup]
        if keys != sorted(keys) or len(set(keys)) != len(keys):
            raise ValueError("roll-up rows are not in the declared order or repeat a row")
        return self


def build_fact_rollup(type_name: str, assertions: Sequence[FactAssertion] | None
                      ) -> JsonMetadataContainer | None:
    """The roll-up container a fact carries, built only from its assertions (``None`` when no
    assertion has a parsed field). Refuses one field marked experimental on one sentence and
    not on another."""
    groups: dict[tuple[int, str, str], tuple[RelationshipFieldEntry, set[int]]] = {}
    experimental: dict[str, bool] = {}
    for number, assertion in enumerate(assertions or ()):
        fields = assertion_fields(assertion.typed_metadata)
        for entry in fields.fields if fields else ():
            if experimental.setdefault(entry.field, entry.experimental) != entry.experimental:
                raise ValueError(f"`{entry.field}` is marked experimental on one assertion and "
                                 "not on another")
            if entry.value is None:
                continue
            key = (FIELD_NAMES.index(entry.field), _value_key(entry.value), entry.by)
            groups.setdefault(key, (entry, set()))[1].add(number)
    if not groups:
        return None
    rows = tuple(
        RollupRow(field=entry.field, value=entry.value, by=entry.by,
                  assertions=tuple(sorted(numbers)), experimental=entry.experimental)
        for _, (entry, numbers) in sorted(groups.items(), key=lambda item: item[0]))
    payload = _dump(FactFieldsRollup(rollup=rows))
    return JsonMetadataContainer(type_name=type_name, schema_ref=REL_FIELDS_SCHEMA_REF,
                                 payload=payload)


def check_fact_fields(detail: RelationshipDetail) -> None:
    """Refuse a fact whose fields break the contract: an assertion's container names another
    relationship type than the fact's predicate, or the fact's ``typed_metadata`` is not
    exactly :func:`build_fact_rollup` of its assertions (missing, edited, or present with
    nothing to roll up). A fact with no relationship fields anywhere may carry any other
    container. Called by :class:`~kgspin_interface.graph_store.RelationshipDetail`'s own
    validation."""
    for number, assertion in enumerate(detail.assertions or ()):
        container = assertion.typed_metadata
        if container is not None and container.type_name != detail.predicate:
            raise ValueError(f"assertion {number}'s fields name type {container.type_name!r}, "
                             f"not the predicate {detail.predicate!r}")
    built = build_fact_rollup(detail.predicate, detail.assertions)
    held = detail.typed_metadata
    holds_fields = held is not None and held.schema_ref == REL_FIELDS_SCHEMA_REF
    if built is None and not holds_fields:
        return
    if built is None:
        raise ValueError("the fact carries a relationship-fields roll-up but no assertion has "
                         "a parsed field")
    if held is None or held.model_dump(mode="json") != built.model_dump(mode="json"):
        raise ValueError("the fact's typed_metadata must be the roll-up of its assertions "
                         "(build_fact_rollup); it is missing or differs")


def check_rollup_container(container: JsonMetadataContainer | None) -> None:
    """Refuse a container that carries :data:`REL_FIELDS_SCHEMA_REF` but is not a canonical
    :class:`FactFieldsRollup`. Called by the light
    :class:`~kgspin_interface.graph_store.Relationship`, whose container is a projection of the
    fact's roll-up: a reader holding the detail can compare the two; this checks the shape."""
    if container is None or container.schema_ref != REL_FIELDS_SCHEMA_REF:
        return
    rollup = FactFieldsRollup.model_validate(container.payload)
    if _dump(rollup) != container.payload:
        raise ValueError("a relationship-fields roll-up payload is not in its canonical form")


def check_declared_fields(detail: RelationshipDetail,
                          declared: Mapping[str, Collection[str]]) -> None:
    """Refuse a fact carrying a field its bundle does not declare for its predicate.
    ``declared`` maps a predicate to its declared field names (the compiled bundle's
    declaration, read by the caller); a predicate missing from it declares none."""
    allowed = declared.get(detail.predicate, ())
    for number, assertion in enumerate(detail.assertions or ()):
        fields = assertion_fields(assertion.typed_metadata)
        for entry in fields.fields if fields else ():
            if entry.field not in allowed:
                raise ValueError(f"assertion {number} carries `{entry.field}`, which the "
                                 f"bundle does not declare for {detail.predicate!r}")


# ---------------------------------------------------------------------------
# The mentions record
# ---------------------------------------------------------------------------


class TextPiece(BaseModel):
    """A piece of document text and its document-absolute span (``len(text)`` long)."""

    model_config = _FROZEN

    text: StrictStr = Field(min_length=1, max_length=_MAX_TEXT)
    span: SourceSpan

    @model_validator(mode="after")
    def _length(self) -> TextPiece:
        if self.span.char_end - self.span.char_start != len(self.text):
            raise ValueError(f"span length is not len(text) for {self.text!r}")
        return self


class LabelledMention(TextPiece):
    """One labelled span a detector found, used by an edge or not. ``label`` is the
    detector's own label (open string); ``sentence`` the zero-based sentence number when the
    producer knows it; ``linked`` the entity id when the span is an admitted entity. A mention
    is never an entity: a dated or priced span stays a span."""

    label: StrictStr = Field(min_length=1, max_length=64)
    sentence: StrictInt | None = Field(default=None, ge=0)
    linked: StrictStr | None = Field(default=None, min_length=1, max_length=MAX_ID_LENGTH)

    def sort_key(self) -> tuple[int, int, str]:
        return (self.span.char_start, self.span.char_end, self.label)


class EdgeVerb(BaseModel):
    """The verb of a sentence that carries edges: the verb, its auxiliaries (in text order),
    the detector's morphology for the verb (feature name -> value in name order, e.g. a tense
    or a mood feature; open strings) and the ids of the edges the sentence carries."""

    model_config = _FROZEN

    sentence: StrictInt = Field(ge=0)
    verb: TextPiece
    auxiliaries: tuple[TextPiece, ...] = Field(default=(), max_length=MAX_AUXILIARIES)
    morphology: dict[StrictStr, StrictStr] = Field(default_factory=dict, max_length=16)
    edge_ids: tuple[StrictStr, ...] = Field(min_length=1, max_length=MAX_EDGE_IDS)

    @field_validator("morphology")
    @classmethod
    def _sorted_features(cls, value: dict[str, str]) -> dict[str, str]:
        if list(value) != sorted(value):
            raise ValueError("morphology features must be given in name order")
        return value

    @model_validator(mode="after")
    def _ordered(self) -> EdgeVerb:
        starts = [aux.span.char_start for aux in self.auxiliaries]
        if starts != sorted(set(starts)):
            raise ValueError("edge verb auxiliaries must be in text order, none repeated")
        if list(self.edge_ids) != sorted(set(self.edge_ids)):
            raise ValueError("edge verb edge_ids must be sorted and distinct")
        return self


class MentionsRecord(BaseModel):
    """The mentions record of one document (experimental, off by default).

    Its own record with its own ``schema_ref``: never part of a graph or extract shape, so it
    cannot be read as graph data. ``labels`` are the detector labels the bundle keeps (sorted);
    every mention's label must be one of them. ``mentions`` are in ``(start, end, label)``
    order and ``edge_verbs`` in ``(sentence, verb start)`` order, none repeated.
    ``doc_text_digest`` is ``sha256:<hex>`` of the prepared text the spans index;
    :func:`check_mentions_text` checks the spans against that text."""

    model_config = _FROZEN

    schema_ref: Literal["kgspin.mentions.v0-experimental"] = "kgspin.mentions.v0-experimental"
    doc_id: StrictStr = Field(min_length=1, max_length=MAX_ID_LENGTH)
    doc_text_digest: StrictStr
    by: StrictStr = Field(min_length=1, max_length=_MAX_NAME)
    labels: tuple[StrictStr, ...] = Field(min_length=1, max_length=MAX_LABELS)
    mentions: tuple[LabelledMention, ...] = Field(default=(), max_length=MAX_MENTIONS)
    edge_verbs: tuple[EdgeVerb, ...] = Field(default=(), max_length=MAX_EDGE_VERBS)

    @field_validator("doc_text_digest")
    @classmethod
    def _digest(cls, value: str) -> str:
        if not _SHA256.fullmatch(value):
            raise ValueError("doc_text_digest must be sha256:<64 lowercase hex>")
        return value

    @model_validator(mode="after")
    def _ordered(self) -> MentionsRecord:
        if list(self.labels) != sorted(set(self.labels)):
            raise ValueError("labels must be sorted and distinct")
        kept = set(self.labels)
        stray = sorted({m.label for m in self.mentions} - kept)
        if stray:
            raise ValueError(f"mention labels not kept by the record: {stray}")
        keys = [m.sort_key() for m in self.mentions]
        if keys != sorted(set(keys)):
            raise ValueError("mentions must be in (start, end, label) order, none repeated")
        verbs = [(v.sentence, v.verb.span.char_start) for v in self.edge_verbs]
        if verbs != sorted(set(verbs)):
            raise ValueError("edge_verbs must be in (sentence, verb start) order, none "
                             "repeated")
        return self


def check_mentions_text(record: MentionsRecord, text: str) -> None:
    """Refuse a mentions record that does not match ``text``: another digest, or any
    mention, verb or auxiliary whose text is not ``text`` at its span."""
    import hashlib

    digest = "sha256:" + hashlib.sha256(text.encode("utf-8")).hexdigest()
    if record.doc_text_digest != digest:
        raise ValueError("the mentions record names another text (doc_text_digest differs)")
    pieces: list[TextPiece] = [*record.mentions]
    for verb in record.edge_verbs:
        pieces.extend((verb.verb, *verb.auxiliaries))
    for piece in pieces:
        a, b = piece.span.char_start, piece.span.char_end
        if text[a:b] != piece.text:
            raise ValueError(f"{piece.text!r} is not the text at [{a}, {b})")


def load_mentions_record(data: Mapping[str, Any] | str | bytes) -> MentionsRecord:
    """Validate a mentions record (a mapping, or its JSON). Another ``schema_ref`` is
    refused."""
    obj = json.loads(data) if isinstance(data, (str, bytes)) else data
    return MentionsRecord.model_validate(obj)


# ---------------------------------------------------------------------------
# Published JSON Schemas and known-answer vectors
# ---------------------------------------------------------------------------

#: The models whose JSON Schemas the generated file publishes, by name.
PUBLISHED_MODELS: Final[tuple[type[BaseModel], ...]] = (
    AssertionFields, FactFieldsRollup, MentionsRecord)


def known_answer_vectors() -> dict[str, Any]:
    """The content of ``schemas/relationship-fields-v0.json``: the two schema names, the
    JSON Schema of each published model, and the fixture fact and mentions record with the
    SHA-256 of their canonical bytes (:func:`~kgspin_interface.hashing.sha256_hex`)."""
    from kgspin_interface.hashing import sha256_hex
    from kgspin_interface.testing import fixture_fields_relationship, fixture_mentions_record

    fact = fixture_fields_relationship()
    mentions = fixture_mentions_record()
    fact_wire = fact.model_dump(mode="json", exclude_none=True)
    mentions_wire = _dump(mentions)
    return {
        "experimental": True,
        "schema_refs": {"fields": REL_FIELDS_SCHEMA_REF, "mentions": MENTIONS_SCHEMA_REF},
        "json_schemas": {model.__name__: model.model_json_schema(mode="serialization")
                         for model in PUBLISHED_MODELS},
        "vectors": {
            "fact": {"model": "RelationshipDetail", "wire": fact_wire,
                     "sha256": sha256_hex(fact_wire)},
            "mentions": {"model": "MentionsRecord", "wire": mentions_wire,
                         "sha256": sha256_hex(mentions_wire)},
        },
    }


def render_relationship_fields_json() -> str:
    """The exact text of ``schemas/relationship-fields-v0.json``."""
    return json.dumps(known_answer_vectors(), indent=2, sort_keys=True,
                      ensure_ascii=False) + "\n"
