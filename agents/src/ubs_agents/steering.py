"""The steering committee (the user): it decides an order the project manager approved
and the controller rejected, when the slack to when it is needed is 0 or below.

The run stops before the simulation and asks. It writes the question to
``runs/<run_id>/steering/<key>.json``, sends a desktop notification, and waits for the
answer: typed in the terminal, when it has one, or written next to the question by
``ubs-agents steer <run_id> godkend|afvis --begrundelse ...``. With a time limit
(``--steer-timeout``, minutes), an unanswered question lets the controller's rejection
stand: it is marked ``<key>.timeout.json``, noted in the month log and the decision log,
and a later answer is refused. ``--no-escalation`` lets the rejection stand at once.
"""

from __future__ import annotations

import contextlib
import json
import select
import subprocess
import sys
import time
from collections.abc import Callable
from pathlib import Path
from typing import Literal

from ubs_agents.stages import Escalation, dump_decision

Answer = tuple[Literal["approve", "reject"], str]
Steering = Callable[[Escalation, str], Answer]
Notify = Callable[[str, str], None]

TIMEOUT_REASON = "Ikke besvaret inden for {minutes:g} min.; controllerens afvisning står."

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


def _timeout_path(question: Path) -> Path:
    return question.with_name(question.stem + ".timeout.json")


def _is_question(path: Path) -> bool:
    return not path.name.endswith((".answer.json", ".timeout.json"))


def notify_user(title: str, message: str) -> None:
    """A desktop notification (macOS), best effort, and the terminal bell."""
    print("\a", end="", flush=True)
    if sys.platform != "darwin":
        return
    script = f"display notification {json.dumps(message)} with title {json.dumps(title)}"
    with contextlib.suppress(OSError, subprocess.SubprocessError):
        subprocess.run(["osascript", "-e", script + ' sound name "Glass"'], timeout=5, check=False)


def wait_for_answer(
    question: Path,
    poll_seconds: float = 2.0,
    timeout: float | None = None,
    terminal: bool = False,
) -> Answer:
    """The answer written next to ``question`` (``ubs-agents steer``), or typed in the
    terminal when ``terminal``. Raises TimeoutError after ``timeout`` seconds."""
    answer = _answer_path(question)
    deadline = None if timeout is None else time.monotonic() + timeout
    while not answer.exists():
        left = None if deadline is None else deadline - time.monotonic()
        if left is not None and left <= 0:
            raise TimeoutError(f"no answer to {question}")
        wait = poll_seconds if left is None else min(poll_seconds, left)
        if terminal and _typed(wait):
            verdict = VERDICTS.get(sys.stdin.readline().strip().lower())
            if verdict is None:
                print("Svar godkend eller afvis.", flush=True)
                continue
            reason = input("Begrundelse: ").strip()
            answer.write_text(
                json.dumps({"answer": verdict, "reason": reason}, ensure_ascii=False),
                encoding="utf-8",
            )
            break
        if not terminal:
            time.sleep(wait)
    data = json.loads(answer.read_text(encoding="utf-8"))
    return data["answer"], data["reason"]


def _typed(seconds: float) -> bool:
    """Whether a line is ready on the terminal within ``seconds``."""
    ready, _, _ = select.select([sys.stdin], [], [], max(0.0, seconds))
    return bool(ready)


def terminal_steering(
    runs_dir: Path, timeout_minutes: float | None = None, notify: Notify = notify_user
) -> Steering:
    """Ask through the question file: answered in the terminal (when there is one) or by
    ``ubs-agents steer``. After ``timeout_minutes`` without an answer the controller's
    rejection stands (``None``: wait as long as it takes)."""

    def ask(esc: Escalation, run_id: str) -> Answer:
        text = escalation_text(esc, run_id)
        question = _question_path(runs_dir, run_id, esc.key)
        question.parent.mkdir(parents=True, exist_ok=True)
        question.write_text(
            json.dumps({"key": esc.key, "text": text}, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        terminal = sys.stdin.isatty()
        limit = (
            f"Uden svar inden for {timeout_minutes:g} min. står controllerens afvisning."
            if timeout_minutes is not None
            else "Kørslen venter, til der er svar."
        )
        print(text)
        print(
            ("Godkend eller afvis (skriv her), eller svar med: " if terminal else "Svar med: ")
            + f'ubs-agents steer {run_id} godkend|afvis --begrundelse "..."\n{limit}',
            flush=True,
        )
        notify(f"Styregruppen: kørsel {run_id}", f"{esc.key} venter på dit svar. {limit}")
        seconds = None if timeout_minutes is None else timeout_minutes * 60
        try:
            return wait_for_answer(question, timeout=seconds, terminal=terminal)
        except TimeoutError:
            reason = TIMEOUT_REASON.format(minutes=timeout_minutes)
            _timeout_path(question).write_text(
                json.dumps({"answer": "reject", "reason": reason}, ensure_ascii=False),
                encoding="utf-8",
            )
            esc.timed_out = True
            print(f"STYREGRUPPEN: {esc.key}: {reason}", flush=True)
            return "reject", reason

    return ask


def _questions(runs_dir: Path, run_id: str) -> list[Path]:
    folder = runs_dir / run_id / "steering"
    if not folder.exists():
        return []
    return sorted(p for p in folder.glob("*.json") if _is_question(p))


def pending(runs_dir: Path, run_id: str) -> list[Path]:
    """Questions that still wait: no answer, and not past the time limit."""
    return [
        q
        for q in _questions(runs_dir, run_id)
        if not _answer_path(q).exists() and not _timeout_path(q).exists()
    ]


def timed_out(runs_dir: Path, run_id: str) -> list[Path]:
    return [q for q in _questions(runs_dir, run_id) if _timeout_path(q).exists()]


def answer(runs_dir: Path, run_id: str, verdict: str, reason: str, key: str | None = None) -> Path:
    """Write the steering committee's answer to a waiting question."""
    choice = VERDICTS.get(verdict.strip().lower())
    if choice is None:
        raise ValueError("svar godkend eller afvis")
    waiting = pending(runs_dir, run_id)
    if key is not None:
        waiting = [q for q in waiting if q.stem == key]
    if not waiting:
        late = [q.stem for q in timed_out(runs_dir, run_id) if key is None or q.stem == key]
        if late:
            raise LookupError(
                f"for sent: {', '.join(late)} gik over tidsgrænsen, controllerens afvisning "
                "stod, og runden er spillet"
            )
        raise LookupError(f"ingen spørgsmål venter på svar i kørsel {run_id}")
    if len(waiting) > 1:
        keys = ", ".join(q.stem for q in waiting)
        raise LookupError(f"flere spørgsmål venter ({keys}): vælg et med --item")
    path = _answer_path(waiting[0])
    path.write_text(
        json.dumps({"answer": choice, "reason": reason}, ensure_ascii=False), encoding="utf-8"
    )
    return path
