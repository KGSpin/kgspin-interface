"""``ExtractionRecord``, ``GraphSource``, and the kit.

0.44.0. Acceptance map:

- AC1 — the record models: round-trip, canonical-JSON stability, unknown
  fields ignored / unknown major refused, the forbidden-field schema test
  (with a MUST-FAIL planted ``grade`` field), no Infinity.
- AC2 — ``GraphSource`` + ``GraphScope`` + ``SourceInfo``; an in-memory
  implementation proves the Protocol implementable.
- AC3 — the testing kit; ``assert_extraction_record`` MUST-FAIL on an
  id-less / unresolved endpoint.
- Amendment 2 — ONLY the record family ignores extras.
- Amendment 3 — the import boundary of the new modules; no domain field
  names; no engine tokens.
"""

from __future__ import annotations

import ast
import copy
import hashlib
import importlib
import inspect
import json
import math
import pickle
import pkgutil
import subprocess
import sys
from collections.abc import Iterable
from pathlib import Path

import pytest
from pydantic import BaseModel, ValidationError, create_model

import kgspin_interface
from kgspin_interface import extraction_record as er_module
from kgspin_interface import graph_source as gsrc_module
from kgspin_interface import testing as kit_module
from kgspin_interface.exceptions import ExtractionRecordFormatError
from kgspin_interface.extraction_record import (
    EXTRACTION_RECORD_FORMAT_VERSION,
    FORBIDDEN_RECORD_FIELD_NAMES,
    RECORD_FAMILY,
    CacheKeyParts,
    ExtractedEntity,
    ExtractionRecord,
    RunHeader,
    TypingVerdict,
)
from kgspin_interface.graph_source import GraphScope, GraphSource, SourceInfo
from kgspin_interface.testing import (
    FIXTURE_DOCUMENT_TEXT,
    assert_extraction_record,
    fixture_extraction_record,
    fixture_extraction_record_dict,
)

#: The fixture's canonical-JSON SHA-256. A change here is a change to the
#: canonical form or to the fixture — both are contract changes.
FIXTURE_SHA256 = "1be53523a8619cff30aa818a25ac12e4d49c12bd76df44b95a8e7321643f9731"

NEW_MODULES = (er_module, gsrc_module, kit_module)


# ---------------------------------------------------------------------------
# AC1 — the record
# ---------------------------------------------------------------------------


def test_fixture_validates_and_its_spans_index_the_document() -> None:
    record = fixture_extraction_record()
    assert record.format_version == EXTRACTION_RECORD_FORMAT_VERSION == 1
    assert record.header.doc_text_digest == hashlib.sha256(
        FIXTURE_DOCUMENT_TEXT.encode("utf-8")
    ).hexdigest()
    for entity in record.entities:
        for mention in entity.mentions:
            s = mention.span
            assert FIXTURE_DOCUMENT_TEXT[s.char_start : s.char_end] == entity.surface
            assert mention.sentence and mention.sentence in FIXTURE_DOCUMENT_TEXT


def test_round_trip_through_canonical_json() -> None:
    record = fixture_extraction_record()
    again = ExtractionRecord.model_validate_json(record.to_canonical_json())
    assert again == record
    assert again.to_canonical_json() == record.to_canonical_json()
    assert again.sha256() == record.sha256()


def test_round_trip_through_full_dump() -> None:
    record = fixture_extraction_record()
    assert ExtractionRecord.model_validate(record.model_dump(mode="json")) == record
    assert ExtractionRecord.model_validate_json(record.model_dump_json()) == record


def test_canonical_json_is_sorted_compact_and_pinned() -> None:
    record = fixture_extraction_record()
    text = record.to_canonical_json()
    parsed = json.loads(text)
    assert text == json.dumps(
        parsed, sort_keys=True, separators=(",", ":"), ensure_ascii=False
    )
    assert record.sha256() == hashlib.sha256(text.encode("utf-8")).hexdigest()
    assert record.sha256() == FIXTURE_SHA256


def test_canonical_json_is_independent_of_input_key_order() -> None:
    data = fixture_extraction_record_dict()
    shuffled = json.loads(json.dumps(data), object_pairs_hook=lambda p: dict(reversed(p)))
    assert list(shuffled) != list(data)
    assert ExtractionRecord.model_validate(shuffled).sha256() == FIXTURE_SHA256


def test_canonical_json_omits_defaults_so_absent_equals_default() -> None:
    # An additive field left at its default must not move an existing
    # record's sha: an explicit default and an absent key hash the same.
    data = fixture_extraction_record_dict()
    data["entities"][0]["parent_type"] = None
    data["relationships"][0]["metadata"] = dict(data["relationships"][0]["metadata"])
    data["header"]["model"] = None
    assert ExtractionRecord.model_validate(data).sha256() == FIXTURE_SHA256


def test_negative_zero_is_written_as_zero() -> None:
    data = fixture_extraction_record_dict()
    data["entities"][0]["typing_verdict"]["dominance"] = -0.0
    text = ExtractionRecord.model_validate(data).to_canonical_json()
    assert "-0.0" not in text
    assert '"dominance":0.0' in text


def test_float_formatting_is_stable_repr() -> None:
    data = fixture_extraction_record_dict()
    data["relationships"][0]["confidence"] = 0.1 + 0.2  # 0.30000000000000004
    text = ExtractionRecord.model_validate(data).to_canonical_json()
    assert '"confidence":0.30000000000000004' in text
    # Integer input to a float field is written as a float, one way only.
    data["relationships"][0]["confidence"] = 1
    assert '"confidence":1.0' in ExtractionRecord.model_validate(data).to_canonical_json()


def test_unknown_fields_are_ignored_at_every_level() -> None:
    data = fixture_extraction_record_dict()
    data["a_field_from_a_later_minor"] = {"anything": 1}
    data["header"]["new_header_field"] = "x"
    data["header"]["cache_key"]["new_key_part"] = "x"
    data["entities"][0]["new_entity_field"] = [1, 2]
    data["entities"][0]["typing_verdict"]["new_verdict_field"] = 0.5
    data["relationships"][0]["new_rel_field"] = True
    data["relationships"][0]["evidence"][0]["new_evidence_field"] = "x"
    record = ExtractionRecord.model_validate(data)
    # Ignored, not carried: the record and its hash are the fixture's.
    assert record == fixture_extraction_record()
    assert record.sha256() == FIXTURE_SHA256
    assert "a_field_from_a_later_minor" not in record.model_dump()


@pytest.mark.parametrize("declared", [0, 2, 99, -1, "1", 1.0, True, None])
def test_unknown_major_is_refused(declared: object) -> None:
    data = fixture_extraction_record_dict()
    data["format_version"] = declared
    with pytest.raises(ExtractionRecordFormatError) as info:
        ExtractionRecord.model_validate(data)
    assert info.value.declared == declared
    assert info.value.supported == (1,)


def test_missing_major_is_refused() -> None:
    data = fixture_extraction_record_dict()
    del data["format_version"]
    with pytest.raises(ExtractionRecordFormatError):
        ExtractionRecord.model_validate(data)


def test_unknown_major_is_refused_before_the_shape_is_read() -> None:
    # A future major may have a wholly different shape; the reader must name
    # the major, not report a pile of shape errors.
    with pytest.raises(ExtractionRecordFormatError):
        ExtractionRecord.model_validate({"format_version": 2, "nodes": []})
    with pytest.raises(ExtractionRecordFormatError):
        ExtractionRecord.model_validate_json('{"format_version": 2, "nodes": []}')


def test_format_error_survives_pickle() -> None:
    exc = ExtractionRecordFormatError(3, (1,))
    back = pickle.loads(pickle.dumps(exc))
    assert (back.declared, back.supported, str(back)) == (3, (1,), str(exc))


def _all_fields(model: type[BaseModel]) -> set[str]:
    return set(model.model_fields)


def forbidden_fields_in(models: Iterable[type[BaseModel]]) -> dict[str, set[str]]:
    """The schema check: exact, case-sensitive field-name equality."""
    hits = {}
    for model in models:
        leaked = _all_fields(model) & FORBIDDEN_RECORD_FIELD_NAMES
        if leaked:
            hits[model.__name__] = leaked
    return hits


def test_no_record_model_carries_a_grade_label_gold_verdict_or_split_field() -> None:
    hits = forbidden_fields_in(RECORD_FAMILY)
    assert not hits, (
        f"The extraction record carries no grade, label, "
        f"gold, truth verdict or split field. Found: {hits}"
    )


def test_forbidden_field_check_catches_a_planted_grade_field() -> None:
    # MUST-FAIL: the check fires on a record model that grows a `grade`.
    planted = create_model("PlantedEntity", __base__=ExtractedEntity, grade=(str | None, None))
    hits = forbidden_fields_in((*RECORD_FAMILY, planted))
    assert hits == {"PlantedEntity": {"grade"}}
    with pytest.raises(AssertionError, match="grade"):
        assert not hits, f"forbidden field(s): {hits}"


def test_forbidden_field_match_is_exact_not_substring() -> None:
    near_misses = create_model(
        "NearMisses",
        __base__=ExtractedEntity,
        upgraded_at=(str | None, None),
        labeled_by=(str | None, None),
        Grade=(str | None, None),
    )
    assert forbidden_fields_in((near_misses,)) == {}
    # The typing verdict's engine-named `state_label` is not a hit.
    assert "state_label" in TypingVerdict.model_fields


def test_record_family_is_every_model_the_module_defines() -> None:
    defined = {
        obj
        for _, obj in inspect.getmembers(er_module, inspect.isclass)
        if issubclass(obj, BaseModel) and obj.__module__ == er_module.__name__
    }
    assert defined == set(RECORD_FAMILY)


@pytest.mark.parametrize("bad", [math.inf, -math.inf, math.nan, "Infinity", "NaN"])
def test_dominance_is_never_infinite(bad: object) -> None:
    data = fixture_extraction_record_dict()
    data["entities"][0]["typing_verdict"]["dominance"] = bad
    with pytest.raises(ValidationError):
        ExtractionRecord.model_validate(data)


@pytest.mark.parametrize(
    "path",
    [
        ("entities", 0, "confidence"),
        ("entities", 0, "typing_verdict", "distribution", "PERSON"),
        ("relationships", 0, "confidence"),
        ("relationships", 0, "metadata", "support"),
    ],
)
def test_no_float_anywhere_may_be_infinite(path: tuple) -> None:
    data = fixture_extraction_record_dict()
    target = data
    for step in path[:-1]:
        target = target[step]
    target[path[-1]] = math.inf
    with pytest.raises(ValidationError):
        ExtractionRecord.model_validate(data)


def test_canonical_json_refuses_infinity_smuggled_past_validation() -> None:
    record = fixture_extraction_record()
    bad_verdict = TypingVerdict.model_construct(dominance=math.inf)
    bad_entity = record.entities[0].model_copy(update={"typing_verdict": bad_verdict})
    bad = record.model_copy(update={"entities": (bad_entity, *record.entities[1:])})
    with pytest.raises(ValueError, match="non-finite"):
        bad.to_canonical_json()


def test_the_record_is_immutable() -> None:
    record = fixture_extraction_record()
    with pytest.raises(ValidationError):
        record.format_version = 2  # type: ignore[misc]


def test_ids_may_not_be_empty() -> None:
    for path in (
        ("entities", 0, "id"),
        ("relationships", 0, "id"),
        ("relationships", 0, "subject_id"),
        ("relationships", 0, "object_id"),
    ):
        data = fixture_extraction_record_dict()
        target = data
        for step in path[:-1]:
            target = target[step]
        target[path[-1]] = ""
        with pytest.raises(ValidationError):
            ExtractionRecord.model_validate(data)


def _header(**overrides: object) -> dict:
    header = copy.deepcopy(fixture_extraction_record_dict()["header"])
    header.update(overrides)
    return header


def test_agentic_header_names_model_and_provider_and_keys_on_the_model() -> None:
    header = _header(tier="agentic", model="model-x", provider="provider-y")
    header["cache_key"] = {**header["cache_key"], "model": "model-x"}
    parsed = RunHeader.model_validate(header)
    assert parsed.cache_key.model == "model-x"


@pytest.mark.parametrize(
    "overrides,key_model",
    [
        ({"tier": "agentic"}, None),  # agentic without model/provider
        ({"tier": "agentic", "model": "m"}, "m"),  # without provider
        ({"tier": "deterministic", "model": "m", "provider": "p"}, "m"),
        ({"tier": "agentic", "model": "m", "provider": "p"}, "other"),  # key disagrees
        ({"tier": "agentic", "model": "m", "provider": "p"}, None),  # key omits model
        ({"flow_id": "another-flow"}, None),  # key cut from another flow
        ({"doc_text_digest": "another-digest"}, None),
        ({"tier": "semi-agentic"}, None),  # closed tier axis
        ({"created_at": "yesterday"}, None),
    ],
)
def test_header_refuses_an_inconsistent_run(overrides: dict, key_model: object) -> None:
    header = _header(**overrides)
    header["cache_key"] = {**header["cache_key"], "model": key_model}
    with pytest.raises(ValidationError):
        RunHeader.model_validate(header)


# ---------------------------------------------------------------------------
# Amendment 2 — ONLY the record family ignores extras
# ---------------------------------------------------------------------------


def _every_package_model() -> dict[str, type[BaseModel]]:
    models: dict[str, type[BaseModel]] = {}
    for info in pkgutil.walk_packages(kgspin_interface.__path__, "kgspin_interface."):
        module = importlib.import_module(info.name)
        for _, obj in inspect.getmembers(module, inspect.isclass):
            if issubclass(obj, BaseModel) and obj.__module__ == info.name:
                models[f"{obj.__module__}.{obj.__qualname__}"] = obj
    return models


def test_only_the_record_family_ignores_extras() -> None:
    family = {f"{m.__module__}.{m.__qualname__}" for m in RECORD_FAMILY}
    ignoring = {
        name
        for name, model in _every_package_model().items()
        if model.model_config.get("extra") == "ignore"
    }
    assert ignoring == family


def test_the_record_family_all_ignore_extras() -> None:
    for model in RECORD_FAMILY:
        assert model.model_config.get("extra") == "ignore", model.__name__


def test_the_port_arguments_keep_the_forbid_default() -> None:
    for model in (GraphScope, SourceInfo):
        assert model.model_config.get("extra") == "forbid", model.__name__
    with pytest.raises(ValidationError):
        GraphScope(doc_ids=("d",), unknown_axis=1)  # type: ignore[call-arg]


def test_no_other_model_changed_its_extra_posture() -> None:
    # The original non-forbid set was exactly {gold.GoldFact: allow}.
    non_forbid = {
        name: model.model_config.get("extra")
        for name, model in _every_package_model().items()
        if model.model_config.get("extra") != "forbid"
    }
    family = {f"{m.__module__}.{m.__qualname__}": "ignore" for m in RECORD_FAMILY}
    assert non_forbid == {**family, "kgspin_interface.gold.GoldFact": "allow"}


# ---------------------------------------------------------------------------
# AC2 — the GraphSource port
# ---------------------------------------------------------------------------


class InMemoryGraphSource:
    """A trivial backend: proves the Protocol is implementable."""

    def __init__(self, records: Iterable[ExtractionRecord]) -> None:
        self._by_key = {r.header.cache_key: r for r in records}

    def get(self, key: CacheKeyParts) -> ExtractionRecord | None:
        return self._by_key.get(key)

    def query(self, scope: GraphScope) -> Iterable[ExtractionRecord]:
        for record in self._by_key.values():
            if scope.doc_ids and record.header.doc_id not in scope.doc_ids:
                continue
            rels = tuple(
                r
                for r in record.relationships
                if (not scope.predicates or r.predicate in scope.predicates)
                and (
                    not scope.entity_ids
                    or {r.subject_id, r.object_id} & set(scope.entity_ids)
                )
            )
            ends = {r.subject_id for r in rels} | {r.object_id for r in rels}
            if scope.predicates or scope.entity_ids:
                ents = tuple(e for e in record.entities if e.id in ends)
                record = record.model_copy(update={"entities": ents, "relationships": rels})
            yield record

    def describe(self) -> SourceInfo:
        return SourceInfo(backend_kind="memory", root="memory://test", format_versions=(1,))


def test_an_in_memory_backend_satisfies_the_protocol() -> None:
    source = InMemoryGraphSource([fixture_extraction_record()])
    assert isinstance(source, GraphSource)
    assert source.describe().format_versions == (EXTRACTION_RECORD_FORMAT_VERSION,)


def test_get_by_cache_key_hits_and_misses() -> None:
    record = fixture_extraction_record()
    source = InMemoryGraphSource([record])
    key = CacheKeyParts.model_validate(record.header.cache_key.model_dump())
    assert source.get(key) == record
    assert source.get(key.model_copy(update={"doc_text_digest": "other"})) is None


def test_query_by_scope_returns_records_whose_edges_resolve() -> None:
    source = InMemoryGraphSource([fixture_extraction_record()])
    (by_doc,) = source.query(GraphScope(doc_ids=("doc-0001",)))
    assert by_doc == fixture_extraction_record()
    assert list(source.query(GraphScope(doc_ids=("doc-9999",)))) == []
    (by_pred,) = source.query(GraphScope(predicates=("located_in",)))
    assert [r.id for r in by_pred.relationships] == ["rel-0002"]
    assert_extraction_record(by_pred)  # a scoped record still resolves
    (by_ent,) = source.query(GraphScope(entity_ids=("obj-0001",)))
    assert [r.id for r in by_ent.relationships] == ["rel-0001"]
    assert_extraction_record(by_ent)


def test_an_object_missing_a_method_is_not_a_graph_source() -> None:
    class NoDescribe:
        def get(self, key): ...
        def query(self, scope): ...

    assert not isinstance(NoDescribe(), GraphSource)


def test_graph_scope_needs_an_axis_and_no_blank_values() -> None:
    with pytest.raises(ValidationError):
        GraphScope()
    with pytest.raises(ValidationError):
        GraphScope(doc_ids=("",))
    with pytest.raises(ValidationError):
        GraphScope(corpus="")
    assert GraphScope(corpus="corpus-a").corpus == "corpus-a"


def test_source_info_names_at_least_one_format_version() -> None:
    with pytest.raises(ValidationError):
        SourceInfo(backend_kind="memory", root="memory://", format_versions=())


# ---------------------------------------------------------------------------
# AC3 — the testing kit
# ---------------------------------------------------------------------------


def test_the_fixture_passes_the_kit_in_every_input_form() -> None:
    record = fixture_extraction_record()
    assert assert_extraction_record(record) == record
    assert assert_extraction_record(fixture_extraction_record_dict()) == record
    assert assert_extraction_record(record.to_canonical_json()) == record


def test_the_fixture_is_a_fresh_copy_each_call() -> None:
    a = fixture_extraction_record_dict()
    a["entities"].clear()
    assert fixture_extraction_record_dict()["entities"]


def test_kit_fails_on_an_id_less_endpoint() -> None:
    # MUST-FAIL: a relationship whose subject carries no id.
    data = fixture_extraction_record_dict()
    data["relationships"][0]["subject_id"] = ""
    with pytest.raises(AssertionError, match="subject_id"):
        assert_extraction_record(data)


def test_kit_fails_on_an_id_less_endpoint_built_past_validation() -> None:
    # MUST-FAIL: the same defect in a record assembled with model_construct.
    record = fixture_extraction_record()
    bad_rel = record.relationships[0].model_copy(update={"object_id": ""})
    bad = record.model_copy(update={"relationships": (bad_rel, *record.relationships[1:])})
    with pytest.raises(AssertionError, match="object_id"):
        assert_extraction_record(bad)


def test_kit_fails_on_a_blank_id() -> None:
    data = fixture_extraction_record_dict()
    data["entities"][2]["id"] = "   "
    with pytest.raises(AssertionError, match=r"entities\[2\] has a blank id"):
        assert_extraction_record(data)


def test_kit_fails_on_an_endpoint_that_resolves_to_no_entity() -> None:
    # The failure shape: an endpoint keyed on something the entity table
    # does not carry (a surface, a versioned key) resolves to nothing.
    data = fixture_extraction_record_dict()
    data["relationships"][1]["object_id"] = "Sample City"
    with pytest.raises(AssertionError, match="resolves to no entity id"):
        assert_extraction_record(data)


def test_kit_fails_on_duplicate_ids() -> None:
    data = fixture_extraction_record_dict()
    data["entities"][1]["id"] = "obj-0001"
    data["relationships"][1]["id"] = "rel-0001"
    with pytest.raises(AssertionError) as info:
        assert_extraction_record(data)
    assert "repeats id 'obj-0001'" in str(info.value)
    assert "repeats id 'rel-0001'" in str(info.value)


def test_kit_passes_an_unknown_major_through_as_the_format_error() -> None:
    data = fixture_extraction_record_dict()
    data["format_version"] = 2
    with pytest.raises(ExtractionRecordFormatError):
        assert_extraction_record(data)


# ---------------------------------------------------------------------------
# Amendment 3 — import boundary, domain and engine purity
# ---------------------------------------------------------------------------

_ALLOWED_THIRD_PARTY = {"pydantic"}
# What pydantic itself pulls in; checked only in the runtime-closure test.
_PYDANTIC_CLOSURE = {
    "pydantic",
    "pydantic_core",
    "typing_extensions",
    "annotated_types",
    "typing_inspection",
}


def _imports_of(path: Path) -> list[tuple[int, str]]:
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    found = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            found += [(node.lineno, alias.name) for alias in node.names]
        elif isinstance(node, ast.ImportFrom):
            assert node.level == 0, f"{path.name}:{node.lineno} uses a relative import"
            found.append((node.lineno, node.module or ""))
    return found


@pytest.mark.parametrize("module", NEW_MODULES, ids=lambda m: m.__name__)
def test_new_modules_import_only_stdlib_pydantic_and_the_interface(module) -> None:
    path = Path(inspect.getfile(module))
    offenders = []
    for lineno, name in _imports_of(path):
        top = name.split(".")[0]
        if top in sys.stdlib_module_names or top == "__future__":
            continue
        if top in _ALLOWED_THIRD_PARTY:
            continue
        if top == "kgspin_interface":
            importlib.import_module(name)  # an EXISTING interface module
            continue
        offenders.append(f"{path.name}:{lineno} imports {name}")
    assert not offenders, offenders


def test_new_modules_runtime_import_closure_is_stdlib_pydantic_and_interface() -> None:
    code = (
        "import sys; before = set(sys.modules)\n"
        "import kgspin_interface.extraction_record, kgspin_interface.graph_source, "
        "kgspin_interface.testing\n"
        "print('\\n'.join(sorted({m.split('.')[0] for m in set(sys.modules) - before})))\n"
    )
    out = subprocess.run(
        [sys.executable, "-c", code], capture_output=True, text=True, check=True
    ).stdout.split()
    allowed = set(sys.stdlib_module_names) | _PYDANTIC_CLOSURE | {"kgspin_interface"}
    extra = sorted(m for m in out if m not in allowed and not m.startswith("_"))
    assert not extra, f"the new modules pull in non-contract packages: {extra}"


_DOMAIN_IDENTIFIER_FIELD_NAMES = {"ticker", "cik", "sic", "nct_id"}


def test_no_domain_identifier_is_a_record_or_port_field_name() -> None:
    for model in (*RECORD_FAMILY, GraphScope, SourceInfo):
        leaked = _DOMAIN_IDENTIFIER_FIELD_NAMES & set(model.model_fields)
        assert not leaked, f"{model.__name__} exposes {leaked} as field names"


_BANNED_ENGINE_TOKENS = ("surrealdb", "surrealql", "surql", "cypher", "gremlin", "surreal")


@pytest.mark.parametrize("module", NEW_MODULES, ids=lambda m: m.__name__)
def test_new_module_source_names_no_database_engine(module) -> None:
    src = Path(inspect.getfile(module)).read_text(encoding="utf-8").lower()
    for token in _BANNED_ENGINE_TOKENS:
        assert token not in src, f"{module.__name__} names {token!r}"


def test_public_surface_exports_the_new_contract() -> None:
    for name in (
        "EXTRACTION_RECORD_FORMAT_VERSION",
        "ExtractionRecord",
        "ExtractionRecordFormatError",
        "GraphScope",
        "GraphSource",
        "SourceInfo",
    ):
        assert name in kgspin_interface.__all__, name
        assert hasattr(kgspin_interface, name), name
