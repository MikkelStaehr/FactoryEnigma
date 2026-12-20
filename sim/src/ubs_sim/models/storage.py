"""Buffers and storage between flow stages."""

from __future__ import annotations

from typing import Self

from pydantic import model_validator

from ubs_sim.calendar import months_to_rounds
from ubs_sim.enums import ADDABLE_STAGES, BufferKind, FlowStage
from ubs_sim.figure import NonNegativeFigure, PositiveFigure
from ubs_sim.models.common import Id, Round, SimModel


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
    price_eur: PositiveFigure | None = None
    lead_time_months: NonNegativeFigure | None = None
    useful_life_years: PositiveFigure | None = None
    ordered_round: Round | None = None  # None: exists from the start of the scenario

    @model_validator(mode="after")
    def _check_stages(self) -> Self:
        if self.from_stage is None and self.to_stage is None:
            raise ValueError(f"buffer {self.id!r} must have from_stage and/or to_stage")
        # An added step's place is in the state, so the state checks buffers that touch
        # one (FactoryState._check_buffers).
        if (
            self.from_stage is not None
            and self.to_stage is not None
            and not {self.from_stage, self.to_stage} & ADDABLE_STAGES
            and self.from_stage.order >= self.to_stage.order
        ):
            raise ValueError(
                f"buffer {self.id!r}: from_stage {self.from_stage.value} must come before "
                f"to_stage {self.to_stage.value} in the flow"
            )
        return self

    def ready_round(self) -> int:
        """First round the buffer can hold lots (before any building constraint)."""
        if self.ordered_round is None:
            return 1
        lead = self.lead_time_months.value if self.lead_time_months is not None else 0
        return self.ordered_round + months_to_rounds(lead)
