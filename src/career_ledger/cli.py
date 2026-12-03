"""Command line entry point."""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

from .checks import run_all
from .workspace import WorkspaceError, load


def _check(ws, args) -> int:
    findings = run_all(ws)
    for finding in findings:
        print(finding)
    print(f"{len(ws.facts)} facts, {len(ws.resumes)} resume(s), {len(findings)} finding(s)")
    return 1 if findings else 0


def _render(ws, args) -> int:
    from .render import render_all

    try:
        written, findings = render_all(ws, args.out, pdf=args.pdf, annotate=args.annotate)
    except RuntimeError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    for path in written:
        print(f"wrote {path}")
    for finding in findings:
        print(finding)
    return 1 if findings else 0


def _draft(ws, args) -> int:
    import json

    import yaml

    from .draft import AnthropicDrafter, DraftError, ReplayDrafter, draft_resume

    base = ws.resumes.get(args.base)
    if base is None:
        print(f"error: base resume {args.base} is not in the workspace", file=sys.stderr)
        return 2
    try:
        if args.replay:
            drafter = ReplayDrafter(json.loads(args.replay.read_text(encoding="utf-8")))
        else:
            drafter = AnthropicDrafter(model=args.model, effort=args.effort)
        result = draft_resume(ws, base, args.jd.read_text(encoding="utf-8"), drafter, max_rounds=args.max_rounds)
    except ImportError:
        print('error: the Claude API client is missing; run: pip install "career-ledger[draft]"', file=sys.stderr)
        return 2
    except DraftError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    for number, findings in enumerate(result.rounds, 1):
        print(f"round {number}: {len(findings)} finding(s)")
        for finding in findings:
            print(f"  {finding.location}: {finding.rule} {finding.message}")
    if not result.accepted:
        print(f"rejected after {len(result.rounds)} round(s); no draft was written")
        return 1
    out = args.out or ws.root / "drafts" / f"{args.jd.parent.name}.{base.language}.yaml"
    out.parent.mkdir(parents=True, exist_ok=True)
    data = result.resume.model_dump(exclude_defaults=True)
    out.write_text(yaml.safe_dump(data, allow_unicode=True, sort_keys=False), encoding="utf-8")
    print(f"accepted after {len(result.rounds)} round(s); wrote {out}")
    return 0


def _trace(ws, args) -> int:
    fact = ws.facts.get(args.fact_id)
    if fact is None:
        print(f"error: fact {args.fact_id} is not in the ledger", file=sys.stderr)
        return 2
    print(f"{fact.id} [{fact.status}, {fact.maturity}, {fact.ownership}] {fact.claim}")
    uses = [(f, loc) for f, r in ws.resumes.items() for loc, b in r.claims() if fact.id in b.facts]
    for file, location in uses:
        print(f"  {file}: {location}")
    print(f"{len(uses)} use(s)")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="ledger", description="Check resumes against a fact ledger.")
    sub = parser.add_subparsers(dest="command", required=True)

    check = sub.add_parser("check", help="lint every resume in a workspace")
    check.add_argument("workspace", type=Path)
    check.set_defaults(func=_check)

    render = sub.add_parser("render", help="render every resume to HTML, and to PDF with --pdf")
    render.add_argument("workspace", type=Path)
    render.add_argument("--out", type=Path, default=Path("build"))
    render.add_argument("--pdf", action="store_true", help="also write a PDF and check it against the source (L009)")
    render.add_argument("--annotate", action="store_true", help="show the cited fact IDs next to each claim")
    render.set_defaults(func=_render)

    trace = sub.add_parser("trace", help="list every claim that cites one fact")
    trace.add_argument("workspace", type=Path)
    trace.add_argument("fact_id")
    trace.set_defaults(func=_trace)

    draft = sub.add_parser("draft", help="draft a resume for a job description; the linter gates the result")
    draft.add_argument("workspace", type=Path)
    draft.add_argument("--jd", type=Path, required=True, help="job description file")
    draft.add_argument("--base", default="resume/resume.en.yaml", help="resume that supplies name, titles and dates")
    draft.add_argument("--out", type=Path, help="output file; default is drafts/<jd folder>.<language>.yaml")
    draft.add_argument("--max-rounds", type=int, default=4)
    draft.add_argument("--model", default="claude-opus-5-5")
    draft.add_argument("--effort", default="medium", choices=["low", "medium", "high", "xhigh", "max"])
    draft.add_argument("--replay", type=Path, help="replay recorded drafts from a JSON file instead of calling the model")
    draft.set_defaults(func=_draft)

    args = parser.parse_args(argv)
    try:
        ws = load(args.workspace)
    except WorkspaceError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    return args.func(ws, args)


if __name__ == "__main__":
    sys.exit(main())
