"""Assertion semantics: polarity, quantification, modality.

An edge in the world graph is an *assertion*: "A acquired B". Extracted text
routinely qualifies that assertion in ways a bare triple cannot carry — the
source may **deny** it, **hedge** it, make it **conditional**, or scope it
over a class rather than an individual. Storing the qualified assertion as
if it were flatly true is a correctness bug, not a missing nicety.

:class:`AssertionSemantics` carries the three orthogonal axes on the
assertion-bearing DTOs (`Relationship`, `RelationshipDetail`). Every axis is
independently optional; ``None`` means *not assessed*, which is distinct from
any asserted value — in particular ``polarity=None`` is **not** the same as
``polarity=POSITIVE``, and a consumer must not silently treat it as such.

**⚠ Enum domains are proposed, NOT ratified.** The members below are a
proposal, chosen as standard, domain-blind
linguistic/logical categories. They are **pending ratification** and may
change before the contract is pinned.

Domain-blindness: the members are generic classes only. No consumer's
vocabulary, no instance identifiers, no domain-literal branching — an
extractor for any corpus maps into the same three axes.
"""

from __future__ import annotations

from enum import StrEnum

from pydantic import BaseModel, ConfigDict, Field

__all__ = [
    "AssertionModality",
    "AssertionPolarity",
    "AssertionQuantification",
    "AssertionSemantics",
]


class AssertionPolarity(StrEnum):
    """Whether the source affirms or denies the assertion.

    Deliberately binary. "Unknown" is expressed by leaving the field
    ``None``, not by a third member — a `NEUTRAL`/`UNKNOWN` member would
    collapse "the source said nothing about polarity" together with "the
    extractor could not decide", and those are different facts.
    """

    POSITIVE = "positive"
    """The source affirms the assertion. ("A acquired B.")"""

    NEGATIVE = "negative"
    """The source denies it. ("A did not acquire B.") A negated assertion is
    still a fact worth storing — it is evidence *against* the edge, and
    dropping it loses that signal."""


class AssertionQuantification(StrEnum):
    """The quantificational scope of the assertion's subject."""

    SPECIFIC = "specific"
    """A named individual. ("This company acquired that one.") The default
    reading for most extracted triples."""

    UNIVERSAL = "universal"
    """Holds for every member of a class. ("All subsidiaries filed.")"""

    EXISTENTIAL = "existential"
    """Holds for at least one unnamed member. ("Some subsidiary filed.")"""

    GENERIC = "generic"
    """A class-level generalization, not a claim about any specific
    individual or a strict universal. ("Subsidiaries file annually.")
    Distinct from UNIVERSAL: generics tolerate exceptions."""


class AssertionModality(StrEnum):
    """The modal force with which the assertion is made."""

    ACTUAL = "actual"
    """Asserted as fact in the actual world."""

    POSSIBLE = "possible"
    """Hedged / epistemically uncertain. ("A may have acquired B.")"""

    NECESSARY = "necessary"
    """Asserted as required or entailed. ("A must file.")"""

    HYPOTHETICAL = "hypothetical"
    """Entertained without commitment. ("Suppose A acquired B.")"""

    CONDITIONAL = "conditional"
    """Holds only under a stated antecedent. ("If X, then A acquires B.")
    The antecedent itself is not modelled here — this axis records only
    that the assertion is conditioned."""

    INTENDED = "intended"
    """A stated future intent or plan, not an accomplished fact.
    ("A intends to acquire B.") Kept separate from POSSIBLE: intent is a
    claim about an agent's commitment, not about the extractor's
    confidence."""


class AssertionSemantics(BaseModel):
    """The three assertion-qualifying axes, all independently optional.

    Frozen + ``extra="forbid"``, matching every other DTO on the port: the
    semantics of an already-extracted assertion do not change in place, and
    an unrecognized key means the producer is writing against a different
    contract version.

    An instance with all three axes ``None`` carries no information; the
    serializer drops it structurally rather than leaking an all-null object
    into the payload (see `kgspin_interface.serializers.defaults`).
    """

    model_config = ConfigDict(frozen=True, extra="forbid")

    polarity: AssertionPolarity | None = Field(
        default=None,
        description=(
            "Whether the source affirms or denies the assertion. None ⇒ not "
            "assessed — NOT equivalent to POSITIVE."
        ),
    )
    quantification: AssertionQuantification | None = Field(
        default=None,
        description=(
            "Quantificational scope of the subject. None ⇒ not assessed — "
            "NOT equivalent to SPECIFIC."
        ),
    )
    modality: AssertionModality | None = Field(
        default=None,
        description=(
            "Modal force of the assertion. None ⇒ not assessed — NOT "
            "equivalent to ACTUAL."
        ),
    )
