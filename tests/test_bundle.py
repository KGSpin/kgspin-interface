"""Bundle type tests.

Tests round-trip serialization and canonicalization stability.
"""
from kgspin_interface.bundle import (
    AnchorKeywords,
    Bundle,
    ConnectivitySieveConfig,
    EntitySubtype,
    EntityType,
    ExtractionHints,
    MasterDataAdapter,
    MasterDataConfig,
    Preprocessor,
    RelationshipPattern,
)
from kgspin_interface.hashing import canonical_bytes, sha256_hex
from kgspin_interface.version import SCHEMA_V2


def _make_test_bundle() -> Bundle:
    """Build a realistic bundle for testing."""
    return Bundle(
        bundle_schema_version=SCHEMA_V2,
        domain="financial",
        version="v26",
        name="financial-v26",
        types=(
            EntityType(
                name="ORG",
                semantic_definition="Companies, agencies, institutions.",
                color="#5ED68A",
                subtypes=(
                    EntitySubtype(
                        name="COMPANY",
                        semantic_definition="A named business entity.",
                        keywords=("company", "corporation", "firm"),
                        stoplist=("management",),
                        positive_examples=("A publicly traded corporation.",),
                        negative_examples=("The stock market experienced a downturn.",),
                        spacy_ner_map={"ORG": 0.3},
                        require_proper_modifier=True,
                    ),
                ),
                spacy_ner_map={"ORG": 0.6},
            ),
            EntityType(
                name="PERSON",
                semantic_definition="People.",
                subtypes=(
                    EntitySubtype(
                        name="CORPORATE_LEADER",
                        semantic_definition="An executive or board member.",
                        keywords=("CEO", "director", "officer"),
                    ),
                ),
            ),
        ),
        relationship_patterns=(
            RelationshipPattern(
                name="holds_position_at",
                semantic_definition="Person holds executive role at company.",
                source_entity_types=("CORPORATE_LEADER",),
                target_entity_types=("COMPANY",),
                anchor_keywords=AnchorKeywords(
                    keywords=("holds", "serves"),
                    signal_strength=0.3,
                ),
                equivalents=("serves as", "is the"),
                extraction_hints=ExtractionHints(
                    object_coreference_to_main=True,
                ),
            ),
        ),
        self_reference_tokens=("the Company", "we", "our"),
        entity_confidence_floor=0.5,
        min_entity_length=3,
        table_to_sentences=True,
        master_data=MasterDataConfig(
            adapters={"COMPANY": MasterDataAdapter(
                storage="json_file",
                path="data/master_data/financial/companies.json",
                capabilities=("exact_match", "alias_match"),
            )},
        ),
        preprocessors=(
            Preprocessor(name="ixbrl_strip", phase="pre", file_types=(".html",)),
        ),
        connectivity_sieve=ConnectivitySieveConfig(
            enabled=True, max_seed_hops=3, max_hub_degree=20,
        ),
    )


def test_bundle_round_trip() -> None:
    """Bundle serializes to JSON and deserializes back without data loss."""
    bundle = _make_test_bundle()
    json_data = bundle.model_dump(mode="json")
    restored = Bundle(**json_data)
    assert restored == bundle


def test_bundle_canonical_stability() -> None:
    """Same bundle built two different ways produces identical canonical bytes.

    This is the foundation of manifest verification. If
    canonical_bytes differs for the same content, hash verification
    is worthless.
    """
    bundle_a = _make_test_bundle()

    # Build the same bundle with fields in a different insertion order
    bundle_b = Bundle(
        bundle_schema_version=SCHEMA_V2,
        version="v26",  # swapped order
        domain="financial",
        name="financial-v26",
        self_reference_tokens=("the Company", "we", "our"),
        types=bundle_a.types,
        relationship_patterns=bundle_a.relationship_patterns,
        entity_confidence_floor=0.5,
        min_entity_length=3,
        table_to_sentences=True,
        master_data=bundle_a.master_data,
        preprocessors=bundle_a.preprocessors,
        connectivity_sieve=bundle_a.connectivity_sieve,
    )

    assert canonical_bytes(bundle_a) == canonical_bytes(bundle_b)
    assert sha256_hex(bundle_a) == sha256_hex(bundle_b)


def test_bundle_hash_changes_on_content_change() -> None:
    """Changing a keyword must change the hash."""
    bundle_a = _make_test_bundle()

    # Change one keyword
    modified_subtype = EntitySubtype(
        name="COMPANY",
        semantic_definition="A named business entity.",
        keywords=("company", "corporation", "firm", "enterprise"),  # added one
        stoplist=("management",),
        positive_examples=("A publicly traded corporation.",),
        negative_examples=("The stock market experienced a downturn.",),
        spacy_ner_map={"ORG": 0.3},
        require_proper_modifier=True,
    )
    modified_type = EntityType(
        name="ORG",
        semantic_definition="Companies, agencies, institutions.",
        color="#5ED68A",
        subtypes=(modified_subtype,),
        spacy_ner_map={"ORG": 0.6},
    )
    bundle_b = bundle_a.model_copy(update={"types": (modified_type, bundle_a.types[1])})

    assert sha256_hex(bundle_a) != sha256_hex(bundle_b)


def test_entity_subtype_fields() -> None:
    """EntitySubtype captures all domain-relevant fields."""
    sub = EntitySubtype(
        name="TEST",
        semantic_definition="A test entity.",
        keywords=("test",),
        stoplist=("noise",),
        blocklist=("block",),
        positive_examples=("This is a test.",),
        negative_examples=("This is not.",),
        spacy_ner_map={"ORG": 0.3},
        require_proper_modifier=True,
    )
    assert sub.name == "TEST"
    assert sub.require_proper_modifier is True
    assert "test" in sub.keywords


def test_relationship_pattern_fields() -> None:
    """RelationshipPattern captures all domain-relevant fields."""
    rp = RelationshipPattern(
        name="develops",
        semantic_definition="Company develops a drug.",
        source_entity_types=("COMPANY",),
        target_entity_types=("DRUG",),
        anchor_keywords=AnchorKeywords(keywords=("develops",)),
        equivalents=("manufactures",),
        positive_examples=("Pfizer develops the vaccine.",),
        negative_examples=("The trial enrolled patients.",),
        extraction_hints=ExtractionHints(subject_coreference=True),
    )
    assert rp.name == "develops"
    assert "COMPANY" in rp.source_entity_types
    assert rp.extraction_hints is not None
    assert rp.extraction_hints.subject_coreference is True
