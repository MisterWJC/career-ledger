"""Lint rules. Each rule is a function that returns findings for one workspace."""
from __future__ import annotations

from dataclasses import dataclass

from ..workspace import Workspace


@dataclass(frozen=True)
class Finding:
    rule: str
    file: str
    location: str
    message: str

    def __str__(self) -> str:
        return f"{self.file}: {self.location}: {self.rule} {self.message}"


def run_all(ws: Workspace) -> list[Finding]:
    from . import (
        l001_citations,
        l002_status,
        l003_maturity,
        l004_numbers,
        l005_ownership,
        l006_retired,
        l007_sensitive,
        l008_parity,
    )

    rules = (
        l001_citations,
        l002_status,
        l003_maturity,
        l004_numbers,
        l005_ownership,
        l006_retired,
        l007_sensitive,
        l008_parity,
    )
    findings: list[Finding] = []
    for rule in rules:
        findings += rule.check(ws)
    return sorted(findings, key=lambda f: (f.file, f.location, f.rule))
