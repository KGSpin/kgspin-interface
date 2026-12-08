"""Extraction-batch feature flags — boolean inert knobs, default OFF.

Four flags gate the 0.33.0 extraction-batch schema additions:

| Flag name | Gates |
|---|---|
| ``extraction.wg9_temporal``    | `transaction_time` / `assertion_time` |
| ``extraction.wg10_provenance`` | `provenance_stamp` |
| ``extraction.wg11_assertion``  | `assertion_semantics` |
| ``extraction.prd057_metadata`` | `typed_metadata` |

**Inert-knob contract.** A flag is a plain boolean with **no** side effect
beyond field visibility at serialization time. The fields themselves are
always present on the DTOs (they are ordinary optional Pydantic fields
defaulting to ``None``); the flag decides only whether a *populated* value
survives into the serialized mapping. Nothing here mutates global state,
reads the environment, or touches the filesystem — construction is pure so
a caller can flip flags per-call without a reset dance.

**Absent keys never throw.** :meth:`ExtractionFlags.from_mapping` treats a
missing key as ``False``. This is the liveness property downstream
consumers depend on: a `kgspin-core` deployment whose config predates this
batch loads cleanly and sees the pre-batch payload shape.

**Liveness / no vestigial config.** Every name in
:data:`EXTRACTION_FLAG_NAMES` must be consumed by
``kgspin_interface.serializers.defaults.GATED_FIELDS``. That invariant is
asserted by ``tests/flags/test_liveness.py`` — a flag declared here and
read by nothing is a defect, not a placeholder.

**Placement is provisional.** The placement recorded here — a dedicated
`config` package, flat dotted names under one `extraction.` prefix, no
layering into the three-YAML model — is provisional and may change.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any, Final

from pydantic import BaseModel, ConfigDict, Field

__all__ = [
    "EXTRACTION_FLAG_NAMES",
    "EXTRACTION_FLAG_PREFIX",
    "ExtractionFlags",
]

EXTRACTION_FLAG_PREFIX: Final[str] = "extraction."
"""The single namespace prefix every batch flag lives under."""

EXTRACTION_FLAG_NAMES: Final[tuple[str, ...]] = (
    "extraction.wg9_temporal",
    "extraction.wg10_provenance",
    "extraction.wg11_assertion",
    "extraction.prd057_metadata",
)
"""Canonical registry of every extraction-batch flag, in declaration order.

The liveness test walks this tuple; adding a name here without wiring a
consumer in `serializers.defaults` fails the build.
"""


class ExtractionFlags(BaseModel):
    """The four extraction-batch inert knobs, all default ``False``.

    Frozen so a flag set can be shared across calls without a caller
    mutating another caller's view. ``extra="forbid"`` so a typo'd
    attribute name is a construction error rather than a silently
    inert knob.

    The Python attribute names drop the ``extraction.`` prefix; the
    dotted wire names in :data:`EXTRACTION_FLAG_NAMES` are what appear
    in config mappings. :meth:`is_enabled` takes the dotted form.
    """

    model_config = ConfigDict(frozen=True, extra="forbid")

    wg9_temporal: bool = Field(
        default=False,
        description=(
            "When ON, `transaction_time` / `assertion_time` survive "
            "serialization. Default OFF ⇒ both keys physically absent."
        ),
    )
    wg10_provenance: bool = Field(
        default=False,
        description=(
            "When ON, `provenance_stamp` survives serialization. "
            "Default OFF ⇒ the key is physically absent."
        ),
    )
    wg11_assertion: bool = Field(
        default=False,
        description=(
            "When ON, `assertion_semantics` survives serialization. "
            "Default OFF ⇒ the key is physically absent."
        ),
    )
    prd057_metadata: bool = Field(
        default=False,
        description=(
            "When ON, `typed_metadata` survives serialization. "
            "Default OFF ⇒ the key is physically absent. Unrelated to the "
            "`typed_metadata()` Resource helper in "
            "`kgspin_interface.resources` — different namespace, see the "
            "note on `TypeMetadataContainer`."
        ),
    )

    @staticmethod
    def attribute_for(flag_name: str) -> str:
        """Map a dotted wire name to this model's attribute name.

        Raises `KeyError` for a name outside :data:`EXTRACTION_FLAG_NAMES`
        — an unregistered flag is a programming error, not a soft miss.
        The soft-miss path is :meth:`from_mapping`, which is about absent
        *config keys*, not unknown *flag names*.
        """
        if flag_name not in EXTRACTION_FLAG_NAMES:
            raise KeyError(
                f"{flag_name!r} is not a registered extraction-batch flag; "
                f"known flags: {', '.join(EXTRACTION_FLAG_NAMES)}"
            )
        return flag_name.removeprefix(EXTRACTION_FLAG_PREFIX)

    def is_enabled(self, flag_name: str) -> bool:
        """Read one flag by its dotted wire name."""
        return bool(getattr(self, self.attribute_for(flag_name)))

    def as_mapping(self) -> dict[str, bool]:
        """This flag set as dotted-name → bool, in registry order."""
        return {name: self.is_enabled(name) for name in EXTRACTION_FLAG_NAMES}

    @classmethod
    def from_mapping(cls, config: Mapping[str, Any] | None) -> ExtractionFlags:
        """Build a flag set from a config mapping; absent keys ⇒ ``False``.

        Accepts either shape, so a caller does not have to know how the
        surrounding config layer flattens things:

        - **dotted** — ``{"extraction.wg9_temporal": True}``
        - **nested** — ``{"extraction": {"wg9_temporal": True}}``

        Both may appear in the same mapping; the dotted form wins on
        conflict (it is the more specific spelling). Keys outside the
        ``extraction.`` namespace, and unknown keys inside it, are
        **ignored** rather than rejected — that is the inert-knob
        no-throw guarantee for configs written against a different
        version of this contract.

        ``None`` (no config at all) yields the all-OFF default.
        """
        if not config:
            return cls()

        values: dict[str, bool] = {}

        nested = config.get("extraction")
        if isinstance(nested, Mapping):
            for short_name, raw in nested.items():
                if f"{EXTRACTION_FLAG_PREFIX}{short_name}" in EXTRACTION_FLAG_NAMES:
                    values[str(short_name)] = bool(raw)

        for flag_name in EXTRACTION_FLAG_NAMES:
            if flag_name in config:
                values[flag_name.removeprefix(EXTRACTION_FLAG_PREFIX)] = bool(
                    config[flag_name]
                )

        return cls(**values)

    @classmethod
    def all_on(cls) -> ExtractionFlags:
        """Every flag ON — the ALL_ON corner of the combinatorial matrix."""
        return cls(
            wg9_temporal=True,
            wg10_provenance=True,
            wg11_assertion=True,
            prd057_metadata=True,
        )
