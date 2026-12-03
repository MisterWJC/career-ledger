"""L005: ownership wording does not exceed the ownership level of the cited facts."""
import re

from ..workspace import Workspace
from . import Finding

RULE = "L005"
SOLE = ("sole", "solely", "single-handedly", "alone", "独立完成", "一人", "独自")
STRONG = ("led", "designed", "architected", "owned", "created", "spearheaded", "drove", "主导", "设计", "独立")
BLOCKED = {"team": STRONG + SOLE, "contributor": STRONG + SOLE, "main_contributor": SOLE, "owner": ()}


def _has(word: str, text: str) -> bool:
    if word.isascii():
        return re.search(rf"\b{re.escape(word)}\b", text) is not None
    return word in text


def check(ws: Workspace) -> list[Finding]:
    out = []
    for file, resume in ws.resumes.items():
        for location, bullet in resume.claims():
            text = bullet.text.lower()
            for fact_id in bullet.facts:
                fact = ws.facts.get(fact_id)
                hits = [w for w in BLOCKED[fact.ownership] if _has(w, text)] if fact else []
                if hits:
                    out.append(Finding(RULE, file, location, f"fact {fact_id} has ownership '{fact.ownership}', but the text says '{hits[0]}'"))
    return out
