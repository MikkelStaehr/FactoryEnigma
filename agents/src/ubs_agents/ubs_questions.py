"""The running list of questions for UBS (questions_for_ubs.md).

New questions are added to the "Åbne" table with the round and run that raised them;
questions already in the file (open or answered) are not added again.
"""

from __future__ import annotations

import re
from pathlib import Path

TEMPLATE = """# Spørgsmål til UBS

Her står de spørgsmål, simuleringen skal have svar på fra UBS.

Når et spørgsmål er besvaret, flyttes det til **Besvaret** med kilde og dato. Selve svaret
skrives ind i [SPEC.md](SPEC.md), og tallet i modellen henviser til den sektion.

## Åbne

## Besvaret

| Spørgsmål | Svar | Kilde | Dato | I SPEC |
|---|---|---|---|---|
"""

OPEN_HEADER = "| Spørgsmål | Rejst af | Runde | Kørsel |\n|---|---|---|---|\n"


def _norm(text: str) -> str:
    return re.sub(r"[^a-z0-9æøå]+", " ", text.lower()).strip()


def _cell(text: str) -> str:
    return text.replace("|", "/").replace("\n", " ").strip()


def existing_questions(text: str) -> set[str]:
    """Normalized first cells of every table row (open and answered)."""
    found = set()
    for line in text.splitlines():
        if line.startswith("|") and not line.startswith("|---"):
            first = line.strip("|").split("|", 1)[0].strip()
            if first and first not in ("Spørgsmål",):
                found.add(_norm(first))
    return found


def add_open_questions(
    path: Path, questions: list[tuple[str, str]], round_: int, run_id: str
) -> list[str]:
    """Add (question, raised_by) pairs that are not in the file yet; return those added."""
    text = path.read_text(encoding="utf-8") if path.exists() else TEMPLATE
    seen = existing_questions(text)
    rows, added = [], []
    for question, raised_by in questions:
        key = _norm(question)
        if not key or key in seen:
            continue
        seen.add(key)
        rows.append(f"| {_cell(question)} | {_cell(raised_by)} | {round_} | `{run_id}` |\n")
        added.append(question)
    if not rows:
        return []
    head, sep, tail = text.partition("## Åbne\n")
    if not sep:  # no open section: append one
        text = text.rstrip() + "\n\n## Åbne\n\n" + OPEN_HEADER + "".join(rows)
    else:
        section, sep2, rest = tail.partition("\n## ")
        if OPEN_HEADER.splitlines()[0] in section:
            section = section.rstrip("\n") + "\n" + "".join(rows)
        else:  # replace the placeholder text with a table
            section = "\n" + OPEN_HEADER + "".join(rows)
        text = head + sep + section + ("\n" + sep2 + rest if sep2 else "")
    path.write_text(text, encoding="utf-8")
    return added
