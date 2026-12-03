"""Load a workspace: the fact ledger and the resumes."""
from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

import yaml
from pydantic import ValidationError

from .schema import Config, Fact, Project, Resume


class WorkspaceError(Exception):
    """The workspace cannot be loaded."""


@dataclass
class Workspace:
    root: Path
    facts: dict[str, Fact]
    resumes: dict[str, Resume]  # key is the path relative to the root
    config: Config = field(default_factory=Config)

    def texts(self, file: str) -> list[tuple[str, str]]:
        """Return every text of one resume that a reader sees, with its location."""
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


def load(root: Path) -> Workspace:
    root = Path(root)
    facts: dict[str, Fact] = {}
    for path in sorted((root / "ledger" / "projects").glob("*.yaml")):
        for fact in _read(path, Project).facts:
            if fact.id in facts:
                raise WorkspaceError(f"{path}: duplicate fact id {fact.id}")
            facts[fact.id] = fact
    if not facts:
        raise WorkspaceError(f"{root}: no facts found under ledger/projects/")
    resumes = {
        str(path.relative_to(root)): _read(path, Resume)
        for path in sorted((root / "resume").glob("*.yaml"))
    }
    config_path = root / "ledger.yaml"
    config = _read(config_path, Config) if config_path.exists() else Config()
    return Workspace(root=root, facts=facts, resumes=resumes, config=config)
