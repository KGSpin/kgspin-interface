"""Per-hub ABC enforcement.

The V8 plugin model splits `BasePlugin` into four hub ABCs
(`DocumentPlugin`, `NormalizationPlugin`, `SynthesisPlugin`, `SievePlugin`).
Each hub declares its own abstract hook (`preprocess_document`,
`normalize_entity`, `synthesize_entities`, `filter_triple`). We verify
independently that each hub rejects instantiation when its hook is
missing, and accepts instantiation when implemented. This proves the
abstract-method enforcement is hub-specific, not just a single shared gate.

The legacy `archetype_domains()` baseline was removed from
`BasePlugin` — dispatch is now bundle-declared and domain-agnostic
(see `docs/protocols/README.md`). Mock subclasses below therefore
implement only the hub's own abstract hook.
"""

from __future__ import annotations

from typing import Any

import pytest

from kgspin_interface import PluginContext
from kgspin_interface.plugin import (
    DocumentPlugin,
    NormalizationPlugin,
    SievePlugin,
    SynthesisPlugin,
)


def test_document_plugin_rejects_missing_preprocess() -> None:
    class MissingPreprocess(DocumentPlugin):
        name = "missing-preprocess"

    with pytest.raises(TypeError):
        MissingPreprocess()  # type: ignore[abstract]


def test_document_plugin_accepts_complete_subclass() -> None:
    class ConcreteDoc(DocumentPlugin):
        name = "doc"

        def preprocess_document(
            self, raw_content: bytes, context: PluginContext
        ) -> str:
            return raw_content.decode("utf-8", errors="replace")

    assert ConcreteDoc().name == "doc"


def test_normalization_plugin_rejects_missing_normalize() -> None:
    class MissingNormalize(NormalizationPlugin):
        name = "missing-normalize"

    with pytest.raises(TypeError):
        MissingNormalize()  # type: ignore[abstract]


def test_normalization_plugin_accepts_complete_subclass() -> None:
    class ConcreteNorm(NormalizationPlugin):
        name = "norm"

        def normalize_entity(
            self, entity: Any, context: PluginContext
        ) -> Any | None:
            return entity

    assert ConcreteNorm().name == "norm"


def test_synthesis_plugin_rejects_missing_synthesize() -> None:
    class MissingSynthesize(SynthesisPlugin):
        name = "missing-synthesize"

    with pytest.raises(TypeError):
        MissingSynthesize()  # type: ignore[abstract]


def test_synthesis_plugin_accepts_complete_subclass() -> None:
    class ConcreteSynth(SynthesisPlugin):
        name = "synth"

        def synthesize_entities(
            self, candidates: list[Any], context: PluginContext
        ) -> list[Any]:
            return candidates

    assert ConcreteSynth().name == "synth"


def test_sieve_plugin_rejects_missing_filter() -> None:
    class MissingFilter(SievePlugin):
        name = "missing-filter"

    with pytest.raises(TypeError):
        MissingFilter()  # type: ignore[abstract]


def test_sieve_plugin_accepts_complete_subclass() -> None:
    class ConcreteSieve(SievePlugin):
        name = "sieve"

        def filter_triple(
            self,
            subject: Any,
            predicate: str,
            obj: Any,
            context: PluginContext,
        ) -> bool:
            return True

    assert ConcreteSieve().name == "sieve"
