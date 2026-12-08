"""Reading a compiled artifact through the plugin-facing contract.

0.42.0. Every case here runs against the
SYNTHETIC artifact (``tests/synthetic_artifact.py``) — no domain names, no
tickers, no bundle ids. The live artifact is exercised by
the demo, whose path is injected at run time and whose digest is recorded in
``demo-output.md``.

The properties under test are the two the reader exists to hold:

* **absent is absent** — a declaration the domain did not make does not come
  back as a default. A default invented in the reader is a value the domain
  never chose, which is the failure the removed nineteen fields embodied.
* **a bad enum refuses** — never coerces. ``bool("disabled")`` is ``True``.
"""

from __future__ import annotations

import hashlib
import json

import pytest

from kgspin_interface.bundle import (
    NATIVE_TUNABLE_NAMES,
    CompiledArtifact,
    CompiledArtifactReader,
    read_compiled_artifact,
)
from kgspin_interface.exceptions import MalformedArtifactError
from tests.synthetic_artifact import synthetic_artifact


@pytest.fixture
def artifact() -> CompiledArtifactReader:
    return CompiledArtifactReader(synthetic_artifact())


# --- identity --------------------------------------------------------------


def test_identity_reads_the_three_version_axes_separately(artifact) -> None:
    """``version`` is the DOMAIN's revision; ``schema_version`` is which
    dictionary it conforms to. Collapsing them loses the question "can this
    block be present at all"."""
    assert artifact.domain == "synthetic"
    assert artifact.version == "0.0.0"
    assert artifact.schema_version == "6.3.3"


def test_digest_is_over_the_whole_artifact_and_matches_the_engine_formula(
    artifact,
) -> None:
    """Pinned against the formula verbatim, not against a stored constant.

    The engine mints the ledger digest with this formula. Two implementations
    that disagree would report one artifact as two domains, and the disagree-
    ment would surface as a provenance mystery rather than as a failing test.
    """
    expected = hashlib.sha256(
        json.dumps(
            synthetic_artifact(),
            sort_keys=True,
            separators=(",", ":"),
            ensure_ascii=False,
        ).encode("utf-8")
    ).hexdigest()
    assert artifact.digest == expected


def test_digest_moves_when_one_stoplist_entry_moves(artifact) -> None:
    """A one-token edit is a different domain of record."""
    data = synthetic_artifact()
    data["ontology"]["effective_lists"]["TYPE_ALPHA"]["stoplist"] = [
        {"tokens": ["stop_beta"]}
    ]
    assert CompiledArtifactReader(data).digest != artifact.digest


def test_linguistic_pack_names_no_path(artifact) -> None:
    """A format-2 artifact inlines its vocabulary and names no file — which is
    what makes two byte-identical artifacts read identically wherever they sit
    on disk."""
    pack = artifact.linguistic_pack
    assert set(pack) == {"name", "version", "vocabulary_digest", "included"}
    assert "/" not in pack["vocabulary_digest"]


def test_source_is_for_messages_only_and_does_not_change_any_reading() -> None:
    here = CompiledArtifactReader(synthetic_artifact(), source="/a/b.json")
    there = CompiledArtifactReader(synthetic_artifact(), source="/c/d.json")
    assert here.digest == there.digest
    assert here.entity_anchors == there.entity_anchors


# --- absent is absent ------------------------------------------------------


def test_a_type_declaring_no_span_completion_is_absent_not_false(artifact) -> None:
    """TYPE_DELTA declares nothing. "the domain turned it off" and "the domain
    said nothing" are different facts and the mapping keeps them apart."""
    assert "TYPE_DELTA" not in artifact.type_span_completion
    assert artifact.type_span_completion["TYPE_BETA"] is False


def test_a_type_declaring_no_confidence_floor_is_absent(artifact) -> None:
    assert set(artifact.type_confidence_floor) == {"TYPE_ALPHA", "TYPE_GAMMA"}


def test_an_undeclared_pack_block_is_empty_not_missing(artifact) -> None:
    assert artifact.pack_vocabulary("no_such_block") == []
    assert artifact.pack_blocks == ["abbreviations", "honorifics"]


def test_reading_an_undeclared_attribute_raises_naming_the_contract(artifact) -> None:
    """The backstop behind the load-time gate: nothing is fabricated."""
    with pytest.raises(AttributeError) as exc:
        _ = artifact.gazetteer_source
    assert "gazetteer_source" in str(exc.value)
    assert "entity_anchors" in str(exc.value)


# --- the two legal spellings ----------------------------------------------


def test_both_sieve_spellings_normalise_to_one_shape(artifact) -> None:
    """The 6.3.2 bare enum and the 6.3.3 block mean the same thing. Normalising
    here is what keeps every consumer from learning that a schema field has two
    spellings."""
    precision = artifact.relationship_precision
    block = precision["rel_one"]["generic_endpoint_sieve"]
    bare = precision["rel_two"]["citation_shape_sieve"]
    assert block["enabled"] == "enabled"
    assert bare == {"enabled": "enabled"}
    assert block["generic_noun_lexicon"] == ["generic_alpha", "generic_beta"]


def test_span_completion_reads_both_spellings(artifact) -> None:
    assert artifact.type_span_completion_block["TYPE_ALPHA"] == {"enabled": True}
    assert artifact.type_span_completion_block["TYPE_BETA"] == {"enabled": False}


# --- a bad enum refuses ----------------------------------------------------


@pytest.mark.parametrize(
    "mutate,where",
    [
        (
            lambda d: d["ontology"]["effective_lists"]["TYPE_ALPHA"].__setitem__(
                "span_completion", "sometimes"
            ),
            "span_completion",
        ),
        (
            lambda d: d["relationships"]["rel_one"].__setitem__("self_loop", "deny"),
            "self_loop",
        ),
        (
            lambda d: d["relationships"]["rel_one"]["formation"].__setitem__(
                "enumeration", "yes"
            ),
            "formation.enumeration",
        ),
        (
            lambda d: d["relationships"]["rel_two"]["precision"].__setitem__(
                "citation_shape_sieve", "maybe"
            ),
            "citation_shape_sieve",
        ),
    ],
    ids=["span_completion", "self_loop", "formation", "precision"],
)
def test_a_value_outside_the_declared_vocabulary_refuses(mutate, where) -> None:
    data = synthetic_artifact()
    mutate(data)
    reader = CompiledArtifactReader(data)
    with pytest.raises(MalformedArtifactError) as exc:
        for name in ("type_span_completion", "relationship_self_loop",
                     "relationship_formation", "relationship_precision"):
            getattr(reader, name)
    assert where.split(".")[-1] in str(exc.value)


def test_a_misspelled_formation_sub_feature_refuses_naming_the_closed_set() -> None:
    """A domain that misspells a sub-feature would otherwise get silence: the
    block parses, nothing arms, and nothing anywhere says so."""
    data = synthetic_artifact()
    data["relationships"]["rel_one"]["formation"]["enumaration"] = "enabled"
    with pytest.raises(MalformedArtifactError) as exc:
        _ = CompiledArtifactReader(data).relationship_formation
    message = str(exc.value)
    assert "enumaration" in message
    assert "subject_coreference" in message


def test_a_non_numeric_confidence_floor_refuses() -> None:
    data = synthetic_artifact()
    data["ontology"]["effective_lists"]["TYPE_ALPHA"]["confidence_floor"] = "high"
    with pytest.raises(MalformedArtifactError):
        _ = CompiledArtifactReader(data).type_confidence_floor


@pytest.mark.parametrize(
    "spelling,armed", [(True, True), ("on", True), (False, False), ("off", False)]
)
def test_the_arming_synonyms_are_accepted_where_the_pair_is_declared(
    spelling, armed
) -> None:
    """A compiler emitting a JSON boolean for a YAML ``enabled`` must read the
    same. This is a NARROW synonym table over the arming pair, not general
    truthiness — the parametrized refusal test above proves that an unknown
    word ("sometimes") still refuses rather than falling to a truthy default.
    """
    data = synthetic_artifact()
    data["ontology"]["effective_lists"]["TYPE_ALPHA"]["span_completion"] = spelling
    assert (
        CompiledArtifactReader(data).type_span_completion["TYPE_ALPHA"] is armed
    )


# --- derived readings ------------------------------------------------------


def test_spacy_label_map_is_projected_not_declared(artifact) -> None:
    """One child projects; a parent that shares its own name projects to
    itself; an ambiguous parent DROPS and the caller can see it dropped."""
    mapping = artifact.spacy_label_map
    assert mapping["PARENT_TWO"] == "TYPE_GAMMA"
    assert mapping["PARENT_THREE"] == "PARENT_THREE"
    assert "PARENT_ONE" not in mapping


def test_protagonist_family_is_derived_from_the_registry(artifact) -> None:
    assert artifact.protagonist_declaration == {
        "family": "PARENT_ONE",
        "subtype": "TYPE_ALPHA",
    }


def test_a_protagonist_the_registry_does_not_place_answers_empty() -> None:
    """The site no-ops rather than a family being invented for it."""
    data = synthetic_artifact()
    data["protagonist"]["declaration_type"] = "TYPE_UNPLACED"
    assert CompiledArtifactReader(data).protagonist_declaration == {}


def test_predicate_exclusions_keep_the_artifact_order_and_list_every_predicate(
    artifact,
) -> None:
    """Order is part of the value — ties resolve first-listed-wins — so a
    caller that sorts this mapping loses the tie-break."""
    exclusions = artifact.predicate_exclusions
    assert list(exclusions) == ["rel_one", "rel_two"]
    assert exclusions["rel_two"] == []


def test_self_reference_is_not_harvested_from_stoplists(artifact) -> None:
    """The same phrase appears in both places for different reasons; reading a
    suppression entry as a resolve source invents the declaration whose absence
    is the finding."""
    assert artifact.self_reference_tokens == ["the_protagonist", "it"]
    assert "stop_alpha" not in artifact.self_reference_tokens


def test_agentic_persona_defaults_to_the_domains_own_description(artifact) -> None:
    """No prompt text originates in the engine."""
    assert artifact.agentic["persona"] == "A synthetic domain that describes nothing."


def test_an_absent_sections_block_excludes_no_step() -> None:
    assert CompiledArtifactReader(synthetic_artifact(sections={})).sections == {}


# --- the whole surface -----------------------------------------------------


def test_the_reader_answers_every_declared_tunable(artifact) -> None:
    """Coverage as a property: a tunable added to the table without a reader
    fails here rather than at a consumer's call site."""
    for name in NATIVE_TUNABLE_NAMES:
        member = getattr(artifact, name)
        if callable(member):
            member = member("abbreviations")
        assert member is not None, name


def test_the_reader_satisfies_the_structural_contract(artifact) -> None:
    assert isinstance(artifact, CompiledArtifact)


def test_read_compiled_artifact_takes_its_path_from_the_caller(tmp_path) -> None:
    """This package ships no artifact and names none — a default path here
    would be one consumer's domain wired into the contract layer."""
    path = tmp_path / "artifact.json"
    path.write_text(json.dumps(synthetic_artifact()), encoding="utf-8")
    loaded = read_compiled_artifact(path)
    assert loaded.digest == CompiledArtifactReader(synthetic_artifact()).digest
    assert loaded.source == str(path)
