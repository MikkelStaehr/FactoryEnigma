"""Decisions (actions) for a round (SPEC.md#decisions).

Each decision is applied to a copy of the state, which is then validated with the
factory-twin rules. If either step fails, the decision is rejected with the reason
and the round continues with the remaining decisions.
"""

from __future__ import annotations

from typing import Annotated, Any, Literal

from pydantic import Field, TypeAdapter, ValidationError

from ubs_sim.calendar import campaign_window
from ubs_sim.engine.report import DecisionOutcome
from ubs_sim.enums import ADDABLE_PLACES, ADDABLE_STAGES, CapexCategory, FlowStage, StaffRole
from ubs_sim.models import Buffer, Building, FactoryState, Line, MachineSpec, UtilityUnit, Zone
from ubs_sim.models.common import Id, Round, SimModel
from ubs_sim.rules import ROLE_WAGE_CLASS, TOTAL_ROUNDS, hourly_rate_dkk


class DecisionError(ValueError):
    """A decision that cannot be applied; the message is the reason."""


class _Decision(SimModel):
    def apply(self, data: dict[str, Any], state: FactoryState) -> str:
        """Change ``data`` (a dump of ``state``) and return a one-line summary."""
        raise NotImplementedError


def _capex(
    data: dict[str, Any],
    round_: int,
    category: CapexCategory,
    amount: float,
    description: str,
    ref_id: str,
    useful_life: Any,
) -> None:
    data["ledger"]["capex_budget"]["entries"].append(
        {
            "round": round_,
            "category": category,
            "amount_eur": amount,
            "description": description,
            "ref_id": ref_id,
            "useful_life_years": useful_life.model_dump() if useful_life is not None else None,
        }
    )


def _step(data: dict[str, Any], stage: FlowStage) -> dict[str, Any]:
    step = next((s for s in data["process_steps"] if s["stage"] is stage), None)
    if step is None:
        raise DecisionError(f"{stage.value} is not in the flow; add it first with add_process_step")
    return step


class AddProcessStep(_Decision):
    """Add an optional step to the flow, at its own place (SPEC.md#process-flow). It is
    part of the flow from the round one of its lines runs; until then lots bypass it."""

    action: Literal["add_process_step"] = "add_process_step"
    stage: FlowStage
    after: FlowStage | None = Field(
        default=None,
        description="Its place: the step it follows, one of its allowed places (optical "
        "sorting: grinding, the default, or cleaning_calibration, before the first "
        "germination test); pre-cleaning and priming have one place each",
    )

    def apply(self, data: dict[str, Any], state: FactoryState) -> str:
        addable = ", ".join(sorted(s.value for s in ADDABLE_STAGES))
        if self.stage not in ADDABLE_STAGES:
            raise DecisionError(f"only these steps can be added: {addable}")
        present = next((s for s in state.process_steps if s.stage is self.stage), None)
        if present is not None:
            where = present.after.value if present.after else "?"
            raise DecisionError(
                f"{self.stage.value} is already in the flow, after {where} (one place at a "
                "time: remove it first to move it)"
            )
        places = ADDABLE_PLACES[self.stage]
        after = self.after or places[0]
        if after not in places:
            allowed = ", ".join(s.value for s in places)
            raise DecisionError(f"{self.stage.value} can stand after {allowed}, not {after.value}")
        data["process_steps"].append({"stage": self.stage, "after": after, "lines": []})
        return f"process step {self.stage.value} added to the flow, after {after.value}"


class RemoveProcessStep(_Decision):
    """Take an added step out of the flow again. The locked steps cannot be removed, and
    a step with machines on its lines cannot either."""

    action: Literal["remove_process_step"] = "remove_process_step"
    stage: FlowStage

    def apply(self, data: dict[str, Any], state: FactoryState) -> str:
        if self.stage not in ADDABLE_STAGES:
            raise DecisionError(
                f"{self.stage.value} is a locked process step: it cannot be removed"
            )
        step = _step(data, self.stage)
        lines = {line["id"] for line in step["lines"]}
        on_lines = [m.id for m in state.machines if m.line_id in lines]
        if on_lines:
            raise DecisionError(
                f"{self.stage.value} has machines on its lines ({', '.join(on_lines)})"
            )
        data["process_steps"] = [s for s in data["process_steps"] if s["stage"] is not self.stage]
        return f"process step {self.stage.value} removed from the flow"


class AddMachineSpec(_Decision):
    action: Literal["add_machine_spec"] = "add_machine_spec"
    spec: MachineSpec

    def apply(self, data: dict[str, Any], state: FactoryState) -> str:
        data["machine_catalog"].append(self.spec.model_dump())
        return f"spec {self.spec.id} ({self.spec.manufacturer} {self.spec.model}) added"


class AddLine(_Decision):
    action: Literal["add_line"] = "add_line"
    stage: FlowStage
    line: Line

    def apply(self, data: dict[str, Any], state: FactoryState) -> str:
        if not self.stage.has_lines:
            raise DecisionError(f"{self.stage.value} is not a process step")
        _step(data, self.stage)["lines"].append(self.line.model_dump())
        return f"line {self.line.id} added to {self.stage.value}"


class OrderMachine(_Decision):
    action: Literal["order_machine"] = "order_machine"
    machine_id: Id
    spec_id: Id
    zone_id: Id
    line_id: Id | None = None
    install_start_round: Round | None = None
    monitors: Id | None = Field(
        default=None,
        description="Only for a condition-monitoring kit: the process machine it monitors",
    )

    def apply(self, data: dict[str, Any], state: FactoryState) -> str:
        spec = next((s for s in state.machine_catalog if s.id == self.spec_id), None)
        if spec is None:
            raise DecisionError(f"unknown machine spec {self.spec_id!r}")
        r = state.current_round
        data["machines"].append(
            {
                "id": self.machine_id,
                "spec_id": self.spec_id,
                "zone_id": self.zone_id,
                "line_id": self.line_id,
                "ordered_round": r,
                "install_start_round": self.install_start_round,
                "monitors": self.monitors,
            }
        )
        _capex(
            data,
            r,
            CapexCategory.MACHINES,
            spec.price_eur.value,
            f"machine {self.machine_id} ({spec.model})",
            self.machine_id,
            spec.useful_life_years,
        )
        return f"{self.machine_id} ({spec.model}) ordered for {spec.price_eur.value:,.0f} EUR"


class SetInstallStart(_Decision):
    action: Literal["set_install_start"] = "set_install_start"
    machine_id: Id
    install_start_round: Round

    def apply(self, data: dict[str, Any], state: FactoryState) -> str:
        machine = next((m for m in state.machines if m.id == self.machine_id), None)
        if machine is None or machine.ordered_round is None:
            raise DecisionError(f"machine {self.machine_id!r} is not ordered")
        r = state.current_round
        started = machine.install_round(state.spec(machine.spec_id))
        if started is not None and started < r:
            raise DecisionError(f"installation of {self.machine_id} started in round {started}")
        if self.install_start_round < r:
            raise DecisionError("installation cannot start in a past round")
        target = next(m for m in data["machines"] if m["id"] == self.machine_id)
        target["install_start_round"] = self.install_start_round
        return f"{self.machine_id} installation starts in round {self.install_start_round}"


class ScheduleRemoval(_Decision):
    action: Literal["schedule_removal"] = "schedule_removal"
    stage: FlowStage
    removal_round: Round

    def apply(self, data: dict[str, Any], state: FactoryState) -> str:
        if not self.stage.has_lines:
            raise DecisionError(f"{self.stage.value} is not a process step")
        legacy = state.step(self.stage).legacy
        r = state.current_round
        if legacy is None:
            raise DecisionError(f"{self.stage.value} has no legacy line")
        if legacy.removal_round is not None and legacy.removal_round <= r:
            raise DecisionError(
                f"legacy {self.stage.value} was already removed in round {legacy.removal_round}"
            )
        if self.removal_round < r:
            raise DecisionError("removal cannot be scheduled in a past round")
        _step(data, self.stage)["legacy"]["removal_round"] = self.removal_round
        return f"legacy {self.stage.value} removed in round {self.removal_round}"


class SetIntakeCutoff(_Decision):
    action: Literal["set_intake_cutoff"] = "set_intake_cutoff"
    campaign: int
    days_before_end: int = Field(ge=0)

    def apply(self, data: dict[str, Any], state: FactoryState) -> str:
        try:
            _, last = campaign_window(self.campaign)
        except ValueError as exc:
            raise DecisionError(str(exc)) from exc
        if last < state.current_round:
            raise DecisionError(f"campaign {self.campaign} is over")
        cutoffs = [c for c in data["intake_cutoffs"] if c["campaign"] != self.campaign]
        cutoffs.append({"campaign": self.campaign, "days_before_end": self.days_before_end})
        data["intake_cutoffs"] = cutoffs
        return (
            f"campaign {self.campaign}: cleaning stops starting new lots "
            f"{self.days_before_end} days before the end"
        )


class AddBuffer(_Decision):
    action: Literal["add_buffer"] = "add_buffer"
    buffer: Buffer

    def apply(self, data: dict[str, Any], state: FactoryState) -> str:
        b = self.buffer
        if b.price_eur is None or b.lead_time_months is None or b.useful_life_years is None:
            raise DecisionError(
                "a new buffer needs price_eur, lead_time_months and useful_life_years"
            )
        r = state.current_round
        dumped = b.model_dump()
        dumped["ordered_round"] = r
        data["buffers"].append(dumped)
        _capex(
            data,
            r,
            CapexCategory.CONSTRUCTION,
            b.price_eur.value,
            f"buffer {b.id}",
            b.id,
            b.useful_life_years,
        )
        return f"buffer {b.id} ({b.capacity_t.value:g} t) ordered"


class AddZone(_Decision):
    action: Literal["add_zone"] = "add_zone"
    zone: Zone

    def apply(self, data: dict[str, Any], state: FactoryState) -> str:
        data["site"]["zones"].append(self.zone.model_dump())
        return f"zone {self.zone.id} ({self.zone.kind.value}) added"


class AddBuilding(_Decision):
    action: Literal["add_building"] = "add_building"
    building: Building

    def apply(self, data: dict[str, Any], state: FactoryState) -> str:
        b = self.building
        if b.existing or b.price_eur is None or b.useful_life_years is None:
            raise DecisionError(
                "a new building needs existing=false, price_eur and useful_life_years"
            )
        r = state.current_round
        dumped = b.model_dump()
        dumped["ordered_round"] = r
        data["site"]["buildings"].append(dumped)
        _capex(
            data,
            r,
            CapexCategory.CONSTRUCTION,
            b.price_eur.value,
            f"building {b.id}",
            b.id,
            b.useful_life_years,
        )
        return f"building {b.id} ordered for {b.price_eur.value:,.0f} EUR"


class OrderUtilityUnit(_Decision):
    action: Literal["order_utility_unit"] = "order_utility_unit"
    unit: UtilityUnit

    def apply(self, data: dict[str, Any], state: FactoryState) -> str:
        u = self.unit
        r = state.current_round
        dumped = u.model_dump()
        dumped["ordered_round"] = r
        data["utilities"]["units"].append(dumped)
        _capex(
            data,
            r,
            CapexCategory.UTILITIES,
            u.price_eur.value,
            f"utility unit {u.id}",
            u.id,
            u.useful_life_years,
        )
        return f"utility unit {u.id} ({u.kind.value}) ordered"


class Hire(_Decision):
    action: Literal["hire"] = "hire"
    staff_id: Id
    role: StaffRole
    name: str | None = None
    hours_per_month: float | None = Field(default=None, gt=0)
    specialty: str | None = None  # a consultant's area of expertise

    def apply(self, data: dict[str, Any], state: FactoryState) -> str:
        if self.role is StaffRole.OPERATOR:
            raise DecisionError("operators are not hired one by one; shift crews follow the lines")
        wage_class = ROLE_WAGE_CLASS[self.role]
        data["staff"].append(
            {
                "id": self.staff_id,
                "name": self.name,
                "role": self.role,
                "wage_class": wage_class,
                "hourly_rate_dkk": hourly_rate_dkk(wage_class),
                "hired_round": state.current_round,
                "hours_per_month": self.hours_per_month,
                "specialty": self.specialty,
            }
        )
        detail = f" ({self.specialty})" if self.specialty else ""
        return f"{self.staff_id} hired as {self.role.value}{detail}"


class Fire(_Decision):
    action: Literal["fire"] = "fire"
    staff_id: Id

    def apply(self, data: dict[str, Any], state: FactoryState) -> str:
        r = state.current_round
        member = next((s for s in state.staff if s.id == self.staff_id), None)
        if member is None or not member.employed_in(r):
            raise DecisionError(f"{self.staff_id!r} is not employed")
        if r >= TOTAL_ROUNDS:
            raise DecisionError("firing in the last round has no effect")
        target = next(s for s in data["staff"] if s["id"] == self.staff_id)
        target["left_round"] = r + 1
        return f"{self.staff_id} leaves after round {r}"


Decision = Annotated[
    AddMachineSpec
    | AddProcessStep
    | RemoveProcessStep
    | AddLine
    | OrderMachine
    | SetInstallStart
    | ScheduleRemoval
    | SetIntakeCutoff
    | AddBuffer
    | AddZone
    | AddBuilding
    | OrderUtilityUnit
    | Hire
    | Fire,
    Field(discriminator="action"),
]
DECISION_ADAPTER: TypeAdapter[Decision] = TypeAdapter(Decision)


def _reason(exc: ValidationError) -> str:
    messages = []
    for error in exc.errors():
        msg = str(error["msg"]).removeprefix("Value error, ")
        msg = msg.replace("invalid factory state:\n- ", "").replace("\n- ", "; ")
        loc = ".".join(str(part) for part in error["loc"])
        messages.append(f"{loc}: {msg}" if loc else msg)
    return "; ".join(messages)


def apply_decisions(
    state: FactoryState, decisions: list[Any]
) -> tuple[FactoryState, list[DecisionOutcome], list[DecisionOutcome]]:
    """Apply decisions in order. Returns the new state, accepted and rejected outcomes."""
    accepted: list[DecisionOutcome] = []
    rejected: list[DecisionOutcome] = []
    for index, raw in enumerate(decisions):
        action = raw.get("action") if isinstance(raw, dict) else getattr(raw, "action", None)
        try:
            decision = raw if isinstance(raw, _Decision) else DECISION_ADAPTER.validate_python(raw)
        except ValidationError as exc:
            rejected.append(DecisionOutcome(index=index, action=action, detail=_reason(exc)))
            continue
        data = state.model_dump()
        try:
            summary = decision.apply(data, state)
            state = FactoryState.model_validate(data)
        except DecisionError as exc:
            rejected.append(DecisionOutcome(index=index, action=action, detail=str(exc)))
        except ValidationError as exc:
            rejected.append(DecisionOutcome(index=index, action=action, detail=_reason(exc)))
        else:
            accepted.append(DecisionOutcome(index=index, action=action, detail=summary))
    return state, accepted, rejected
