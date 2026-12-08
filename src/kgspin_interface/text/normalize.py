"""Canonical plaintext + evidence-offset resolution.

Two responsibilities:

1. **Canonical plaintext production**: turn raw HTML (SEC 10-K) or raw
   ClinicalTrials.gov JSON into a deterministic plaintext + content-SHA.
   The lander persists ``source.txt`` + ``manifest.json`` next to
   ``raw.html`` / ``raw.json``; demo, build_rag_corpus, and eval
   harnesses all read from there.

2. **Evidence-offset resolution**: given an Evidence-emitted ``sentence_text``
   and a list of chunks (with absolute char offsets into the canonical
   plaintext), return the absolute char_span for the sentence + a
   ``join_confidence ∈ {sentence, chunk, none}`` flag.

   The resolver is **chunking-scheme-independent** by design: it does
   a global verbatim search across the plaintext first, then falls
   back to a text-content chunk search. This decouples downstream
   consumers from any particular extractor's chunk_id convention.

The ``NORMALIZATION_VERSION`` constant pins the canonicalizer's behavior
so consumers can detect when a re-normalization is needed (manifest
records the version it was generated under; mismatches trigger rebuild).
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass
from hashlib import sha256
from typing import Literal

# Bump when the strip / normalization rules change. Manifests record the
# version they were generated under; mismatches trigger rebuild.
NORMALIZATION_VERSION = "v1.2026-05-01"

# The clinical JSON canonicalizer's layout version, versioned separately from
# ``NORMALIZATION_VERSION`` (which pins the HTML strip rules and is asserted
# equal at import by the demo's SEC normalizer). Bump when a clinical label,
# block, or block order changes. v4 renders every field the clinical
# bootstrap needs (lossless text of record); see the layout
# table in ``canonical_plaintext_from_clinical_json``.
CLINICAL_NORMALIZATION_VERSION = "v4.2026-10-20"


JoinConfidence = Literal["sentence", "chunk", "none"]


@dataclass(frozen=True)
class ChunkSpan:
    """A chunk's absolute span in the canonical plaintext.

    The resolver only needs ``text`` (for content matching) and the
    ``char_offset_start`` / ``char_offset_end`` (for translating chunk-relative
    positions to absolute). Caller's chunks.json rows will typically carry
    additional fields (id, source_section, etc.) — those are dropped at
    resolve-time.
    """

    text: str
    char_offset_start: int
    char_offset_end: int


# ---------------------------------------------------------------------------
# Canonical plaintext production
# ---------------------------------------------------------------------------


_MULTI_BLANK_LINE_RE = re.compile(r"\n{3,}")


def canonical_plaintext_from_html(html: str) -> tuple[str, str]:
    """Strip an HTML document to canonical plaintext.

    Returns ``(plaintext, plaintext_sha256_hex)``. Deterministic:
    same input bytes always produce the same output bytes + SHA.

    Strip rules (NORMALIZATION_VERSION = "v1.2026-05-01"):
    - Remove ``<script>`` and ``<style>`` subtrees entirely.
    - Walk the DOM and join text nodes with ``\\n`` separators.
    - Strip per-node whitespace.
    - Collapse runs of 3+ consecutive newlines to ``\\n\\n``.
    - Strip leading / trailing whitespace from the result.
    """
    from bs4 import BeautifulSoup

    soup = BeautifulSoup(html, "html.parser")
    for tag in soup.find_all(["script", "style"]):
        tag.decompose()
    text = soup.get_text("\n", strip=True)
    text = _MULTI_BLANK_LINE_RE.sub("\n\n", text).strip()
    return text, plaintext_sha256(text)


def canonical_plaintext_from_clinical_json(payload_json: str) -> tuple[str, str, str]:
    """Strip a ClinicalTrials.gov v2 JSON record to canonical plaintext.

    Returns ``(plaintext, plaintext_sha256_hex, sponsor_name)``.

    The sponsor name is returned alongside because the lander needs it
    as the H-module's ``main_entity`` for clinical extraction (it isn't
    derivable from the plaintext alone without re-parsing the JSON, and
    the canonicalizer already has it in hand). Its extraction is unchanged
    since v1: ``leadSponsor.name`` else ``"Unknown Sponsor"``.

    Section ordering and labels are part of the normalization contract —
    bumping ``CLINICAL_NORMALIZATION_VERSION`` is required if either changes,
    since downstream offsets are recorded against this exact byte layout.

    Layout (``CLINICAL_NORMALIZATION_VERSION = "v4.2026-10-20"``). Blocks are
    joined by a blank line (``"\\n\\n"``); a block is emitted only when its
    source value is present and non-empty. List items keep the record's
    order (one labelled block per item). ``(v3)`` marks the blocks the v3
    layout already emitted; they keep their labels, bytes and relative
    order, so the v3 blocks are an ordered subsequence of the v4 output.
    The one v3 block whose bytes can change is ``Arm:``, which gains a
    ``[TYPE]`` tag when ``armGroups[].type`` is present.

    =====  ==================================================================
    order  block (source path under ``protocolSection`` unless noted)
    =====  ==================================================================
     1     ``Title: <officialTitle|briefTitle>``                         (v3)
     2     ``Acronym: <identificationModule.acronym>``
     3     ``NCT: <nctId>``                                              (v3)
     4     ``Org study ID: <orgStudyIdInfo.id>``
     5     ``Secondary ID: <id> (<type>)``  per ``secondaryIdInfos[]``
     6     ``Sponsor: <leadSponsor.name>``                               (v3)
     7     ``Sponsor class: <leadSponsor.class>``
     8     ``Collaborator: <name> (<class>)``  per ``collaborators[]``
     9     ``Responsible party: <type> — <investigatorFullName>, <investigatorAffiliation>``
    10     ``Status: <statusModule.overallStatus>``
    11     ``Why stopped: <statusModule.whyStopped>``
    12     ``Start date: <startDateStruct.date>``
    13     ``Primary completion date: <primaryCompletionDateStruct.date>``
    14     ``Completion date: <completionDateStruct.date>``
    15     ``Study type: <designModule.studyType>``
    16     ``Phase: <phase>``  per ``designModule.phases[]``
    17     ``Enrollment: <designModule.enrollmentInfo.count>``
    18     ``FDA regulated drug: true|false``  (``oversightModule.isFdaRegulatedDrug``)
    19     ``FDA regulated device: true|false``  (``oversightModule.isFdaRegulatedDevice``)
    20     ``Summary:`` / ``Detailed description:``                      (v3)
    21     ``Condition: …`` then ``Keyword: …``                          (v3)
    22     ``Condition MeSH: <term>``  per ``derivedSection.conditionBrowseModule.meshes[]``
    23     per arm: ``Arm: <label> [<type>] — <description>``            (v3)
           then ``Arm interventions: <a>; <b>`` (``armGroups[].interventionNames``)
    24     per intervention: ``Intervention: <name> (<type>) — <description>`` (v3)
           then ``Intervention other names: <a>; <b>`` (``otherNames``)
    25     ``Intervention MeSH: <term>``  per ``derivedSection.interventionBrowseModule.meshes[]``
    26     ``Primary / Secondary / Other outcome: …``                     (v3)
    27     ``Eligibility:``                                              (v3)
    28     ``Official: <name> (<role>, <affiliation>)``  per ``overallOfficials[]``
    29     ``Location: <facility> — <city>, <state>, <country>``  per ``locations[]``
    30     ``Reference: PMID <pmid> (<type>) — <citation>``  per ``referencesModule.references[]``
    31     ``Results point of contact: <organization>``
           (``resultsSection.moreInfoModule.pointOfContact``; only when the record has a
           ``resultsSection``; the results tables are not rendered)
    =====  ==================================================================

    Missing sub-fields inside a composite line are dropped together with
    their separator (e.g. a location with no state renders
    ``Location: <facility> — <city>, <country>``). Placeholder values
    (officials named "MD", a company as an official) are rendered as-is.
    The output carries no timestamps and depends only on the input bytes.
    """
    data = json.loads(payload_json)
    proto = _obj(data.get("protocolSection"))
    derived = _obj(data.get("derivedSection"))
    id_module = _obj(proto.get("identificationModule"))
    status_module = _obj(proto.get("statusModule"))
    spons_module = _obj(proto.get("sponsorCollaboratorsModule"))
    oversight_module = _obj(proto.get("oversightModule"))
    desc_module = _obj(proto.get("descriptionModule"))
    cond_module = _obj(proto.get("conditionsModule"))
    design_module = _obj(proto.get("designModule"))
    arms_module = _obj(proto.get("armsInterventionsModule"))
    out_module = _obj(proto.get("outcomesModule"))
    elig_module = _obj(proto.get("eligibilityModule"))
    contacts_module = _obj(proto.get("contactsLocationsModule"))
    refs_module = _obj(proto.get("referencesModule"))

    lead = _obj(spons_module.get("leadSponsor"))
    sponsor = lead.get("name") or "Unknown Sponsor"

    parts: list[str] = []

    # -- identification ---------------------------------------------------
    if (title := id_module.get("officialTitle") or id_module.get("briefTitle")):
        parts.append(f"Title: {title}")
    if (acronym := _s(id_module.get("acronym"))):
        parts.append(f"Acronym: {acronym}")
    if (nct_id := id_module.get("nctId")):
        parts.append(f"NCT: {nct_id}")
    if (org_id := _s(_obj(id_module.get("orgStudyIdInfo")).get("id"))):
        parts.append(f"Org study ID: {org_id}")
    for sec in _items(id_module.get("secondaryIdInfos")):
        if (sec_id := _s(sec.get("id"))):
            parts.append("Secondary ID: " + sec_id + _paren(sec.get("type")))

    # -- sponsorship --------------------------------------------------------
    parts.append(f"Sponsor: {sponsor}")
    if (lead_class := _s(lead.get("class"))):
        parts.append(f"Sponsor class: {lead_class}")
    for collab in _items(spons_module.get("collaborators")):
        if (collab_name := _s(collab.get("name"))):
            parts.append("Collaborator: " + collab_name + _paren(collab.get("class")))
    rp = _obj(spons_module.get("responsibleParty"))
    rp_who = _join(", ", rp.get("investigatorFullName"), rp.get("investigatorAffiliation"))
    if (rp_line := _join(" — ", rp.get("type"), rp_who)):
        parts.append(f"Responsible party: {rp_line}")

    # -- status + design ------------------------------------------------------
    if (status := _s(status_module.get("overallStatus"))):
        parts.append(f"Status: {status}")
    if (why := _s(status_module.get("whyStopped"))):
        parts.append(f"Why stopped: {why}")
    for label, key in (
        ("Start date", "startDateStruct"),
        ("Primary completion date", "primaryCompletionDateStruct"),
        ("Completion date", "completionDateStruct"),
    ):
        if (date := _s(_obj(status_module.get(key)).get("date"))):
            parts.append(f"{label}: {date}")
    if (study_type := _s(design_module.get("studyType"))):
        parts.append(f"Study type: {study_type}")
    for phase in design_module.get("phases") or []:
        if (phase_s := _s(phase)):
            parts.append(f"Phase: {phase_s}")
    if (count := _s(_obj(design_module.get("enrollmentInfo")).get("count"))):
        parts.append(f"Enrollment: {count}")
    for label, key in (
        ("FDA regulated drug", "isFdaRegulatedDrug"),
        ("FDA regulated device", "isFdaRegulatedDevice"),
    ):
        if (flag := _s(oversight_module.get(key))):
            parts.append(f"{label}: {flag}")

    # -- description + conditions (v3) ----------------------------------------
    if (summary := desc_module.get("briefSummary")):
        parts.append("Summary:\n" + summary)
    if (detail := desc_module.get("detailedDescription")):
        parts.append("Detailed description:\n" + detail)
    for cond in (cond_module.get("conditions") or []):
        parts.append(f"Condition: {cond}")
    for kw in (cond_module.get("keywords") or []):
        parts.append(f"Keyword: {kw}")
    for mesh in _items(_obj(derived.get("conditionBrowseModule")).get("meshes")):
        if (term := _s(mesh.get("term"))):
            parts.append(f"Condition MeSH: {term}")

    # -- arms + interventions ---------------------------------------------------
    for arm in _items(arms_module.get("armGroups")):
        arm_type = _s(arm.get("type"))
        parts.append(
            "Arm: "
            + arm.get("label", "")
            + (f" [{arm_type}]" if arm_type else "")
            + " — "
            + arm.get("description", "")
        )
        if (names := _semi(arm.get("interventionNames"))):
            parts.append(f"Arm interventions: {names}")
    for itv in _items(arms_module.get("interventions")):
        parts.append(
            "Intervention: "
            + itv.get("name", "")
            + " ("
            + itv.get("type", "")
            + ") — "
            + itv.get("description", "")
        )
        if (other := _semi(itv.get("otherNames"))):
            parts.append(f"Intervention other names: {other}")
    for mesh in _items(_obj(derived.get("interventionBrowseModule")).get("meshes")):
        if (term := _s(mesh.get("term"))):
            parts.append(f"Intervention MeSH: {term}")

    # -- outcomes + eligibility (v3) --------------------------------------------
    for outcome in (out_module.get("primaryOutcomes") or []):
        parts.append("Primary outcome: " + outcome.get("measure", ""))
    for outcome in (out_module.get("secondaryOutcomes") or []):
        parts.append("Secondary outcome: " + outcome.get("measure", ""))
    for outcome in (out_module.get("otherOutcomes") or []):
        parts.append("Other outcome: " + outcome.get("measure", ""))
    if (crit := elig_module.get("eligibilityCriteria")):
        parts.append("Eligibility:\n" + crit)

    # -- people, places, literature ----------------------------------------------
    for off in _items(contacts_module.get("overallOfficials")):
        detail_s = _join(", ", off.get("role"), off.get("affiliation"))
        if (off_line := _join(" ", off.get("name"), f"({detail_s})" if detail_s else None)):
            parts.append(f"Official: {off_line}")
    for loc in _items(contacts_module.get("locations")):
        place = _join(", ", loc.get("city"), loc.get("state"), loc.get("country"))
        if (loc_line := _join(" — ", loc.get("facility"), place)):
            parts.append(f"Location: {loc_line}")
    for ref in _items(refs_module.get("references")):
        pmid = _s(ref.get("pmid"))
        head = _join(" ", f"PMID {pmid}" if pmid else None,
                     f"({_s(ref.get('type'))})" if _s(ref.get("type")) else None)
        if (ref_line := _join(" — ", head, ref.get("citation"))):
            parts.append(f"Reference: {ref_line}")
    if "resultsSection" in data:
        results = _obj(data.get("resultsSection"))
        poc = _obj(_obj(results.get("moreInfoModule")).get("pointOfContact"))
        if (poc_org := _s(poc.get("organization"))):
            parts.append(f"Results point of contact: {poc_org}")

    plaintext = "\n\n".join(p for p in parts if p)
    return plaintext, plaintext_sha256(plaintext), sponsor


def _obj(value: object) -> dict:
    """``value`` if it is a dict, else ``{}`` (tolerates null/absent modules)."""
    return value if isinstance(value, dict) else {}


def _items(value: object) -> list[dict]:
    """The dict items of a JSON list, in record order (non-dicts skipped)."""
    return [v for v in value if isinstance(v, dict)] if isinstance(value, list) else []


def _s(value: object) -> str:
    """Render a scalar deterministically: ``None``/blank -> ``""``,
    booleans -> ``true``/``false`` (JSON spelling), else ``str().strip()``."""
    if value is None:
        return ""
    if isinstance(value, bool):
        return "true" if value else "false"
    return str(value).strip()


def _join(sep: str, *values: object) -> str:
    """Join the non-empty rendered values with ``sep``."""
    return sep.join(s for s in (_s(v) for v in values) if s)


def _paren(value: object) -> str:
    """``" (<value>)"`` when present, else ``""``."""
    s = _s(value)
    return f" ({s})" if s else ""


def _semi(values: object) -> str:
    """Join a JSON list of scalars with ``"; "`` in record order."""
    if not isinstance(values, list):
        return ""
    return _join("; ", *values)


def plaintext_sha256(plaintext: str) -> str:
    """Stable SHA-256 hex digest of canonical plaintext (utf-8 encoded)."""
    return sha256(plaintext.encode("utf-8")).hexdigest()


# ---------------------------------------------------------------------------
# Evidence-offset resolution (chunking-scheme-independent)
# ---------------------------------------------------------------------------


# Minimum substring length to count as a chunk-level anchor when the
# full sentence isn't present. Below this threshold, false-positive risk
# (matching a short common phrase) outweighs the offset signal.
_MIN_CHUNK_ANCHOR_LEN = 20

# How much of the sentence prefix to use as a chunk-level fallback anchor.
# Short enough to survive LLM tail-paraphrasing (a 30-char prefix typically
# captures the named entities + verb without overcommitting on the
# specific noun phrase the LLM may have rewritten); long enough to
# disambiguate from coincidentally-shared short phrases.
_CHUNK_ANCHOR_HEAD_LEN = 30


def resolve_evidence_offsets(
    plaintext: str,
    chunks: list[ChunkSpan],
    sentence_text: str,
) -> tuple[tuple[int, int] | None, JoinConfidence]:
    """Resolve a sentence's absolute char_span in the plaintext.

    Returns ``(span, confidence)``:

    - ``("sentence",)`` — sentence_text appears verbatim in plaintext;
      span is the exact byte offsets. High-precision join.
    - ``("chunk",)`` — sentence head (first 80 chars, ≥20 char prefix)
      appears in some chunk's text; span is the full chunk's offsets.
      Coarser join; useful for downweighted-but-not-discarded retrieval.
    - ``("none",)`` — sentence didn't match anywhere; span is None.
      Caller decides whether to include or skip.

    The algorithm is **chunking-scheme-independent** — chunks are looked
    up by text containment, not by chunk_id, so consumers don't need
    extractor-side chunking to align with the corpus builder's chunking.
    """
    sentence = (sentence_text or "").strip()
    if not sentence:
        return (None, "none")

    # Step 1: global verbatim search across the canonical plaintext.
    idx = plaintext.find(sentence)
    if idx >= 0:
        return ((idx, idx + len(sentence)), "sentence")

    # Step 2: text-content chunk fallback. Find a chunk whose slice of
    # plaintext contains either the full sentence (sentence-level match)
    # or at least a long-enough prefix (chunk-level match).
    head = sentence[:_CHUNK_ANCHOR_HEAD_LEN]
    head_is_anchorable = len(head) >= _MIN_CHUNK_ANCHOR_LEN

    for ch in chunks:
        chunk_text = plaintext[ch.char_offset_start : ch.char_offset_end]
        if sentence in chunk_text:
            rel = chunk_text.find(sentence)
            absolute_start = ch.char_offset_start + rel
            return ((absolute_start, absolute_start + len(sentence)), "sentence")
        if head_is_anchorable and head in chunk_text:
            return ((ch.char_offset_start, ch.char_offset_end), "chunk")

    # Step 3: no anchor anywhere.
    return (None, "none")
