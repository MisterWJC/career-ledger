"""Mark a fact as verified by adding evidence. A person runs this; a model never does."""
from __future__ import annotations

import json
import re
from pathlib import Path

import yaml
from pydantic import ValidationError

from .schema import Evidence, Fact, Project


class VerifyError(Exception):
    """The fact could not be verified. The ledger file is unchanged."""


def find(root: Path, fact_id: str) -> tuple[Path, Project, Fact]:
    for path in sorted((Path(root) / "ledger" / "projects").glob("*.yaml")):
        project = Project.model_validate(yaml.safe_load(path.read_text(encoding="utf-8")))
        for fact in project.facts:
            if fact.id == fact_id:
                return path, project, fact
    raise VerifyError(f"fact {fact_id} is not in the ledger")


def edit(text: str, fact_id: str, evidence: Evidence) -> str:
    """Return the ledger file text with the evidence added and the status set to verified.

    The edit works on lines, not on parsed YAML, so comments and layout stay as the person wrote them.
    """
    lines = text.splitlines(keepends=True)
    head = re.compile(rf"^(\s*-\s+)id:\s*['\"]?{re.escape(fact_id)}['\"]?\s*(#.*)?$")
    start = next((i for i, line in enumerate(lines) if head.match(line)), None)
    if start is None:
        raise VerifyError(f"cannot find the line '- id: {fact_id}'; edit the file by hand")
    key_indent = len(head.match(lines[start]).group(1))
    indent_of = lambda line: len(line) - len(line.lstrip(" "))  # noqa: E731
    end = start + 1
    while end < len(lines) and (not lines[end].strip() or indent_of(lines[end]) >= key_indent):
        end += 1

    def key_line(name: str) -> int | None:
        prefix = " " * key_indent + name + ":"
        return next((i for i in range(start, end) if lines[i].startswith(prefix)), None)

    status = key_line("status")
    if status is None:
        raise VerifyError(f"{fact_id} has no status line; edit the file by hand")
    lines[status] = re.sub(r"status:\s*\w+", "status: verified", lines[status], count=1)

    item = f"{{type: {evidence.type}, ref: {json.dumps(evidence.ref, ensure_ascii=False)}, date: {evidence.date}}}"
    at = key_line("evidence")
    if at is None:
        anchor = key_line("ownership") or status
        new = [" " * key_indent + "evidence:\n", " " * (key_indent + 2) + f"- {item}\n"]
        lines[anchor + 1 : anchor + 1] = new
    elif lines[at].split("#")[0].rstrip().endswith("[]"):
        lines[at : at + 1] = [" " * key_indent + "evidence:\n", " " * (key_indent + 2) + f"- {item}\n"]
    else:
        last = at
        while last + 1 < end and lines[last + 1].strip() and not re.match(rf"^ {{{key_indent}}}\w", lines[last + 1]):
            last += 1
        if last == at:
            raise VerifyError(f"cannot read the evidence list of {fact_id}; edit the file by hand")
        item_indent = indent_of(lines[at + 1])
        lines[last + 1 : last + 1] = [" " * item_indent + f"- {item}\n"]
    if not lines[-1].endswith("\n"):
        lines[-1] += "\n"
    return "".join(lines)


def verify(root: Path, fact_id: str, evidence: Evidence) -> tuple[Path, Fact, str]:
    """Return (file, updated fact, new file text). The caller writes the text."""
    path, project, fact = find(root, fact_id)
    updated = fact.model_copy(update={"status": "verified", "evidence": [*fact.evidence, evidence]})
    expected = project.model_copy(update={"facts": [updated if f.id == fact_id else f for f in project.facts]})
    text = edit(path.read_text(encoding="utf-8"), fact_id, evidence)
    # The edited text must parse to exactly the intended change, and to nothing else.
    try:
        parsed = Project.model_validate(yaml.safe_load(text))
    except (yaml.YAMLError, ValidationError) as exc:
        raise VerifyError(f"the edit of {path} did not parse; edit the file by hand") from exc
    if parsed != expected:
        raise VerifyError(f"the edit of {path} changed more than {fact_id}; edit the file by hand")
    return path, updated, text
