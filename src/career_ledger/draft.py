"""Draft a resume for one job description. A model writes; the linter decides what ships."""
from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import Protocol

from pydantic import BaseModel

from .checks import Finding, run_all
from .schema import Bullet, Experience, Resume
from .workspace import Workspace

DEFAULT_MODEL = "claude-opus-5-5"

SYSTEM = """You write resumes from a fact ledger. A deterministic linter checks your draft after you write it, \
and a draft that fails is sent back to you with the findings.

The ledger is the only source of truth about the candidate. The job description tells you what to emphasize; \
it never adds facts.

How the linter reads a draft:
- Every claim (headline, summary item, bullet) lists the fact IDs it relies on. A claim with no fact, or with an unknown fact, fails.
- Every number in a claim must be a metric of a cited fact. Keep the qualifier: a lower bound is written like "12+", \
an approximate value like "about 40%", a range like "15-20%". Leave out numbers that the cited facts do not hold.
- A fact that is not in production must be labeled in the text: "internal beta" for internal_beta, "prototype" for prototype.
- Wording must not exceed ownership. For team or contributor facts, do not write led, designed, architected, owned or created. \
For main_contributor facts, do not claim sole authorship.
- Retired wording listed on a fact must not appear.
- No absolute money amounts.

Choose the facts that fit the job description, and put the most relevant claims first. It is fine to leave a fact out. \
Write in the language of the base resume. Use only the employers of the base resume, with the same names."""


class DraftBullet(BaseModel):
    text: str
    facts: list[str]


class DraftExperience(BaseModel):
    employer: str
    bullets: list[DraftBullet]


class Draft(BaseModel):
    """The part of a resume that the model writes. Names, titles, dates and education come from the base resume."""

    headline: DraftBullet
    summary: list[DraftBullet]
    skills: list[str]
    experience: list[DraftExperience]


class DraftError(Exception):
    """The model could not produce a usable draft."""


class Drafter(Protocol):
    def start(self, system: str, prompt: str) -> Draft: ...

    def revise(self, feedback: str) -> Draft: ...


class AnthropicDrafter:
    """Drafter backed by the Claude API. It keeps the conversation, so each revision sees the earlier drafts."""

    def __init__(self, model: str = DEFAULT_MODEL, effort: str = "medium"):
        import anthropic  # optional dependency: pip install "career-ledger[draft]"

        self._client = anthropic.Anthropic()  # credentials come from the environment
        self._model, self._effort = model, effort
        self._system = ""
        self._messages: list[dict] = []

    def start(self, system: str, prompt: str) -> Draft:
        self._system = system
        self._messages = [{"role": "user", "content": prompt}]
        return self._call()

    def revise(self, feedback: str) -> Draft:
        self._messages.append({"role": "user", "content": feedback})
        return self._call()

    def _call(self) -> Draft:
        import anthropic

        try:
            response = self._parse()
        except anthropic.AuthenticationError as exc:
            raise DraftError("no valid Claude API credentials; set ANTHROPIC_API_KEY") from exc
        except anthropic.RateLimitError as exc:
            raise DraftError("the Claude API rate limit was hit; try again later") from exc
        except anthropic.APIStatusError as exc:
            raise DraftError(f"the Claude API returned status {exc.status_code}: {exc.message}") from exc
        except anthropic.APIConnectionError as exc:
            raise DraftError("the Claude API could not be reached") from exc
        if response.stop_reason == "refusal":
            raise DraftError("the model declined the request")
        if response.stop_reason == "max_tokens" or response.parsed_output is None:
            raise DraftError(f"the model returned no complete draft (stop_reason={response.stop_reason})")
        # Append the full content, not only the text. The API needs the thinking blocks back unchanged.
        self._messages.append({"role": "assistant", "content": response.content})
        return response.parsed_output

    def _parse(self):
        return self._client.beta.messages.parse(
            model=self._model,
            max_tokens=16000,
            system=self._system,
            messages=self._messages,
            output_format=Draft,
            output_config={"effort": self._effort},
            # If a safety classifier declines the request, the API retries it on a fallback model.
            betas=["server-side-fallback-2026-07-01"],
            fallbacks="default",
        )


class ReplayDrafter:
    """Drafter that replays recorded drafts. It needs no API key. Use it for tests and demos."""

    def __init__(self, drafts: list[dict]):
        self._drafts = [Draft.model_validate(d) for d in drafts]
        self.feedback: list[str] = []

    def start(self, system: str, prompt: str) -> Draft:
        return self._next()

    def revise(self, feedback: str) -> Draft:
        self.feedback.append(feedback)
        return self._next()

    def _next(self) -> Draft:
        if not self._drafts:
            raise DraftError("the replay has no more drafts")
        return self._drafts.pop(0)


@dataclass
class DraftResult:
    resume: Resume | None
    rounds: list[list[Finding]] = field(default_factory=list)

    @property
    def accepted(self) -> bool:
        return bool(self.rounds) and not self.rounds[-1]


def build_prompt(ws: Workspace, base: Resume, jd: str) -> str:
    facts = [
        {
            "id": f.id,
            "claim": f.claim,
            "maturity": f.maturity,
            "ownership": f.ownership,
            "metrics": [m.model_dump(exclude_none=True) for m in f.metrics],
            "retired_wording": f.retired_wording,
        }
        for f in ws.facts.values()
        if f.status == "verified"  # the model never sees facts that a resume may not cite
    ]
    frame = {
        "language": base.language,
        "name": base.name,
        "employers": [{"employer": e.employer, "title": e.title, "period": e.period} for e in base.experience],
    }
    return (
        f"<job_description>\n{jd.strip()}\n</job_description>\n\n"
        f"<base_resume>\n{json.dumps(frame, ensure_ascii=False, indent=2)}\n</base_resume>\n\n"
        f"<facts>\n{json.dumps(facts, ensure_ascii=False, indent=2)}\n</facts>\n\n"
        "Write the draft for this job description."
    )


def merge(draft: Draft, base: Resume) -> tuple[Resume, list[Finding]]:
    """Put the drafted text into the frame of the base resume. The model cannot change names, titles or dates."""
    by_employer = {e.employer: e for e in base.experience}
    findings = [
        Finding("D001", "draft", f"experience[{i}]", f"employer '{e.employer}' is not in the base resume")
        for i, e in enumerate(draft.experience)
        if e.employer not in by_employer
    ]
    drafted = {e.employer: e for e in draft.experience}
    experience = [
        Experience(
            employer=e.employer,
            title=e.title,
            period=e.period,
            bullets=[Bullet(text=b.text, facts=b.facts) for b in drafted[e.employer].bullets],
        )
        for e in base.experience
        if e.employer in drafted and drafted[e.employer].bullets
    ]
    resume = base.model_copy(
        update={
            "headline": Bullet(text=draft.headline.text, facts=draft.headline.facts),
            "summary": [Bullet(text=b.text, facts=b.facts) for b in draft.summary],
            "skills": draft.skills,
            "experience": experience,
        }
    )
    return resume, findings


def lint(ws: Workspace, resume: Resume) -> list[Finding]:
    return run_all(Workspace(root=ws.root, facts=ws.facts, resumes={"draft": resume}, config=ws.config))


def feedback_message(findings: list[Finding]) -> str:
    lines = "\n".join(f"- {f.location}: {f.rule} {f.message}" for f in findings)
    return (
        f"The linter rejected the draft:\n{lines}\n\n"
        "Return the full corrected draft. Fix each finding from the ledger. "
        "If the ledger does not support a claim, remove the claim."
    )


def draft_resume(ws: Workspace, base: Resume, jd: str, drafter: Drafter, max_rounds: int = 4) -> DraftResult:
    """Run the loop: the drafter writes, the linter checks, the findings go back, until the draft is clean."""
    result = DraftResult(resume=None)
    draft = drafter.start(SYSTEM, build_prompt(ws, base, jd))
    for round_no in range(1, max_rounds + 1):
        resume, findings = merge(draft, base)
        findings = findings + lint(ws, resume)
        result.rounds.append(findings)
        if not findings:
            result.resume = resume
            return result
        if round_no < max_rounds:
            draft = drafter.revise(feedback_message(findings))
    return result
