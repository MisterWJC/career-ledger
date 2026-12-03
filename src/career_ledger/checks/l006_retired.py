"""L006: retired wording does not appear in any resume."""
import re

from ..workspace import Workspace
from . import Finding

RULE = "L006"


def _norm(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip().lower()


def check(ws: Workspace) -> list[Finding]:
    retired = [(fact.id, _norm(p)) for fact in ws.facts.values() for p in fact.retired_wording if p.strip()]
    out = []
    for file, resume in ws.resumes.items():
        for location, bullet in resume.claims():
            text = _norm(bullet.text)
            for fact_id, phrase in retired:
                if phrase in text:
                    out.append(Finding(RULE, file, location, f"retired wording of {fact_id}: '{phrase}'"))
    return out
