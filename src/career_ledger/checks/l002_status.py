"""L002: a resume cites verified facts only."""
from ..workspace import Workspace
from . import Finding

RULE = "L002"


def check(ws: Workspace) -> list[Finding]:
    out = []
    for file, resume in ws.resumes.items():
        for location, bullet in resume.claims():
            for fact_id in bullet.facts:
                fact = ws.facts.get(fact_id)
                if fact and fact.status != "verified":
                    out.append(Finding(RULE, file, location, f"fact {fact_id} is {fact.status}, not verified"))
    return out
