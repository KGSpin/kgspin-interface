"""Plugins receive the compiled artifact, and a dead field fails the load.

0.42.0.

The end-to-end case at the foot of this module is the one that matters: a real
``SievePlugin`` reads real tunables off a real (synthetic) compiled artifact and
its decisions change with the artifact's declarations. Before the cutover the
plugin could not have done that at all — ``PluginContext`` carried two flattened
strings, and the levers it would have wanted lived on a mirror of an engine
dataclass that no artifact ever carried.
"""

from __future__ import annotations

import pickle
from typing import Any

import pytest
from pydantic import ValidationError

from kgspin_interface.bundle import (
    NATIVE_TUNABLE_NAMES,
    CompiledArtifactReader,
)
from kgspin_interface.exceptions import (
    ProtocolMismatchError,
    UndeclaredContractFieldError,
)
from kgspin_interface.plugin import (
    BasePlugin,
    DocumentMetadata,
    FlowIdentity,
    PluginContext,
    SievePlugin,
    assert_plugin_contract,
)
from kgspin_interface.version import SCHEMA_V2
from tests.synthetic_artifact import synthetic_artifact


@pytest.fixture
def artifact() -> CompiledArtifactReader:
    return CompiledArtifactReader(synthetic_artifact())


@pytest.fixture
def context(artifact) -> PluginContext:
    return PluginContext(
        flow=FlowIdentity.of(artifact),
        artifact=artifact,
        main_entity="ENTITY_ONE",
        source_document="document_one",
        document_metadata=DocumentMetadata(
            mime_type="text/plain", source_url="https://example.invalid/doc"
        ),
    )


# --- the flow identity -----------------------------------------------------


def test_flow_identity_reads_five_fields_off_the_artifact(artifact) -> None:
    """Fewer than five cannot answer "was this run the same as that one"."""
    flow = FlowIdentity.of(artifact)
    assert flow.domain == "synthetic"
    assert flow.domain_version == "0.0.0"
    assert flow.schema_version == "6.3.3"
    assert flow.digest == artifact.digest
    assert flow.linguistic_pack == "synthetic-pack@0.0.0"


def test_flow_identity_is_frozen_and_closed(artifact) -> None:
    flow = FlowIdentity.of(artifact)
    with pytest.raises(ValidationError):
        flow.domain = "other"  # type: ignore[misc]
    with pytest.raises(ValidationError):
        FlowIdentity(**{**flow.model_dump(), "bundle_domain": "other"})


def test_flow_identity_survives_a_pickle_round_trip(artifact) -> None:
    """It travels to worker processes with the extraction it identifies."""
    flow = FlowIdentity.of(artifact)
    assert pickle.loads(pickle.dumps(flow)) == flow


# --- the context -----------------------------------------------------------


def test_context_carries_the_compiled_artifact(context, artifact) -> None:
    assert context.compiled_artifact is artifact
    assert context.compiled_artifact.relation_kind["rel_two"] == "cross_hub"


def test_context_is_frozen(context) -> None:
    with pytest.raises(ValidationError):
        context.main_entity = "ENTITY_TWO"  # type: ignore[misc]


def test_context_rejects_the_retired_flattened_fields(artifact) -> None:
    """``bundle_version`` / ``bundle_domain`` are gone, not deprecated. A
    caller still passing them is told so rather than having them ignored."""
    with pytest.raises(ValidationError) as exc:
        PluginContext(
            bundle_version="0.0.0",
            bundle_domain="synthetic",
            main_entity="ENTITY_ONE",
            source_document="document_one",
            document_metadata=DocumentMetadata(
                mime_type="text/plain", source_url="https://example.invalid/doc"
            ),
        )
    message = str(exc.value)
    assert "bundle_version" in message and "bundle_domain" in message


def test_context_chunk_id_defaults_none(context) -> None:
    assert context.chunk_id is None


# --- the load-time gate ----------------------------------------------------


class _Reads(BasePlugin):
    name = "reads-declared-tunables"
    version = "1.0.0"
    reads = ("relationship_precision", "entity_anchors")


class _ReadsNothing(BasePlugin):
    name = "reads-nothing"
    version = "1.0.0"


class _ReadsDead(BasePlugin):
    """Written against the pre-cutover contract."""

    name = "reads-dead-fields"
    version = "1.0.0"
    reads = ("gazetteer_source", "entity_anchors", "honorifics_extension")


class _WrongSchema(BasePlugin):
    name = "wrong-schema"
    version = "1.0.0"
    schema_version = "0.0.0-not-a-contract"


def test_a_plugin_reading_declared_tunables_loads() -> None:
    assert_plugin_contract(_Reads)
    assert_plugin_contract(_Reads())


def test_a_plugin_reading_nothing_loads() -> None:
    """A document preprocessor that only looks at bytes and mime type is not
    required to invent a declaration."""
    assert_plugin_contract(_ReadsNothing)


def test_a_plugin_reading_a_dead_field_fails_the_load_naming_it() -> None:
    """AC-2. The name is the whole product of the failure: an author who is
    told which field died can act in one edit."""
    with pytest.raises(UndeclaredContractFieldError) as exc:
        assert_plugin_contract(_ReadsDead)
    error = exc.value
    assert error.fields == ("gazetteer_source", "honorifics_extension")
    assert error.plugin == "reads-dead-fields"
    assert error.schema_version == "6.3.3"
    message = str(error)
    assert "gazetteer_source" in message
    assert "honorifics_extension" in message
    # The field it CAN read is not reported as a problem.
    assert "'entity_anchors'" not in message.split("Declared tunables")[0]


def test_the_refusal_lists_every_offender_not_just_the_first() -> None:
    """One load-and-fix cycle per plugin, not one per dead field."""
    with pytest.raises(UndeclaredContractFieldError) as exc:
        assert_plugin_contract(_ReadsDead)
    assert len(exc.value.fields) == 2


def test_the_refusal_offers_no_replacement_name() -> None:
    """No rename table. A guessed rename that lands on the wrong
    field is the silent-wrong-default failure again, wearing a helpful face."""
    with pytest.raises(UndeclaredContractFieldError) as exc:
        assert_plugin_contract(_ReadsDead)
    message = str(exc.value)
    assert "renamed" not in message.lower()
    assert "instead" not in message.lower()


def test_the_refusal_names_the_contract_so_the_author_can_fix_it() -> None:
    with pytest.raises(UndeclaredContractFieldError) as exc:
        assert_plugin_contract(_ReadsDead)
    for name in NATIVE_TUNABLE_NAMES:
        assert name in str(exc.value)


def test_a_wrong_contract_version_still_fails_first() -> None:
    """The long-standing V8 gate is unchanged and is checked before reads —
    a plugin built against another contract version cannot have its read
    declarations meaningfully judged."""
    with pytest.raises(ProtocolMismatchError):
        assert_plugin_contract(_WrongSchema)


def test_a_conforming_plugin_declares_the_current_schema_version() -> None:
    assert _Reads.schema_version == SCHEMA_V2


# --- end to end ------------------------------------------------------------


class _GenericEndpointSieve(SievePlugin):
    """A real sieve driven entirely by the artifact's own declarations.

    Reads two tunables and nothing else: which predicates arm the generic-
    endpoint sieve, and the lexicon each one refuses. Carrying a lexicon of its
    own would make it a domain-bearing plugin, which is the thing the schema
    moved this content into the domain to prevent.
    """

    name = "generic-endpoint-sieve"
    version = "1.0.0"
    reads = ("relationship_precision", "predicate_exclusions")

    def filter_triple(
        self, subject: Any, predicate: str, obj: Any, context: PluginContext
    ) -> bool:
        levers = context.compiled_artifact.relationship_precision.get(predicate, {})
        sieve = levers.get("generic_endpoint_sieve") or {}
        if sieve.get("enabled") != "enabled":
            return True
        lexicon = {t.lower() for t in sieve.get("generic_noun_lexicon") or ()}
        return str(obj).lower() not in lexicon


def test_a_plugin_runs_end_to_end_against_a_compiled_artifact(context) -> None:
    """AC-3, committed half: load the plugin, then run it, and see its
    decisions follow the artifact's declarations."""
    plugin = _GenericEndpointSieve()
    assert_plugin_contract(plugin)

    # rel_one arms the sieve and declares the lexicon: a generic endpoint drops.
    assert plugin.filter_triple("s", "rel_one", "generic_alpha", context) is False
    # A named endpoint on the same predicate survives.
    assert plugin.filter_triple("s", "rel_one", "ENTITY_TWO", context) is True
    # rel_two does not arm this lever at all: every endpoint survives.
    assert plugin.filter_triple("s", "rel_two", "generic_alpha", context) is True


def test_the_same_plugin_follows_a_different_artifact(artifact) -> None:
    """The plugin holds no domain content, so re-pointing it at another
    artifact changes its behaviour with no plugin edit."""
    data = synthetic_artifact()
    data["relationships"]["rel_one"]["precision"]["generic_endpoint_sieve"] = {
        "enabled": "disabled",
        "generic_noun_lexicon": ["generic_alpha"],
    }
    other = CompiledArtifactReader(data)
    context = PluginContext(
        flow=FlowIdentity.of(other),
        artifact=other,
        main_entity="ENTITY_ONE",
        source_document="document_one",
        document_metadata=DocumentMetadata(
            mime_type="text/plain", source_url="https://example.invalid/doc"
        ),
    )
    assert other.digest != artifact.digest
    assert (
        _GenericEndpointSieve().filter_triple("s", "rel_one", "generic_alpha", context)
        is True
    )
