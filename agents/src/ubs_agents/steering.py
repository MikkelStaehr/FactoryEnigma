"""The steering committee (the user): it decides an order the project manager approved
and the controller rejected, when the slack to when it is needed is 0 or below.

The run stops before the simulation and asks. In a terminal it asks there. Without one
(a run in the background), it writes the question to ``runs/<run_id>/steering/<key>.json``
and waits for the answer, which ``ubs-agents steer <run_id> godkend|afvis --begrundelse
...`` writes next to it. ``--no-escalation`` lets the controller's rejection stand.
"""

from __future__ import annotations

import json
import sys
import time
from collections.abc import Callable
from pathlib import Path
from typing import Literal

from ubs_agents.stages import Escalation, dump_decision

Answer = tuple[Literal["approve", "reject"], str]
Steering = Callable[[Escalation, str], Answer]

VERDICTS: dict[str, Literal["approve", "reject"]] = {
    "godkend": "approve",
    "afvis": "reject",
    "approve": "approve",
    "reject": "reject",
}


def _eur(value: float | None) -> str:
    return "ukendt" if value is None else f"EUR {value:,.0f}".replace(",", ".")


def escalation_text(esc: Escalation, run_id: str) -> str:
    d = esc.deadline
    decision = json.dumps(dump_decision(esc.item.decision), ensure_ascii=False)
    latest = f"r{d.latest}" if d.latest else "ingen"
    after = esc.free_after_reserve_eur - (esc.commitment_eur or 0) - esc.reserve_eur
    return "\n".join(
        [
            "",
            f"STYREGRUPPEN: kørsel {run_id}, runde {d.now} ({esc.key})",
            "Controlleren har afvist en bestilling, som projektlederen har godkendt, og "
            "luften er 0 eller negativ. Kørslen venter før simuleringen.",
            f"Bestilling: {decision}",
            f"Projektlederens begrundelse: {esc.item.rationale}",
            f"Controllerens begrundelse: {esc.controller_reason}",
            f"Frist og luft: klar senest r{d.need_round} ({d.need_what}); seneste "
            f"bestillingsrunde {latest}; luft {d.slack} runde(r); bestilt nu: klar "
            f"r{d.ready_if_now}",
            f"Budget: binder {_eur(esc.commitment_eur)} plus reserve "
            f"{_eur(esc.reserve_eur)}; frit efter reserven {_eur(esc.free_after_reserve_eur)}"
            f" før, {_eur(after)} efter",
        ]
    )


def _question_path(runs_dir: Path, run_id: str, key: str) -> Path:
    return runs_dir / run_id / "steering" / f"{key}.json"


def _answer_path(question: Path) -> Path:
    return question.with_name(question.stem + ".answer.json")


def wait_for_answer(
    question: Path, poll_seconds: float = 2.0, timeout: float | None = None
) -> Answer:
    answer = _answer_path(question)
    waited = 0.0
    while not answer.exists():
        if timeout is not None and waited >= timeout:
            raise TimeoutError(f"no answer to {question}")
        time.sleep(poll_seconds)
        waited += poll_seconds
    data = json.loads(answer.read_text(encoding="utf-8"))
    return data["answer"], data["reason"]


def terminal_steering(runs_dir: Path) -> Steering:
    """Ask in the terminal, or (without one) through the files and `ubs-agents steer`."""

    def ask(esc: Escalation, run_id: str) -> Answer:
        text = escalation_text(esc, run_id)
        if sys.stdin.isatty():
            print(text)
            while True:
                verdict = VERDICTS.get(input("Godkend eller afvis? ").strip().lower())
                if verdict:
                    break
                print("Svar godkend eller afvis.")
            reason = input("Begrundelse: ").strip()
            return verdict, reason
        question = _question_path(runs_dir, run_id, esc.key)
        question.parent.mkdir(parents=True, exist_ok=True)
        question.write_text(
            json.dumps({"key": esc.key, "text": text}, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        print(text)
        print(
            f'Svar med: ubs-agents steer {run_id} godkend|afvis --begrundelse "..."',
            flush=True,
        )
        return wait_for_answer(question)

    return ask


def pending(runs_dir: Path, run_id: str) -> list[Path]:
    folder = runs_dir / run_id / "steering"
    if not folder.exists():
        return []
    questions = sorted(p for p in folder.glob("*.json") if not p.name.endswith(".answer.json"))
    return [q for q in questions if not _answer_path(q).exists()]


def answer(runs_dir: Path, run_id: str, verdict: str, reason: str, key: str | None = None) -> Path:
    """Write the steering committee's answer to a waiting question."""
    choice = VERDICTS.get(verdict.strip().lower())
    if choice is None:
        raise ValueError("svar godkend eller afvis")
    waiting = pending(runs_dir, run_id)
    if key is not None:
        waiting = [q for q in waiting if q.stem == key]
    if not waiting:
        raise LookupError(f"ingen spørgsmål venter på svar i kørsel {run_id}")
    if len(waiting) > 1:
        keys = ", ".join(q.stem for q in waiting)
        raise LookupError(f"flere spørgsmål venter ({keys}): vælg et med --item")
    path = _answer_path(waiting[0])
    path.write_text(
        json.dumps({"answer": choice, "reason": reason}, ensure_ascii=False), encoding="utf-8"
    )
    return path
