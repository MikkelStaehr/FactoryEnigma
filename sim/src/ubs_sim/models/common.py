"""Base model and shared field types."""

from __future__ import annotations

from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field, StringConstraints

from ubs_sim.rules import TOTAL_ROUNDS


class SimModel(BaseModel):
    """Base for all twin models: unknown fields are rejected."""

    model_config = ConfigDict(extra="forbid")


Id = Annotated[str, StringConstraints(pattern=r"^[A-Za-z0-9][A-Za-z0-9_.-]*$", max_length=64)]
Round = Annotated[int, Field(ge=1, le=TOTAL_ROUNDS)]


def duplicates(ids: list[str]) -> list[str]:
    """Ids that occur more than once, in first-seen order."""
    seen: set[str] = set()
    dupes: list[str] = []
    for i in ids:
        if i in seen and i not in dupes:
            dupes.append(i)
        seen.add(i)
    return dupes
