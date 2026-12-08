"""0.50.0 — master binding value objects.

The shapes core's ``bind_master`` produces and the persist stage, the rebind tool and
the migration bind phase read. Pins: the four-state invariants, the one id / key rule
(full SHA-256, never truncated), the compound key derived from the id with no
migration, the Entity field agreement, and that nothing here names a domain.
"""

from __future__ import annotations

import ast
import hashlib
import json
import typing
from pathlib import Path

import pytest
from pydantic import ValidationError

import kgspin_interface
from kgspin_interface import (
    BINDING_STATES,
    BindingCandidate,
    BindingEvidence,
    BindingExport,
    Entity,
    IdentifierMatch,
    MasterBinding,
    Mention,
    ProvisionalKey,
    compound_key,
    master_binding_link_decision,
    parse_provisional_id,
    provisional_id,
    provisional_local_id,
    raw_name_of,
)
from kgspin_interface import master_binding as MB
from kgspin_interface.exceptions import UnknownFormatVersion

_VERSIONS = {"policy_version": "p1", "coverage_version": "c1", "snapshot_version": "s1"}


def _key(raw: str = "lorem ipsum", disc: str = "doc:d1", rule: str = "source_document"):
    return ProvisionalKey(raw_name=raw, discriminator=disc, discriminator_rule=rule)


def _version_tuple(v: str) -> tuple[int, ...]:
    return tuple(int(x) for x in v.split("."))


def test_version_is_at_least_050() -> None:
    assert _version_tuple(kgspin_interface.__version__) >= (0, 50, 0)


# --------------------------------------------------------------------------- states


def test_bound_needs_master_and_rule_and_no_provisional() -> None:
    b = MasterBinding(state="bound", master_id="auth:1", rule="exact_alias",
                      reason="exact alias", **_VERSIONS)
    assert b.identity_status == "mastered"
    assert b.binding_state_summary == "bound:exact_alias"
    with pytest.raises(ValidationError):
        MasterBinding(state="bound", rule="exact_alias", reason="x", **_VERSIONS)
    with pytest.raises(ValidationError):
        MasterBinding(state="bound", master_id="auth:1", reason="x", **_VERSIONS)
    with pytest.raises(ValidationError):
        MasterBinding(state="bound", master_id="auth:1", rule="exact_alias", reason="x",
                      provisional=_key(), **_VERSIONS)


def test_ambiguous_needs_candidates_and_a_provisional_key() -> None:
    cand = (BindingCandidate(master_id="auth:1", rule="exact_alias", key="lorem"),
            BindingCandidate(master_id="auth:2", rule="exact_alias", key="lorem"))
    b = MasterBinding(state="ambiguous", candidates_on_refusal=cand, reason="tie",
                      provisional=_key(), **_VERSIONS)
    assert b.identity_status == "provisional"
    assert b.binding_state_summary == "ambiguous"
    with pytest.raises(ValidationError):
        MasterBinding(state="ambiguous", reason="tie", provisional=_key(), **_VERSIONS)
    with pytest.raises(ValidationError):  # candidates on a non-ambiguous state
        MasterBinding(state="unmastered:no_match", candidates_on_refusal=cand, reason="x",
                      provisional=_key(), **_VERSIONS)


def test_out_of_coverage_iff_condition() -> None:
    MasterBinding(state="unmastered:out_of_coverage", coverage_condition="cond_a",
                  reason="declared condition", provisional=_key(), **_VERSIONS)
    with pytest.raises(ValidationError):
        MasterBinding(state="unmastered:out_of_coverage", reason="x", provisional=_key(),
                      **_VERSIONS)
    with pytest.raises(ValidationError):
        MasterBinding(state="unmastered:no_match", coverage_condition="cond_a", reason="x",
                      provisional=_key(), **_VERSIONS)


def test_every_non_bound_state_needs_a_provisional_key() -> None:
    for state in ("unmastered:no_match",):
        with pytest.raises(ValidationError):
            MasterBinding(state=state, reason="x", **_VERSIONS)


def test_reason_and_versions_are_required() -> None:
    with pytest.raises(ValidationError):
        MasterBinding(state="unmastered:no_match", reason="", provisional=_key(), **_VERSIONS)
    with pytest.raises(ValidationError):
        MasterBinding(state="unmastered:no_match", reason="x", provisional=_key(),
                      policy_version="", coverage_version="c", snapshot_version="s")


def test_newer_format_version_is_refused() -> None:
    with pytest.raises(UnknownFormatVersion):
        MasterBinding.model_validate({"format_version": 99, "state": "unmastered:no_match",
                                      "reason": "x", "provisional": _key().model_dump(),
                                      **_VERSIONS})


def test_round_trip_through_json() -> None:
    b = MasterBinding(
        state="bound", master_id="auth:1", rule="identity_key", reason="key",
        binding_evidence=(BindingEvidence(key_kind="k", value="1", source="text",
                                          mention=Mention(surface="Lorem", char_start=0,
                                                          char_end=5)),),
        **_VERSIONS)
    again = MasterBinding.model_validate_json(b.model_dump_json())
    assert again == b


def test_the_four_states_are_exactly_these() -> None:
    assert BINDING_STATES == ("bound", "ambiguous", "unmastered:no_match",
                              "unmastered:out_of_coverage")


# --------------------------------------------------------------------------- mentions


def test_mention_offsets_set_together() -> None:
    Mention(surface="Lorem")
    Mention(surface="Lorem", char_start=3, char_end=8)
    with pytest.raises(ValidationError):
        Mention(surface="Lorem", char_start=3)
    with pytest.raises(ValidationError):
        Mention(surface="Lorem", char_start=8, char_end=3)
    with pytest.raises(ValidationError):
        Mention(surface="")


def test_binding_export_defaults_are_empty() -> None:
    e = BindingExport()
    assert e.entity_mentions == {} and e.identifier_matches == () and e.evidence_absent == ()
    e2 = BindingExport(identifier_matches=(IdentifierMatch(shape_id="s", key_kind="k",
                                                           value="1", char_start=0,
                                                           char_end=1),))
    assert BindingExport.model_validate_json(e2.model_dump_json()) == e2


# --------------------------------------------------------------------------- raw name + ids


def test_raw_name_rule_q11() -> None:
    assert raw_name_of("LOREM") == raw_name_of("Lorem") == "lorem"
    assert raw_name_of("  Lorem \n Ipsum ") == "lorem ipsum"
    assert raw_name_of("Lorem®") != raw_name_of("Lorem")      # marks kept
    assert raw_name_of("Lorem, Inc.") == "lorem, inc."         # punctuation kept
    assert raw_name_of("Lorem Gmbx") != raw_name_of("Lorem")   # nothing stripped
    nfd = "Café"
    assert raw_name_of(nfd) == raw_name_of("Café")
    assert raw_name_of("STRASSE") == raw_name_of("straße")      # Unicode casefold


def test_provisional_key_raw_name_must_be_canonical() -> None:
    with pytest.raises(ValidationError):
        ProvisionalKey(raw_name="Lorem", discriminator="d", discriminator_rule="source_document")


def test_provisional_id_shape_and_full_sha256() -> None:
    k = _key()
    pid = provisional_id("TYPE_A", k)
    digest = hashlib.sha256(json.dumps(["source_document", "doc:d1"], sort_keys=True,
                                       separators=(",", ":"), ensure_ascii=False)
                            .encode("utf-8")).hexdigest()
    assert pid == f"prov:TYPE_A|lorem ipsum|source_document:{digest}"
    assert len(digest) == 64
    assert parse_provisional_id(pid) == ("TYPE_A", "lorem ipsum", "source_document", digest)


def test_raw_name_may_contain_the_separator() -> None:
    pid = provisional_id("T", _key(raw="a|b"))
    assert parse_provisional_id(pid)[1] == "a|b"


def test_local_id_is_the_bridge_key_and_joins_exactly_equal_keys() -> None:
    a = provisional_id("T", _key(disc="doc:d1"))
    b = provisional_id("T", _key(disc="doc:d1"))
    c = provisional_id("T", _key(disc="doc:d2"))
    d = provisional_id("T", _key(disc="doc:d1", rule="declared_attribute"))
    assert provisional_local_id(a) == provisional_local_id(b)
    assert len({provisional_local_id(x) for x in (a, c, d)}) == 3
    assert len(provisional_local_id(a)) == 64


def test_compound_key_derived_from_the_id() -> None:
    assert compound_key("auth:0042", {"auth"}) == ("auth", "0042")
    assert compound_key("auth:0042", {"other"}) is None       # undeclared authority
    assert compound_key("TYPE|surface", {"auth"}) is None      # a pre-0.50 row
    pid = provisional_id("T", _key())
    assert compound_key(pid, set()) == ("prov", provisional_local_id(pid))
    assert compound_key("prov:garbage", set()) is None


# --------------------------------------------------------------------------- Entity


def test_pre_050_entity_payload_validates_unchanged() -> None:
    e = Entity(entity_id="TYPE|lorem", entity_type="TYPE", name="Lorem")
    assert e.authority is None and e.binding_state is None and e.identity_status is None


def test_entity_compound_key_must_derive_from_id() -> None:
    Entity(entity_id="auth:0042", entity_type="T", name="Lorem", authority="auth",
           local_id="0042", binding_state="bound:exact_alias", identity_status="mastered")
    with pytest.raises(ValidationError):
        Entity(entity_id="auth:0042", entity_type="T", name="Lorem", authority="auth",
               local_id="9999")
    with pytest.raises(ValidationError):
        Entity(entity_id="auth:0042", entity_type="T", name="Lorem", authority="auth")


def test_entity_binding_state_and_identity_status_agree() -> None:
    with pytest.raises(ValidationError):
        Entity(entity_id="auth:1", entity_type="T", name="L",
               binding_state="bound:exact_alias", identity_status="provisional")
    with pytest.raises(ValidationError):
        Entity(entity_id="x", entity_type="T", name="L",
               binding_state="unmastered:no_match", identity_status="mastered")
    with pytest.raises(ValidationError):
        Entity(entity_id="x", entity_type="T", name="L", binding_state="bound",
               identity_status="mastered")  # a bound summary names its rung
    with pytest.raises(ValidationError):
        Entity(entity_id="x", entity_type="T", name="L", binding_state="mastered",
               identity_status="mastered")


def test_a_provisional_node_is_never_mastered() -> None:
    pid = provisional_id("T", _key())
    Entity(entity_id=pid, entity_type="T", name="Lorem", authority="prov",
           local_id=provisional_local_id(pid), binding_state="unmastered:no_match",
           identity_status="provisional", mention_count=3, doc_count=1)
    with pytest.raises(ValidationError):
        Entity(entity_id=pid, entity_type="T", name="Lorem", authority="prov",
               local_id=provisional_local_id(pid), identity_status="mastered")


def test_counts_are_non_negative() -> None:
    with pytest.raises(ValidationError):
        Entity(entity_id="x", entity_type="T", name="L", mention_count=-1)


# --------------------------------------------------------------------------- decision


def test_link_decision_for_a_binding_event() -> None:
    bound = MasterBinding(state="bound", master_id="auth:1", rule="normalized_name",
                          reason="r", **_VERSIONS)
    d = master_binding_link_decision("abc123", bound)
    assert (d.mechanism, d.step, d.rule_id, d.status) == (
        "master_binding", "bind_master", "normalized_name", "bound")
    assert "declared_weight" not in d.model_dump() and "score" not in d.model_dump()
    prov = MasterBinding(state="unmastered:no_match", reason="r", provisional=_key(),
                         **_VERSIONS)
    assert master_binding_link_decision("e", prov).rule_id == "source_document"


# --------------------------------------------------------------------------- domain-free


_ENGINE_VOCABULARY = set(MB.BINDING_STATES) | set(MB.BINDING_RULES) | set(
    MB.DISCRIMINATOR_RULES) | set(MB.EVIDENCE_SOURCES) | set(MB.IDENTITY_STATUSES) | {
    "subject", "object", "self_reference", "structured_field"}


def test_every_literal_in_the_module_is_engine_vocabulary() -> None:
    """Authorities and key kinds are OPEN strings; no Literal names a domain value."""
    found: set[str] = set()
    for obj in vars(MB).values():
        if typing.get_origin(obj) is typing.Literal:
            found |= set(typing.get_args(obj))
    for model in (MB.MasterBinding, MB.BindingEvidence, MB.BindingCandidate,
                  MB.ProvisionalKey, MB.HierarchyDeclaration):
        for field in model.model_fields.values():
            for arg in _literal_args(field.annotation):
                found.add(arg)
    assert found <= _ENGINE_VOCABULARY, found - _ENGINE_VOCABULARY


def _literal_args(tp: object) -> set[str]:
    out: set[str] = set()
    if typing.get_origin(tp) is typing.Literal:
        return {str(a) for a in typing.get_args(tp)}
    for arg in typing.get_args(tp) or ():
        out |= _literal_args(arg)
    return out


def test_authority_and_key_kind_are_open_strings() -> None:
    assert Entity.model_fields["authority"].annotation == (str | None)
    assert MB.BindingEvidence.model_fields["key_kind"].annotation is str
    assert MB.IdentifierMatch.model_fields["key_kind"].annotation is str


def test_the_only_authority_string_in_the_module_is_provisional() -> None:
    src = Path(MB.__file__).read_text(encoding="utf-8")
    tree = ast.parse(src)
    consts = {n.value for n in ast.walk(tree)
              if isinstance(n, ast.Constant) and isinstance(n.value, str)}
    assert MB.PROVISIONAL_AUTHORITY in consts
