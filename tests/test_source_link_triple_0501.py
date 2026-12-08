"""0.50.1: the full provenance triple on a SourceLink."""

from __future__ import annotations

import pytest

from kgspin_interface.provenance import ProvenanceTriple
from kgspin_interface.source_links import LinkScope, SourceLink

TRIPLE = ProvenanceTriple(code_sha="c0de", bundle_version="fam-v1.2.3+sha.abc",
                          pipeline_version="pipe-a")


def _link(**kw) -> SourceLink:
    base = dict(link_id="L1", target_kind="entity", target_id="E1", chunk_id="C1", doc_id="D1",
                span_basis="unplaced", scope=LinkScope(pipeline="pipe-a", family="fam"),
                link_class="source_text")
    return SourceLink(**{**base, **kw})


def test_a_pre_0501_link_validates_unchanged():
    assert _link().provenance_triple is None


def test_the_full_bundle_version_round_trips():
    link = _link(provenance_triple=TRIPLE)
    back = SourceLink.model_validate(link.model_dump(mode="json"))
    assert back.provenance_triple.bundle_version == "fam-v1.2.3+sha.abc"
    assert back == link


def test_the_triple_names_the_scope_pipeline():
    with pytest.raises(ValueError, match="scope's pipeline"):
        _link(provenance_triple=TRIPLE.model_copy(update={"pipeline_version": "pipe-b"}))
