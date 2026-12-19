"""Buffers and storage between flow stages."""

from __future__ import annotations

from typing import Self

from pydantic import model_validator

from ubs_sim.enums import BufferKind, FlowStage
from ubs_sim.figure import PositiveFigure
from ubs_sim.models.common import Id, SimModel


class Buffer(SimModel):
    """A buffer or storage (bin, silo, bag store, warehouse) between two flow stages.

    Raw receipt, the storage stage and shipping are represented by buffers.
    Lots waiting for germination tests also occupy buffer capacity.
    """

    id: Id
    name: str | None = None
    kind: BufferKind
    capacity_t: PositiveFigure
    zone_id: Id
    from_stage: FlowStage | None = None
    to_stage: FlowStage | None = None

    @model_validator(mode="after")
    def _check_stages(self) -> Self:
        if self.from_stage is None and self.to_stage is None:
            raise ValueError(f"buffer {self.id!r} must have from_stage and/or to_stage")
        if (
            self.from_stage is not None
            and self.to_stage is not None
            and self.from_stage.order >= self.to_stage.order
        ):
            raise ValueError(
                f"buffer {self.id!r}: from_stage {self.from_stage.value} must come before "
                f"to_stage {self.to_stage.value} in the flow"
            )
        return self
