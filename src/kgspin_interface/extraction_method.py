"""Canonical extraction-method enum for the KGSpin cluster.

Mirrors the existing ``kgspin_core.models.lineage.ExtractionMethod`` value
set (including ``L_MODULE_RELATIONSHIP_RULE``), relocated here so
kgspin-interface — the cluster's contract-graph root — is the source of truth.
kgspin-core re-exports this symbol.

`StrEnum` preserves str-equality back-compat with existing comparisons
(``record["extraction_method"] == "semantic_fingerprint"``) and ensures
``json.dumps`` produces the bare wire value, not ``"ExtractionMethod.X"``.
"""

from __future__ import annotations

from enum import StrEnum


class ExtractionMethod(StrEnum):
    SEMANTIC_FINGERPRINT = "semantic_fingerprint"
    INFERENCE_RULE = "inference_rule"
    H_MODULE_CONTEXT = "h_module_context"
    Q_HEAD_VALIDATED = "q_head_validated"
    HUMAN_ANNOTATED = "human_annotated"
    DETERMINISTIC_MAPPING = "deterministic_mapping"
    DISCOVERY_HEAD = "discovery_head"
    DISCOVERY_HEAD_NLI = "discovery_head_nli"
    ANCHOR_HEAD = "anchor_head"
    # The GLiREL relationship head
    # (``_extract_relationships_glirel``, source_path="glirel") had no
    # provenance tag, so its surviving candidates were mislabeled
    # SEMANTIC_FINGERPRINT in output (the wire-up defect that made head output
    # invisible). Distinct from PAIRWISE_GLIREL, which is the pairwise head over
    # the Canonical Actor Index.
    GLIREL_HEAD = "glirel_head"
    TABLE_EXTRACTION = "table_extraction"
    LATE_BINDING = "late_binding"
    PAIRWISE_GLIREL = "pairwise_glirel"
    PAIRWISE_GLIREL_CROSS_CHUNK = "pairwise_glirel_cross_chunk"
    SLUG_RESOLUTION = "slug_resolution"
    FUZZY_SNAPPED = "fuzzy_snapped"
    FAN_OUT = "fan_out"
    DETERMINISTIC_CLASSIFICATION = "deterministic_classification"
    PASSIVE_HARVESTER = "passive_harvester"
    AGENTIC_FLASH = "agentic_flash"
    AGENTIC_ANALYST = "agentic_analyst"
    DISCOVERY_RAPID = "discovery_rapid"
    DISCOVERY_AGENTIC = "discovery_agentic"
    L_MODULE_RELATIONSHIP_RULE = "l_module_relationship_rule"
