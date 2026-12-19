"""``ubs-agents apply-answers``: from UBS's answers to changed model values.

1. Read data/questions_for_ubs.md: the open questions that have an answer from UBS.
2. The summarizer model reads each answer and lists the scenario values it gives, each
   with the words of the answer that give it (checked to be in the answer).
3. Show the changes. Nothing changes yet; the plan is kept on disk, keyed by the
   contents of the questions file and the scenario.
4. ``--apply`` makes exactly the changes shown:
   - each value in the scenario gets the new number, with ``source:
     SPEC.md#answers-from-ubs`` (legacy numbers stay estimates that cite the answer),
   - SPEC.md gets a row per answer under "Answers from UBS",
   - the question moves to "Besvaret" with an "Anvendt:" line.
   If the files changed since the preview, it shows the new plan instead.
"""

from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass
from datetime import date
from pathlib import Path

from ubs_agents.budget import BudgetExceeded
from ubs_agents.calls import AgentCaller
from ubs_agents.scenario_values import Change as ValueChange
from ubs_agents.scenario_values import (
    ScenarioValue,
    apply_changes,
    catalog,
    format_number,
)
from ubs_agents.schemas import AnswerChange, AnswerPlanItem, AnswerPlanSubmission
from ubs_agents.ubs_questions import Question, QuestionsFile

SPEC_SECTION = "## Answers from UBS"

ANSWERS_SYSTEM = "You turn a plant owner's answers into exact model values. You never guess."

ANSWERS_TASK = """# Turn UBS's answers into model values
For each question below, read UBS's answer and list the model values it gives:
- Use only paths from the model values list. The value must be in the unit of the current
  value (a share as 0.88, not 88 %; EUR not DKK unless the path says DKK).
- For each change, quote the words of the answer that give the value, verbatim.
- If the answer gives no number for a model value (a qualitative answer, or a value the
  model does not have), list no change and say why in `note`. Never guess a number the
  answer does not give.
Call submit_answer_plan with one item per question id.

# Questions with answers from UBS
{questions}

# Model values (path = current value, basis)
{values}"""


def _norm(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip().casefold()


def plan_key(questions_text: str, scenario_text: str) -> str:
    return hashlib.sha256((questions_text + "\0" + scenario_text).encode()).hexdigest()[:16]


@dataclass
class Plan:
    items: list[AnswerPlanItem]
    questions: list[Question]

    def item(self, question_id: str) -> AnswerPlanItem:
        found = next((i for i in self.items if i.question_id == question_id), None)
        return found or AnswerPlanItem(question_id=question_id)

    def value_changes(self) -> list[ValueChange]:
        return [
            ValueChange(
                c.path, c.value, f"UBS answer {i.question_id} (SPEC.md#answers-from-ubs): {c.quote}"
            )
            for i in self.items
            for c in i.changes
        ]


# ---------------------------------------------------------------------- planning


def _change_problems(
    change: AnswerChange,
    question: Question,
    values: dict[str, ScenarioValue],
    scenario_text: str,
) -> list[str]:
    if change.path not in values:
        return [f"{question.id}: {change.path!r} is not a model value; use a path from the list"]
    if _norm(change.quote) not in _norm(question.answer):
        return [f"{question.id}: the quote {change.quote!r} is not in UBS's answer; quote it"]
    try:
        apply_changes(scenario_text, [ValueChange(change.path, change.value, "check")])
    except Exception as exc:  # the scenario's own validation explains why
        return [f"{question.id}: {change.path} = {change.value:g} is not valid: {exc}"]
    return []


def make_plan(
    caller: AgentCaller, pending: list[Question], scenario_text: str
) -> tuple[Plan, list[str]]:
    """Ask the summarizer model which values each answer sets; keep only valid changes."""
    values = catalog(scenario_text)
    by_id = {q.id: q for q in pending}

    def check(sub: AnswerPlanSubmission) -> list[str]:
        problems = [
            f"{item.question_id!r} is not one of the questions"
            for item in sub.items
            if item.question_id not in by_id
        ]
        for item in sub.items:
            question = by_id.get(item.question_id)
            for change in item.changes if question else []:
                problems += _change_problems(change, question, values, scenario_text)
        changes = [ValueChange(c.path, c.value, "check") for i in sub.items for c in i.changes]
        if not problems and changes:
            try:
                apply_changes(scenario_text, changes)
            except Exception as exc:
                problems.append(f"the changes do not fit together: {exc}")
        return problems

    questions_text = "\n\n".join(
        f"## {q.id}: {q.text}\nTeam estimate meanwhile: {q.estimate}\n"
        f"Values the team expected it to affect: {', '.join(q.paths) or 'none'}\n"
        f"Answer from UBS: {q.answer}"
        for q in pending
    )
    values_text = "\n".join(
        f"- {v.path} = {format_number(v.value)} ({v.basis})" for v in values.values()
    )
    try:
        sub, errors = caller.call(
            agent=None,
            stage="answers",
            task=ANSWERS_TASK.format(questions=questions_text, values=values_text),
            submission=AnswerPlanSubmission,
            tool_name="submit_answer_plan",
            tool_description="Submit the model values each answer gives.",
            effort=caller.config.effort.summarizer,
            system=(ANSWERS_SYSTEM,),
            include_briefing=False,
            meta={
                "questions": [{"id": q.id, "answer": q.answer, "paths": q.paths} for q in pending]
            },
            validate=check,
        )
    except BudgetExceeded as exc:
        return Plan([], pending), [str(exc)]
    if sub is None:
        return Plan([], pending), errors
    items = []
    for item in sub.items:
        question = by_id.get(item.question_id)
        if question is None:
            continue
        kept = [c for c in item.changes if not _change_problems(c, question, values, scenario_text)]
        dropped = len(item.changes) - len(kept)
        note = item.note
        if dropped:
            note = f"{note} ({dropped} change(s) left out: not valid)".strip()
        items.append(AnswerPlanItem(question_id=item.question_id, changes=kept, note=note))
    plan = Plan(items, pending)
    try:
        apply_changes(scenario_text, plan.value_changes())
    except Exception as exc:
        return Plan([AnswerPlanItem(question_id=q.id) for q in pending], pending), [str(exc)]
    return plan, errors


def save_plan(plan: Plan, path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    data = {"items": [i.model_dump(mode="json") for i in plan.items]}
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")


def load_plan(path: Path, pending: list[Question]) -> Plan | None:
    if not path.exists():
        return None
    sub = AnswerPlanSubmission.model_validate_json(path.read_text(encoding="utf-8"))
    return Plan(sub.items, pending)


# ---------------------------------------------------------------------- showing


def preview(plan: Plan, values: dict[str, ScenarioValue], scenario_name: str) -> str:
    lines = [f"Svar fra UBS, der ikke er anvendt endnu: {len(plan.questions)}", ""]
    for q in plan.questions:
        item = plan.item(q.id)
        lines.append(f"{q.id}: {q.text}")
        lines.append(f"  Svar: {' '.join(q.answer.split())}")
        if item.changes:
            lines.append(f"  Ændrer i {scenario_name}:")
            for c in item.changes:
                v = values[c.path]
                lines.append(
                    f"    {c.path}: {format_number(v.value)} ({v.basis}) -> "
                    f"{format_number(c.value)}   «{c.quote}»"
                )
                if v.shared_with:
                    lines.append(f"      samme YAML-anker, ændres også: {', '.join(v.shared_with)}")
        else:
            lines.append("  Ingen tal i modellen ændres. Svaret står i SPEC.md og i briefingen.")
        if item.note:
            lines.append(f"  Bemærk: {item.note}")
        lines.append("")
    lines.append(
        f'Desuden: hvert svar får en række i SPEC.md under "{SPEC_SECTION[3:]}", og '
        'spørgsmålene flyttes til "Besvaret".'
    )
    return "\n".join(lines)


# ---------------------------------------------------------------------- applying


def _cell(text: str) -> str:
    return " ".join(text.replace("|", "/").split())


def change_summary(item: AnswerPlanItem, values: dict[str, ScenarioValue]) -> str:
    return "; ".join(
        f"`{c.path}` {format_number(values[c.path].value)} → {format_number(c.value)}"
        for c in item.changes
    )


def add_spec_rows(spec: str, rows: list[str]) -> str:
    """Append rows to the table under "## Answers from UBS"."""
    lines = spec.split("\n")
    try:
        start = lines.index(SPEC_SECTION)
    except ValueError as exc:
        raise ValueError(f"SPEC.md has no {SPEC_SECTION!r} section") from exc
    end = next((i for i in range(start + 1, len(lines)) if lines[i].startswith("## ")), len(lines))
    table = [i for i in range(start + 1, end) if lines[i].startswith("|")]
    if not table:
        raise ValueError(f"SPEC.md: no table under {SPEC_SECTION!r}")
    at = table[-1] + 1
    return "\n".join([*lines[:at], *rows, *lines[at:]])


def apply_plan(
    plan: Plan,
    questions: QuestionsFile,
    scenario_path: Path,
    spec_path: Path,
    today: date | None = None,
) -> list[str]:
    """Make the plan's changes in the scenario, SPEC.md and the questions file."""
    day = (today or date.today()).isoformat()
    scenario_text = scenario_path.read_text(encoding="utf-8")
    values = catalog(scenario_text)
    changes = plan.value_changes()
    new_scenario = apply_changes(scenario_text, changes) if changes else scenario_text
    rows, done = [], []
    for q in plan.questions:
        item = plan.item(q.id)
        summary = change_summary(item, values)
        rows.append(
            f"| {q.id} | {_cell(q.text)} | {_cell(q.answer)} | {summary or 'none'} | {day} |"
        )
        note = (
            f"{day}: {summary}" if summary else f"{day}: ingen tal i modellen ændret"
        ) + " (se SPEC.md#answers-from-ubs)"
        questions.mark_applied(q.id, note)
        done.append(f"{q.id}: {summary or 'ingen tal ændret'}")
    new_spec = add_spec_rows(spec_path.read_text(encoding="utf-8"), rows)
    # Write only after every step above has succeeded.
    if new_scenario != scenario_text:
        scenario_path.write_text(new_scenario, encoding="utf-8")
    spec_path.write_text(new_spec, encoding="utf-8")
    questions.save()
    return done
