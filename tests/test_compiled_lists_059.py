"""0.59.0 — the compiled-lists record and its per-entry origins.

Mirrors core's shape (``kgspin_core.compile.includes``, ``compiled-list-shape.md``). Neutral
placeholder data only. Byte parity with core's resolver itself is checked outside this suite
(it needs core's dependencies).
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pytest
from pydantic import ValidationError

from kgspin_interface.compiled_lists import (
    COMPILED_LISTS_CONTRACT_DIGEST,
    ORIGIN_INLINE,
    ORIGINS_REQUIRED_FROM_SCHEMA,
    CompiledListField,
    CompiledListsRecord,
    CompiledMapField,
    CompiledSingleField,
    DeclaredFieldType,
    LegalFormEntry,
    ListEntryOrigin,
    ListReference,
    PatternEntry,
    RemovedEntry,
    cancelled_values,
    compiled_list_field_hash,
    compiled_lists_field_sets,
    compiled_lists_payload,
    describe_compiled_lists_drift,
    is_reference_content,
    legal_form_key,
    origins_required,
    parse_file_id,
    parse_list_reference,
    read_compiled_lists,
    source_kind,
)
from kgspin_interface.hashing import canonical_bytes
from kgspin_interface.master_contract import MASTER_CONTRACT_DIGEST
from kgspin_interface.testing import (
    COMPILED_LIST_CASES,
    COMPILED_LIST_RECORD_FIELD_TYPES,
    assert_compiled_lists_contract,
    compiled_list_case_model,
)

FIXTURES = Path(__file__).parent / "fixtures"
REF = "dir/file@1.2.3#some_list"
REF2 = "dir/other@1.0.0#some_list"
INC = "dir/inc@1.0.0"


def _o(source=ORIGIN_INLINE) -> dict:
    return {"source": source, "removed_by_not": False}


def _record(lists: dict, files: dict | None = None, includes: list | None = None) -> dict:
    return {"lists": lists, "files": files or {}, "includes": includes or [],
            "resolver": {"module": "kgspin_core.compile.includes", "version": "1.0.0"}}


# -- P1.1 grammar ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "text, parts",
    [
        ("linguistic/en@7.0.0#function_words", ("linguistic/en", "7.0.0", "function_words")),
        ("common/en-defaults@1.0.0#honorifics", ("common/en-defaults", "1.0.0", "honorifics")),
        ("a@1.0.0#x", ("a", "1.0.0", "x")),
        ("a.b/c_d@10.20.30#9.l-2", ("a.b/c_d", "10.20.30", "9.l-2")),
    ],
)
def test_grammar_accepts(text: str, parts: tuple[str, str, str]) -> None:
    ref = parse_list_reference(text)
    assert (ref.file, ref.version, ref.list) == parts
    assert ref.text == text == str(ref)
    assert ref.file_id == f"{parts[0]}@{parts[1]}"


@pytest.mark.parametrize(
    "text",
    ["", "inline", "a@1.0.0", "a#x", "@1.0.0#x", "a@1#x", "a@1.0#x", "a@1.0.0-rc#x", "a@1.0.0#",
     "/abs@1.0.0#x", "a/../b@1.0.0#x", "a//b@1.0.0#x", "a/./b@1.0.0#x", "a/@1.0.0#x",
     "a@1.0.0#x y", "a@1.0.0#x#y", "a b@1.0.0#x", "a@1.0.0#-x"],
)
def test_grammar_refuses_reference(text: str) -> None:
    with pytest.raises(ValueError):
        parse_list_reference(text)


def test_grammar_file_id() -> None:
    assert parse_file_id("inc/one@1.0.0") == ("inc/one", "1.0.0")
    for bad in ("inc/one", "inc/one@1.0", "../inc@1.0.0", "inc@1.0.0#l"):
        with pytest.raises(ValueError):
            parse_file_id(bad)
    with pytest.raises(ValidationError):
        ListReference(file="../f", version="1.0.0", list="l")


def test_source_kinds() -> None:
    assert source_kind("inline") == "inline"
    assert source_kind(REF) == "reference"
    assert source_kind(INC) == "include"
    for bad in ("Inline", "", "x", "a@1#l"):
        with pytest.raises(ValueError):
            source_kind(bad)


# -- P1.2 origin record ---------------------------------------------------------------------


def test_origin_one_source_is_a_plain_string() -> None:
    origin = ListEntryOrigin.model_validate(_o(REF))
    assert origin.model_dump(mode="json") == {"source": REF, "removed_by_not": False}
    assert origin.sources == [REF]
    with pytest.raises(ValidationError, match="one-element"):
        ListEntryOrigin.model_validate(_o([REF]))


def test_origin_arrived_twice_lists_both_in_order() -> None:
    origin = ListEntryOrigin.model_validate(_o([REF, ORIGIN_INLINE]))
    assert origin.sources == [REF, ORIGIN_INLINE]
    assert is_reference_content(origin)  # a both-origin entry is reference content
    with pytest.raises(ValidationError, match="once per entry"):
        ListEntryOrigin.model_validate(_o([REF, REF]))


def test_origin_strictness() -> None:
    with pytest.raises(ValidationError):
        ListEntryOrigin.model_validate({"source": ORIGIN_INLINE})
    with pytest.raises(ValidationError):
        ListEntryOrigin.model_validate({**_o(), "extra": 1})
    with pytest.raises(ValidationError):
        ListEntryOrigin.model_validate({"source": ORIGIN_INLINE, "removed_by_not": 0})
    with pytest.raises(ValidationError):
        ListEntryOrigin.model_validate(_o("Inline"))
    assert not is_reference_content(ListEntryOrigin.model_validate(_o()))
    assert is_reference_content(ListEntryOrigin.model_validate(_o(INC)))


# -- P1.3 entry types -----------------------------------------------------------------------


def _list(entry_type: str, entries: list, origins: list | None = None, **kw) -> CompiledListField:
    return CompiledListField.model_validate(
        {"entry_type": entry_type, "entries": entries,
         "origins": origins if origins is not None else [_o() for _ in entries], **kw})


def test_words_are_non_empty_strings() -> None:
    assert _list("words", ["a", "-"]).entries == ["a", "-"]
    for bad in ({"key": "k"}, 1, None, True, {"ref": REF}, {"not": "a"}, ""):
        with pytest.raises((ValidationError, ValueError)):
            _list("words", ["a", bad])


def test_pattern_records() -> None:
    field = _list("pattern", [{"key": "k", "pattern": "^a", "meaning": "m"}])
    assert field.entries == [PatternEntry(key="k", pattern="^a", meaning="m", enabled=True)]
    assert field.model_dump(mode="json")["entries"][0]["enabled"] is True
    for bad in ({"key": "k", "pattern": "^a"},
                {"key": "k", "pattern": "^a", "meaning": "m", "x": 1},
                {"key": "", "pattern": "^a", "meaning": "m"},
                {"key": "k", "pattern": "^a", "meaning": "m", "enabled": "yes"}):
        with pytest.raises(ValidationError):
            _list("pattern", [bad])
    with pytest.raises((ValidationError, ValueError)):
        _list("pattern", ["^a"])


def test_legal_form_records() -> None:
    field = _list("legal_form", [{"form": "F Co"}, {"form": "G", "aliases": ["G."], "note": "n"}])
    assert field.model_dump(mode="json")["entries"] == [
        {"form": "F Co", "enabled": True},
        {"form": "G", "aliases": ["G."], "enabled": True, "note": "n"},
    ]
    assert field.entries[1].provenance == {"note": "n"}  # type: ignore[union-attr]
    for bad in ({"aliases": ["F"]}, {"form": "..."}, {"form": "F", "aliases": ["--"]},
                {"form": "F", "note": {"nested": 1}}, {"form": "F", "enabled": None}):
        with pytest.raises(ValidationError):
            _list("legal_form", [bad])


def test_legal_form_key_mirrors_core() -> None:
    assert legal_form_key("Q.V.") == legal_form_key("qv") == "qv"
    assert legal_form_key("S.à r.l.") == "sàrl"
    assert legal_form_key(" - ") == ""


@pytest.mark.parametrize(
    "entry_type, entries",
    [
        ("words", ["a", "a"]),
        ("pattern", [{"key": "k", "pattern": "^a", "meaning": "m"},
                     {"key": "k", "pattern": "^b", "meaning": "n"}]),
        ("legal_form", [{"form": "F.G."}, {"form": "fg"}]),
    ],
)
def test_entries_unique_by_identity(entry_type: str, entries: list) -> None:
    with pytest.raises(ValidationError, match="kept once"):
        _list(entry_type, entries)


# -- P1.4 field shapes ----------------------------------------------------------------------


def test_origins_parallel_and_present() -> None:
    with pytest.raises(ValidationError, match="parallel"):
        _list("words", ["a", "b"], [_o()])
    with pytest.raises(ValidationError, match="removed_by_not is false"):
        _list("words", ["a"], [{"source": REF, "removed_by_not": True}])


def test_removed_records_confirmed_i19() -> None:
    rec = {"value": "z", "source": REF, "removed_by_not": True, "not_position": 3,
           "not_source": "inline"}
    field = _list("words", ["a"], removed=[rec])
    assert cancelled_values(field) == ["z"]
    assert RemovedEntry.model_validate({**rec, "not_source": INC}).not_source == INC
    with pytest.raises(ValidationError, match="still in the list"):
        _list("words", ["z"], removed=[rec])
    with pytest.raises(ValidationError, match="ordered"):
        _list("words", ["a"], removed=[rec, {**rec, "value": "y", "not_position": 1}])
    for bad in ({"removed_by_not": False}, {"not_position": -1}, {"not_source": REF},
                {"source": [REF]}):
        with pytest.raises(ValidationError):
            RemovedEntry.model_validate({**rec, **bad})
    assert "removed" not in _list("words", ["a"]).model_dump(mode="json")


def test_map_and_single_fields() -> None:
    mapped = CompiledMapField.model_validate(
        {"entry_type": "words", "keys": {"k1": {"entries": ["a"], "origins": [_o()]},
                                          "k2": {"entries": [], "origins": []}}})
    assert mapped.keys["k2"].entries == []
    with pytest.raises(ValidationError, match="holds pattern entries"):
        CompiledMapField.model_validate(
            {"entry_type": "words", "keys": {"k": {"entry_type": "pattern", "entries": [],
                                                    "origins": []}}})
    single = CompiledSingleField.model_validate({"value": "sov", "origin": _o(REF)})
    assert single.origin.source == REF
    with pytest.raises(ValidationError, match="one source"):
        CompiledSingleField.model_validate({"value": "sov", "origin": _o([REF, ORIGIN_INLINE])})
    with pytest.raises(ValidationError):
        CompiledSingleField.model_validate({"value": ["sov"], "origin": _o()})


def test_record_shape() -> None:
    sha = "0" * 64
    files = {INC: {"path": "dir/inc@1.0.0.yaml", "sha256": sha}}
    rec = CompiledListsRecord.model_validate(_record({}, files, [INC]))
    assert rec.includes == [INC]
    with pytest.raises(ValidationError, match="not among the files"):
        CompiledListsRecord.model_validate(_record({}, {}, [INC]))
    with pytest.raises(ValidationError, match="sorted"):
        CompiledListsRecord.model_validate(_record({}, {"z/x@1.0.0": files[INC], **files}))
    with pytest.raises(ValidationError):
        CompiledListsRecord.model_validate(_record({}, {INC: {"path": "p", "sha256": "xyz"}}))
    with pytest.raises(ValidationError):
        CompiledListsRecord.model_validate({**_record({}), "extra": 1})


DECLARED = {
    "fw": {"kind": "list", "entry_type": "words"},
    "forms": {"kind": "list", "entry_type": "legal_form",
              "provenance_keys": ["note"]},
    "roles": {"kind": "map", "entry_type": "words"},
    "order": {"kind": "single"},
    "unset": {"kind": "list", "entry_type": "words"},
}
LISTS = {
    "fw": ["a", "b"], "fw__origins": [_o(), _o(REF)], "fw__removed": [],
    "forms": [{"form": "F", "enabled": True, "note": "n"}], "forms__origins": [_o(REF)],
    "forms__removed": [],
    "roles": {"left": ["l"]}, "roles__origins": {"left": [_o(REF2)]},
    "roles__removed": {"left": []},
    "order": "sov", "order__origins": _o(INC),
}


def test_read_compiled_lists_round_trip() -> None:
    fields = read_compiled_lists(_record(LISTS), field_types=DECLARED, schema_version="6.3.47")
    assert fields is not None
    assert sorted(fields) == ["forms", "fw", "order", "roles"]  # 'unset' is absent, not empty
    assert canonical_bytes(compiled_lists_payload(fields)) == canonical_bytes(LISTS)


@pytest.mark.parametrize(
    "edit, message",
    [
        ({"stray": []}, "does not declare"),
        ({"unset__origins": []}, "present but unset is not"),
        ({"fw__origins": None}, None),
        ({"fw__removed": None}, None),
        ({"order__removed": []}, "single value has no"),
        ({"roles__origins": {"right": []}}, "same keys"),
        ({"forms": [{"form": "F", "enabled": True, "other": 1}]}, "not declared for this field"),
    ],
)
def test_read_compiled_lists_refusals(edit: dict, message: str | None) -> None:
    lists = {**LISTS, **edit}
    lists = {k: v for k, v in lists.items() if v is not None}
    with pytest.raises(ValueError, match=message):
        read_compiled_lists(_record(lists), field_types=DECLARED, schema_version="6.3.47")


def test_declared_field_type_shape() -> None:
    with pytest.raises(ValidationError):
        DeclaredFieldType(kind="single", entry_type="words")
    with pytest.raises(ValidationError):
        DeclaredFieldType(kind="list")
    with pytest.raises(ValidationError):
        DeclaredFieldType(kind="list", entry_type="words", provenance_keys=("note",))


# -- the 6.3.47 gate -------------------------------------------------------------------------


@pytest.mark.parametrize(
    "version, required",
    [("6.3.46", False), ("6.3.44", False), ("6.3.47", True), ("6.3.100", True),
     ("6.4.0", True), ("7", True), ("6.3", False)],
)
def test_origins_required_from_6_3_47(version: str, required: bool) -> None:
    assert ORIGINS_REQUIRED_FROM_SCHEMA == "6.3.47"
    assert origins_required(version) is required


@pytest.mark.parametrize("version", ["", "v6.3.47", "6.3.47-rc1", "6..3", None])
def test_origins_required_refuses_malformed_versions(version: object) -> None:
    with pytest.raises(ValueError):
        origins_required(version)  # type: ignore[arg-type]


def test_reader_applies_the_gate() -> None:
    assert read_compiled_lists(None, field_types=DECLARED, schema_version="6.3.46") is None
    with pytest.raises(ValueError, match="requires the compiled-lists record"):
        read_compiled_lists(None, field_types=DECLARED, schema_version="6.3.47")
    with pytest.raises(ValueError, match="mixed shape"):
        read_compiled_lists(_record(LISTS), field_types=DECLARED, schema_version="6.3.46")


# -- the three parts that are ordinary contract ----------------------------------------------


def test_i19_parts_are_ordinary_contract() -> None:
    import kgspin_interface.compiled_lists as CL

    assert not hasattr(CL, "PROVISIONAL_SHAPE_PARTS")  # the marking is dropped
    assert (CL.ORIGINS_SUFFIX, CL.REMOVED_SUFFIX) == ("__origins", "__removed")
    assert source_kind(INC) == "include"
    assert ListEntryOrigin.model_validate(_o(INC)).source == INC


# -- P1.7 known-answer cases, drift kit ------------------------------------------------------


@pytest.mark.parametrize("case", COMPILED_LIST_CASES, ids=lambda c: c.name)
def test_known_answer_cases(case) -> None:
    model = compiled_list_case_model(case)
    assert model.model_dump(mode="json") == case.payload  # one byte form
    assert hashlib.sha256(canonical_bytes(model)).hexdigest() == case.sha256
    raw = json.dumps(case.payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    assert hashlib.sha256(raw.encode("utf-8")).hexdigest() == case.sha256
    if case.kind != "record":
        assert compiled_list_field_hash(model) == case.sha256


def test_record_case_reads_with_its_declared_types() -> None:
    record = next(c for c in COMPILED_LIST_CASES if c.kind == "record").payload
    fields = read_compiled_lists(record, field_types=COMPILED_LIST_RECORD_FIELD_TYPES,
                                 schema_version="6.3.47")
    assert fields is not None
    assert compiled_lists_payload(fields) == record["lists"]


def test_cases_name_only_synthetic_files() -> None:
    for case in COMPILED_LIST_CASES:
        assert "linguistic/" not in json.dumps(case.payload)


def test_contract_digest_pinned() -> None:
    assert COMPILED_LISTS_CONTRACT_DIGEST == (
        "457d8b218aee361853807f40e16e6989801be06018f10aa77890bb25c386c980"
    )
    assert_compiled_lists_contract(COMPILED_LISTS_CONTRACT_DIGEST)


def test_field_sets_match_the_0_59_0_fixture() -> None:
    pinned = json.loads((FIXTURES / "compiled-lists-field-sets-0.59.0.json").read_text())
    assert pinned == compiled_lists_field_sets()
    assert_compiled_lists_contract(pinned)


def test_drift_names_the_field() -> None:
    pinned = compiled_lists_field_sets()
    pinned["ListEntryOrigin"] = {"fields": ["source"]}
    assert describe_compiled_lists_drift(pinned) == ["ListEntryOrigin: added removed_by_not"]
    with pytest.raises(AssertionError, match="added removed_by_not"):
        assert_compiled_lists_contract(pinned)
    with pytest.raises(AssertionError, match="digest"):
        assert_compiled_lists_contract("0" * 64)
    assert describe_compiled_lists_drift(pinned, models=["PatternEntry"]) == []
    with pytest.raises(ValueError, match="not compiled-list contract models"):
        compiled_lists_field_sets(["Bundle"])


def test_master_contract_digest_pinned_at_060() -> None:
    # 0.59.x kept the 0.58.0 digest (22a2df3d...); 0.60.0 moves it once, for growth format 2
    assert MASTER_CONTRACT_DIGEST == (
        "5d227dab1fd87aaea812b61a0c3003a981cefeeed178fca554103076261ea5f1"
    )


def test_legal_form_entry_model_alone() -> None:
    assert LegalFormEntry(form="F").model_dump(mode="json") == {"form": "F", "enabled": True}
