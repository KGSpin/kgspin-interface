"""kgspin-interface 0.59.0: the schema's field-type table, map keys, the readers, bundle placement.

Synthetic field names only (``fw``, ``roles``, ...); the real schema is read only by the
skip-guarded test at the end, at blueprint's pinned commit.
"""

from __future__ import annotations

import subprocess
from pathlib import Path

import pytest
from pydantic import ValidationError

from kgspin_interface.compiled_lists import (
    LIST_FIELDS_KEY,
    CompiledMapField,
    DeclaredFieldType,
    compiled_lists_record_of,
    declared_field_types_from_schema,
    declared_list_fields_of_schema,
    read_bundle_compiled_lists,
    read_compiled_lists,
    read_lists_mapping,
)
from kgspin_interface.testing import COMPILED_LIST_CASES, COMPILED_LIST_RECORD_FIELD_TYPES

BLUEPRINT = Path(__file__).resolve().parents[2] / "kgspin-blueprint"
BLUEPRINT_P1_COMMIT = "eaaa008d81f58de160b2d0133abd3bdb6f0658c9"
#: blueprint P2 batch 1: schema 6.3.48 with map_entry_type and ner_models.dependency_roles
BLUEPRINT_P2_COMMIT = "e9a673ba4467ff82d3181c52e2b58e25ae6a8799"

SECTION = {
    "surface": "BOOTSTRAP_ONLY",
    "description": "the section's own keys are not fields",
    "fw": {"entry_type": "words", "read_site": "vocabulary.fw"},
    "pats": {"entry_type": "pattern"},
    "forms": {"entry_type": "legal_form", "provenance_keys": ["note", "src"]},
    "order": {"entry_type": "single"},
    "roles": {"entry_type": "map", "map_keys": ["left", "right"], "map_entry_type": "words"},
    "kinds": {"entry_type": "map", "map_keys": ["k"], "map_entry_type": "pattern"},
}


def _o(source: str = "inline") -> dict:
    return {"source": source, "removed_by_not": False}


def test_schema_table_kinds() -> None:
    table = declared_field_types_from_schema(SECTION)
    assert sorted(table) == ["forms", "fw", "kinds", "order", "pats", "roles"]
    assert table["fw"] == DeclaredFieldType(kind="list", entry_type="words")
    assert table["pats"].entry_type == "pattern"
    assert table["forms"].provenance_keys == ("note", "src")
    assert table["order"] == DeclaredFieldType(kind="single")
    assert table["roles"] == DeclaredFieldType(kind="map", entry_type="words",
                                               map_keys=("left", "right"))
    assert table["kinds"].entry_type == "pattern"


@pytest.mark.parametrize(
    "decl, message",
    [
        ({"read_site": "x"}, "entry_type None"),
        ({"entry_type": "list"}, "entry_type 'list'"),
        ({"entry_type": "map", "map_entry_type": "words"}, "declares its map_keys"),
        ({"entry_type": "map", "map_keys": ["a"]}, r"declares its map_entry_type$"),
        ({"entry_type": "map", "map_keys": ["a"], "map_entry_type": "single"}, "entry_type"),
        ({"entry_type": "words", "provenance_keys": ["a"]}, "only a legal-form"),
        ({"entry_type": "words", "map_keys": ["a"]}, None),  # map_keys ignored off a map
        ({"entry_type": "map", "map_keys": ["a", "a"], "map_entry_type": "words"}, "distinct"),
    ],
)
def test_schema_table_refusals(decl: dict, message: str | None) -> None:
    if message is None:
        assert declared_field_types_from_schema({"f": decl})["f"].map_keys == ()
        return
    with pytest.raises(ValueError, match=message) as info:
        declared_field_types_from_schema({"f": decl})
    assert "vocabulary.f" in str(info.value)


def test_schema_table_refuses_a_non_mapping_section() -> None:
    with pytest.raises(ValueError, match="mapping"):
        declared_field_types_from_schema(["fw"])  # type: ignore[arg-type]


def test_declared_map_keys_only_on_a_map() -> None:
    with pytest.raises(ValidationError, match="only a map field"):
        DeclaredFieldType(kind="list", entry_type="words", map_keys=("a",))
    with pytest.raises(ValidationError, match="distinct"):
        DeclaredFieldType(kind="map", entry_type="words", map_keys=("a", "a"))


def _map_lists(keys: dict[str, list[str]]) -> dict:
    return {"roles": keys,
            "roles__origins": {k: [_o() for _ in v] for k, v in keys.items()},
            "roles__removed": {k: [] for k in keys}}


def test_map_keys_checked_against_the_declaration() -> None:
    table = declared_field_types_from_schema(SECTION)
    got = read_lists_mapping(_map_lists({"left": ["a"]}), field_types=table)
    assert isinstance(got["roles"], CompiledMapField) and set(got["roles"].keys) == {"left"}
    with pytest.raises(ValueError, match=r"map keys the schema does not declare: \['middle'\]"):
        read_lists_mapping(_map_lists({"left": ["a"], "middle": ["b"]}), field_types=table)
    loose = {"roles": DeclaredFieldType(kind="map", entry_type="words")}  # no keys named: unchecked
    assert set(read_lists_mapping(_map_lists({"middle": ["b"]}), field_types=loose)["roles"].keys) \
        == {"middle"}


def test_lists_reader_equals_the_record_reader() -> None:
    record = next(c for c in COMPILED_LIST_CASES if c.kind == "record").payload
    whole = read_compiled_lists(record, field_types=COMPILED_LIST_RECORD_FIELD_TYPES,
                                schema_version="6.3.47")
    alone = read_lists_mapping(record["lists"], field_types=COMPILED_LIST_RECORD_FIELD_TYPES)
    assert alone == whole


def test_lists_reader_refusals() -> None:
    table = declared_field_types_from_schema(SECTION)
    with pytest.raises(ValueError, match=r"does not declare: \['stray', 'stray__origins'\]"):
        read_lists_mapping({"stray": [], "stray__origins": []}, field_types=table)
    with pytest.raises(ValueError, match="mapping"):
        read_lists_mapping([], field_types=table)  # type: ignore[arg-type]
    assert read_lists_mapping({}, field_types=table) == {}  # nothing set is not an error


def _blueprint_schema(rev: str = BLUEPRINT_P1_COMMIT, version: str = "6.3.47") -> bytes | None:
    if not (BLUEPRINT / ".git").exists():
        return None
    done = subprocess.run(["git", "-C", str(BLUEPRINT), "show",
                           f"{rev}:references/schemas/v{version}.yaml"],
                          capture_output=True)
    return done.stdout if done.returncode == 0 else None


def test_schema_wide_table_reads_fields_outside_vocabulary() -> None:
    """A field declared outside ``vocabulary`` is found by its ``read_site`` (its own path), at the
    top level or one section down; a node whose read_site is elsewhere is not a field."""
    schema = {
        "vocabulary": {"description": "x", "fw": {"entry_type": "words"}},
        "roles": {"entry_type": "map", "read_site": "roles", "map_keys": ["a"],
                  "map_entry_type": "words"},
        "models": {"merge": "vote", "deps": {"entry_type": "map", "read_site": "models.deps",
                                             "map_keys": ["s"], "map_entry_type": "words"},
                   "prose": {"entry_type": "words", "read_site": "elsewhere"}},
        "notes": "scalar",
    }
    got = declared_list_fields_of_schema(schema)
    assert {k: p for k, (p, _t) in got.items()} == {
        "fw": "vocabulary.fw", "roles": "roles", "deps": "models.deps"}
    assert got["deps"][1] == DeclaredFieldType(kind="map", entry_type="words", map_keys=("s",))
    with pytest.raises(ValueError, match=r"models\.deps: a map field declares its map_entry_type"):
        declared_list_fields_of_schema({"models": {"deps": {
            "entry_type": "map", "read_site": "models.deps", "map_keys": ["s"]}}})
    with pytest.raises(ValueError, match=r"bare name 'fw' is also vocabulary\.fw$"):
        declared_list_fields_of_schema({**schema, "other": {"fw": {
            "entry_type": "words", "read_site": "other.fw"}}})
    with pytest.raises(ValueError, match="mapping"):
        declared_list_fields_of_schema(["x"])  # type: ignore[arg-type]


def test_blueprint_schema_6348_table_at_its_pinned_commit() -> None:
    """Schema 6.3.48 at blueprint's P2 commit names every map's ``map_entry_type`` and moves
    ``dependency_roles`` under ``ner_models``: 26 declared fields, by bare name."""
    raw = _blueprint_schema(BLUEPRINT_P2_COMMIT, "6.3.48")
    if raw is None:
        pytest.skip("kgspin-blueprint at the P2 commit is not beside this checkout")
    import yaml

    table = declared_list_fields_of_schema(yaml.safe_load(raw))
    assert len(table) == 26
    assert table["dependency_roles"][0] == "ner_models.dependency_roles"
    assert table["dependency_roles"][1].kind == "map"
    assert all(p == f"vocabulary.{n}" for n, (p, _t) in table.items() if n != "dependency_roles")
    assert sorted(n for n, (_p, t) in table.items() if t.kind == "map") == [
        "clause_punctuation", "dependency_roles", "past_participle", "relative_pronoun"]


def test_blueprint_schema_table_at_its_pinned_commit() -> None:
    """The frozen 6.3.47 at blueprint's P1 commit predates ``map_entry_type``: its maps name their
    inner type only in prose ("a list of strings"), so the table is refused, naming the key. With
    the key written as that prose says (``words``), the rest of the table reads as the schema
    declares it."""
    raw = _blueprint_schema()
    if raw is None:
        pytest.skip("kgspin-blueprint at the P1 commit is not beside this checkout")
    import yaml

    vocabulary = yaml.safe_load(raw)["vocabulary"]
    with pytest.raises(ValueError, match=r"a map field declares its map_entry_type$"):
        declared_field_types_from_schema(vocabulary)
    maps = sorted(k for k, v in vocabulary.items() if isinstance(v, dict)
                  and v.get("entry_type") == "map")
    assert len(maps) == 3
    patched = {k: ({**v, "map_entry_type": "words"} if k in maps else v)
               for k, v in vocabulary.items()}
    table = declared_field_types_from_schema(patched)
    kinds = sorted((t.kind, t.entry_type or "") for t in table.values())
    assert len(table) == 25
    assert kinds.count(("list", "words")) == 14 and kinds.count(("list", "pattern")) == 4
    assert kinds.count(("single", "")) == 3 and kinds.count(("map", "words")) == 3
    assert [t.provenance_keys for t in table.values() if t.entry_type == "legal_form"] == [
        ("elf_codes", "jurisdictions", "languages", "source", "source_kind")]
    assert all(t.map_keys for t in table.values() if t.kind == "map")


# -- placement in a compiled bundle ---------------------------------------------------------


def _bundle(version: str = "6.3.47", **over) -> dict:
    record = next(c for c in COMPILED_LIST_CASES if c.kind == "record").payload
    rest = {k: v for k, v in record.items() if k != "lists"}
    bundle = {"bundle_schema_version": version, LIST_FIELDS_KEY: record["lists"],
              "compile_provenance": {"source_digest": "x", LIST_FIELDS_KEY: rest}}
    bundle.update(over)
    return bundle


def test_record_of_joins_the_two_places() -> None:
    record = next(c for c in COMPILED_LIST_CASES if c.kind == "record").payload
    assert LIST_FIELDS_KEY == "list_fields"
    assert compiled_lists_record_of(_bundle()) == record
    assert compiled_lists_record_of({"bundle_schema_version": "6.3.46",
                                     "compile_provenance": {}}) is None


@pytest.mark.parametrize(
    "edit, message",
    [
        ({"compile_provenance": {}}, "carries list_fields but not compile_provenance.list_fields"),
        ({LIST_FIELDS_KEY: None}, "carries compile_provenance.list_fields but not list_fields"),
        ({"compile_provenance": {LIST_FIELDS_KEY: {"lists": {}, "files": {}}}},
         "the record without its lists"),
    ],
)
def test_record_of_refuses_a_half_written_record(edit: dict, message: str) -> None:
    bundle = {k: v for k, v in _bundle(**edit).items() if v is not None}
    with pytest.raises(ValueError, match=message):
        compiled_lists_record_of(bundle)


def test_read_bundle_compiled_lists() -> None:
    record = next(c for c in COMPILED_LIST_CASES if c.kind == "record").payload
    got = read_bundle_compiled_lists(_bundle(), field_types=COMPILED_LIST_RECORD_FIELD_TYPES)
    assert got == read_compiled_lists(record, field_types=COMPILED_LIST_RECORD_FIELD_TYPES,
                                      schema_version="6.3.47")
    with pytest.raises(ValueError, match="mixed shape"):
        read_bundle_compiled_lists(_bundle("6.3.46"), field_types=COMPILED_LIST_RECORD_FIELD_TYPES)
    with pytest.raises(ValueError, match="requires the compiled-lists record"):
        read_bundle_compiled_lists({"bundle_schema_version": "6.3.47", "vocabulary": {}},
                                   field_types=COMPILED_LIST_RECORD_FIELD_TYPES)
    assert read_bundle_compiled_lists({"bundle_schema_version": "6.3.46"},
                                      field_types=COMPILED_LIST_RECORD_FIELD_TYPES) is None
    with pytest.raises(ValueError, match="bundle_schema_version"):
        read_bundle_compiled_lists({}, field_types=COMPILED_LIST_RECORD_FIELD_TYPES)


# -- resolver.list_layer, and fields read at their read site ---------------------------------


def test_resolver_stamp_list_layer_is_optional() -> None:
    from kgspin_interface.compiled_lists import CompiledListsRecord, ResolverStamp
    from kgspin_interface.hashing import canonical_bytes

    record = next(c for c in COMPILED_LIST_CASES if c.kind == "record").payload
    assert "list_layer" not in record["resolver"]
    assert canonical_bytes(CompiledListsRecord.model_validate(record)) == canonical_bytes(record)
    stamped = {**record, "resolver": {**record["resolver"], "list_layer": "1.0.0"}}
    assert canonical_bytes(CompiledListsRecord.model_validate(stamped)) == canonical_bytes(stamped)
    assert ResolverStamp(module="m", version="1.0.0").model_dump() == {"module": "m",
                                                                      "version": "1.0.0"}
    with pytest.raises(ValidationError, match="list_layer"):
        ResolverStamp(module="m", version="1.0.0", list_layer="one")
    got = read_bundle_compiled_lists(
        _bundle(compile_provenance={LIST_FIELDS_KEY: {k: v for k, v in stamped.items()
                                                      if k != "lists"}}),
        field_types=COMPILED_LIST_RECORD_FIELD_TYPES)
    assert got == read_bundle_compiled_lists(_bundle(),
                                             field_types=COMPILED_LIST_RECORD_FIELD_TYPES)


def _sited(name: str) -> tuple[dict, dict]:
    """The case bundle with field ``name`` (and its suffix keys) moved to ``models.<name>``."""
    bundle = _bundle()
    lists = dict(bundle[LIST_FIELDS_KEY])
    moved = {k: lists.pop(k) for k in list(lists) if k == name or k.startswith(name + "__")}
    bundle[LIST_FIELDS_KEY] = lists
    bundle["models"] = {"merge": "vote", **moved}
    return bundle, {name: "models." + name}


def test_field_read_at_its_read_site() -> None:
    flat = read_bundle_compiled_lists(_bundle(), field_types=COMPILED_LIST_RECORD_FIELD_TYPES)
    assert flat is not None
    name = sorted(flat)[0]
    bundle, sites = _sited(name)
    got = read_bundle_compiled_lists(bundle, field_types=COMPILED_LIST_RECORD_FIELD_TYPES,
                                     read_sites={**sites, "other": "vocabulary.other"})
    assert got == flat
    # without read sites the field is absent, not refused: the caller passes them
    alone = read_bundle_compiled_lists(bundle, field_types=COMPILED_LIST_RECORD_FIELD_TYPES)
    assert alone is not None and name not in alone
    # the field at both places is refused
    both = {**bundle, LIST_FIELDS_KEY: _bundle()[LIST_FIELDS_KEY]}
    with pytest.raises(ValueError, match=r"compiles at its read site models\..*"):
        compiled_lists_record_of(both, read_sites=sites)
    # read-site keys with no record are a half-written record
    with pytest.raises(ValueError, match="read-site fields .* but not compile_provenance"):
        compiled_lists_record_of({"models": bundle["models"]}, read_sites=sites)
