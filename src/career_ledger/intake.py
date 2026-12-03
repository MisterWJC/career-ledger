"""Turn a candidate's notes into ledger facts. A model proposes and asks; code stores every fact as pending."""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Callable, Literal, Protocol

from pydantic import BaseModel

from .checks import Finding
from .llm import DEFAULT_MODEL, ClaudeSession, ModelError
from .numbers import extract
from .schema import Fact, Maturity, Metric, Ownership, Project

SYSTEM = """You turn a candidate's notes about one project into ledger facts, and you ask the follow-up questions \
a careful interviewer would ask.

A fact is one claim that could be checked on its own. Write each claim as one plain sentence.

- Put every number of a claim into its metrics, with a unit and a qualifier: exact, at_least or approx. \
For a range, use value and max. Use the unit "percent" for percentages.
- Set ownership from what the candidate did personally: owner, main_contributor, contributor or team. \
When the notes are unclear, choose the lower level and ask.
- Set maturity: production, internal_beta, prototype, design_only or planned. When the notes are unclear, ask.
- Do not add numbers, dates, team sizes or results that the notes and answers do not state. Ask instead.

Ask at most 5 questions, the most important first. Good questions close a gap that an interviewer would probe: \
the baseline, unit or time window of a metric; who else worked on it; whether it runs in production; what evidence exists.
When the answers leave nothing important open, return an empty question list.

You cannot verify a fact. Code stores every fact as pending until a person adds evidence."""


class ProposedMetric(BaseModel):
    name: str
    value: float
    max: float | None
    unit: str
    qualifier: Literal["exact", "at_least", "approx"]


class ProposedFact(BaseModel):
    claim: str
    maturity: Maturity
    ownership: Ownership
    metrics: list[ProposedMetric]


class IntakeTurn(BaseModel):
    facts: list[ProposedFact]
    questions: list[str]


class Interviewer(Protocol):
    def start(self, system: str, prompt: str) -> IntakeTurn: ...

    def revise(self, feedback: str) -> IntakeTurn: ...


def claude_interviewer(model: str = DEFAULT_MODEL, effort: str = "medium") -> Interviewer:
    return ClaudeSession(IntakeTurn, model=model, effort=effort)


class ReplayInterviewer:
    """Interviewer that replays recorded turns. It needs no API key."""

    def __init__(self, turns: list[dict]):
        self._turns = [IntakeTurn.model_validate(t) for t in turns]
        self.feedback: list[str] = []

    def start(self, system: str, prompt: str) -> IntakeTurn:
        return self._next()

    def revise(self, feedback: str) -> IntakeTurn:
        self.feedback.append(feedback)
        return self._next()

    def _next(self) -> IntakeTurn:
        if not self._turns:
            raise ModelError("the replay has no more turns")
        return self._turns.pop(0)


@dataclass
class IntakeResult:
    facts: list[ProposedFact]
    open_questions: list[str]
    findings: list[Finding]
    asked: list[tuple[str, str]] = field(default_factory=list)


def validate(facts: list[ProposedFact]) -> list[Finding]:
    """I001: every number in a claim has a metric. A number without a metric cannot be checked later."""
    out = []
    for i, fact in enumerate(facts):
        keys = {(m.value, m.max, m.unit == "percent") for m in fact.metrics}
        for claim in extract(fact.claim):
            if claim.key() not in keys:
                out.append(Finding("I001", "intake", f"facts[{i}]", f"number '{claim.raw}' in the claim has no metric"))
    return out


def run_intake(
    notes: str,
    interviewer: Interviewer,
    ask: Callable[[str], str] | None = None,
    max_rounds: int = 3,
) -> IntakeResult:
    """Run the loop: the model proposes facts and questions, the candidate answers, the model refines."""
    asked: list[tuple[str, str]] = []
    turn = interviewer.start(SYSTEM, f"<notes>\n{notes.strip()}\n</notes>\n\nPropose the facts and your questions.")
    for round_no in range(1, max_rounds + 1):
        findings = validate(turn.facts)
        questions = turn.questions if ask else []
        if (not questions and not findings) or round_no == max_rounds:
            break
        answers = [(q, ask(q)) for q in questions]
        asked += answers
        parts = [f"Q: {q}\nA: {a}" for q, a in answers]
        parts += [f"- {f.location}: {f.rule} {f.message}" for f in findings]
        turn = interviewer.revise("\n\n".join(parts) + "\n\nReturn the full updated facts and any remaining questions.")
    return IntakeResult(facts=turn.facts, open_questions=turn.questions, findings=validate(turn.facts), asked=asked)


def to_project(name: str, employer: str, proposals: list[ProposedFact], existing_ids: set[str]) -> Project:
    """Build ledger facts. Code assigns the IDs and sets every status to pending; the model controls neither."""
    letters = re.sub(r"[^A-Za-z]", "", name).upper()
    prefix = (letters[:3] or "FCT").ljust(3, "X")
    used = [int(i.split("-")[1]) for i in existing_ids if i.split("-")[0] == prefix]
    start = max(used, default=0) + 1
    facts = [
        Fact(
            id=f"{prefix}-{start + n:03d}",
            claim=p.claim,
            status="pending",
            maturity=p.maturity,
            ownership=p.ownership,
            metrics=[Metric(**m.model_dump()) for m in p.metrics],
        )
        for n, p in enumerate(proposals)
    ]
    return Project(project=name, employer=employer, facts=facts)
