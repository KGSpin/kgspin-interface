"""A SYNTHETIC v6.3.3-conformant compiled artifact, carrying no domain.

kgspin-interface is domain-agnostic (it carries zero domain content), and a committed test
that reads one consumer's shipped bundle imports that consumer's domain into the contract
layer — its type names, its predicates, its self-reference literals — through the back door
of a fixture. The live artifact still gets exercised: the demo run takes its PATH from the
environment. What is COMMITTED is this.

Every identifier here is a positional placeholder — ``PARENT_ONE``,
``TYPE_ALPHA``, ``rel_one``, ``token_alpha`` — chosen so that a reader cannot
mistake one for a real type, predicate, ticker, company or bundle id, and so
that a future edit cannot quietly reintroduce one. The SHAPE is real: every key
below is declared at a path in the vendored domain-schema key index, and
``test_native_contract_derivation.py`` proves the fixture uses no key the
dictionary does not declare.
"""

from __future__ import annotations

import hashlib
import json
from typing import Any


def _vocabulary_digest(vocabulary: dict[str, Any]) -> str:
    """The compiler's digest formula over the inlined pack vocabulary."""
    canonical = json.dumps(
        vocabulary, sort_keys=True, separators=(",", ":"), ensure_ascii=False
    ).encode("utf-8")
    return hashlib.sha256(canonical).hexdigest()


_PACK_VOCABULARY: dict[str, list[str]] = {
    # Structurally an abbreviation block: dot-less members, dotted members and
    # honorifics, which is what the period-mask accessors split on. The strings
    # are nonsense on purpose — a real abbreviation list is language content and
    # belongs to the linguistic pack, not to a contract-repo fixture.
    "abbreviations": ["Abbr", "Xy.Z", "Qq"],
    "honorifics": ["Hon."],
}


def synthetic_artifact(**overrides: Any) -> dict[str, Any]:
    """A complete, conformant compiled artifact with no domain content.

    Exercises every accessor on the plugin-facing tunables contract at least
    once, including both legal spellings of the two precision sieves (bare enum
    on one predicate, block on the other) — the pair a reader normalises, and
    the pair a single-spelling fixture would leave untested.

    ``overrides`` are merged at the TOP level only, so a test can replace one
    block wholesale (``synthetic_artifact(sections={})``) without the helper
    guessing at a deep-merge policy.
    """
    vocabulary = {k: list(v) for k, v in _PACK_VOCABULARY.items()}
    artifact: dict[str, Any] = {
        "artifact": "domain_bundle",
        "artifact_format": 2,
        "bundle_schema_version": "6.3.3",
        "identity": {
            "bundle_schema_version": "6.3.3",
            "linguistic_pack": "synthetic-pack@0.0.0",
            "name": "synthetic",
            "domain": "synthetic",
            "domain_version": "0.0.0",
            "description": "A synthetic domain that describes nothing.",
        },
        "ontology": {
            "children_by_parent": {
                "PARENT_ONE": ["TYPE_ALPHA", "TYPE_BETA"],
                "PARENT_TWO": ["TYPE_GAMMA"],
                "PARENT_THREE": ["PARENT_THREE", "TYPE_DELTA"],
            },
            "effective_lists": {
                "TYPE_ALPHA": {
                    "keywords": [{"tokens": ["token_alpha", "token_beta"]}],
                    "anchors": [{"tokens": ["anchor_alpha"], "match": "exact"}],
                    "stoplist": [{"tokens": ["stop_alpha"]}],
                    "negation": [{"tokens": ["not_alpha"]}],
                    "span_completion": "enabled",
                    "confidence_floor": 0.5,
                },
                "TYPE_BETA": {
                    "keywords": ["token_gamma"],
                    "anchors": [],
                    "stoplist": [],
                    "negation": [],
                    # The BLOCK spelling of the same lever, disarmed.
                    "span_completion": {"enabled": "disabled"},
                },
                "TYPE_GAMMA": {"keywords": [], "confidence_floor": 0.25},
                # Declares neither lever: ABSENT from both mappings, which is
                # the case that distinguishes "said nothing" from "said off".
                "TYPE_DELTA": {"keywords": ["token_delta"]},
            },
            "suppress": [{"tokens": ["suppress_alpha"], "use": "suppress"}],
        },
        "evidence_weights": {
            "TYPE_ALPHA": {"family_one": 0.9, "family_two": 0.4},
            "TYPE_BETA": {"family_one": 0.5},
        },
        "relationships": {
            "rel_one": {
                "definition": "A synthetic relation.",
                "subject_types": ["TYPE_ALPHA"],
                "object_types": ["TYPE_BETA"],
                "symmetric": False,
                "protagonist_role": "subject",
                "relation_kind": "standard",
                "signal_strength": 0.75,
                "excludes": ["rel_two"],
                "extraction_hints": {"subject_coreference": "enabled"},
                "anchors": [{"tokens": ["rel_anchor_one"]}],
                "negation": [{"tokens": ["never_one"]}],
                "self_loop": "refuse",
                "formation": {
                    "enumeration": "enabled",
                    "subject_gate": "disabled",
                    "subject_coreference": "protagonist",
                    "object_typing_by_role": "enabled",
                },
                "precision": {
                    # 6.3.3 BLOCK spelling, with the content the lever consults.
                    "generic_endpoint_sieve": {
                        "enabled": "enabled",
                        "generic_noun_lexicon": ["generic_alpha", "generic_beta"],
                    },
                    "licensing_cue": {
                        "enabled": "enabled",
                        "cue_window_tokens": 8,
                        "inversion_cues": ["inversion cue alpha"],
                    },
                },
            },
            "rel_two": {
                "definition": "A second synthetic relation.",
                "subject_types": ["TYPE_BETA"],
                "object_types": ["TYPE_BETA"],
                "symmetric": True,
                "relation_kind": "cross_hub",
                "signal_strength": 0.5,
                "excludes": [],
                "anchors": [{"tokens": ["rel_anchor_two"]}],
                "negation": [{"tokens": ["never_two"]}],
                "precision": {
                    # 6.3.2 BARE ENUM spelling of the same lever — still legal.
                    "citation_shape_sieve": "enabled",
                },
            },
        },
        "protagonist": {
            "declaration_type": "TYPE_ALPHA",
            "self_reference": [{"tokens": ["the_protagonist", "it"]}],
        },
        "sections": {"section_one": {"features": {"feature_one": "disabled"}}},
        "agentic": {
            "pre_prompt": "Synthetic pre-payload guardrail.",
            "post_prompt": "Synthetic post-payload guardrail.",
        },
        "linguistic_pack": {
            "name": "synthetic-pack",
            "version": "0.0.0",
            "included": sorted(vocabulary),
            "vocabulary": vocabulary,
            "vocabulary_digest": _vocabulary_digest(vocabulary),
        },
    }
    artifact.update(overrides)
    return artifact


#: Every artifact key the fixture uses, as a dictionary path — the derivation
#: test resolves each against the vendored key index. Built by hand rather than
#: walked, because the walk would have to know which mapping keys are open key
#: DOMAINS (type names, predicate names) and which are declared field names,
#: and that knowledge is exactly what the test is checking.
SYNTHETIC_ARTIFACT_SCHEMA_PATHS: tuple[str, ...] = (
    "identity.bundle_schema_version",
    "identity.linguistic_pack",
    "identity.name",
    "identity.domain",
    "identity.domain_version",
    "identity.description",
    "ontology.<SPACY_TYPE>.<DOMAIN_TYPE>.keywords",
    "ontology.<SPACY_TYPE>.<DOMAIN_TYPE>.anchors",
    "ontology.<SPACY_TYPE>.<DOMAIN_TYPE>.stoplist",
    "ontology.<SPACY_TYPE>.<DOMAIN_TYPE>.negation",
    "ontology.<SPACY_TYPE>.<DOMAIN_TYPE>.span_completion",
    "ontology.<SPACY_TYPE>.<DOMAIN_TYPE>.confidence_floor",
    "ontology.<SPACY_TYPE>.<DOMAIN_TYPE>.evidence_weights",
    "ontology.suppress",
    "relationships.<REL_NAME>.definition",
    "relationships.<REL_NAME>.subject_types",
    "relationships.<REL_NAME>.object_types",
    "relationships.<REL_NAME>.symmetric",
    "relationships.<REL_NAME>.protagonist_role",
    "relationships.<REL_NAME>.relation_kind",
    "relationships.<REL_NAME>.signal_strength",
    "relationships.<REL_NAME>.excludes",
    "relationships.<REL_NAME>.extraction_hints",
    "relationships.<REL_NAME>.anchors",
    "relationships.<REL_NAME>.negation",
    "relationships.<REL_NAME>.self_loop",
    "relationships.<REL_NAME>.formation.enumeration",
    "relationships.<REL_NAME>.formation.subject_gate",
    "relationships.<REL_NAME>.formation.subject_coreference",
    "relationships.<REL_NAME>.formation.object_typing_by_role",
    "relationships.<REL_NAME>.precision.generic_endpoint_sieve",
    "relationships.<REL_NAME>.precision.generic_endpoint_sieve.enabled",
    "relationships.<REL_NAME>.precision.generic_endpoint_sieve.generic_noun_lexicon",
    "relationships.<REL_NAME>.precision.licensing_cue.enabled",
    "relationships.<REL_NAME>.precision.licensing_cue.cue_window_tokens",
    "relationships.<REL_NAME>.precision.licensing_cue.inversion_cues",
    "relationships.<REL_NAME>.precision.citation_shape_sieve",
    "protagonist.declaration_type",
    "protagonist.self_reference",
    "sections.<SECTION_NAME>.features",
    "agentic.pre_prompt",
    "agentic.post_prompt",
)
