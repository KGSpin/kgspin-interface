"""Typed per-type metadata containers.

`Entity.metadata` is an open ``dict[str, object]`` bag: anything goes, nothing
is validated, and a consumer reading it cannot tell which shape to expect.
:class:`TypeMetadataContainer` is the **typed sibling** — append-only, never a
replacement. The legacy bag stays exactly as it is (append-only
policy); nothing is renamed and nothing migrates.

**What "strictly typed" means here, and why the payload is `JsonValue`.**
The container's *structure* is strict: which entity-type or relation-type the
bag describes, and which schema its payload conforms to, are both required.
The *payload* is bounded to JSON rather than to a concrete model, because
this repo is the domain-agnostic contract layer — binding the payload to a
consumer's metadata model would embed that consumer's domain vocabulary in
an engine every other consumer also loads. The payload's real shape is named
by :attr:`TypeMetadataContainer.schema_ref`, a pointer into the resource
registry, so a consumer that *does* know the shape validates against the
registered schema.

A consumer with a concrete model can parametrize the generic directly::

    TypeMetadataContainer[MyFilingMetadata](
        type_name="filing", payload=MyFilingMetadata(...)
    )

**Name adjacency — read this before grepping.**
``kgspin_interface.resources.typed_metadata`` is an existing *function* that
resolves a `Resource`'s metadata to its registered class. It is unrelated to
this container and to the ``typed_metadata`` *field* 0.33.0 adds to the
graph DTOs. Same word, three namespaces: a module-level helper, a DTO field,
and this class. The naming collision is a known open item.
"""

from __future__ import annotations

from typing import Generic, TypeVar

from pydantic import BaseModel, ConfigDict, Field, JsonValue

__all__ = ["TypeMetadataContainer"]

MetadataT = TypeVar("MetadataT")
"""The payload type. Unbounded so `JsonValue` — the domain-agnostic default
used by the DTO fields — is a legal parametrization alongside a consumer's
own `BaseModel`."""


class TypeMetadataContainer(BaseModel, Generic[MetadataT]):
    """A per-entity-type / per-relation-type metadata bag with a declared shape.

    Frozen + ``extra="forbid"``: the container describes metadata already
    attached to a node or edge, and an unrecognized key means a contract
    version mismatch.

    :attr:`type_name` is the bundle-defined entity-type or relation-type this
    bag describes — it is carried explicitly rather than inferred from the
    enclosing DTO so a container stays self-describing once detached from it
    (in a log line, a diff, a message payload).

    **Emptiness.** A container carrying only `type_name` is *not* empty and
    the serializer keeps it: the producer set that string deliberately, and
    "this node has company-type metadata, currently unpopulated" is a
    different claim from "this node has no metadata". Only a wholly-null
    container is dropped. See `kgspin_interface.serializers.defaults._is_empty`
    for the one structural rule that governs this for every gated field.
    """

    model_config = ConfigDict(frozen=True, extra="forbid")

    type_name: str = Field(
        min_length=1,
        description=(
            "The bundle-defined entity-type or relation-type this metadata "
            "describes. A type NAME, never an instance id — a container "
            "keyed by an individual entity would put instance data in a "
            "per-type slot."
        ),
    )
    schema_ref: str | None = Field(
        default=None,
        description=(
            "Optional resource-registry reference naming the schema the "
            "payload conforms to. The domain-agnostic escape hatch: the "
            "engine does not know the payload's shape, but it can carry the "
            "pointer to whoever does. None ⇒ the payload is unschematized "
            "JSON and a consumer must treat it defensively."
        ),
    )
    payload: MetadataT | None = Field(
        default=None,
        description=(
            "The metadata itself. Typed as `JsonValue` on the port DTOs; a "
            "consumer with a concrete model parametrizes the generic and "
            "gets full validation."
        ),
    )


JsonMetadataContainer = TypeMetadataContainer[JsonValue]
"""The concrete parametrization the `GraphStore` port DTOs use.

Named so the DTO field annotations stay readable and so there is exactly one
parametrization on the wire — a second one would fork the JSON schema the
port publishes.
"""
