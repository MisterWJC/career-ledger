# Instructions for coding agents

This file tells a coding agent how to work in a career-ledger workspace.
It works with Claude Code, Codex, Antigravity and any other agent that can edit files and run a command.
Copy it into the workspace, or point the agent at it.

You write. `ledger check` decides. A resume or an answer is done only when `ledger check` ends with `0 finding(s)`.

## Workspace layout

- `ledger/projects/*.yaml`: the facts. They are the only source of truth about the candidate.
- `resume/*.yaml`: resumes. `answers/*.yaml`: interview answers.
- `ledger.yaml`: optional settings, such as sensitive patterns.

## Draft a resume for a job description

1. Read the job description and every file in `ledger/projects/`.
2. Copy an existing resume to `resume/<role>.<language>.yaml`.
3. Keep the name, contact, employers, titles, periods and education unchanged.
4. Rewrite the headline, summary, skills and bullets for the job. Put the most relevant claims first.
5. Run `ledger check <workspace>`.
6. Fix each finding in the resume. If the ledger does not support a claim, remove the claim.
7. Repeat steps 5 and 6 until the output ends with `0 finding(s)`.
8. If findings remain after 4 runs, stop and report them. Do not report the resume as done.

The job description tells you what to emphasize. It never adds facts.

## What the linter checks

- Every claim lists the fact IDs it relies on, under `facts`. The facts must exist and have `status: verified`.
- Every number in a claim is a metric of a cited fact. Keep the qualifier: `12+` for `at_least`, `about 40%` for `approx`, `15-20%` for a range.
- A fact that is not in production is labeled in the text: `internal beta`, `prototype`, `design only` or `planned`.
- Wording does not exceed ownership. For `team` and `contributor` facts, do not write led, designed, architected, owned or created.
- Retired wording of a cited fact does not appear. Absolute money amounts do not appear.
- Language versions of one resume cite the same facts and state the same numbers.

## Add facts from notes

1. Write one fact per claim that could be checked on its own, in `ledger/projects/<project>.yaml`.
2. Set `status: pending` on every new fact. Put every number of the claim into `metrics`.
3. Ask the candidate about each gap: baseline, unit, time window, who else did the work, whether it runs in production.
4. Do not add numbers, dates or results that the candidate did not state.

## Never

- Never set `status: verified`, never add evidence, and never run `ledger verify`. Only the candidate does that.
- Never change a fact, a metric or `ledger.yaml` to make a finding go away.
- Never report success without the output of the last `ledger check` run.
