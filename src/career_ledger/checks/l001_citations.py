"""L001: every claim cites at least one fact, and every cited fact exists."""
from ..workspace import Workspace
from . import Finding

RULE = "L001"


def check(ws: Workspace) -> list[Finding]:
    out = []
    for file, resume in ws.resumes.items():
        for location, bullet in resume.claims():
            if not bullet.facts:
                out.append(Finding(RULE, file, location, "the claim cites no fact"))
            for fact_id in bullet.facts:
                if fact_id not in ws.facts:
                    out.append(Finding(RULE, file, location, f"fact {fact_id} is not in the ledger"))
    return out
