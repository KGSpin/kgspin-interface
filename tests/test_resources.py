"""resources.py: envelope + pointer union + kind metadata."""

from __future__ import annotations

from datetime import UTC, datetime

import pytest
from pydantic import TypeAdapter, ValidationError

from kgspin_interface.resources import (
    BundleCompiledMetadata,
    BundleSourceYamlMetadata,
    CorpusDocumentMetadata,
    CustomPointer,
    FetcherMetadata,
    FilePointer,
    HttpsPointer,
    InvocationSpec,
    PipelineConfigMetadata,
    PluginMetadata,
    Pointer,
    PromptTemplateMetadata,
    Provenance,
    Resource,
    ResourceKind,
    ResourceStatus,
    S3Pointer,
    derive_default_fetcher_pointer,
)


def _now() -> datetime:
    return datetime(2026, 4, 16, 14, 30, 0, tzinfo=UTC)


def _provenance() -> Provenance:
    return Provenance(registered_at=_now(), registered_by="test-actor")


# --- Pointer discriminator ---


POINTER_ADAPTER: TypeAdapter[Pointer] = TypeAdapter(Pointer)


def test_file_pointer_round_trip_via_union() -> None:
    p = POINTER_ADAPTER.validate_python({"type": "file", "value": "/tmp/x"})
    assert isinstance(p, FilePointer)
    assert p.value == "/tmp/x"


def test_https_pointer_round_trip_via_union() -> None:
    p = POINTER_ADAPTER.validate_python(
        {"type": "https", "value": "https://sec.gov/foo"}
    )
    assert isinstance(p, HttpsPointer)


def test_s3_pointer_round_trip_via_union() -> None:
    p = POINTER_ADAPTER.validate_python(
        {"type": "s3", "value": "s3://bucket/key"}
    )
    assert isinstance(p, S3Pointer)


def test_custom_pointer_round_trip_via_union() -> None:
    p = POINTER_ADAPTER.validate_python(
        {"type": "custom", "scheme": "gs", "value": "gs://bucket/key"}
    )
    assert isinstance(p, CustomPointer)
    assert p.scheme == "gs"


def test_pointer_discriminator_rejects_unknown_type() -> None:
    with pytest.raises(ValidationError):
        POINTER_ADAPTER.validate_python({"type": "ftp", "value": "ftp://x"})


def test_pointer_is_frozen() -> None:
    p = FilePointer(value="/tmp/x")
    with pytest.raises(ValidationError):
        p.value = "/tmp/y"  # type: ignore[misc]


# --- Resource envelope ---


def test_resource_accepts_corpus_document_metadata_dict() -> None:
    r = Resource(
        id="corpus:financial:sec:abc",
        kind=ResourceKind.CORPUS_DOCUMENT,
        pointer=FilePointer(value="/corpus/financial/sec/ACME/raw.html"),
        metadata={"domain": "financial", "source": "sec"},
        provenance=_provenance(),
    )
    assert r.kind == ResourceKind.CORPUS_DOCUMENT
    assert r.status == ResourceStatus.DRAFT


def test_resource_rejects_extra_top_level_fields() -> None:
    with pytest.raises(ValidationError):
        Resource(  # type: ignore[call-arg]
            id="x",
            kind=ResourceKind.CORPUS_DOCUMENT,
            pointer=FilePointer(value="/x"),
            metadata={},
            provenance=_provenance(),
            smuggled="nope",
        )


# --- Pointer-required validator ---


def test_resource_pointer_required_for_corpus_document() -> None:
    with pytest.raises(ValidationError) as exc_info:
        Resource(
            id="corpus:x:y:z",
            kind=ResourceKind.CORPUS_DOCUMENT,
            pointer=None,
            metadata={},
            provenance=_provenance(),
        )
    assert "requires a non-None pointer" in str(exc_info.value)


def test_resource_pointer_required_for_bundle_compiled() -> None:
    with pytest.raises(ValidationError):
        Resource(
            id="bundle_compiled:x:y",
            kind=ResourceKind.BUNDLE_COMPILED,
            pointer=None,
            metadata={},
            provenance=_provenance(),
        )


def test_resource_pointer_optional_for_tuning_run() -> None:
    # tuning_run is the single exception — accepts pointer=None
    r = Resource(
        id="run:abc",
        kind=ResourceKind.TUNING_RUN,
        pointer=None,
        metadata={},
        provenance=_provenance(),
    )
    assert r.pointer is None


# --- M-2 (0.19.0): validate_assignment ---


def test_resource_kind_reassignment_bypass_is_dead() -> None:
    """The verified M-2 bypass: construct a pointer-less tuning_run,
    then reassign `kind` — pre-fix this silently produced a
    pointer-less PLUGIN envelope the rest of the fleet assumes is
    impossible. `kind` is now a frozen field: the assignment is
    rejected outright, before any mutation lands."""
    r = Resource(
        id="run:abc",
        kind=ResourceKind.TUNING_RUN,
        pointer=None,
        metadata={},
        provenance=_provenance(),
    )
    with pytest.raises(ValidationError) as exc_info:
        r.kind = ResourceKind.PLUGIN
    assert "frozen" in str(exc_info.value).lower()
    # The failed assignment must not have taken effect.
    assert r.kind == ResourceKind.TUNING_RUN


def test_resource_pointer_none_reassignment_raises() -> None:
    """The mirror bypass: nulling `pointer` on a non-tuning-run
    resource must raise, not silently violate the invariant.

    NOTE (pydantic 2.x limitation): with validate_assignment the
    after-model-validator runs AFTER the field value is applied, so on
    failure the instance is left mutated. The contract guarantee here
    is fail-LOUD — the mutation can no longer succeed silently; a
    caller that swallows the ValidationError and keeps using the
    instance is on its own (same posture as any post-exception
    object)."""
    r = Resource(
        id="corpus:x:y:z",
        kind=ResourceKind.CORPUS_DOCUMENT,
        pointer=FilePointer(value="/data/x.txt"),
        metadata={},
        provenance=_provenance(),
    )
    with pytest.raises(ValidationError) as exc_info:
        r.pointer = None
    assert "requires a non-None pointer" in str(exc_info.value)


def test_resource_status_mutation_still_works() -> None:
    """Admin's sanctioned mutation path — flipping `status` in place —
    must keep working (the reason Resource is not frozen)."""
    r = Resource(
        id="run:abc",
        kind=ResourceKind.TUNING_RUN,
        pointer=None,
        metadata={},
        provenance=_provenance(),
    )
    r.status = ResourceStatus.ACTIVE
    assert r.status == ResourceStatus.ACTIVE
    r.status = ResourceStatus.DEPRECATED
    assert r.status == ResourceStatus.DEPRECATED


def test_resource_assignment_still_rejects_wrong_types() -> None:
    """validate_assignment also re-runs FIELD validation on
    assignment — a junk status string is rejected."""
    r = Resource(
        id="run:abc",
        kind=ResourceKind.TUNING_RUN,
        pointer=None,
        metadata={},
        provenance=_provenance(),
    )
    with pytest.raises(ValidationError):
        r.status = "not-a-status"  # type: ignore[assignment]


# --- Kind-specific metadata models ---


def test_corpus_document_metadata_frozen_and_extra_forbid() -> None:
    m = CorpusDocumentMetadata(
        domain="financial",
        source="sec",
        identifier={"ticker": "ACME"},
        fetch_timestamp=_now(),
    )
    with pytest.raises(ValidationError):
        m.domain = "clinical"  # type: ignore[misc]
    with pytest.raises(ValidationError):
        CorpusDocumentMetadata(  # type: ignore[call-arg]
            domain="financial",
            source="sec",
            identifier={},
            fetch_timestamp=_now(),
            smuggled="nope",
        )


def test_corpus_document_metadata_safe_for_export_excludes_source_extras() -> None:
    safe = CorpusDocumentMetadata.safe_for_export_fields()
    assert "source_extras" not in safe
    assert "identifier" in safe


def test_bundle_compiled_metadata_fields() -> None:
    m = BundleCompiledMetadata(
        domain="financial",
        bundle_schema_version="2.0",
        bundle_hash="a" * 64,
        compiled_at=_now(),
        compiler="kgspin-core@1.5.3",
    )
    assert m.bundle_schema_version == "2.0"
    # all fields are safe for export
    assert "bundle_hash" in BundleCompiledMetadata.safe_for_export_fields()


def test_bundle_source_yaml_metadata_fields() -> None:
    m = BundleSourceYamlMetadata(
        domain="financial",
        bundle_yaml_hash="b" * 64,
    )
    assert m.bundle_yaml_hash == "b" * 64


# --- InvocationSpec (Deviation 1) ---


def test_invocation_spec_accepts_all_five_base_types() -> None:
    for base in (
        "DocumentFetcher",
        "DocumentPlugin",
        "NormalizationPlugin",
        "SynthesisPlugin",
        "SievePlugin",
    ):
        spec = InvocationSpec(
            fetcher_id="fetcher:x",
            contract_version="1.0",
            base_type=base,
        )
        assert spec.base_type == base


def test_invocation_spec_rejects_unknown_base_type() -> None:
    with pytest.raises(ValidationError):
        InvocationSpec(
            fetcher_id="fetcher:x",
            contract_version="1.0",
            base_type="UnknownHub",
        )


def test_fetcher_metadata_wraps_invocation_spec() -> None:
    m = FetcherMetadata(
        spec=InvocationSpec(
            fetcher_id="fetcher:edgar",
            contract_version="1.0",
            base_type="DocumentFetcher",
            module_path="example_app.fetchers.edgar:Edgar",
        ),
        capabilities=("edgar", "10-k"),
        owner="demo-team",
    )
    assert m.spec.base_type == "DocumentFetcher"


def test_plugin_metadata_uses_invocation_spec_for_hubs() -> None:
    m = PluginMetadata(
        spec=InvocationSpec(
            fetcher_id="plugin:ixbrl_strip",
            contract_version="1.0",
            base_type="DocumentPlugin",
            module_path="example_app.plugins.ixbrl:IxbrlStrip",
        ),
        hubs=("document",),
        priority=100,
        schema_version="2.0",
    )
    assert m.hubs == ("document",)
    assert m.spec.base_type == "DocumentPlugin"


# --- pipeline_config / prompt_template ResourceKind values + metadata classes ---


def test_resource_kind_pipeline_config_and_prompt_template_present() -> None:
    assert ResourceKind.PIPELINE_CONFIG.value == "pipeline_config"
    assert ResourceKind.PROMPT_TEMPLATE.value == "prompt_template"


def test_pipeline_config_metadata_roundtrip() -> None:
    md = PipelineConfigMetadata(
        name="agentic_flash",
        version="1.0.0",
        schema_version=1,
        description="Fast agentic extraction",
        stages_count=3,
        backends_used=("anthropic", "openai"),
        fusion_policy="union",
    )
    assert md.name == "agentic_flash"
    assert md.fusion_policy == "union"
    # frozen
    with pytest.raises(ValidationError):
        md.name = "changed"  # type: ignore[misc]


def test_pipeline_config_metadata_extra_forbid() -> None:
    with pytest.raises(ValidationError):
        PipelineConfigMetadata(  # type: ignore[call-arg]
            name="x",
            version="1.0.0",
            schema_version=1,
            description="",
            stages_count=1,
            backends_used=(),
            fusion_policy="union",
            smuggled="nope",
        )


def test_pipeline_config_metadata_safe_for_export_covers_all_fields() -> None:
    safe = PipelineConfigMetadata.safe_for_export_fields()
    for field in (
        "name",
        "version",
        "schema_version",
        "description",
        "stages_count",
        "backends_used",
        "fusion_policy",
    ):
        assert field in safe


def test_prompt_template_metadata_roundtrip() -> None:
    md = PromptTemplateMetadata(
        name="h_module_v1",
        version="1.0.0",
        template_hash="a" * 64,
        description="H-Module primary prompt",
        intended_for=("agentic_analyst", "agentic_flash"),
    )
    assert md.name == "h_module_v1"
    assert md.template_hash == "a" * 64


def test_prompt_template_metadata_defaults() -> None:
    md = PromptTemplateMetadata(
        name="h_module_v1",
        version="1.0.0",
        template_hash="a" * 64,
    )
    assert md.description == ""
    assert md.intended_for == ()


def test_resource_envelope_accepts_pipeline_config_kind() -> None:
    r = Resource(
        id="pipeline_config:agentic_flash:1.0.0",
        kind=ResourceKind.PIPELINE_CONFIG,
        pointer=FilePointer(value="/configs/agentic_flash/1.0.0.yaml"),
        metadata={"name": "agentic_flash", "version": "1.0.0"},
        provenance=_provenance(),
    )
    assert r.kind == ResourceKind.PIPELINE_CONFIG


def test_resource_envelope_accepts_prompt_template_kind() -> None:
    r = Resource(
        id="prompt_template:h_module_v1:1.0.0",
        kind=ResourceKind.PROMPT_TEMPLATE,
        pointer=FilePointer(value="/templates/h_module_v1/1.0.0.txt"),
        metadata={"name": "h_module_v1", "version": "1.0.0"},
        provenance=_provenance(),
    )
    assert r.kind == ResourceKind.PROMPT_TEMPLATE


def test_resource_envelope_requires_pointer_for_pipeline_config() -> None:
    """The pointer-required validator extends to new kinds — pipeline_config
    requires a pointer (the YAML bytes live there)."""
    with pytest.raises(ValidationError):
        Resource(
            id="pipeline_config:x:1.0.0",
            kind=ResourceKind.PIPELINE_CONFIG,
            pointer=None,
            metadata={},
            provenance=_provenance(),
        )


# --- derive_default_fetcher_pointer ---


def test_derive_default_fetcher_pointer_module_path_precedence() -> None:
    """When all three handles are populated, `module_path` wins — matches
    admin's launcher precedence (in-process Python path preferred)."""
    spec = InvocationSpec(
        fetcher_id="demo.edgar",
        contract_version="1.0",
        base_type="DocumentFetcher",
        module_path="example_app.fetchers.edgar:Edgar",
        image="ghcr.io/org/edgar:v1",
        binary_name="edgar-cli",
    )
    pointer = derive_default_fetcher_pointer(spec)
    assert isinstance(pointer, CustomPointer)
    assert pointer.scheme == "python-module"
    assert pointer.value == "example_app.fetchers.edgar:Edgar"


def test_derive_default_fetcher_pointer_image_when_no_module_path() -> None:
    """With only `image` set, the helper emits an `oci-image` scheme."""
    spec = InvocationSpec(
        fetcher_id="demo.containerized",
        contract_version="1.0",
        base_type="DocumentFetcher",
        image="ghcr.io/org/edgar:v1",
    )
    pointer = derive_default_fetcher_pointer(spec)
    assert isinstance(pointer, CustomPointer)
    assert pointer.scheme == "oci-image"
    assert pointer.value == "ghcr.io/org/edgar:v1"


def test_derive_default_fetcher_pointer_binary_name_when_no_other() -> None:
    """With only `binary_name` set, the helper emits a `stdio-binary`
    scheme — reserved for the future stdio-subprocess invocation contract."""
    spec = InvocationSpec(
        fetcher_id="demo.subprocess",
        contract_version="1.0",
        base_type="DocumentFetcher",
        binary_name="edgar-cli",
    )
    pointer = derive_default_fetcher_pointer(spec)
    assert isinstance(pointer, CustomPointer)
    assert pointer.scheme == "stdio-binary"
    assert pointer.value == "edgar-cli"


def test_derive_default_fetcher_pointer_raises_on_empty_spec() -> None:
    """When none of the three handles are set, raises `ValueError` whose
    message names ALL three field names so the caller knows which knob to
    populate without re-reading the docstring."""
    spec = InvocationSpec(
        fetcher_id="demo.empty",
        contract_version="1.0",
        base_type="DocumentFetcher",
    )
    with pytest.raises(ValueError) as excinfo:
        derive_default_fetcher_pointer(spec)
    msg = str(excinfo.value)
    assert "module_path" in msg
    assert "image" in msg
    assert "binary_name" in msg
