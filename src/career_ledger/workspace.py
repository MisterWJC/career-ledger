"""Load a workspace: the fact ledger and the resumes."""
from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

import yaml
from pydantic import ValidationError

from .schema import AnswerSet, Bullet, Config, Fact, Project, Resume


class WorkspaceError(Exception):
    """The workspace cannot be loaded."""


@dataclass
class Workspace:
    root: Path
    facts: dict[str, Fact]
    resumes: dict[str, Resume]  # key is the path relative to the root
    config: Config = field(default_factory=Config)
    answers: dict[str, AnswerSet] = field(default_factory=dict)

    def documents(self) -> list[str]:
        """Return every file that holds claims: resumes first, then answer files."""
        return sorted(self.resumes) + sorted(self.answers)

    def claims(self, file: str) -> list[tuple[str, Bullet]]:
        """Return every claim of one document with its location."""
        return (self.resumes.get(file) or self.answers[file]).claims()

    def groups(self) -> list[list[str]]:
        """Return the sets of files that are language versions of the same content.

        Resumes named <name>.<language>.yaml share a group when <name> is the same. Answers share a group per project.
        """
        by_name: dict[str, list[str]] = {}
        for file in sorted(self.resumes):
            by_name.setdefault(Path(file).name.split(".")[0], []).append(file)
        by_project: dict[str, list[str]] = {}
        for file in sorted(self.answers):
            by_project.setdefault(self.answers[file].project, []).append(file)
        return list(by_name.values()) + list(by_project.values())

    def texts(self, file: str) -> list[tuple[str, str]]:
        """Return every text of one document that a reader or listener gets, with its location."""
        if file in self.answers:
            return [(loc, b.text) for loc, b in self.claims(file)]
        resume = self.resumes[file]
        out = [(loc, b.text) for loc, b in resume.claims()]
        out += [(f"skills[{i}]", s) for i, s in enumerate(resume.skills)]
        out += [(f"education[{i}]", s) for i, s in enumerate(resume.education)]
        return out


def _read(path: Path, model):
    try:
        return model.model_validate(yaml.safe_load(path.read_text(encoding="utf-8")))
    except (yaml.YAMLError, ValidationError) as exc:
        raise WorkspaceError(f"{path}: {exc}") from exc


def load(root: Path, allow_empty: bool = False) -> Workspace:
    root = Path(root)
    facts: dict[str, Fact] = {}
    for path in sorted((root / "ledger" / "projects").glob("*.yaml")):
        for fact in _read(path, Project).facts:
            if fact.id in facts:
                raise WorkspaceError(f"{path}: duplicate fact id {fact.id}")
            facts[fact.id] = fact
    if not facts and not allow_empty:
        raise WorkspaceError(f"{root}: no facts found under ledger/projects/")
    resumes = {
        str(path.relative_to(root)): _read(path, Resume)
        for path in sorted((root / "resume").glob("*.yaml"))
    }
    answers = {
        str(path.relative_to(root)): _read(path, AnswerSet)
        for path in sorted((root / "answers").glob("*.yaml"))
    }
    config_path = root / "ledger.yaml"
    config = _read(config_path, Config) if config_path.exists() else Config()
    return Workspace(root=root, facts=facts, resumes=resumes, config=config, answers=answers)
