# career-ledger

[![ci](https://github.com/MisterWJC/career-ledger/actions/workflows/ci.yml/badge.svg)](https://github.com/MisterWJC/career-ledger/actions/workflows/ci.yml)
[![license: MIT](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE)
![python 3.11+](https://img.shields.io/badge/python-3.11%2B-blue.svg)

**A resume that cannot overclaim.** Every line in your resume and every interview answer must trace to a verified fact. A linter enforces it. A model may write the text, but code decides what ships.

![Example resume with the cited fact IDs shown next to each claim](docs/example-annotated.png)

*The fictional example, rendered with `--annotate`. Each claim shows the fact IDs it relies on.*

## The problem

Resumes drift, one small edit at a time:

| What the facts say | What the resume ends up saying |
|---|---|
| Cost fell by 15-20% | "Cut cost by nearly 30%" |
| The team built it, you wrote one part | "Designed and led" |
| A prototype | "Launched" |
| A number you corrected last month | The old number, copied back from an old file |

Asking an LLM to polish the resume makes this worse. It improves the wording, not the truth. Then an interviewer asks one follow-up question, and the claim falls apart.

## The idea

Separate the facts from the writing, and let code guard the line between them.

- **The ledger** holds facts. Each fact has an ID, a verification status, a maturity level, an ownership level, evidence, and metrics.
- **Resumes and interview answers** are derived. Each claim cites the fact IDs it relies on.
- **The linter** is plain code. It calls no model. It blocks any claim the ledger does not support.

## See it in one minute

```bash
git clone https://github.com/MisterWJC/career-ledger && cd career-ledger
uv venv --python 3.11 .venv && uv pip install --python .venv/bin/python -e .

.venv/bin/ledger draft examples/alex-chen \
  --jd examples/alex-chen/roles/harbor-freight-data-platform/jd.md \
  --replay examples/alex-chen/roles/harbor-freight-data-platform/replay.json
```

A draft that overclaims is rejected. The findings go back to the writer. The corrected draft passes:

```text
round 1: 8 finding(s)
  experience[0].bullets[0]: L006 retired wording of TRK-002: 'eliminated all duplicate events'
  experience[0].bullets[1]: L005 fact TRK-003 has ownership 'main_contributor', but the text says 'alone'
  experience[0].bullets[2]: L004 number 'nearly 30%' is not in the cited facts
  experience[0].bullets[2]: L006 retired wording of WHC-001: 'cut warehouse cost by nearly 30%'
  experience[0].bullets[3]: L003 fact WHC-002 is internal_beta; say so, for example 'beta'
  experience[0].bullets[3]: L004 number '12': metric 'rules' is a lower bound, write it as 12+
  experience[0].bullets[4]: L003 fact WHC-003 is prototype; say so, for example 'prototype'
  summary[0]: L004 number '40 million' is not in the cited facts
round 2: 0 finding(s)
accepted after 2 round(s); wrote examples/alex-chen/drafts/harbor-freight-data-platform.en.yaml
```

This run needs no API key. `--replay` feeds two recorded drafts through the real loop. The drafts were written by hand for the demo. The candidate, the employer and every number in `examples/` are invented.

## How it works

```text
 notes ──▶ intake ──▶ LEDGER ──▶ draft ──▶ check ──▶ render
           model       facts      model     code      code
           proposes    (YAML)     writes    gates     HTML + PDF
           code stores                        │
           as pending           findings ◀────┘
```

| Command | What it does | Who decides |
|---|---|---|
| `ledger intake` | Turns project notes into facts and asks follow-up questions. | The model proposes. Code stores every fact as `pending`. |
| `ledger draft` | Writes a resume for one job description. | The model writes. The linter gates. A failed draft is not written. |
| `ledger check` | Lints every resume and every interview answer. | Code only. |
| `ledger render` | Writes HTML and PDF, and checks the PDF against the source. | Code only. |
| `ledger trace` | Lists every claim that cites one fact. | Code only. |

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

A verified fact must have evidence. Unknown keys are errors, so a typo cannot hide a field.

## Claims: resumes and interview answers

A resume is one YAML file per language under `resume/`. Each line cites its facts:

```yaml
- text: Lowered monthly warehouse compute cost by 15-20% through partition pruning and a query review.
  facts: [WHC-001]
```

Interview answers work the same way, under `answers/`, one file per project and language:

```yaml
- id: overview-30s
  question: Tell me about the parcel pipeline in 30 seconds.
  text: >
    I own the parcel-event pipeline at Northwind Parcel. It merges scan events from 14 carriers
    into one model. I added deduplication by event key, and the duplicate rate dropped
    from 3.2% to about 0.1%.
  facts: [TRK-001, TRK-002]
```

Files of the same resume or project are treated as language versions. They must cite the same facts and state the same numbers.

## The rules

| Rule | Check |
|---|---|
| L001 | Every claim cites at least one fact, and every cited fact exists. |
| L002 | Claims cite verified facts only. |
| L003 | A claim that cites a non-production fact carries the maturity label, such as "prototype" or "internal beta". |
| L004 | Every number in a claim matches a metric of a cited fact, including "+" and "about". |
| L005 | Ownership wording does not exceed the ownership level. Team work is not described as "led" or "designed". |
| L006 | Retired wording does not appear. |
| L007 | Sensitive patterns do not appear. Absolute money amounts are built in. Add your own in `ledger.yaml`. |
| L008 | Language versions cite the same facts and state the same numbers. |
| L009 | Every source text appears in the rendered PDF, and the PDF stays within the page limit. Runs with `render --pdf`. |

Number extraction reads English and Chinese forms: `3,000+`, `about 40%`, `15-20%`, `40 million`, `约 0.1%`, `18.7 万`, `300 以上`.

`ledger check` exits with code 1 when it finds a problem, so it can gate a CI job.

Optional settings live in `ledger.yaml` at the workspace root:

```yaml
max_pages: 2
sensitive_patterns:
  - {name: internal project code, pattern: "PROJ-[A-Z]+"}
```

## Intake: from notes to facts

`ledger intake` reads free-text notes about a project. A model proposes facts and asks the questions a careful interviewer would ask. You answer, and it refines the facts.

```bash
.venv/bin/ledger intake examples/alex-chen --project route-eta --employer "Northwind Parcel" \
  --notes examples/alex-chen/intake/route-eta.notes.md \
  --replay examples/alex-chen/intake/route-eta.replay.json --dry-run
```

```text
Q: Which error measure do the 9 and 4 hours refer to, and over which time window was each one measured?
A: Median absolute error. Before: March 2026. After: June 2026.

Q: Is there a record that links the drop in support tickets to this project?
A: No. The ticket drop happened in the same quarter, but nobody measured the link.
...
- id: ROU-003
  claim: Support tickets about late parcels dropped by about 20% in the same quarter.
  status: pending
  maturity: production
  ownership: team
```

The model proposes. It cannot verify:

- Code assigns the fact IDs.
- Code stores every fact as `pending`, with no evidence. A pending fact cannot be cited (L002).
- A fact becomes citable after a person adds evidence and sets `status: verified`.
- Code checks that every number in a claim has a metric (I001). A gap goes back to the model.

## Draft: a model writes, the linter gates

`ledger draft` writes a resume for one job description.

- The model sees verified facts only. It cannot cite a pending fact, because it never receives one.
- The model writes the headline, the summary, the skills and the bullets. Names, titles, dates and education come from the base resume, so the model cannot change them.
- The linter checks each draft. The findings go back to the model. A draft that still fails after `--max-rounds` is not written.

To draft with Claude, install the optional client and set `ANTHROPIC_API_KEY`:

```bash
uv pip install --python .venv/bin/python -e ".[draft]"
.venv/bin/ledger draft examples/alex-chen --jd examples/alex-chen/roles/harbor-freight-data-platform/jd.md
```

The default model is `claude-opus-5-5`. Change it with `--model`, and the reasoning depth with `--effort`. Each round is one API call that returns structured output, so the draft always parses. `ledger intake` uses the same client.

## Render and trace

```bash
.venv/bin/ledger render examples/alex-chen --out build --pdf --annotate
.venv/bin/ledger trace examples/alex-chen WHC-001
```

- `render` writes one HTML file per resume. With `--pdf` it also writes a PDF through headless Chrome or Chromium and checks the PDF against the source. Set `CHROME_BIN` if the browser is not on the path.
- `trace` lists every resume line and interview answer that cites one fact. Run it before you change a fact.

## Design choices

- **Deterministic gates, not model judgment.** A second model that "reviews" the first one can repeat the same mistake. A rule that compares a number with a metric cannot.
- **The model gets less, not more.** It never sees unverified facts, and it never owns IDs, statuses, names or dates.
- **Replay instead of mocks.** The model sits behind a small interface. Tests and demos feed recorded turns through the same loop that production uses.
- **Small surface.** About 1,200 lines of Python. Four runtime dependencies. The Claude client is optional.

## Known limits

- The Claude paths of `draft` and `intake` are covered by tests through recorded turns. They have not been run against the live API in this repository's CI.
- The linter checks that a number exists in a cited fact. It does not check that the sentence around the number means the same thing.
- L003 and L005 use fixed word lists. They catch common wording, not every phrasing.
- Number words such as "three" are not checked. A bare four-digit number from 1990 to 2100 is read as a year.
- There is no command to promote a fact from pending to verified. Edit the YAML.

## Development

```bash
.venv/bin/python -m unittest discover -s tests
.venv/bin/ledger check examples/alex-chen
```

CI runs the tests, lints the example, renders it to PDF, and runs both replay loops.

## License

MIT. See [LICENSE](LICENSE).
