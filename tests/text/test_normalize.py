"""Tests for ``kgspin_interface.text.normalize``.

Three groups:

1. **Canonical plaintext** golden-file tests with byte-stable outputs +
   ``NORMALIZATION_VERSION`` round-trip (so a version bump is detected).
2. **Resolution algorithm** parametrized tests covering sentence-level,
   chunk-level, and none confidence outcomes.
3. **Sponsor-name extraction** for clinical JSON.
"""
from __future__ import annotations

from kgspin_interface.text.normalize import (
    NORMALIZATION_VERSION,
    ChunkSpan,
    canonical_plaintext_from_clinical_json,
    canonical_plaintext_from_html,
    plaintext_sha256,
    resolve_evidence_offsets,
)

# ---------------------------------------------------------------------------
# Canonical plaintext — HTML
# ---------------------------------------------------------------------------


def test_html_strip_removes_script_and_style_subtrees():
    html = """
    <html><head>
      <script>console.log('skip me');</script>
      <style>body { display: none; }</style>
    </head><body>
      <p>Keep this paragraph.</p>
      <script>also skip</script>
      <p>And this one.</p>
    </body></html>
    """
    plaintext, _ = canonical_plaintext_from_html(html)
    assert "console.log" not in plaintext
    assert "display: none" not in plaintext
    assert "also skip" not in plaintext
    assert "Keep this paragraph." in plaintext
    assert "And this one." in plaintext


def test_html_strip_collapses_runs_of_blank_lines():
    html = "<p>A</p>\n\n\n\n\n<p>B</p>"
    plaintext, _ = canonical_plaintext_from_html(html)
    # No more than one consecutive blank line (i.e. no "\n\n\n").
    assert "\n\n\n" not in plaintext


def test_html_strip_is_deterministic():
    html = "<html><body><p>Apple Inc. is a company.</p></body></html>"
    p1, sha1 = canonical_plaintext_from_html(html)
    p2, sha2 = canonical_plaintext_from_html(html)
    assert p1 == p2
    assert sha1 == sha2


def test_html_strip_sha_matches_recompute():
    html = "<p>The quick brown fox.</p>"
    plaintext, sha = canonical_plaintext_from_html(html)
    assert sha == plaintext_sha256(plaintext)


def test_html_strip_golden_apple_paragraph():
    """Pinned golden-file test — fixed input → fixed output. Bumps to
    NORMALIZATION_VERSION should require updating this assertion (and
    flagging the bump in any consumer that persists offsets)."""
    html = (
        "<html><body>"
        "<p>Apple Inc. designs, manufactures and markets smartphones.</p>"
        "<p>Tim Cook serves as Chief Executive Officer.</p>"
        "</body></html>"
    )
    plaintext, sha = canonical_plaintext_from_html(html)
    expected = (
        "Apple Inc. designs, manufactures and markets smartphones.\n"
        "Tim Cook serves as Chief Executive Officer."
    )
    assert plaintext == expected
    assert sha == plaintext_sha256(expected)


def test_html_strip_normalization_version_is_set():
    """If NORMALIZATION_VERSION isn't a non-empty string, downstream
    manifests can't pin against it."""
    assert isinstance(NORMALIZATION_VERSION, str)
    assert NORMALIZATION_VERSION
    assert NORMALIZATION_VERSION.startswith("v")


# ---------------------------------------------------------------------------
# Canonical plaintext — clinical JSON
# ---------------------------------------------------------------------------


_NCT_FIXTURE = {
    "protocolSection": {
        "identificationModule": {
            "officialTitle": "A Trial of Stelara in Crohn's Disease",
            "nctId": "NCT00174785",
        },
        "descriptionModule": {
            "briefSummary": "This is a brief summary.",
            "detailedDescription": "This is a longer description.",
        },
        "conditionsModule": {
            "conditions": ["Crohn's Disease"],
            "keywords": ["IBD", "Stelara"],
        },
        "armsInterventionsModule": {
            "armGroups": [{"label": "Active", "description": "ustekinumab"}],
            "interventions": [
                {"name": "Stelara", "type": "DRUG", "description": "subcutaneous"}
            ],
        },
        "outcomesModule": {
            "primaryOutcomes": [{"measure": "Clinical response at week 6"}],
            "secondaryOutcomes": [{"measure": "Adverse events"}],
        },
        "eligibilityModule": {"eligibilityCriteria": "Age 18+"},
        "sponsorCollaboratorsModule": {"leadSponsor": {"name": "Centocor, Inc."}},
    }
}


def test_clinical_strip_returns_sponsor():
    import json as _json
    plaintext, sha, sponsor = canonical_plaintext_from_clinical_json(_json.dumps(_NCT_FIXTURE))
    assert sponsor == "Centocor, Inc."
    assert sha == plaintext_sha256(plaintext)


def test_clinical_strip_includes_all_section_labels():
    import json as _json
    plaintext, _, _ = canonical_plaintext_from_clinical_json(_json.dumps(_NCT_FIXTURE))
    assert "Title:" in plaintext
    assert "NCT: NCT00174785" in plaintext
    assert "Sponsor: Centocor, Inc." in plaintext
    assert "Summary:" in plaintext
    assert "Detailed description:" in plaintext
    assert "Condition: Crohn's Disease" in plaintext
    assert "Keyword: Stelara" in plaintext
    assert "Arm: Active" in plaintext
    assert "Intervention: Stelara (DRUG)" in plaintext
    assert "Primary outcome: Clinical response at week 6" in plaintext
    assert "Secondary outcome: Adverse events" in plaintext
    assert "Eligibility:" in plaintext


def test_clinical_strip_handles_missing_sponsor():
    import json as _json
    payload = {"protocolSection": {"identificationModule": {"nctId": "NCT99999999"}}}
    _, _, sponsor = canonical_plaintext_from_clinical_json(_json.dumps(payload))
    assert sponsor == "Unknown Sponsor"


def test_clinical_strip_is_deterministic():
    import json as _json
    payload_str = _json.dumps(_NCT_FIXTURE)
    p1, sha1, sp1 = canonical_plaintext_from_clinical_json(payload_str)
    p2, sha2, sp2 = canonical_plaintext_from_clinical_json(payload_str)
    assert (p1, sha1, sp1) == (p2, sha2, sp2)


# ---------------------------------------------------------------------------
# resolve_evidence_offsets
# ---------------------------------------------------------------------------


# Synthetic fixture: 3 chunks, ~80 chars each, with known sentence content.
# Intentionally small so per-test reasoning about the algorithm is tractable.
_FIXTURE_PLAINTEXT = (
    "Apple Inc. designs and manufactures smartphones, computers, and tablets.\n"
    "Tim Cook serves as Chief Executive Officer of Apple Inc.\n"
    "The company was founded in 1976 by Steve Jobs, Steve Wozniak, and Ronald Wayne."
)
# Chunk 0: first sentence; Chunk 1: second sentence; Chunk 2: third.
_FIXTURE_CHUNKS = [
    ChunkSpan(
        text=_FIXTURE_PLAINTEXT[0:73],
        char_offset_start=0,
        char_offset_end=73,
    ),
    ChunkSpan(
        text=_FIXTURE_PLAINTEXT[73:130],
        char_offset_start=73,
        char_offset_end=130,
    ),
    ChunkSpan(
        text=_FIXTURE_PLAINTEXT[130:],
        char_offset_start=130,
        char_offset_end=len(_FIXTURE_PLAINTEXT),
    ),
]


def test_resolve_verbatim_sentence_returns_sentence_confidence():
    """A sentence that appears verbatim in plaintext resolves at sentence-level."""
    sentence = "Tim Cook serves as Chief Executive Officer of Apple Inc."
    span, conf = resolve_evidence_offsets(_FIXTURE_PLAINTEXT, _FIXTURE_CHUNKS, sentence)
    assert conf == "sentence"
    assert span is not None
    start, end = span
    assert _FIXTURE_PLAINTEXT[start:end] == sentence


def test_resolve_paraphrased_sentence_falls_back_to_chunk():
    """A sentence whose head is in a chunk but full text differs (LLM
    paraphrased the tail) resolves at chunk-level."""
    # Head matches chunk 1 exactly; tail is paraphrased.
    sentence = "Tim Cook serves as Chief Executive Officer of the company since 2011."
    span, conf = resolve_evidence_offsets(_FIXTURE_PLAINTEXT, _FIXTURE_CHUNKS, sentence)
    assert conf == "chunk"
    assert span is not None
    # Chunk-level match returns the WHOLE chunk's span (chunk 1: 73-130).
    assert span == (73, 130)


def test_resolve_unrelated_sentence_returns_none():
    """A sentence whose head doesn't appear anywhere → none."""
    sentence = "Microsoft acquired Activision Blizzard for $68.7 billion in 2023."
    span, conf = resolve_evidence_offsets(_FIXTURE_PLAINTEXT, _FIXTURE_CHUNKS, sentence)
    assert conf == "none"
    assert span is None


def test_resolve_empty_sentence_returns_none():
    span, conf = resolve_evidence_offsets(_FIXTURE_PLAINTEXT, _FIXTURE_CHUNKS, "")
    assert conf == "none"
    assert span is None


def test_resolve_whitespace_only_sentence_returns_none():
    span, conf = resolve_evidence_offsets(_FIXTURE_PLAINTEXT, _FIXTURE_CHUNKS, "   \n\t  ")
    assert conf == "none"
    assert span is None


def test_resolve_short_head_below_anchor_threshold_returns_none():
    """A sentence whose head is below the 20-char anchor threshold can't
    safely chunk-match; returns none rather than risking false positives."""
    # 10 chars — below the 20-char anchor minimum.
    sentence = "Tim Cook!"
    span, conf = resolve_evidence_offsets(_FIXTURE_PLAINTEXT, _FIXTURE_CHUNKS, sentence)
    # Won't match verbatim ("Tim Cook!" with bang isn't in plaintext) →
    # head is "Tim Cook!" which IS in chunk 1, but len < 20 → no anchor →
    # returns none.
    assert conf == "none"


def test_resolve_no_chunks_global_search_still_works():
    """Even without chunks, a verbatim global search should work."""
    sentence = "Tim Cook serves as Chief Executive Officer of Apple Inc."
    span, conf = resolve_evidence_offsets(_FIXTURE_PLAINTEXT, [], sentence)
    assert conf == "sentence"
    assert span is not None


def test_resolve_first_chunk_match_wins():
    """When sentence appears in multiple chunks (overlapping window
    case), the first chunk in the list wins. Stable for testing."""
    # Construct chunks with overlap so "Apple Inc." appears in both.
    plaintext = "Apple Inc. is a company. Apple Inc. makes phones."
    chunks = [
        ChunkSpan(text=plaintext[0:25], char_offset_start=0, char_offset_end=25),
        ChunkSpan(text=plaintext[25:], char_offset_start=25, char_offset_end=len(plaintext)),
    ]
    # Verbatim search finds first occurrence globally.
    span, conf = resolve_evidence_offsets(plaintext, chunks, "Apple Inc.")
    assert conf == "sentence"
    assert span == (0, 10)
