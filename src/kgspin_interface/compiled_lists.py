"""Compiled list fields and their per-entry origins (0.59.0).

Every list the engine reads is a declared bundle field. A source bundle writes a
field as one flat array of entries and references (``{ref: <file>@<X.Y.Z>#<list>}``), may cancel a
referenced value with ``{not: <value>}``, and may ``include`` files that set fields. The compiler
(core's ``kgspin_core.compile.includes``) explodes the references, applies the
cancellations, keeps a value that arrives twice once, and writes **plain lists**. A run never opens
an included file.

Core defines the compiled shape (its ``compiled-list-shape.md``); this module mirrors it so the
a fitting workflow and the adapter read one shape. The compiler emits one record::

    {lists: {F: ..., F__origins: ..., F__removed: ...},       # per field F
     files: {"<file>@<X.Y.Z>": {path, sha256}},               # every file read
     includes: ["<file>@<X.Y.Z>", ...],                       # applied includes, in order
     resolver: {module, version}}

Per field, by kind:

* **list** — ``F`` an array of entries; ``F__origins`` an array parallel to ``F``; ``F__removed``
  an array (``[]`` when nothing was removed);
* **map** — ``F`` is ``{key: array}`` for the keys that were set; ``F__origins`` and ``F__removed``
  are ``{key: array}`` with the same keys;
* **single** — ``F`` one scalar; ``F__origins`` ONE origin record; no ``F__removed``.

The **origin record** is ``{source, removed_by_not}``. ``source`` is ``"inline"`` (the bundle's
own array) or ``"<file>@<X.Y.Z>#<list>"`` (a ``{ref}``); an entry that arrived more than once lists
every distinct source, in arrival order, as an array (never a one-element array). In ``F__origins``
``removed_by_not`` is always ``false``: a removed entry is no longer in ``F``.

Matching core's output: the ``F__removed`` record is :class:`RemovedEntry`; an origin ``source``
of ``"<file>@<X.Y.Z>"`` marks a literal written in an include file's ``fields``; and the key
suffixes are ``__origins`` / ``__removed``.

The record is **required from bundle schema 6.3.47** (:data:`ORIGINS_REQUIRED_FROM_SCHEMA`); an
older bundle carries the pack shape and no compiled-lists record. **Placement:** a
compiled bundle holds the ``lists`` mapping under :data:`LIST_FIELDS_KEY` (``list_fields``, core's
``NEW_SHAPE_KEY``) and the rest of the record (``files``, ``includes``, ``resolver``) at
``compile_provenance.list_fields``; :func:`compiled_lists_record_of` joins them and
:func:`read_bundle_compiled_lists` reads a whole compiled bundle. Source bundles keep
``vocabulary.<field>``.

Domain-agnostic: no field name and no list content is enumerated here. Field names, their kinds and
entry types (and a legal-form field's provenance keys) are blueprint's schema; the caller passes
them.
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Mapping, Sequence
from typing import Any, Literal

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    StrictBool,
    StrictStr,
    field_validator,
    model_serializer,
    model_validator,
)

from kgspin_interface.hashing import sha256_hex

#: The ``source`` of an entry the bundle wrote itself.
ORIGIN_INLINE: str = "inline"

#: The bundle schema version from which a compiled bundle carries its compiled-lists record.
ORIGINS_REQUIRED_FROM_SCHEMA: str = "6.3.47"

#: Where a compiled bundle holds its lists, and where ``compile_provenance`` holds the rest of the
#: record (core ``kgspin_core.flow.list_fields.NEW_SHAPE_KEY``).
LIST_FIELDS_KEY: str = "list_fields"

#: Key suffixes of the parallel arrays (core §7).
ORIGINS_SUFFIX: str = "__origins"
REMOVED_SUFFIX: str = "__removed"

#: The entry types of an array field. A map holds one of them per key.
ListEntryType = Literal["words", "pattern", "legal_form"]
LIST_ENTRY_TYPES: tuple[str, ...] = ("words", "pattern", "legal_form")

#: The kinds of a declared field: an array of one entry type, a map of them, or one scalar.
FieldKind = Literal["list", "map", "single"]

#: Where an origin source came from.
SourceKind = Literal["inline", "reference", "include"]

# Core's grammar (kgspin_core.compile.includes _ID / _INCLUDE_RE / _REF_RE), mirrored exactly.
_ID = r"(?P<file>[A-Za-z0-9_][A-Za-z0-9_./-]*)@(?P<version>[0-9]+\.[0-9]+\.[0-9]+)"
_INCLUDE_RE = re.compile(rf"^{_ID}$")
_REFERENCE_RE = re.compile(rf"^{_ID}#(?P<list>[A-Za-z0-9_][A-Za-z0-9_.-]*)$")


def _check_file_path(file: str, text: str) -> None:
    if any(part in ("", ".", "..") for part in file.split("/")):
        raise ValueError(f"{text!r}: a file path is relative, with no empty, '.' or '..' segment")


class ListReference(BaseModel):
    """A whole named list in a versioned file: ``<file>@<X.Y.Z>#<list>``."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    file: StrictStr
    version: StrictStr
    list: StrictStr

    @model_validator(mode="after")
    def _grammar(self) -> ListReference:
        parse_list_reference(self.text)
        return self

    @property
    def text(self) -> str:
        """The reference as written: ``<file>@<X.Y.Z>#<list>``."""
        return f"{self.file}@{self.version}#{self.list}"

    @property
    def file_id(self) -> str:
        """The file it names, as ``files`` keys it: ``<file>@<X.Y.Z>``."""
        return f"{self.file}@{self.version}"

    def __str__(self) -> str:
        return self.text


def parse_list_reference(text: str) -> ListReference:
    """Parse ``<file>@<X.Y.Z>#<list>``; raise ``ValueError`` naming the text otherwise."""
    match = _REFERENCE_RE.match(text) if isinstance(text, str) else None
    if match is None:
        raise ValueError(f"not a list reference: {text!r} (expected <file>@<X.Y.Z>#<list>)")
    _check_file_path(match["file"], text)
    return ListReference.model_construct(
        file=match["file"], version=match["version"], list=match["list"]
    )


def parse_file_id(text: str) -> tuple[str, str]:
    """Parse an include / file id ``<file>@<X.Y.Z>`` into ``(file, version)``."""
    match = _INCLUDE_RE.match(text) if isinstance(text, str) else None
    if match is None:
        raise ValueError(f"not a file id: {text!r} (expected <file>@<X.Y.Z>)")
    _check_file_path(match["file"], text)
    return match["file"], match["version"]


def source_kind(source: str) -> SourceKind:
    """``inline``, ``reference`` (``<file>@<X.Y.Z>#<list>``) or ``include`` (``<file>@<X.Y.Z>``,
    a literal from an include file). ``ValueError`` for anything else."""
    if source == ORIGIN_INLINE:
        return "inline"
    if isinstance(source, str) and "#" in source:
        parse_list_reference(source)
        return "reference"
    try:
        parse_file_id(source)
    except ValueError:
        raise ValueError(
            f"not an origin source: {source!r} (expected 'inline', <file>@<X.Y.Z>#<list> or "
            "<file>@<X.Y.Z>)"
        ) from None
    return "include"


def _check_sources(value: str | list[str]) -> str | list[str]:
    if isinstance(value, list):
        if len(value) < 2:
            raise ValueError(
                "an entry that arrived once has a plain-string source, never a one-element array"
            )
        if len(set(value)) != len(value):
            raise ValueError(f"a source is listed once per entry, got {value}")
    for source in [value] if isinstance(value, str) else value:
        source_kind(source)
    return value


class ListEntryOrigin(BaseModel):
    """Where one compiled entry came from: ``{source, removed_by_not}``.

    ``source`` is one source string, or — when the entry arrived more than once — an array of at
    least two distinct sources in arrival order (the first is where the entry was kept). Both keys
    are always written; in ``F__origins`` ``removed_by_not`` is false.
    """

    model_config = ConfigDict(frozen=True, extra="forbid")

    source: StrictStr | list[StrictStr]
    removed_by_not: StrictBool

    @field_validator("source")
    @classmethod
    def _source(cls, value: str | list[str]) -> str | list[str]:
        return _check_sources(value)

    @property
    def sources(self) -> list[str]:
        """Every source of the entry, in arrival order."""
        return [self.source] if isinstance(self.source, str) else list(self.source)


def _check_present_origin(origin: ListEntryOrigin, where: str) -> None:
    if origin.removed_by_not:
        raise ValueError(
            f"{where}: removed_by_not is false in __origins "
            "(a removed entry is no longer in the list)"
        )


class PatternEntry(BaseModel):
    """An entry of a ``pattern`` field: ``key``, ``pattern``, ``meaning`` required; ``enabled``
    always written (default true). Core compiles the pattern; it is not compiled here."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    key: StrictStr = Field(min_length=1)
    pattern: StrictStr = Field(min_length=1)
    meaning: StrictStr = Field(min_length=1)
    enabled: StrictBool = True


def legal_form_key(text: str) -> str:
    """A legal form's identity: its letters and digits, NFC, case-folded (core's ``form_key``)."""
    return "".join(c for c in unicodedata.normalize("NFC", str(text)).casefold() if c.isalnum())


_LEGAL_FORM_KEYS = ("form", "aliases", "enabled")
_ProvenanceScalar = StrictStr | int | float | bool | None
_ProvenanceValue = _ProvenanceScalar | list[_ProvenanceScalar]


class LegalFormEntry(BaseModel):
    """An entry of a ``legal_form`` field: ``form`` required (holding a letter or digit),
    ``aliases`` only when given, ``enabled`` always written (default true).

    Every other key on the wire is one of the field's **provenance keys**, which blueprint's schema
    declares per field; each holds a scalar or a list of scalars. On input they are gathered into
    :attr:`provenance` and on output written back as top-level keys, so the bytes are the
    compiler's. Which keys a field admits is checked by the reader given the declared set
    (:func:`read_compiled_lists`), not here. (The model stays ``extra="forbid"``.)
    """

    model_config = ConfigDict(frozen=True, extra="forbid")

    form: StrictStr
    aliases: list[StrictStr] | None = None
    enabled: StrictBool = True
    provenance: dict[StrictStr, _ProvenanceValue] = Field(default_factory=dict)

    @model_validator(mode="before")
    @classmethod
    def _gather_provenance(cls, data: Any) -> Any:
        if not isinstance(data, Mapping):
            return data
        known = {k: v for k, v in data.items() if k in _LEGAL_FORM_KEYS}
        return {**known, "provenance": {k: v for k, v in data.items() if k not in _LEGAL_FORM_KEYS}}

    @model_validator(mode="after")
    def _keys(self) -> LegalFormEntry:
        if not legal_form_key(self.form):
            raise ValueError("a legal-form record requires a 'form' holding a letter or digit")
        for alias in self.aliases or ():
            if not legal_form_key(alias):
                raise ValueError(f"alias {alias!r} holds no letter or digit")
        return self

    @model_serializer(mode="wrap")
    def _wire(self, handler: Any) -> dict[str, Any]:
        data = handler(self)
        provenance = data.pop("provenance", {}) or {}
        if data.get("aliases") is None:
            data.pop("aliases", None)
        return {**data, **provenance}


ListEntry = StrictStr | PatternEntry | LegalFormEntry

_ENTRY_CLASS: dict[str, type[BaseModel] | None] = {
    "words": None,
    "pattern": PatternEntry,
    "legal_form": LegalFormEntry,
}


def _entry_identity(entry_type: str, entry: Any) -> str:
    if entry_type == "words":
        return entry
    if entry_type == "pattern":
        return entry.key
    return legal_form_key(entry.form)


def _typed_entries(entry_type: Any, entries: Any) -> Any:
    if not isinstance(entries, list) or entry_type not in _ENTRY_CLASS:
        return entries
    wanted = _ENTRY_CLASS[entry_type]
    typed: list[Any] = []
    for i, entry in enumerate(entries):
        if wanted is None:
            if not isinstance(entry, str):
                raise ValueError(
                    f"entry {i} of a words field must be a string, got {type(entry).__name__}"
                )
            if entry == "":
                raise ValueError(f"entry {i} of a words field is an empty string, not a token")
            typed.append(entry)
        elif isinstance(entry, wanted):
            typed.append(entry)
        elif isinstance(entry, Mapping):
            typed.append(wanted.model_validate(entry))
        else:
            raise ValueError(
                f"entry {i} of a {entry_type} field must be a {wanted.__name__} record, "
                f"got {type(entry).__name__}"
            )
    return typed


class RemovedEntry(BaseModel):
    """One ``F__removed`` record: an entry a ``{not}`` removed.

    ``value`` is the removed entry in its compiled form; ``source`` is where it came from (as in an
    origin); ``not_position`` is the index of the ``{not}`` in the array that held it, and
    ``not_source`` where that array was written (``inline`` or an include ``<file>@<X.Y.Z>``).
    """

    model_config = ConfigDict(frozen=True, extra="forbid")

    value: Any
    source: StrictStr | list[StrictStr]
    removed_by_not: Literal[True]
    not_position: int = Field(ge=0, strict=True)
    not_source: StrictStr

    @field_validator("source")
    @classmethod
    def _source(cls, value: str | list[str]) -> str | list[str]:
        return _check_sources(value)

    @field_validator("not_source")
    @classmethod
    def _not_source(cls, value: str) -> str:
        if value != ORIGIN_INLINE:
            parse_file_id(value)
        return value


class CompiledListField(BaseModel):
    """One compiled array field (or one key of a map): entries, their parallel origins and, when the
    compiler wrote them, the entries a ``{not}`` removed.

    ``origins`` is parallel to ``entries`` (same length, record *i* for entry *i*). Entries are
    unique by identity: words by value, patterns by ``key``, legal forms by :func:`legal_form_key`.
    """

    model_config = ConfigDict(frozen=True, extra="forbid")

    entry_type: ListEntryType
    entries: list[ListEntry]
    origins: list[ListEntryOrigin]
    removed: list[RemovedEntry] | None = None

    @model_validator(mode="before")
    @classmethod
    def _type_entries(cls, data: Any) -> Any:
        if isinstance(data, Mapping) and "entries" in data:
            return {**data, "entries": _typed_entries(data.get("entry_type"), data["entries"])}
        return data

    @model_validator(mode="after")
    def _invariants(self) -> CompiledListField:
        seen: dict[str, int] = {}
        for i, entry in enumerate(self.entries):
            ident = _entry_identity(self.entry_type, entry)
            if ident in seen:
                raise ValueError(
                    f"entry {i} repeats entry {seen[ident]} (identity {ident!r}); a value that "
                    "arrives twice is kept once, with every source in its origin"
                )
            seen[ident] = i
        if len(self.origins) != len(self.entries):
            raise ValueError(
                f"__origins has {len(self.origins)} records for {len(self.entries)} entries; "
                "it is parallel to the list, one record per entry"
            )
        for i, origin in enumerate(self.origins):
            _check_present_origin(origin, f"__origins[{i}]")
        for i, rec in enumerate(self.removed or ()):
            value = _typed_entries(self.entry_type, [rec.value])[0]
            if _entry_identity(self.entry_type, value) in seen:
                raise ValueError(f"__removed[{i}] names an entry still in the list")
        positions = [r.not_position for r in self.removed or ()]
        if positions != sorted(positions):
            raise ValueError("__removed is ordered by not_position")
        return self

    @model_serializer(mode="wrap")
    def _omit_unset_removed(self, handler: Any) -> dict[str, Any]:
        data = handler(self)
        if data.get("removed") is None:
            data.pop("removed", None)
        return data


class CompiledMapField(BaseModel):
    """A map field (e.g. parser roles): fixed keys (blueprint's schema), each a compiled
    array of the map's one entry type. Only the keys that were set are present."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    entry_type: ListEntryType
    keys: dict[StrictStr, CompiledListField]

    @model_validator(mode="before")
    @classmethod
    def _key_lists(cls, data: Any) -> Any:
        if not isinstance(data, Mapping) or not isinstance(data.get("keys"), Mapping):
            return data
        keys = {}
        for name, value in data["keys"].items():
            if isinstance(value, Mapping) and "entry_type" not in value:
                value = {**value, "entry_type": data.get("entry_type")}
            keys[name] = value
        return {**data, "keys": keys}

    @model_validator(mode="after")
    def _one_type(self) -> CompiledMapField:
        for name, field in self.keys.items():
            if not name:
                raise ValueError("a map field key is a non-empty string")
            if field.entry_type != self.entry_type:
                raise ValueError(
                    f"key {name!r} holds {field.entry_type} entries in a {self.entry_type} map"
                )
        return self


class CompiledSingleField(BaseModel):
    """A single-value field (e.g. a word order): one scalar and ONE origin record."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    value: StrictStr | int | float | bool
    origin: ListEntryOrigin

    @model_validator(mode="after")
    def _one_origin(self) -> CompiledSingleField:
        _check_present_origin(self.origin, "__origins")
        if isinstance(self.origin.source, list):
            raise ValueError("a single value has one source")
        return self


CompiledField = CompiledListField | CompiledMapField | CompiledSingleField


class ListFileRead(BaseModel):
    """One file the compiler read: its path under the include root (POSIX) and its bytes' sha256."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    path: StrictStr = Field(min_length=1)
    sha256: StrictStr = Field(pattern=r"^[0-9a-f]{64}$")


class ResolverStamp(BaseModel):
    """Which resolver compiled the lists (blueprint records it: the compiler-skew guard)."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    module: StrictStr = Field(min_length=1)
    version: StrictStr = Field(pattern=r"^[0-9]+\.[0-9]+\.[0-9]+$")
    #: The list-layer version that compiled the bundle (core's ``LIST_LAYER_VERSION``).
    #: Optional: a record written by the resolver alone has none, and none is written back.
    list_layer: StrictStr | None = Field(default=None, pattern=r"^[0-9]+\.[0-9]+\.[0-9]+$")

    @model_serializer(mode="wrap")
    def _omit_unset_list_layer(self, handler: Any) -> dict[str, Any]:
        data = handler(self)
        if data.get("list_layer") is None:
            data.pop("list_layer", None)
        return data


class CompiledListsRecord(BaseModel):
    """The compiler's whole record: ``{lists, files, includes, resolver}``.

    ``lists`` is kept as written (field names are the schema's); :func:`read_compiled_lists` reads
    its fields given their declared kinds.
    """

    model_config = ConfigDict(frozen=True, extra="forbid")

    lists: dict[StrictStr, Any]
    files: dict[StrictStr, ListFileRead]
    includes: list[StrictStr]
    resolver: ResolverStamp

    @model_validator(mode="after")
    def _ids(self) -> CompiledListsRecord:
        for file_id in self.files:
            parse_file_id(file_id)
        if list(self.files) != sorted(self.files):
            raise ValueError("files is keyed in sorted order")
        for i, inc in enumerate(self.includes):
            parse_file_id(inc)
            if inc not in self.files:
                raise ValueError(f"includes[{i}] {inc!r} is not among the files read")
        if len(set(self.includes)) != len(self.includes):
            raise ValueError("an include is applied once")
        return self


# -- declared field types (from blueprint's schema; passed by the caller) ---------------------


class DeclaredFieldType(BaseModel):
    """What the schema declares for one field: its kind, its entry type (list / map), for a
    legal-form field the provenance keys it admits, and for a map field its fixed keys.

    ``map_keys`` empty on a map means the keys are not checked (a caller's synthetic table); the
    table read from blueprint's schema (:func:`declared_field_types_from_schema`) always names them.
    """

    model_config = ConfigDict(frozen=True, extra="forbid")

    kind: FieldKind
    entry_type: ListEntryType | None = None
    provenance_keys: tuple[StrictStr, ...] = ()
    map_keys: tuple[StrictStr, ...] = ()

    @model_validator(mode="after")
    def _shape(self) -> DeclaredFieldType:
        if (self.kind == "single") != (self.entry_type is None):
            raise ValueError("a list or map field declares its entry type; a single declares none")
        if self.provenance_keys and self.entry_type != "legal_form":
            raise ValueError("only a legal-form field declares provenance keys")
        if self.map_keys and self.kind != "map":
            raise ValueError("only a map field declares map keys")
        if len(set(self.map_keys)) != len(self.map_keys):
            raise ValueError("map keys are distinct")
        return self


# -- the schema gate and the reader -----------------------------------------------------------


def _version_tuple(version: str) -> tuple[int, ...]:
    if not isinstance(version, str) or not re.fullmatch(r"\d+(?:\.\d+)*", version):
        raise ValueError(f"not a dotted-integer schema version: {version!r}")
    return tuple(int(p) for p in version.split("."))


def origins_required(schema_version: str) -> bool:
    """True when a bundle of ``schema_version`` must carry the compiled-lists record (≥ 6.3.47)."""
    return _version_tuple(schema_version) >= _version_tuple(ORIGINS_REQUIRED_FROM_SCHEMA)


def _check_provenance(field: CompiledListField, name: str, declared: DeclaredFieldType) -> None:
    if field.entry_type != "legal_form":
        return
    allowed = set(declared.provenance_keys)
    for i, entry in enumerate(field.entries):
        extra = sorted(set(entry.provenance) - allowed)  # type: ignore[union-attr]
        if extra:
            raise ValueError(
                f"{name}[{i}]: provenance keys {extra} are not declared for this field "
                f"(declared {sorted(allowed)})"
            )


def read_compiled_field(
    name: str, lists: Mapping[str, Any], declared: DeclaredFieldType
) -> CompiledField | None:
    """Read field ``name`` from a compiled ``lists`` mapping; ``None`` when the field is absent (set
    by neither the bundle nor its includes — distinct from a field declared ``[]``)."""
    if name not in lists:
        for suffix in (ORIGINS_SUFFIX, REMOVED_SUFFIX):
            if name + suffix in lists:
                raise ValueError(f"{name + suffix} is present but {name} is not")
        return None
    value = lists[name]
    if name + ORIGINS_SUFFIX not in lists:
        raise ValueError(f"{name} has no {name + ORIGINS_SUFFIX} (required from 6.3.47)")
    origins = lists[name + ORIGINS_SUFFIX]
    removed = lists.get(name + REMOVED_SUFFIX)
    if declared.kind == "single":
        if name + REMOVED_SUFFIX in lists:
            raise ValueError(f"a single value has no {name + REMOVED_SUFFIX}")
        return CompiledSingleField.model_validate({"value": value, "origin": origins})
    if declared.kind == "list":
        if removed is None:
            raise ValueError(f"{name} has no {name + REMOVED_SUFFIX} ([] when nothing was removed)")
        field = CompiledListField.model_validate(
            {"entry_type": declared.entry_type, "entries": value, "origins": origins,
             "removed": removed}
        )
        _check_provenance(field, name, declared)
        return field
    if not isinstance(value, Mapping) or not isinstance(origins, Mapping):
        raise ValueError(f"{name} is a map field: it and its origins are {{key: array}} mappings")
    removed = removed if removed is not None else {}
    if not isinstance(removed, Mapping) or set(origins) != set(value) or set(removed) != set(value):
        raise ValueError(f"{name}: the map, its origins and its removed arrays have the same keys")
    if declared.map_keys:
        undeclared = sorted(set(value) - set(declared.map_keys))
        if undeclared:
            raise ValueError(f"{name}: map keys the schema does not declare: {undeclared}")
    mapped = CompiledMapField.model_validate(
        {"entry_type": declared.entry_type,
         "keys": {k: {"entries": value[k], "origins": origins[k], "removed": removed[k]}
                  for k in value}}
    )
    for key, field in mapped.keys.items():
        _check_provenance(field, f"{name}.{key}", declared)
    return mapped


def read_compiled_lists(
    record: Mapping[str, Any] | None,
    *,
    field_types: Mapping[str, DeclaredFieldType | Mapping[str, Any]],
    schema_version: str,
) -> dict[str, CompiledField] | None:
    """Read a compiled bundle's lists record against the declared field types.

    From 6.3.47 the record is required; below it a bundle carries the older pack shape, so the
    record must be absent and ``None`` is returned. Every key of ``lists`` must be a declared field
    or one of its parallel arrays (an undeclared key is refused, naming it). Returns field name ->
    compiled field for the fields present.
    """
    required = origins_required(schema_version)
    if record is None:
        if required:
            raise ValueError(
                f"bundle schema {schema_version} requires the compiled-lists record "
                f"(from {ORIGINS_REQUIRED_FROM_SCHEMA})"
            )
        return None
    if not required:
        raise ValueError(
            f"bundle schema {schema_version} predates the compiled-lists record "
            f"({ORIGINS_REQUIRED_FROM_SCHEMA}); one here is a mixed shape"
        )
    parsed = CompiledListsRecord.model_validate(record)
    return read_lists_mapping(parsed.lists, field_types=field_types)


def read_lists_mapping(
    lists: Mapping[str, Any],
    *,
    field_types: Mapping[str, DeclaredFieldType | Mapping[str, Any]],
) -> dict[str, CompiledField]:
    """Read a compiled ``lists`` mapping (``F`` / ``F__origins`` / ``F__removed``) on its own,
    against the declared field types: the part of :func:`read_compiled_lists` that needs no
    ``files`` / ``includes`` / ``resolver``. A 6.3.47 compiled bundle's ``vocabulary`` is this
    mapping (blueprint's schema, ``vocabulary.read_site``).

    Every key must be a declared field or one of its parallel arrays (an undeclared key is refused,
    naming it). Returns field name -> compiled field for the fields present.
    """
    if not isinstance(lists, Mapping):
        raise ValueError(f"lists is a mapping, got {type(lists).__name__}")
    declared = {n: (t if isinstance(t, DeclaredFieldType) else DeclaredFieldType.model_validate(t))
                for n, t in field_types.items()}
    known = set(declared) | {n + s for n in declared for s in (ORIGINS_SUFFIX, REMOVED_SUFFIX)}
    unknown = sorted(set(lists) - known)
    if unknown:
        raise ValueError(f"lists holds keys the schema does not declare: {unknown}")
    out: dict[str, CompiledField] = {}
    for name, ftype in declared.items():
        field = read_compiled_field(name, lists, ftype)
        if field is not None:
            out[name] = field
    return out


#: A schema field's ``entry_type`` -> its kind here. ``single`` and ``map`` are kinds; the three
#: entry types are list fields.
_SCHEMA_KINDS: dict[str, FieldKind] = {
    "words": "list", "pattern": "list", "legal_form": "list", "single": "single", "map": "map",
}

def declared_field_types_from_schema(vocabulary: Mapping[str, Any]) -> dict[str, DeclaredFieldType]:
    """The field-type table from blueprint's schema: its ``vocabulary`` section (6.3.47+), one
    declaration per field, each with an ``entry_type`` (``words`` / ``pattern`` / ``legal_form`` /
    ``single`` / ``map``), and ``provenance_keys`` / ``map_keys`` where the schema names them. A map
    declaration names its inner entry type as ``map_entry_type``; nothing is implied.

    The section's own scalar keys (``surface``, ``description``, ...) are not fields. A mapping
    without an ``entry_type``, an unknown entry type, or a map with no ``map_keys`` or no
    ``map_entry_type`` is refused, naming the field.
    """
    if not isinstance(vocabulary, Mapping):
        raise ValueError(
            f"the schema's vocabulary section is a mapping, got {type(vocabulary).__name__}"
        )
    out: dict[str, DeclaredFieldType] = {}
    for name, decl in vocabulary.items():
        if not isinstance(decl, Mapping):
            continue  # the section's own description keys
        etype = decl.get("entry_type")
        if etype not in _SCHEMA_KINDS:
            raise ValueError(f"vocabulary.{name}: entry_type {etype!r} is not one of "
                             f"{sorted(_SCHEMA_KINDS)}")
        kind = _SCHEMA_KINDS[etype]
        spec: dict[str, Any] = {"kind": kind}
        if kind == "list":
            spec["entry_type"] = etype
        elif kind == "map":
            if not decl.get("map_keys"):
                raise ValueError(f"vocabulary.{name}: a map field declares its map_keys")
            if not decl.get("map_entry_type"):
                raise ValueError(
                    f"vocabulary.{name}: a map field declares its map_entry_type"
                )
            spec["entry_type"] = decl["map_entry_type"]
            spec["map_keys"] = tuple(decl["map_keys"])
        if decl.get("provenance_keys"):
            spec["provenance_keys"] = tuple(decl["provenance_keys"])
        try:
            out[str(name)] = DeclaredFieldType.model_validate(spec)
        except ValueError as exc:
            raise ValueError(f"vocabulary.{name}: {exc}") from exc
    return out


def declared_list_fields_of_schema(
    schema: Mapping[str, Any],
) -> dict[str, tuple[str, DeclaredFieldType]]:
    """Every declared list field of a whole blueprint schema document (6.3.47+), by its bare name,
    as ``(source path, field type)``.

    The ``vocabulary`` section's fields are read by :func:`declared_field_types_from_schema` (source
    path ``vocabulary.<name>``). A field declared outside that section (6.3.47's top-level
    ``dependency_roles``; 6.3.48's ``ner_models.dependency_roles``) is a top-level node, or a child
    of a top-level section, whose ``entry_type`` is one of the five kinds and whose ``read_site``
    is its own path; it is read by the same rules (a map declares its ``map_entry_type``). Two
    fields with one bare name are refused.
    """
    if not isinstance(schema, Mapping):
        raise ValueError(f"a schema document is a mapping, got {type(schema).__name__}")
    found: list[tuple[str, str, Mapping[str, Any]]] = []
    for section, node in schema.items():
        if section == "vocabulary" or not isinstance(node, Mapping):
            continue
        candidates = [(str(section), node)] + [
            (f"{section}.{name}", child) for name, child in node.items()
            if isinstance(child, Mapping)
        ]
        for path, decl in candidates:
            if decl.get("entry_type") in _SCHEMA_KINDS and decl.get("read_site") == path:
                found.append((path.rpartition(".")[2], path, decl))
    vocabulary = schema.get("vocabulary")
    out: dict[str, tuple[str, DeclaredFieldType]] = {
        name: (f"vocabulary.{name}", ftype)
        for name, ftype in declared_field_types_from_schema(
            vocabulary if vocabulary is not None else {}
        ).items()
    }
    for name, path, decl in found:
        if name in out:
            raise ValueError(f"{path}: the bare name {name!r} is also {out[name][0]}")
        try:
            (_, ftype), = declared_field_types_from_schema({name: decl}).items()
        except ValueError as exc:
            raise ValueError(str(exc).replace(f"vocabulary.{name}:", f"{path}:", 1)) from exc
        out[name] = (path, ftype)
    return out


def compiled_lists_payload(fields: Mapping[str, CompiledField]) -> dict[str, Any]:
    """The inverse of :func:`read_compiled_field`: the ``lists`` mapping a compiler writes for
    ``fields`` (``F``, ``F__origins`` and, for list and map fields, ``F__removed``)."""
    out: dict[str, Any] = {}
    for name, field in fields.items():
        if isinstance(field, CompiledSingleField):
            out[name] = field.value
            out[name + ORIGINS_SUFFIX] = field.origin.model_dump(mode="json")
        elif isinstance(field, CompiledMapField):
            dumped = {k: f.model_dump(mode="json") for k, f in field.keys.items()}
            out[name] = {k: d["entries"] for k, d in dumped.items()}
            out[name + ORIGINS_SUFFIX] = {k: d["origins"] for k, d in dumped.items()}
            out[name + REMOVED_SUFFIX] = {k: d.get("removed", []) for k, d in dumped.items()}
        else:
            dumped_field = field.model_dump(mode="json")
            out[name] = dumped_field["entries"]
            out[name + ORIGINS_SUFFIX] = dumped_field["origins"]
            out[name + REMOVED_SUFFIX] = dumped_field.get("removed", [])
    return out


# -- canonical bytes ---------------------------------------------------------------------------


def compiled_list_field_hash(field: CompiledField) -> str:
    """SHA-256 of the field's canonical JSON (the one canonical form, ``sha256_hex``)."""
    return sha256_hex(field.model_dump(mode="json"))


def _at_read_sites(bundle: Mapping[str, Any], lists: Mapping[str, Any] | None,
                   read_sites: Mapping[str, str]) -> dict[str, Any]:
    """The compiled keys of each field declared outside ``vocabulary``, at its read site."""
    out: dict[str, Any] = {}
    for name, path in read_sites.items():
        if path == f"vocabulary.{name}":
            continue
        *parents, leaf = path.split(".")
        node: Any = bundle
        for part in parents:
            node = node.get(part) if isinstance(node, Mapping) else None
        for suffix in ("", ORIGINS_SUFFIX, REMOVED_SUFFIX):
            if lists is not None and name + suffix in lists:
                raise ValueError(f"{LIST_FIELDS_KEY} holds {name + suffix!r}: the field "
                                 f"compiles at its read site {path}")
            if isinstance(node, Mapping) and leaf + suffix in node:
                out[name + suffix] = node[leaf + suffix]
    return out


def compiled_lists_record_of(
    bundle: Mapping[str, Any],
    *,
    read_sites: Mapping[str, str] | None = None,
) -> dict[str, Any] | None:
    """The compiled-lists record of a compiled bundle: ``lists`` from
    ``bundle["list_fields"]``, ``files`` / ``includes`` / ``resolver`` from
    ``bundle["compile_provenance"]["list_fields"]``.

    ``read_sites`` (bare name -> source path, as :func:`declared_list_fields_of_schema` gives) adds
    each field declared outside ``vocabulary`` from its read site, e.g. ``dependency_roles`` (with
    its ``__origins`` / ``__removed``) from ``ner_models``; such a field under ``list_fields`` is
    refused. Without ``read_sites`` only ``list_fields`` is read. ``None`` when the bundle carries
    no record; a part without the rest is refused (a half-written record)."""
    if not isinstance(bundle, Mapping):
        raise ValueError(f"a compiled bundle is a mapping, got {type(bundle).__name__}")
    lists = bundle.get(LIST_FIELDS_KEY)
    provenance = bundle.get("compile_provenance")
    rest = provenance.get(LIST_FIELDS_KEY) if isinstance(provenance, Mapping) else None
    sited = _at_read_sites(bundle, lists if isinstance(lists, Mapping) else None,
                           read_sites or {})
    if lists is None and rest is None and not sited:
        return None
    where = f"compile_provenance.{LIST_FIELDS_KEY}"
    if rest is None:
        have = LIST_FIELDS_KEY if lists is not None else f"read-site fields {sorted(sited)}"
        raise ValueError(f"the bundle carries {have} but not {where}: a half-written record")
    if lists is None:
        raise ValueError(f"the bundle carries {where} but not {LIST_FIELDS_KEY}: a half-written "
                         "record")
    if not isinstance(rest, Mapping) or "lists" in rest:
        raise ValueError(f"{where} is the record without its lists ({{files, includes, resolver}})")
    if not isinstance(lists, Mapping):
        raise ValueError(f"{LIST_FIELDS_KEY} is a mapping, got {type(lists).__name__}")
    return {"lists": {**lists, **sited}, **rest}


def read_bundle_compiled_lists(
    bundle: Mapping[str, Any],
    *,
    field_types: Mapping[str, DeclaredFieldType | Mapping[str, Any]],
    read_sites: Mapping[str, str] | None = None,
) -> dict[str, CompiledField] | None:
    """Read a whole compiled bundle's lists: its ``bundle_schema_version``, the
    record :func:`compiled_lists_record_of` joins (each field at its read site when ``read_sites``
    is given), then :func:`read_compiled_lists` (required from 6.3.47, refused below it as a mixed
    shape)."""
    version = bundle.get("bundle_schema_version") if isinstance(bundle, Mapping) else None
    if not isinstance(version, str):
        raise ValueError("a compiled bundle names its bundle_schema_version")
    return read_compiled_lists(compiled_lists_record_of(bundle, read_sites=read_sites),
                               field_types=field_types, schema_version=version)


def is_reference_content(origin: ListEntryOrigin) -> bool:
    """True when any source of the entry is not the bundle's own (a ``{ref}``, or a literal from
    an include file). Such an entry is reference content: a workflow's editor never edits
    it, and a both-origin entry counts as reference content."""
    return any(s != ORIGIN_INLINE for s in origin.sources)


def cancelled_values(field: CompiledListField) -> list[Any]:
    """The values a ``{not}`` removed from the field, in ``{not}`` order (for a workflow's
    ``contradicts_negation`` refusal). Empty when the compiler wrote no removed array."""
    return [r.value for r in field.removed or ()]


# -- drift kit ---------------------------------------------------------------------------------

#: The wire models of the compiled-list contract, in the drift kit.
COMPILED_LISTS_MODELS: tuple[type[BaseModel], ...] = (
    CompiledListField,
    CompiledListsRecord,
    CompiledMapField,
    CompiledSingleField,
    DeclaredFieldType,
    LegalFormEntry,
    ListEntryOrigin,
    ListFileRead,
    ListReference,
    PatternEntry,
    RemovedEntry,
    ResolverStamp,
)


def compiled_lists_field_sets(models: Sequence[str] | None = None) -> dict[str, Any]:
    """Model name -> ``{"fields": [...], "literals": {...}?}`` for the compiled-list contract."""
    from kgspin_interface.master_contract import _entry

    structure = {m.__name__: _entry(m) for m in COMPILED_LISTS_MODELS}
    if models is not None:
        unknown = sorted(set(models) - set(structure))
        if unknown:
            raise ValueError(
                f"not compiled-list contract models: {unknown}; known: {sorted(structure)}"
            )
        structure = {name: structure[name] for name in models}
    return dict(sorted(structure.items()))


def compiled_lists_contract_digest(field_sets: Mapping[str, Any] | None = None) -> str:
    """SHA-256 of a field-set structure (the current one by default)."""
    return sha256_hex(compiled_lists_field_sets() if field_sets is None else dict(field_sets))


COMPILED_LISTS_CONTRACT_DIGEST: str = compiled_lists_contract_digest()
"""The digest of the compiled-list contract's field-set structure at this release."""


def describe_compiled_lists_drift(
    expected: str | Mapping[str, Any], *, models: Sequence[str] | None = None
) -> list[str]:
    """Drift lines between a pinned digest or field-set structure and this release; ``[]`` when
    equal. A pinned structure gives added / removed lines per model; a bare digest that differs
    gives one line naming both digests and the current models."""
    from kgspin_interface.master_contract import _diff_structures

    current = compiled_lists_field_sets(models)
    if isinstance(expected, Mapping):
        pinned = dict(expected)
        if models is not None:
            pinned = {k: v for k, v in pinned.items() if k in set(models)}
        return _diff_structures(pinned, current)
    if compiled_lists_contract_digest(current) == expected:
        return []
    return [
        f"compiled-list contract digest {expected} != {compiled_lists_contract_digest(current)} "
        f"(models: {sorted(current)}); pin the field-set structure to see the fields"
    ]


__all__ = [
    "COMPILED_LISTS_CONTRACT_DIGEST",
    "COMPILED_LISTS_MODELS",
    "LIST_ENTRY_TYPES",
    "LIST_FIELDS_KEY",
    "ORIGINS_REQUIRED_FROM_SCHEMA",
    "ORIGINS_SUFFIX",
    "ORIGIN_INLINE",
    "REMOVED_SUFFIX",
    "CompiledField",
    "CompiledListField",
    "CompiledListsRecord",
    "CompiledMapField",
    "CompiledSingleField",
    "DeclaredFieldType",
    "FieldKind",
    "LegalFormEntry",
    "ListEntry",
    "ListEntryOrigin",
    "ListEntryType",
    "ListFileRead",
    "ListReference",
    "PatternEntry",
    "RemovedEntry",
    "ResolverStamp",
    "SourceKind",
    "cancelled_values",
    "compiled_list_field_hash",
    "compiled_lists_contract_digest",
    "compiled_lists_field_sets",
    "compiled_lists_payload",
    "compiled_lists_record_of",
    "declared_field_types_from_schema",
    "declared_list_fields_of_schema",
    "describe_compiled_lists_drift",
    "is_reference_content",
    "legal_form_key",
    "origins_required",
    "parse_file_id",
    "parse_list_reference",
    "read_bundle_compiled_lists",
    "read_compiled_field",
    "read_compiled_lists",
    "read_lists_mapping",
    "source_kind",
]
