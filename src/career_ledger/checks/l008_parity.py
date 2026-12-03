"""L008: language versions of a resume cite the same facts and state the same numbers."""
from collections import Counter

from ..numbers import extract
from ..workspace import Workspace
from . import Finding

RULE = "L008"


def check(ws: Workspace) -> list[Finding]:
    files = sorted(ws.resumes)
    if len(files) < 2:
        return []
    ref_file = files[0]
    ref = dict(ws.resumes[ref_file].claims())
    out = []
    for file in files[1:]:
        other = dict(ws.resumes[file].claims())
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
