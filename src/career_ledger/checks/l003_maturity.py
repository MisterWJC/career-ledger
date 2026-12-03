"""L003: a claim that cites a non-production fact carries the maturity label."""
from ..workspace import Workspace
from . import Finding

RULE = "L003"
LABELS = {
    "internal_beta": ("beta", "internal", "pilot", "内测", "内部", "试点"),
    "prototype": ("prototype", "proof of concept", "poc", "原型"),
    "design_only": ("design proposal", "design only", "proposed", "设计方案", "方案设计"),
    "planned": ("planned", "plan to", "计划", "规划"),
}


def check(ws: Workspace) -> list[Finding]:
    out = []
    for file, resume in ws.resumes.items():
        for location, bullet in resume.claims():
            text = bullet.text.lower()
            for fact_id in bullet.facts:
                fact = ws.facts.get(fact_id)
                labels = LABELS.get(fact.maturity) if fact else None
                if labels and not any(label in text for label in labels):
                    out.append(Finding(RULE, file, location, f"fact {fact_id} is {fact.maturity}; say so, for example '{labels[0]}'"))
    return out
