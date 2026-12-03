"""L008: language versions of a resume or an answer set cite the same facts and state the same numbers."""
from collections import Counter

from ..numbers import extract
from ..workspace import Workspace
from . import Finding

RULE = "L008"


def check(ws: Workspace) -> list[Finding]:
    out = []
    for files in ws.groups():
        if len(files) >= 2:
            out += _compare(ws, files[0], files[1:])
    return out


def _compare(ws: Workspace, ref_file: str, others: list[str]) -> list[Finding]:
    ref = dict(ws.claims(ref_file))
    out = []
    for file in others:
        other = dict(ws.claims(file))
        for location in sorted(set(ref) | set(other)):
            a, b = ref.get(location), other.get(location)
            if a is None or b is None:
                out.append(Finding(RULE, file, location, f"the claim exists in only one of {ref_file} and {file}"))
                continue
            if set(a.facts) != set(b.facts):
                out.append(Finding(RULE, file, location, f"cited facts differ from {ref_file}"))
            if Counter(c.key() for c in extract(a.text)) != Counter(c.key() for c in extract(b.text)):
                out.append(Finding(RULE, file, location, f"numbers differ from {ref_file}"))
    return out
