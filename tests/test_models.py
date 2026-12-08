"""Tests for kgspin_interface.models — domain-model contracts.

Round-trip serialization for every public type plus invariant tests
for the closed task vocabulary.
"""

from __future__ import annotations

import pytest
from pydantic import ValidationError

from kgspin_interface.models import (
    CoreferenceResolutionOutput,
    DomainModelDescriptor,
    EntityRecognitionOutput,
    RelationExtractionOutput,
    ResolvedModelRef,
    SpanRef,
    SpanSegmentationOutput,
    TypeClassificationOutput,
)


def test_domain_model_descriptor_round_trip() -> None:
    descriptor = DomainModelDescriptor(
        domain="financial",
        task="entity-recognition",
        version="v0.2.1",
        uri="model://financial/entity-recognition/v0.2.1",
        input_span_max_tokens=512,
        base_protocol_version="0.8.1",
        weight_signature="sig:abc123",
    )
    rehydrated = DomainModelDescriptor(**descriptor.model_dump())
    assert rehydrated == descriptor


def test_domain_model_descriptor_rejects_unknown_task() -> None:
    with pytest.raises(ValidationError):
        DomainModelDescriptor(
            domain="financial",
            task="not-a-real-task",  # type: ignore[arg-type]
            version="v0.1.0",
            uri="model://financial/not-a-real-task/v0.1.0",
            input_span_max_tokens=64,
            base_protocol_version="0.8.1",
            weight_signature="sig:x",
        )


def test_domain_model_descriptor_input_span_bounds() -> None:
    # Below floor
    with pytest.raises(ValidationError):
        DomainModelDescriptor(
            domain="financial",
            task="entity-recognition",
            version="v0.1.0",
            uri="model://financial/entity-recognition/v0.1.0",
            input_span_max_tokens=32,  # < 64
            base_protocol_version="0.8.1",
            weight_signature="sig:x",
        )
    # Above ceiling
    with pytest.raises(ValidationError):
        DomainModelDescriptor(
            domain="financial",
            task="entity-recognition",
            version="v0.1.0",
            uri="model://financial/entity-recognition/v0.1.0",
            input_span_max_tokens=16384,  # > 8192
            base_protocol_version="0.8.1",
            weight_signature="sig:x",
        )


def test_entity_recognition_output_round_trip() -> None:
    output = EntityRecognitionOutput(
        span_text="Acme Corp",
        char_offset=10,
        char_len=9,
        type_scores={"COMPANY": 0.83, "PERSON": 0.04},
        confidence=0.91,
    )
    rehydrated = EntityRecognitionOutput(**output.model_dump())
    assert rehydrated == output


def test_entity_recognition_output_confidence_unit_interval() -> None:
    with pytest.raises(ValidationError):
        EntityRecognitionOutput(
            span_text="Acme",
            char_offset=0,
            char_len=4,
            type_scores={"COMPANY": 1.0},
            confidence=1.5,  # out of unit interval
        )


def test_entity_recognition_output_char_offset_non_negative() -> None:
    with pytest.raises(ValidationError):
        EntityRecognitionOutput(
            span_text="Acme",
            char_offset=-1,
            char_len=4,
            type_scores={"COMPANY": 1.0},
            confidence=0.9,
        )


def test_entity_recognition_output_char_len_at_least_one() -> None:
    with pytest.raises(ValidationError):
        EntityRecognitionOutput(
            span_text="",
            char_offset=0,
            char_len=0,
            type_scores={},
            confidence=0.0,
        )


def test_relation_extraction_output_round_trip() -> None:
    subject = SpanRef(span_text="Acme", char_offset=0, char_len=4)
    obj = SpanRef(span_text="Globex", char_offset=20, char_len=6)
    output = RelationExtractionOutput(
        subject_span=subject,
        object_span=obj,
        relation_scores={"acquires": 0.7, "partners_with": 0.2},
        confidence=0.65,
    )
    rehydrated = RelationExtractionOutput(**output.model_dump())
    assert rehydrated == output


def test_type_classification_output_round_trip() -> None:
    span = SpanRef(span_text="Acme", char_offset=0, char_len=4)
    output = TypeClassificationOutput(
        entity_span=span,
        parent_type="COMPANY",
        subtype_scores={"PUBLIC_COMPANY": 0.6, "PRIVATE_COMPANY": 0.4},
        confidence=0.6,
    )
    rehydrated = TypeClassificationOutput(**output.model_dump())
    assert rehydrated == output


def test_coreference_resolution_output_round_trip() -> None:
    mention = SpanRef(span_text="it", char_offset=50, char_len=2)
    antecedent = SpanRef(span_text="Acme", char_offset=0, char_len=4)
    output = CoreferenceResolutionOutput(
        mention_span=mention,
        antecedent_span=antecedent,
        coreference_score=0.88,
    )
    rehydrated = CoreferenceResolutionOutput(**output.model_dump())
    assert rehydrated == output


def test_coreference_resolution_singleton_mention() -> None:
    mention = SpanRef(span_text="John", char_offset=0, char_len=4)
    output = CoreferenceResolutionOutput(
        mention_span=mention,
        antecedent_span=None,
        coreference_score=0.0,
    )
    assert output.antecedent_span is None


def test_span_segmentation_output_empty_default() -> None:
    output = SpanSegmentationOutput(segmentation_score=0.5)
    assert output.proposed_spans == ()


def test_span_segmentation_output_round_trip() -> None:
    spans = (
        SpanRef(span_text="Acme", char_offset=0, char_len=4),
        SpanRef(span_text="Globex", char_offset=20, char_len=6),
    )
    output = SpanSegmentationOutput(proposed_spans=spans, segmentation_score=0.7)
    rehydrated = SpanSegmentationOutput(**output.model_dump())
    assert rehydrated == output


def test_resolved_model_ref_round_trip() -> None:
    ref = ResolvedModelRef(
        task="entity-recognition",
        uri="model://financial/entity-recognition/v0.2.1",
        weight_hash="sha256:deadbeef",
        training_manifest_uri="manifest://example/financial/v0.2.1",
    )
    rehydrated = ResolvedModelRef(**ref.model_dump())
    assert rehydrated == ref


def test_resolved_model_ref_rejects_unknown_task() -> None:
    with pytest.raises(ValidationError):
        ResolvedModelRef(
            task="not-a-task",  # type: ignore[arg-type]
            uri="x",
            weight_hash="x",
            training_manifest_uri="x",
        )


def test_descriptor_extra_fields_rejected() -> None:
    """frozen + extra='forbid' — shadow fields would silently break
    canonical hashes."""
    with pytest.raises(ValidationError):
        DomainModelDescriptor(
            domain="financial",
            task="entity-recognition",
            version="v0.1.0",
            uri="model://financial/entity-recognition/v0.1.0",
            input_span_max_tokens=64,
            base_protocol_version="0.8.1",
            weight_signature="sig:x",
            shadow_field="should be rejected",  # type: ignore[call-arg]
        )


def test_package_root_re_exports() -> None:
    """The new symbols must round-trip through the package root."""
    from kgspin_interface import (
        CoreferenceResolutionOutput as PkgRootCoref,
    )
    from kgspin_interface import (
        DomainModelDescriptor as PkgRootDescriptor,
    )
    from kgspin_interface import (
        EntityRecognitionOutput as PkgRootER,
    )
    from kgspin_interface import (
        ModelTask,
    )
    from kgspin_interface import (
        RelationExtractionOutput as PkgRootRE,
    )
    from kgspin_interface import (
        ResolvedModelRef as PkgRootResolved,
    )
    from kgspin_interface import (
        SpanRef as PkgRootSpan,
    )
    from kgspin_interface import (
        SpanSegmentationOutput as PkgRootSegment,
    )
    from kgspin_interface import (
        TypeClassificationOutput as PkgRootType,
    )

    assert PkgRootDescriptor is DomainModelDescriptor
    assert PkgRootER is EntityRecognitionOutput
    assert PkgRootRE is RelationExtractionOutput
    assert PkgRootType is TypeClassificationOutput
    assert PkgRootCoref is CoreferenceResolutionOutput
    assert PkgRootSegment is SpanSegmentationOutput
    assert PkgRootSpan is SpanRef
    assert PkgRootResolved is ResolvedModelRef
    # ModelTask is a typing.Literal — assert it has the 5 expected members.
    from typing import get_args
    assert set(get_args(ModelTask)) == {
        "entity-recognition",
        "relation-extraction",
        "type-classification",
        "coreference-resolution",
        "span-segmentation",
    }
