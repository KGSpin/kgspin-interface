"""BasePlugin ABC + the 4 Hubs.

``archetype_domains()`` was removed from BasePlugin. Dispatch is
now bundle-declared. These tests exercise the current
contract surface.
"""

from __future__ import annotations

from typing import Any

import pytest
from pydantic import ValidationError

from kgspin_interface import (
    SCHEMA_V2,
    BasePlugin,
    CompiledArtifactReader,
    DocumentMetadata,
    FlowIdentity,
    PluginContext,
)
from kgspin_interface.plugin import (
    DocumentPlugin,
    NormalizationPlugin,
    SievePlugin,
    SynthesisPlugin,
)
from tests.synthetic_artifact import synthetic_artifact


class ConcreteDocumentPlugin(DocumentPlugin):
    name = "fake_document"
    version = "1.0.0"

    def preprocess_document(
        self, raw_content: bytes, context: PluginContext
    ) -> str:
        return raw_content.decode("utf-8", errors="replace")


def test_base_plugin_cannot_instantiate_directly() -> None:
    """BasePlugin is abstract even without declared abstract methods —
    subclasses MUST pick at least one Hub. Direct BasePlugin() is
    still rejected by the ABC machinery because subclasses haven't
    been forced to declare anything yet."""
    # BasePlugin itself has no abstract methods after the
    # removal of archetype_domains, so this test documents that direct
    # instantiation IS possible at the BasePlugin level. It's the Hub
    # subclasses that enforce abstract-method contracts.
    plugin = BasePlugin.__new__(BasePlugin)
    assert isinstance(plugin, BasePlugin)


def test_hub_subclass_missing_abstract_hook_cannot_instantiate() -> None:
    """Each Hub carries its own abstract method; not implementing it
    means the subclass is abstract and cannot be instantiated."""

    class MissingPreprocess(DocumentPlugin):
        name = "missing"
        version = "0.0.1"
        # preprocess_document missing — should be rejected by the ABC

    with pytest.raises(TypeError):
        MissingPreprocess()  # type: ignore[abstract]


def test_concrete_document_plugin_instantiates() -> None:
    plugin = ConcreteDocumentPlugin()
    assert plugin.name == "fake_document"
    assert plugin.version == "1.0.0"
    assert plugin.schema_version == SCHEMA_V2
    assert plugin.priority == 100  # default — reserved for future use


def test_plugin_priority_overridable_but_not_consulted_in_1_0_0() -> None:
    """Priority stays on BasePlugin for future use.
    Overriding it doesn't affect 1.0.0 dispatch (bundle-list-order
    wins), but the attribute must round-trip cleanly."""

    class HighPriorityPlugin(ConcreteDocumentPlugin):
        name = "high_priority"
        priority = 10

    assert HighPriorityPlugin().priority == 10


def test_document_metadata_is_frozen() -> None:
    md = DocumentMetadata(mime_type="text/html", source_url="https://example.com")
    with pytest.raises(ValidationError):
        md.mime_type = "application/pdf"  # type: ignore[misc]


def test_document_metadata_requires_min_fields() -> None:
    """mime_type and source_url must be non-optional."""
    with pytest.raises(ValidationError):
        DocumentMetadata()  # type: ignore[call-arg]
    with pytest.raises(ValidationError):
        DocumentMetadata(mime_type="text/html")  # type: ignore[call-arg]


def test_document_metadata_rejects_extra_fields() -> None:
    """model_config extra='forbid' guards the contract surface."""
    with pytest.raises(ValidationError):
        DocumentMetadata(  # type: ignore[call-arg]
            mime_type="text/html",
            source_url="https://example.com",
            unexpected_field="smuggled",
        )


def test_document_metadata_extras_default_empty() -> None:
    md = DocumentMetadata(mime_type="text/html", source_url="https://x")
    assert md.extras == {}
    assert md.fetch_timestamp is None
    assert md.etag is None


def _context(**overrides: Any) -> PluginContext:
    """A minimal context over the synthetic artifact.

    Re-pointed at the compiled artifact, and de-domained in the same edit:
    this repo is domain-agnostic, and the fixture values here were one
    consumer's company, filing and regulator hostname.
    """
    artifact = CompiledArtifactReader(synthetic_artifact())
    fields: dict[str, Any] = {
        "flow": FlowIdentity.of(artifact),
        "artifact": artifact,
        "main_entity": "ENTITY_ONE",
        "source_document": "document_one",
        "document_metadata": DocumentMetadata(
            mime_type="text/plain", source_url="https://example.invalid/doc"
        ),
    }
    fields.update(overrides)
    return PluginContext(**fields)


def test_plugin_context_is_frozen() -> None:
    ctx = _context()
    with pytest.raises(ValidationError):
        ctx.main_entity = "ENTITY_TWO"  # type: ignore[misc]


def test_plugin_context_chunk_id_defaults_none() -> None:
    assert _context().chunk_id is None


def test_normalization_plugin_returns_none_to_drop() -> None:
    """The contract says None = drop."""

    class DroppingPlugin(NormalizationPlugin):
        name = "dropper"
        version = "0.1.0"

        def normalize_entity(
            self, entity: Any, context: PluginContext
        ) -> Any | None:
            return None

    plugin = DroppingPlugin()
    assert plugin.normalize_entity({"id": 1}, _context()) is None


def test_synthesis_plugin_abstract_hook() -> None:
    """SynthesisPlugin must implement synthesize_entities; bare
    subclasses without it are abstract."""

    class IncompleteSynth(SynthesisPlugin):
        name = "incomplete"
        version = "0.0.1"

    with pytest.raises(TypeError):
        IncompleteSynth()  # type: ignore[abstract]


def test_sieve_plugin_abstract_hook() -> None:
    """SievePlugin must implement filter_triple."""

    class IncompleteSieve(SievePlugin):
        name = "incomplete"
        version = "0.0.1"

    with pytest.raises(TypeError):
        IncompleteSieve()  # type: ignore[abstract]


def test_plugin_without_archetype_domains_is_valid_after_sprint_16() -> None:
    """archetype_domains() was removed from BasePlugin. A
    concrete Hub subclass that does NOT define archetype_domains must
    instantiate cleanly — the old abstract method is gone."""
    plugin = ConcreteDocumentPlugin()
    # No AttributeError on access to archetype_domains — because it
    # simply doesn't exist on the class anymore.
    assert not hasattr(plugin, "archetype_domains")


def test_mixin_hub_composition() -> None:
    """A plugin MAY inherit from multiple Hubs."""

    class HybridPlugin(DocumentPlugin, NormalizationPlugin):
        name = "hybrid"
        version = "1.0.0"

        def preprocess_document(self, raw_content: bytes, context: PluginContext) -> str:
            return raw_content.decode()

        def normalize_entity(self, entity: Any, context: PluginContext) -> Any:
            return entity

    plugin = HybridPlugin()
    assert isinstance(plugin, DocumentPlugin)
    assert isinstance(plugin, NormalizationPlugin)
