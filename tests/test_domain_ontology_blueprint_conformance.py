"""Backward contract — kgspin-blueprint's emitted bundles against this model.

The forward half (``test_domain_ontology_core_reader_census.py``) proves the
model covers everything kgspin-core READS. This half proves it accepts
everything kgspin-blueprint EMITS, losslessly — the two directions a contract
layer has to satisfy at once.

"Losslessly" is the load-bearing word. A model that validated the block and
silently dropped a key would pass a naive round-trip against itself and still
corrupt every bundle that went through it. So the assertion is against the
SOURCE YAML: parse it, validate it, dump it back, compare. The only
normalization allowed is tuple-vs-list, which is a Python container choice and
not a wire difference (both serialize to a JSON array / YAML sequence).

SKIPPED, not passed, when the sibling checkout is absent.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from kgspin_interface.bundle import Bundle, EntityConstraints
from kgspin_interface.domain_ontology import (
    DOMAIN_ONTOLOGY_SECTIONS,
    DomainOntology,
    SectionDisposition,
)
from kgspin_interface.version import SCHEMA_V2

yaml = pytest.importorskip("yaml")

_BLUEPRINT_FINANCE = (
    Path(__file__).resolve().parent.parent.parent
    / "kgspin-blueprint"
    / "references"
    / "bundles"
    / "domains"
    / "financial"
)

#: The schema-completion revision is the artifact this contract exists to admit:
#: kgspin-blueprint's generator spliced kgspin-core's handoff values into it
#: verbatim, and `extra="forbid"` rejected the result until now.
_COMPLETION_BUNDLE = _BLUEPRINT_FINANCE / "financial-v0.2.4-schema-completion.yaml"


def _lineage_bundles() -> list[Path]:
    """Every finance-lineage bundle carrying a ``domain_ontology`` block."""
    if not _BLUEPRINT_FINANCE.is_dir():
        return []
    out: list[Path] = []
    for path in sorted(_BLUEPRINT_FINANCE.glob("*.yaml")):
        try:
            text = path.read_text(encoding="utf-8")
        except OSError:  # pragma: no cover
            continue
        if "domain_ontology:" in text:
            out.append(path)
    return out


_LINEAGE = _lineage_bundles()

_SKIP_REASON = (
    "SKIPPED: no kgspin-blueprint bundle carrying a domain_ontology block "
    "found. Run from a workspace where kgspin-interface and kgspin-blueprint "
    "are sibling checkouts."
)

pytestmark = pytest.mark.skipif(not _LINEAGE, reason=_SKIP_REASON)


def _normalize(value: Any) -> Any:
    """Tuples to lists, recursively. The ONLY normalization this test allows.

    Deliberately does not sort, coerce case, drop empties or reorder keys — any
    of which would let a real difference through while looking like tidying.
    """
    if isinstance(value, (list, tuple)):
        return [_normalize(item) for item in value]
    if isinstance(value, dict):
        return {key: _normalize(item) for key, item in value.items()}
    return value


def _load(path: Path) -> dict[str, Any]:
    return yaml.safe_load(path.read_text(encoding="utf-8"))


@pytest.mark.parametrize("path", _LINEAGE, ids=lambda p: p.stem)
def test_emitted_ontology_validates(path: Path) -> None:
    """Every emitted block loads through the contract without an override."""
    block = _load(path).get("domain_ontology") or {}
    ontology = DomainOntology.model_validate(block)
    assert ontology.declared_sections(), (
        f"{path.name} carries a domain_ontology block that this contract reads "
        f"as declaring nothing — a validation pass that means nothing."
    )


@pytest.mark.parametrize("path", _LINEAGE, ids=lambda p: p.stem)
def test_emitted_ontology_round_trips_losslessly(path: Path) -> None:
    """Parse → validate → dump reproduces the source block exactly.

    ``by_alias=True`` because the wire keys ``from`` / ``to`` are Python
    keywords and are carried on aliased fields; ``exclude_defaults=True``
    because the contract must not INVENT keys the bundle did not author — an
    empty section materialized on dump would be this repo declaring a domain
    position, in the negative.
    """
    source = _load(path).get("domain_ontology") or {}
    ontology = DomainOntology.model_validate(source)
    dumped = ontology.model_dump(by_alias=True, exclude_defaults=True)
    assert _normalize(dumped) == _normalize(source), (
        f"{path.name}: the domain_ontology block does not survive a round trip "
        f"through kgspin_interface.domain_ontology unchanged. Keys only in the "
        f"source are DROPPED by the contract; keys only in the dump are "
        f"INVENTED by it."
    )


@pytest.mark.parametrize("path", _LINEAGE, ids=lambda p: p.stem)
def test_emitted_companion_fields_validate(path: Path) -> None:
    """``spacy_type_rubric`` and ``entity_constraints.surface_suffix_keep_pattern``.

    Neither is a ``domain_ontology`` section; both ride in the same handoff
    artifact because the same evacuation removed core's in-code fallback for
    each, and both were rejected by this repo's ``extra="forbid"`` until now.
    """
    raw = _load(path)
    if "spacy_type_rubric" in raw:
        bundle = Bundle(
            bundle_schema_version=SCHEMA_V2,
            domain=raw["domain"],
            version=raw["version"],
            spacy_type_rubric=raw["spacy_type_rubric"],
        )
        assert _normalize(bundle.spacy_type_rubric) == _normalize(
            raw["spacy_type_rubric"]
        )
    constraints = raw.get("entity_constraints") or {}
    if "surface_suffix_keep_pattern" in constraints:
        typed = EntityConstraints.model_validate(constraints)
        assert typed.surface_suffix_keep_pattern == constraints["surface_suffix_keep_pattern"]


def test_completion_bundle_is_the_full_thirteen() -> None:
    """The schema-completion revision emits every section blueprint should.

    Thirteen: the eleven kgspin-core actually reads, plus the two whose seam
    exists but is unwired. NOT the two RESERVED sections — blueprint is right
    to omit those, and the census decides that core's index yields, not blueprint.
    """
    if not _COMPLETION_BUNDLE.is_file():
        pytest.skip(f"SKIPPED: {_COMPLETION_BUNDLE.name} not in the sibling checkout")
    emitted = set(_load(_COMPLETION_BUNDLE).get("domain_ontology") or {})
    expected = {
        name
        for name, spec in DOMAIN_ONTOLOGY_SECTIONS.items()
        if spec.emitted_by_blueprint
    }
    assert emitted == expected, (
        f"emitted-but-uncensused: {sorted(emitted - expected)}; "
        f"censused-but-unemitted: {sorted(expected - emitted)}. The census's "
        f"emitted_by_blueprint axis is stale, or blueprint changed what it "
        f"emits — either way the census needs re-reading."
    )
    assert len(emitted) == 13


def test_reserved_sections_are_absent_from_every_emitted_bundle() -> None:
    """The other half of the census decision, asserted rather than assumed.

    If blueprint starts emitting a RESERVED section, a bundle is carrying a
    value nothing reads — a known defect shape — and someone should know.
    """
    reserved = {
        name
        for name, spec in DOMAIN_ONTOLOGY_SECTIONS.items()
        if spec.disposition is SectionDisposition.RESERVED
    }
    for path in _LINEAGE:
        emitted = set(_load(path).get("domain_ontology") or {})
        assert not (emitted & reserved), (
            f"{path.name} emits RESERVED section(s) {sorted(emitted & reserved)}, "
            f"which no kgspin-core reader consumes. Either core grew a reader "
            f"(update the census) or the bundle authored a dead key."
        )


def test_completion_bundle_ontology_survives_a_bundle_construction() -> None:
    """The block reaches ``Bundle``, not just its own sub-model.

    kgspin-core's load path slices a bundle dict to the fields this contract
    honours before constructing ``Bundle``; this asserts the ontology arrives
    intact through that construction, which is the path a consumer takes.
    """
    if not _COMPLETION_BUNDLE.is_file():
        pytest.skip(f"SKIPPED: {_COMPLETION_BUNDLE.name} not in the sibling checkout")
    raw = _load(_COMPLETION_BUNDLE)
    bundle = Bundle(
        bundle_schema_version=SCHEMA_V2,
        domain=raw["domain"],
        version=raw["version"],
        domain_ontology=raw["domain_ontology"],
        spacy_type_rubric=raw.get("spacy_type_rubric") or {},
        entity_constraints=raw.get("entity_constraints") or {},
    )
    assert len(bundle.domain_ontology.declared_sections()) == 13
    assert bundle.spacy_type_rubric
    assert bundle.entity_constraints.surface_suffix_keep_pattern
    dumped = bundle.model_dump(by_alias=True, exclude_defaults=True)
    assert _normalize(dumped["domain_ontology"]) == _normalize(raw["domain_ontology"])
