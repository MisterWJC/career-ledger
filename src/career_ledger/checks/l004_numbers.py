"""L004: every number in a claim matches a metric of a cited fact."""
from ..numbers import NumberClaim, extract
from ..schema import Metric
from ..workspace import Workspace
from . import Finding

RULE = "L004"


def _mismatch(claim: NumberClaim, metric: Metric) -> str | None:
    """Return why the claim does not fit the metric, or None when it fits."""
    if claim.percent != (metric.unit == "percent"):
        return f"unit differs from metric '{metric.name}' ({metric.unit})"
    if claim.max is not None:
        return None  # a range states its own bounds
    if claim.at_least and metric.qualifier != "at_least":
        return f"metric '{metric.name}' is {metric.qualifier}, but the text says at least"
    if metric.qualifier == "at_least" and not claim.at_least:
        return f"metric '{metric.name}' is a lower bound, write it as {metric.value:g}+"
    if metric.qualifier == "approx" and not claim.approx:
        return f"metric '{metric.name}' is approximate, but the text states it as exact"
    return None  # writing "about" in front of an exact value is allowed


def check(ws: Workspace) -> list[Finding]:
    out = []
    for file, resume in ws.resumes.items():
        for location, bullet in resume.claims():
            metrics = [m for fid in bullet.facts if fid in ws.facts for m in ws.facts[fid].metrics]
            for claim in extract(bullet.text):
                same_value = [m for m in metrics if m.value == claim.value and m.max == claim.max]
                if not same_value:
                    out.append(Finding(RULE, file, location, f"number '{claim.raw}' is not in the cited facts"))
                    continue
                reasons = [_mismatch(claim, m) for m in same_value]
                if all(reasons):
                    out.append(Finding(RULE, file, location, f"number '{claim.raw}': {reasons[0]}"))
    return out
