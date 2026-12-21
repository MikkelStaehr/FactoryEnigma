"""Industry 4.5 status per round (SPEC.md#industry-45-evaluation).

The rule is an estimate: a requirement counts as met from what installed,
operational machines contribute (``MachineSpec.industry45``).
"""

from __future__ import annotations

from ubs_sim.engine.flow import MonthResult
from ubs_sim.engine.report import I45Status
from ubs_sim.enums import FlowStage, I45Requirement, MachineCategory, MachineStatus
from ubs_sim.models import FactoryState

# Requirements that every running step on new equipment must cover.
PER_STEP = (
    I45Requirement.NO_MANUAL_ENTRY,
    I45Requirement.LOT_TRACEABILITY,
    I45Requirement.INLINE_QUALITY,
    I45Requirement.ENERGY_PER_TON,
)


def evaluate(
    state: FactoryState, month: MonthResult, bottleneck: FlowStage | None
) -> list[I45Status]:
    specs = {s.id: s for s in state.machine_catalog}
    running = [
        stage
        for stage, runners in month.lines.items()
        if runners and sum(r.schedule.total for r in runners) > 0
    ]
    legacy = sorted(s.value for s in running if month.equipment[s] == "legacy")
    operational = [
        m for m in state.machines if state.machine_status(m) is MachineStatus.OPERATIONAL
    ]
    covered: dict[FlowStage, set[I45Requirement]] = {}
    for stage in running:
        reqs: set[I45Requirement] = set()
        for runner in month.lines[stage]:
            for _, spec in runner.machines:
                reqs.update(spec.industry45)
        covered[stage] = reqs

    def status(req: I45Requirement, met: bool, reason: str) -> I45Status:
        return I45Status(requirement=req, met=met, reason=reason)

    results: list[I45Status] = []
    legacy_reason = f"legacy equipment runs ({', '.join(legacy)})" if legacy else ""

    for req in PER_STEP:
        if legacy:
            results.append(status(req, False, legacy_reason))
        elif not running:
            results.append(status(req, False, "no step runs this round"))
        else:
            missing = sorted(s.value for s in running if req not in covered[s])
            results.append(
                status(
                    req,
                    not missing,
                    f"not covered on: {', '.join(missing)}" if missing else "all running steps",
                )
            )

    critical = [m for m in operational if specs[m.spec_id].critical]
    lacking = sorted(
        m.id for m in critical if I45Requirement.MACHINE_DATA not in specs[m.spec_id].industry45
    )
    if legacy:
        results.append(status(I45Requirement.MACHINE_DATA, False, legacy_reason))
    elif not critical:
        results.append(status(I45Requirement.MACHINE_DATA, False, "no critical machines"))
    else:
        reason = f"no automatic data: {', '.join(lacking)}" if lacking else "all critical machines"
        results.append(status(I45Requirement.MACHINE_DATA, not lacking, reason))

    if bottleneck is None:
        results.append(status(I45Requirement.PREDICTIVE_MAINTENANCE, False, "no bottleneck"))
    elif month.equipment[bottleneck] != "new":
        results.append(
            status(
                I45Requirement.PREDICTIVE_MAINTENANCE,
                False,
                f"bottleneck {bottleneck.value} is not on new equipment",
            )
        )
    else:
        machines = [
            (m, spec)
            for r in month.lines[bottleneck]
            for m, spec in r.machines
            if spec.category is MachineCategory.PROCESS
        ]
        lacking = sorted(
            m.id
            for m, spec in machines
            if I45Requirement.PREDICTIVE_MAINTENANCE not in spec.industry45
        )
        reason = (
            f"bottleneck machines without it: {', '.join(lacking)}"
            if lacking
            else f"all machines on bottleneck {bottleneck.value}"
        )
        results.append(status(I45Requirement.PREDICTIVE_MAINTENANCE, not lacking, reason))

    erp = [m.id for m in operational if I45Requirement.ERP_TO_LINE in specs[m.spec_id].industry45]
    if legacy:
        results.append(status(I45Requirement.ERP_TO_LINE, False, legacy_reason))
    else:
        reason = f"via {', '.join(sorted(erp))}" if erp else "no system connects ERP to the lines"
        results.append(status(I45Requirement.ERP_TO_LINE, bool(erp) and bool(running), reason))

    order = list(I45Requirement)
    return sorted(results, key=lambda s: order.index(s.requirement))


def describe(statuses: list[I45Status]) -> str:
    """ "x/7: the requirements met" in one line, for summaries."""
    met = [s.requirement.value for s in statuses if s.met]
    return f"{len(met)}/{len(I45Requirement)}: " + (", ".join(met) if met else "none met")
