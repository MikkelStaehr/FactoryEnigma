"""Provenance-tagged numbers.

Every number that describes the real world, or an assumption about it, is a
:class:`Figure`: a value plus exactly one of

* ``source``   - an http(s) URL, or ``SPEC.md#<anchor>`` for locked game rules, or
* ``estimate`` - a written rationale.

An estimate may also say how sure it is (``confidence``: low, medium or high) and, for a
number, the ``interval`` it lies in. The agent team sets them on its own estimates
(SPEC.md#agent-team).

Estimates that are known placeholders contain the marker ``TODO`` in their
rationale, so they can be listed and replaced later (see SPEC.md#data-provenance).

Simulation state (current round, tons in a lot, ledger postings, ...) is not
tagged: it is derived from tagged inputs.
"""

from __future__ import annotations

import math
import re
from collections.abc import Iterator
from typing import Annotated, Any, Literal, Self

from pydantic import (
    AfterValidator,
    BaseModel,
    ConfigDict,
    SerializerFunctionWrapHandler,
    field_validator,
    model_serializer,
    model_validator,
)

SOURCE_PATTERN = re.compile(r"^(https?://\S+|SPEC\.md#[a-z0-9-]+)$")
TODO_MARKER = "TODO"

Confidence = Literal["low", "medium", "high"]


class Provenance(BaseModel):
    """Where a number (or an assumption) comes from: a source or an estimate."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    source: str | None = None
    estimate: str | None = None
    confidence: Confidence | None = None  # how sure an estimate is; estimates only

    @model_validator(mode="after")
    def _exactly_one_basis(self) -> Self:
        if (self.source is None) == (self.estimate is None):
            raise ValueError("exactly one of 'source' (URL) or 'estimate' (rationale) must be set")
        if self.confidence is not None and self.estimate is None:
            raise ValueError("'confidence' belongs to an estimate, not to a sourced number")
        if self.source is not None and not SOURCE_PATTERN.match(self.source):
            raise ValueError(
                f"source must be an http(s) URL or 'SPEC.md#<anchor>', got {self.source!r}"
            )
        if self.estimate is not None and not self.estimate.strip():
            raise ValueError("estimate rationale must not be empty")
        return self

    @model_serializer(mode="wrap")
    def _serialize(self, handler: SerializerFunctionWrapHandler) -> dict[str, Any]:
        # Keep YAML compact: value first, unset basis omitted.
        data = handler(self)
        ordered: dict[str, Any] = {"value": data["value"]} if "value" in data else {}
        ordered.update((k, v) for k, v in data.items() if k != "value" and v is not None)
        return ordered

    @property
    def is_estimate(self) -> bool:
        return self.estimate is not None

    @property
    def is_todo(self) -> bool:
        return self.estimate is not None and TODO_MARKER in self.estimate


class Figure(Provenance):
    """A number with provenance."""

    value: int | float
    interval: list[float] | None = None  # [low, high] around an estimate; estimates only

    @field_validator("value", mode="before")
    @classmethod
    def _reject_bool(cls, v: Any) -> Any:
        if isinstance(v, bool):
            raise ValueError("value must be a number, not a boolean")
        return v

    @field_validator("value")
    @classmethod
    def _finite(cls, v: int | float) -> int | float:
        if not math.isfinite(v):
            raise ValueError("value must be finite")
        return v

    @model_validator(mode="after")
    def _check_interval(self) -> Self:
        if self.interval is None:
            return self
        if self.estimate is None:
            raise ValueError("'interval' belongs to an estimate, not to a sourced number")
        if len(self.interval) != 2 or not all(math.isfinite(x) for x in self.interval):
            raise ValueError("interval must be two finite numbers [low, high]")
        low, high = self.interval
        if not low <= self.value <= high:
            raise ValueError(f"interval [{low:g}, {high:g}] must contain the value {self.value:g}")
        return self


def _positive(f: Figure) -> Figure:
    if f.value <= 0:
        raise ValueError(f"value must be > 0, got {f.value}")
    return f


def _non_negative(f: Figure) -> Figure:
    if f.value < 0:
        raise ValueError(f"value must be >= 0, got {f.value}")
    return f


def _fraction(f: Figure) -> Figure:
    if not 0 < f.value <= 1:
        raise ValueError(f"value must be in (0, 1], got {f.value}")
    return f


def _share(f: Figure) -> Figure:
    if not 0 <= f.value <= 1:
        raise ValueError(f"value must be in [0, 1], got {f.value}")
    return f


PositiveFigure = Annotated[Figure, AfterValidator(_positive)]
NonNegativeFigure = Annotated[Figure, AfterValidator(_non_negative)]
FractionFigure = Annotated[Figure, AfterValidator(_fraction)]
ShareFigure = Annotated[Figure, AfterValidator(_share)]


def iter_provenance(obj: Any, path: str = "") -> Iterator[tuple[str, Provenance]]:
    """Yield ``(path, provenance)`` for every Provenance/Figure nested in ``obj``."""
    if isinstance(obj, Provenance):
        yield path, obj
    elif isinstance(obj, BaseModel):
        for name in type(obj).model_fields:
            yield from iter_provenance(getattr(obj, name), f"{path}.{name}" if path else name)
    elif isinstance(obj, list | tuple):
        for i, item in enumerate(obj):
            yield from iter_provenance(item, f"{path}[{i}]")
    elif isinstance(obj, dict):
        for key, item in obj.items():
            yield from iter_provenance(item, f"{path}.{key}" if path else str(key))
