# career-ledger

A fact ledger and a resume linter. Every claim in a resume must trace to a verified fact.

## Why

Resumes drift. A number is rounded up in one version. A team result becomes "I designed". A prototype becomes "launched". An old claim that was already corrected comes back from an old file.

An LLM that polishes a resume makes this worse, because it optimizes the wording, not the truth.

career-ledger separates the two jobs:

- The **ledger** holds facts. Each fact has an ID, a verification status, a maturity level, an ownership level, evidence, and metrics.
- The **resume** is derived data. Each claim cites the fact IDs it relies on.
- The **linter** is deterministic code. It does not call a model. It blocks claims that the ledger does not support.

An LLM can still write and rephrase. The linter decides what is allowed to ship.

![Example resume with the cited fact IDs shown next to each claim](docs/example-annotated.png)

The picture shows the fictional example, rendered with `--annotate`. Each claim shows the fact IDs it cites.

## Quick start

```bash
uv venv --python 3.11 .venv
uv pip install --python .venv/bin/python -e .
.venv/bin/ledger check examples/alex-chen
.venv/bin/ledger render examples/alex-chen --out build --pdf --annotate
.venv/bin/ledger trace examples/alex-chen WHC-001
```

- `check` runs every lint rule. It exits with code 1 when it finds a problem.
- `render` writes one HTML file per resume. With `--pdf` it also writes a PDF through headless Chrome or Chromium and checks the PDF against the source. Set `CHROME_BIN` if the browser is not on the path.
- `trace` lists every claim that cites one fact. Use it before you change a fact.

The example candidate is fictional. Every name, employer and number in `examples/` is invented.

## The ledger

One YAML file per project, under `ledger/projects/`.

```yaml
project: warehouse-cost
employer: Northwind Parcel
facts:
  - id: WHC-001
    claim: Partition pruning and a query review lowered the monthly warehouse compute cost.
    status: verified          # verified | pending | disputed | illustrative
    maturity: production      # production | internal_beta | prototype | design_only | planned
    ownership: main_contributor   # owner | main_contributor | contributor | team
    evidence:
      - {type: measurement, ref: "billing export, 2026-05 vs 2026-08", date: 2026-09-03}
    metrics:
      - {name: compute_cost_reduction, value: 15, max: 20, unit: percent, qualifier: approx}
    retired_wording:
      - "cut warehouse cost by nearly 30%"
```

A verified fact must have evidence. Unknown keys are errors.

## The resume

One YAML file per language, under `resume/`. The linter treats the files as versions of the same resume.

```yaml
experience:
  - employer: Northwind Parcel
    title: Senior Data Engineer
    period: 2022 - present
    bullets:
      - text: Lowered monthly warehouse compute cost by 15-20% through partition pruning and a query review.
        facts: [WHC-001]
```

## Rules

| Rule | Check |
|---|---|
| L001 | Every claim cites at least one fact, and every cited fact exists. |
| L002 | A resume cites verified facts only. |
| L003 | A claim that cites a non-production fact carries the maturity label, such as "prototype" or "internal beta". |
| L004 | Every number in a claim matches a metric of a cited fact, including "+" and "about". |
| L005 | Ownership wording does not exceed the ownership level. Team work is not described as "led" or "designed". |
| L006 | Retired wording does not appear in any resume. |
| L007 | Sensitive patterns do not appear. Absolute money amounts are built in. Add your own in `ledger.yaml`. |
| L008 | Language versions cite the same facts and state the same numbers. |
| L009 | Every source text appears in the rendered PDF, and the PDF stays within the page limit. Runs with `render --pdf`. |

Number extraction reads English and Chinese forms: `3,000+`, `about 40%`, `15-20%`, `40 million`, `约 0.1%`, `18.7 万`, `300 以上`.

Optional settings live in `ledger.yaml` at the workspace root:

```yaml
max_pages: 2
sensitive_patterns:
  - {name: internal project code, pattern: "PROJ-[A-Z]+"}
```

## What a failure looks like

Change one bullet in the example to `Cut warehouse cost by nearly 30% with 20 rules.` and run the check again:

```text
resume/resume.en.yaml: experience[0].bullets[2]: L004 number 'nearly 30%' is not in the cited facts
resume/resume.en.yaml: experience[0].bullets[2]: L004 number '20' is not in the cited facts
resume/resume.en.yaml: experience[0].bullets[2]: L006 retired wording of WHC-001: 'cut warehouse cost by nearly 30%'
8 facts, 1 resume(s), 3 finding(s)
```

The command exits with code 1 when it finds a problem, so it can gate a CI job.

## Known limits

- Number words such as "three" are not checked.
- A bare four-digit number from 1990 to 2100 is read as a year.
- The linter checks that a number exists in a cited fact. It does not check that the sentence around the number means the same thing.
- L003 and L005 use fixed word lists. They catch common wording, not every phrasing.

## Tests

```bash
.venv/bin/python -m unittest discover -s tests
```

## Roadmap

1. Ledger schema, loader, L001, L002, L004, L006. **Done.**
2. HTML and PDF rendering, L003, L005, L007, L008, L009, CI. **Done.**
3. An agent skill for intake, new roles, and post-interview updates.
