"""The shared list of questions for UBS (data/questions_for_ubs.md).

One block per question, in Danish:

    ### Q-002: <the question>

    - Først stillet: kørsel `<run id>`, runde 1
    - Teamets estimat imens: <what the team works with until UBS answers>
    - Påvirker: `sim_params.mass_yield.pelleting` (nu 3)
    - Svar fra UBS:

New questions from the team go to "Åbne". Mikkel writes UBS's answer after "Svar fra
UBS:"; ``ubs-agents apply-answers`` then changes the model values and moves the
question to "Besvaret" with an "Anvendt:" line. Questions already in the file (open
or answered) are not added again.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path

HEADER = """# Spørgsmål til UBS

Spørgsmål, som simuleringen skal have svar på fra UBS. Filen er fælles for alle kørsler:
teamet tilføjer nye spørgsmål med sit estimat, og briefingen viser dem i næste runde,
så de ikke stilles igen.

**Sådan svarer du:** skriv svaret efter `Svar fra UBS:` under spørgsmålet, gerne med tal
og enhed. Kør derefter:

    uv run --project agents ubs-agents apply-answers

Kommandoen viser, hvilke værdier i scenariet og SPEC.md svarene vil ændre, uden at
ændre noget. Med `--apply` gennemføres præcis de viste ændringer. Indtil da arbejder
teamet med sit estimat og får svaret i briefingen.
"""

OPEN = "Åbne"
ANSWERED = "Besvaret"

LABELS = {
    "asked": "Først stillet",
    "estimate": "Teamets estimat imens",
    "affects": "Påvirker",
    "answer": "Svar fra UBS",
    "applied": "Anvendt",
}
NO_AFFECTS = "ingen tal i modellen"

_HEADING = re.compile(r"^###\s+(Q-\d+):\s*(.*)$")
_FIELD = re.compile(r"^-\s+(" + "|".join(map(re.escape, LABELS.values())) + r"):\s?(.*)$")
_PATH = re.compile(r"`([^`]+)`")


def normalize(text: str) -> str:
    return re.sub(r"[^a-z0-9æøå]+", " ", text.lower()).strip()


@dataclass
class Question:
    id: str
    text: str
    asked: str = ""
    estimate: str = ""
    affects: str = NO_AFFECTS
    answer: str = ""
    applied: str = ""
    extra: list[str] = field(default_factory=list)  # lines we do not know, kept as written

    @property
    def paths(self) -> list[str]:
        """The model values the answer may change (backticked paths in "Påvirker")."""
        return [p for p in _PATH.findall(self.affects) if not p.startswith("SPEC.md")]

    @property
    def answered(self) -> bool:
        return bool(self.answer.strip())

    def render(self) -> str:
        lines = [f"### {self.id}: {self.text}", ""]
        for key, label in LABELS.items():
            value = getattr(self, key)
            if key == "applied" and not value:
                continue
            first, *rest = (value or "").split("\n")
            lines.append(f"- {label}: {first}".rstrip())
            lines += [f"  {line}".rstrip() for line in rest]
        lines += self.extra
        return "\n".join(lines)


@dataclass
class QuestionsFile:
    path: Path
    header: str = HEADER
    open: list[Question] = field(default_factory=list)
    answered: list[Question] = field(default_factory=list)

    # ------------------------------------------------------------------ reading

    @classmethod
    def load(cls, path: Path) -> QuestionsFile:
        if not path.exists():
            return cls(path)
        return cls.parse(path.read_text(encoding="utf-8"), path)

    @classmethod
    def parse(cls, text: str, path: Path) -> QuestionsFile:
        header_lines: list[str] = []
        sections: dict[str, list[Question]] = {OPEN: [], ANSWERED: []}
        section: str | None = None
        seen_section = False
        current: Question | None = None
        key: str | None = None
        for raw in text.splitlines():
            line = raw.rstrip()
            if line.startswith("## ") and line[3:].strip() in sections:
                section, seen_section = line[3:].strip(), True
                current, key = None, None
                continue
            if not seen_section:
                header_lines.append(raw)
                continue
            if line.startswith("## "):  # an unknown section: not ours
                section, current, key = None, None, None
                continue
            if section is None:
                continue
            heading = _HEADING.match(line)
            if heading:
                current = Question(id=heading.group(1), text=heading.group(2).strip(), affects="")
                sections[section].append(current)
                key = None
                continue
            if current is None:
                continue
            match = _FIELD.match(line)
            if match:
                key = next(k for k, v in LABELS.items() if v == match.group(1))
                setattr(current, key, match.group(2).strip())
            elif line.strip() and key is not None:  # continuation of a field
                value = getattr(current, key)
                setattr(current, key, f"{value}\n{line.strip()}".strip())
            elif line.strip():
                current.extra.append(line)
        header = "\n".join(header_lines).strip() + "\n" if header_lines else HEADER
        return cls(path, header, sections[OPEN], sections[ANSWERED])

    # ------------------------------------------------------------------ writing

    def render(self) -> str:
        parts = [self.header.rstrip(), f"## {OPEN}"]
        parts += [q.render() for q in self.open] or ["Ingen."]
        parts.append(f"## {ANSWERED}")
        parts += [q.render() for q in self.answered] or ["Ingen."]
        return "\n\n".join(parts) + "\n"

    def save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text(self.render(), encoding="utf-8")

    # ------------------------------------------------------------------ questions

    @property
    def all(self) -> list[Question]:
        return [*self.open, *self.answered]

    def find(self, text: str) -> Question | None:
        key = normalize(text)
        return next((q for q in self.all if normalize(q.text) == key), None)

    def get(self, question_id: str) -> Question | None:
        return next((q for q in self.all if q.id == question_id), None)

    def next_id(self) -> str:
        numbers = [int(q.id.split("-")[1]) for q in self.all]
        return f"Q-{max(numbers, default=0) + 1:03d}"

    def add(
        self, text: str, estimate: str, affects: str, run_id: str, round_: int
    ) -> Question | None:
        """Add a new open question; None if the file already has it (open or answered)."""
        if not normalize(text) or self.find(text) is not None:
            return None
        question = Question(
            id=self.next_id(),
            text=text.strip(),
            asked=f"kørsel `{run_id}`, runde {round_}",
            estimate=estimate.strip(),
            affects=affects or NO_AFFECTS,
        )
        self.open.append(question)
        return question

    def pending(self) -> list[Question]:
        """Open questions that have an answer from UBS, not applied yet."""
        return [q for q in self.open if q.answered]

    def mark_applied(self, question_id: str, note: str) -> None:
        question = next(q for q in self.open if q.id == question_id)
        question.applied = note
        self.open.remove(question)
        self.answered.append(question)
