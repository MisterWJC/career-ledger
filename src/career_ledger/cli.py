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
    print(f"{len(ws.facts)} facts, {len(ws.resumes)} resume(s), {len(ws.answers)} answer file(s), {len(findings)} finding(s)")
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


def _model_args(parser) -> None:
    from .llm import BACKEND_ORDER

    parser.add_argument(
        "--backend",
        default="auto",
        choices=["auto", *BACKEND_ORDER],
        help="model backend; auto takes the first one available: " + ", ".join(BACKEND_ORDER),
    )
    parser.add_argument(
        "--backend-cmd",
        help="any command that reads the prompt on stdin (or as {prompt}) and prints the reply (or writes it to {out})",
    )
    parser.add_argument("--model", help="model name for the backend; default is the backend's own default")
    parser.add_argument(
        "--effort", default="medium", choices=["low", "medium", "high", "xhigh", "max"], help="api backend only"
    )


def _open(output_format, args):
    from .llm import open_session

    name, session = open_session(
        output_format, backend=args.backend, command=args.backend_cmd, model=args.model, effort=args.effort
    )
    print(f"backend: {name}")
    return session


def _draft(ws, args) -> int:
    import json

    import yaml

    from .draft import Draft, ReplayDrafter, draft_resume
    from .llm import ModelError

    base = ws.resumes.get(args.base)
    if base is None:
        print(f"error: base resume {args.base} is not in the workspace", file=sys.stderr)
        return 2
    try:
        if args.replay:
            drafter = ReplayDrafter(json.loads(args.replay.read_text(encoding="utf-8")))
        else:
            drafter = _open(Draft, args)
        result = draft_resume(ws, base, args.jd.read_text(encoding="utf-8"), drafter, max_rounds=args.max_rounds)
    except ImportError:
        print('error: the api backend needs the Claude API client; run: pip install "career-ledger[draft]"', file=sys.stderr)
        return 2
    except ModelError as exc:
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


def _intake(ws, args) -> int:
    import json

    import yaml

    from .intake import IntakeTurn, ReplayInterviewer, run_intake, to_project
    from .llm import ModelError

    ask = None
    try:
        if args.replay:
            replay = json.loads(args.replay.read_text(encoding="utf-8"))
            interviewer, recorded = ReplayInterviewer(replay["turns"]), list(replay.get("answers", []))

            def ask(question: str) -> str:
                answer = recorded.pop(0) if recorded else ""
                print(f"Q: {question}\nA: {answer}\n")
                return answer
        else:
            interviewer = _open(IntakeTurn, args)
            if sys.stdin.isatty() and not args.no_questions:
                ask = lambda question: input(f"Q: {question}\nA: ")  # noqa: E731
        result = run_intake(args.notes.read_text(encoding="utf-8"), interviewer, ask, max_rounds=args.max_rounds)
    except ImportError:
        print('error: the api backend needs the Claude API client; run: pip install "career-ledger[draft]"', file=sys.stderr)
        return 2
    except ModelError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    project = to_project(args.project, args.employer, result.facts, set(ws.facts))
    text = yaml.safe_dump(project.model_dump(mode="json", exclude_defaults=True), allow_unicode=True, sort_keys=False)
    for finding in result.findings:
        print(f"{finding.location}: {finding.rule} {finding.message}")
    for question in result.open_questions:
        print(f"open question: {question}")
    if args.dry_run:
        print(text, end="")
        print(f"{len(project.facts)} pending fact(s); dry run, nothing was written")
        return 0
    target = ws.root / "ledger" / "projects" / f"{args.project}.yaml"
    if target.exists():
        target = target.with_name(f"{args.project}.intake.yaml")
    if target.exists():
        print(f"error: {target} exists; merge it into the project file first", file=sys.stderr)
        return 2
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(text, encoding="utf-8")
    print(f"wrote {len(project.facts)} pending fact(s) to {target}")
    print("A fact becomes citable after you add evidence: ledger verify <workspace> <fact id> --type ... --ref ...")
    return 0


def _verify(ws, args) -> int:
    from datetime import date

    from .schema import Evidence
    from .verify import VerifyError, verify

    try:
        when = date.fromisoformat(args.date) if args.date else date.today()
    except ValueError:
        print(f"error: --date must be YYYY-MM-DD, not '{args.date}'", file=sys.stderr)
        return 2
    try:
        path, fact, text = verify(ws.root, args.fact_id, Evidence(type=args.type, ref=args.ref, date=when))
    except VerifyError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    before = ws.facts[args.fact_id]
    print(f"{fact.id} [{before.status} -> verified] {fact.claim}")
    print(f"  evidence: {args.type}, {args.ref}, {when}")
    # Verification is a person's decision. Without a terminal, the caller must pass --yes on purpose.
    if not args.yes:
        if not sys.stdin.isatty():
            print("error: verify needs a person; run it in a terminal, or pass --yes", file=sys.stderr)
            return 2
        if input("Is this evidence real, and does it support the claim? [y/N] ").strip().lower() != "y":
            print("nothing was written")
            return 1
    path.write_text(text, encoding="utf-8")
    print(f"wrote {path}")
    return 0


def _trace(ws, args) -> int:
    fact = ws.facts.get(args.fact_id)
    if fact is None:
        print(f"error: fact {args.fact_id} is not in the ledger", file=sys.stderr)
        return 2
    print(f"{fact.id} [{fact.status}, {fact.maturity}, {fact.ownership}] {fact.claim}")
    uses = [(f, loc) for f in ws.documents() for loc, b in ws.claims(f) if fact.id in b.facts]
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

    verify = sub.add_parser("verify", help="add evidence to a fact and set its status to verified")
    verify.add_argument("workspace", type=Path)
    verify.add_argument("fact_id")
    verify.add_argument("--type", required=True, choices=["code", "query", "measurement", "document", "user_statement"])
    verify.add_argument("--ref", required=True, help="where the evidence is: a commit and path, a query, a document")
    verify.add_argument("--date", help="date of the evidence, YYYY-MM-DD; default is today")
    verify.add_argument("--yes", action="store_true", help="do not ask for confirmation")
    verify.set_defaults(func=_verify)

    draft = sub.add_parser("draft", help="draft a resume for a job description; the linter gates the result")
    draft.add_argument("workspace", type=Path)
    draft.add_argument("--jd", type=Path, required=True, help="job description file")
    draft.add_argument("--base", default="resume/resume.en.yaml", help="resume that supplies name, titles and dates")
    draft.add_argument("--out", type=Path, help="output file; default is drafts/<jd folder>.<language>.yaml")
    draft.add_argument("--max-rounds", type=int, default=4)
    _model_args(draft)
    draft.add_argument("--replay", type=Path, help="replay recorded drafts from a JSON file instead of calling the model")
    draft.set_defaults(func=_draft)

    intake = sub.add_parser("intake", help="turn project notes into pending facts and follow-up questions")
    intake.add_argument("workspace", type=Path)
    intake.add_argument("--project", required=True, help="project name, used for the file name and the fact ID prefix")
    intake.add_argument("--employer", required=True)
    intake.add_argument("--notes", type=Path, required=True, help="free-text notes about the project")
    intake.add_argument("--max-rounds", type=int, default=3)
    intake.add_argument("--no-questions", action="store_true", help="do not ask follow-up questions")
    intake.add_argument("--dry-run", action="store_true", help="print the facts instead of writing them")
    _model_args(intake)
    intake.add_argument("--replay", type=Path, help="replay recorded turns and answers from a JSON file")
    intake.set_defaults(func=_intake)

    args = parser.parse_args(argv)
    try:
        ws = load(args.workspace, allow_empty=args.command == "intake")
    except WorkspaceError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    return args.func(ws, args)


if __name__ == "__main__":
    sys.exit(main())
