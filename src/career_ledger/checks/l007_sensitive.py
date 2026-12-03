"""L007: sensitive patterns do not appear in a resume."""
import re

from ..workspace import Workspace
from . import Finding

RULE = "L007"
MONEY = re.compile(
    r"[$€£¥]\s?\d|\b\d[\d,.]*\s?(?:k|m|thousand|million|billion)?\s?(?:USD|EUR|GBP|CNY|RMB|dollars|yuan)\b|\d[\d,.]*\s?(?:万|亿)?\s?(?:美元|人民币|元)",
    re.IGNORECASE,
)


def check(ws: Workspace) -> list[Finding]:
    patterns = [("absolute money amount", MONEY)]
    patterns += [(p.name, re.compile(p.pattern)) for p in ws.config.sensitive_patterns]
    out = []
    for file in ws.documents():
        for location, text in ws.texts(file):
            for name, pattern in patterns:
                if pattern.search(text):
                    out.append(Finding(RULE, file, location, f"sensitive pattern: {name}"))
    return out
