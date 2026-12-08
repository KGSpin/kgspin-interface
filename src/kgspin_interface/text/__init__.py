"""Text normalization + evidence-offset resolution for kgspin pipelines.

The ``normalize`` submodule owns the canonical-plaintext contract — the
single producer of `source.txt` from raw HTML / clinical-trial JSON. All
downstream consumers (landers, demo, build_rag_corpus, eval harnesses)
should call into this module rather than re-implementing whitespace /
HTML / structural normalization.

Added to consolidate four
divergent strip implementations behind one versioned utility, and to
enable lander-side persistence of canonical `source.txt + manifest.json`
for the joinable two-store cache redesign.
"""

from kgspin_interface.text.normalize import (
    CLINICAL_NORMALIZATION_VERSION,
    NORMALIZATION_VERSION,
    ChunkSpan,
    JoinConfidence,
    canonical_plaintext_from_clinical_json,
    canonical_plaintext_from_html,
    plaintext_sha256,
    resolve_evidence_offsets,
)

__all__ = [
    "CLINICAL_NORMALIZATION_VERSION",
    "NORMALIZATION_VERSION",
    "ChunkSpan",
    "JoinConfidence",
    "canonical_plaintext_from_clinical_json",
    "canonical_plaintext_from_html",
    "plaintext_sha256",
    "resolve_evidence_offsets",
]
