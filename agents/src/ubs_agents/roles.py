"""Which staff members take part as agents, and their system prompts."""

from __future__ import annotations

from dataclasses import dataclass
from functools import cache
from pathlib import Path

from ubs_sim import FactoryState
from ubs_sim.enums import StaffRole

PROMPTS = Path(__file__).with_name("prompts")

# Speaking order in a round: the leader first, the money last before the decision.
ORDER = [
    StaffRole.PROJECT_MANAGER,
    StaffRole.PROCESS_ENGINEER,
    StaffRole.AUTOMATION_OT_ENGINEER,
    StaffRole.DATA_ML_DEVELOPER,
    StaffRole.MAINTENANCE_MANAGER,
    StaffRole.SHIFT_SUPERVISOR,
    StaffRole.RISK_MANAGER,
    StaffRole.CONSULTANT,
    StaffRole.CONTROLLER,
]


@dataclass(frozen=True)
class Agent:
    staff_id: str
    role: StaffRole
    name: str | None = None
    specialty: str | None = None
    hours_per_month: float | None = None

    @property
    def label(self) -> str:
        return f"{self.staff_id} ({self.role.value})"


def active_agents(state: FactoryState) -> list[Agent]:
    """Staff employed this round take part; operators are shift crews, not agents."""
    r = state.current_round
    agents = [
        Agent(s.id, s.role, s.name, s.specialty, s.hours_per_month)
        for s in state.staff
        if s.employed_in(r) and s.role is not StaffRole.OPERATOR
    ]
    return sorted(agents, key=lambda a: (ORDER.index(a.role), a.staff_id))


def find(agents: list[Agent], role: StaffRole) -> Agent | None:
    return next((a for a in agents if a.role is role), None)


@cache
def common_prompt() -> str:
    return (PROMPTS / "common.md").read_text(encoding="utf-8")


@cache
def _role_text(role: StaffRole) -> str:
    return (PROMPTS / f"{role.value}.md").read_text(encoding="utf-8")


def role_prompt(agent: Agent) -> str:
    text = _role_text(agent.role) + f"\nYour staff id is `{agent.staff_id}`."
    if agent.role is StaffRole.CONSULTANT:
        text += (
            f"\nYour specialty: {agent.specialty or 'not specified'}. "
            f"Paid hours this month: {agent.hours_per_month or 0:g}."
        )
    return text
