"""Where Industry 4.5 is covered in a round, and so where its effects apply
(SPEC.md#industry-45-effects).

Coverage is read from the state at the start of the round: the machines that are
operational in it. A step is covered by a requirement when an operational machine on one
of its running lines contributes it; legacy steps are never covered.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from ubs_sim.enums import FlowStage, I45Requirement, MachineCategory, MachineStatus
from ubs_sim.models import FactoryState


@dataclass
class I45Coverage:
    # Per step on new lines: the requirements its running lines' machines contribute
    steps: dict[FlowStage, set[I45Requirement]] = field(default_factory=dict)
    # An operational machine or system brings ERP orders to the lines
    erp: bool = False
    # Process machines under predictive maintenance: by their spec, or a kit monitors them
    monitored: set[str] = field(default_factory=set)
    # Tested steps whose samples an operational lab instrument screens fast
    rapid_steps: set[FlowStage] = field(default_factory=set)

    def covers(self, stage: FlowStage, requirement: I45Requirement) -> bool:
        return requirement in self.steps.get(stage, set())


def coverage(state: FactoryState, round_: int | None = None) -> I45Coverage:
    r = state.current_round if round_ is None else round_
    specs = {s.id: s for s in state.machine_catalog}
    operational = [
        m for m in state.machines if state.machine_status(m, r) is MachineStatus.OPERATIONAL
    ]
    result = I45Coverage()
    for step in state.process_steps:
        if step.legacy is not None and step.legacy.operational_in(r):
            continue
        reqs: set[I45Requirement] = set()
        for line in step.lines:
            on_line = [m for m in state.machines if m.line_id == line.id]
            process = [m for m in on_line if specs[m.spec_id].category is MachineCategory.PROCESS]
            if not process or any(
                state.machine_status(m, r) is not MachineStatus.OPERATIONAL for m in process
            ):
                continue  # the line does not run
            for m in on_line:
                if state.machine_status(m, r) is MachineStatus.OPERATIONAL:
                    reqs.update(specs[m.spec_id].industry45)
        if reqs:
            result.steps[step.stage] = reqs
    pdm = I45Requirement.PREDICTIVE_MAINTENANCE
    for m in operational:
        spec = specs[m.spec_id]
        if I45Requirement.ERP_TO_LINE in spec.industry45:
            result.erp = True
        if spec.category is MachineCategory.PROCESS and pdm in spec.industry45:
            result.monitored.add(m.id)
        if m.monitors is not None and pdm in spec.industry45:
            result.monitored.add(m.monitors)
        if spec.category is MachineCategory.LAB_INSTRUMENT:
            result.rapid_steps.update(spec.rapid_test_steps)
    return result
