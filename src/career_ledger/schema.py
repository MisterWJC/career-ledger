"""Data models for the fact ledger and the resume."""
from __future__ import annotations

from datetime import date
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

Status = Literal["verified", "pending", "disputed", "illustrative"]
Maturity = Literal["production", "internal_beta", "prototype", "design_only", "planned"]
Ownership = Literal["owner", "main_contributor", "contributor", "team"]
Qualifier = Literal["exact", "at_least", "approx"]
EvidenceType = Literal["code", "query", "measurement", "document", "user_statement"]


class Strict(BaseModel):
    """Base model. Unknown keys are errors, so a typo cannot hide a field."""

    model_config = ConfigDict(extra="forbid")


class Evidence(Strict):
    type: EvidenceType
    ref: str
    date: date


class Metric(Strict):
    name: str
    value: float
    max: float | None = None  # upper bound of a range such as 10-20
    unit: str  # "percent", "count", "PB", ...
    qualifier: Qualifier = "exact"


class Fact(Strict):
    id: str = Field(pattern=r"^[A-Z]{2,6}-\d{3}$")
    claim: str
    status: Status
    maturity: Maturity
    ownership: Ownership
    evidence: list[Evidence] = []
    metrics: list[Metric] = []
    allowed_wording: dict[str, str] = {}
    retired_wording: list[str] = []

    @model_validator(mode="after")
    def verified_needs_evidence(self) -> "Fact":
        if self.status == "verified" and not self.evidence:
            raise ValueError(f"{self.id}: a verified fact needs at least one evidence entry")
        return self


class Project(Strict):
    project: str
    employer: str
    facts: list[Fact]


class SensitivePattern(Strict):
    name: str
    pattern: str


class Config(Strict):
    """Optional workspace settings, read from ledger.yaml."""

    max_pages: int = 2
    sensitive_patterns: list[SensitivePattern] = []


class Bullet(Strict):
    text: str
    facts: list[str] = []


class Answer(Strict):
    id: str
    question: str
    text: str
    facts: list[str] = []


class AnswerSet(Strict):
    """Spoken interview answers for one project, in one language."""

    language: str
    project: str
    answers: list[Answer]

    def claims(self) -> list[tuple[str, Bullet]]:
        return [(f"answers[{a.id}]", Bullet(text=a.text, facts=a.facts)) for a in self.answers]


class Experience(Strict):
    employer: str
    title: str
    period: str
    bullets: list[Bullet]


class Resume(Strict):
    language: str
    name: str
    headline: Bullet
    contact: list[str] = []
    summary: list[Bullet] = []
    skills: list[str] = []
    experience: list[Experience]
    education: list[str] = []

    def claims(self) -> list[tuple[str, Bullet]]:
        """Return every claim with its location inside the resume."""
        out = [("headline", self.headline)]
        out += [(f"summary[{i}]", b) for i, b in enumerate(self.summary)]
        for i, exp in enumerate(self.experience):
            out += [(f"experience[{i}].bullets[{j}]", b) for j, b in enumerate(exp.bullets)]
        return out
