"""L002: resumes and interview answers cite verified facts only."""
from ..workspace import Workspace
from . import Finding

RULE = "L002"


def check(ws: Workspace) -> list[Finding]:
    out = []
    for file in ws.documents():
        for location, bullet in ws.claims(file):
            for fact_id in bullet.facts:
                fact = ws.facts.get(fact_id)
                if fact and fact.status != "verified":
                    out.append(Finding(RULE, file, location, f"fact {fact_id} is {fact.status}, not verified"))
    return out
