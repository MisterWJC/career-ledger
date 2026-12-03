"""Tests. Each rule has one workspace that breaks only that rule."""
import copy
import json
import tempfile
import unittest
from pathlib import Path

import yaml

from career_ledger.checks import run_all
from career_ledger.cli import main
from career_ledger.draft import ReplayDrafter, draft_resume
from career_ledger.intake import ReplayInterviewer, run_intake, to_project
from career_ledger.numbers import extract
from career_ledger.render import find_chrome, render_all, to_html
from career_ledger.workspace import WorkspaceError, load

EXAMPLE = Path(__file__).resolve().parents[1] / "examples" / "alex-chen"

LEDGER = {
    "project": "demo",
    "employer": "Acme",
    "facts": [
        {
            "id": "DEM-001",
            "claim": "Migrated jobs to the new scheduler.",
            "status": "verified",
            "maturity": "production",
            "ownership": "owner",
            "evidence": [{"type": "code", "ref": "repo@abc1234", "date": "2026-01-01"}],
            "metrics": [
                {"name": "jobs", "value": 300, "unit": "count", "qualifier": "at_least"},
                {"name": "runtime_cut", "value": 40, "unit": "percent", "qualifier": "approx"},
            ],
            "retired_wording": ["migrated every job alone"],
        },
        {
            "id": "DEM-002",
            "claim": "Saved storage cost.",
            "status": "pending",
            "maturity": "production",
            "ownership": "team",
        },
        {
            "id": "DEM-003",
            "claim": "The platform team built a deployment tool.",
            "status": "verified",
            "maturity": "production",
            "ownership": "team",
            "evidence": [{"type": "code", "ref": "repo@abc1234", "date": "2026-01-01"}],
        },
        {
            "id": "DEM-004",
            "claim": "A cost dashboard exists as a prototype.",
            "status": "verified",
            "maturity": "prototype",
            "ownership": "owner",
            "evidence": [{"type": "code", "ref": "repo@abc1234", "date": "2026-01-01"}],
        },
    ],
}


def resume(text: str, facts: list[str], language: str = "en") -> dict:
    return {
        "language": language,
        "name": "Test Person",
        "headline": {"text": "Data engineer.", "facts": ["DEM-001"]},
        "experience": [
            {"employer": "Acme", "title": "Engineer", "period": "2024 - 2026", "bullets": [{"text": text, "facts": facts}]}
        ],
    }


def rules(text: str, facts: list[str], ledger: dict = LEDGER, zh_text: str | None = None, config: dict | None = None) -> set[str]:
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        (root / "ledger" / "projects").mkdir(parents=True)
        (root / "resume").mkdir()
        dump = lambda data: yaml.safe_dump(data, allow_unicode=True)
        (root / "ledger" / "projects" / "demo.yaml").write_text(dump(ledger), encoding="utf-8")
        (root / "resume" / "resume.en.yaml").write_text(dump(resume(text, facts)), encoding="utf-8")
        if zh_text is not None:
            (root / "resume" / "resume.zh.yaml").write_text(dump(resume(zh_text, facts, "zh")), encoding="utf-8")
        if config is not None:
            (root / "ledger.yaml").write_text(dump(config), encoding="utf-8")
        return {f.rule for f in run_all(load(root))}


class RuleTests(unittest.TestCase):
    def test_clean_claim_passes(self):
        self.assertEqual(rules("Migrated 300+ jobs and cut runtime by about 40%.", ["DEM-001"]), set())

    def test_l001_no_citation(self):
        self.assertEqual(rules("Migrated jobs to the new scheduler.", []), {"L001"})

    def test_l001_unknown_fact(self):
        self.assertEqual(rules("Migrated jobs to the new scheduler.", ["DEM-999"]), {"L001"})

    def test_l002_pending_fact(self):
        self.assertEqual(rules("Saved storage cost.", ["DEM-002"]), {"L002"})

    def test_l004_number_not_in_ledger(self):
        self.assertEqual(rules("Migrated 500+ jobs.", ["DEM-001"]), {"L004"})

    def test_l004_approx_stated_as_exact(self):
        self.assertEqual(rules("Cut runtime by 40%.", ["DEM-001"]), {"L004"})

    def test_l004_lower_bound_needs_plus(self):
        self.assertEqual(rules("Migrated 300 jobs.", ["DEM-001"]), {"L004"})

    def test_l004_unit_mismatch(self):
        self.assertEqual(rules("Migrated 300+% of jobs.", ["DEM-001"]), {"L004"})

    def test_l006_retired_wording(self):
        self.assertEqual(rules("Migrated  every job ALONE to the new scheduler.", ["DEM-001"]), {"L006"})

    def test_l003_prototype_needs_label(self):
        self.assertEqual(rules("Built a cost dashboard.", ["DEM-004"]), {"L003"})
        self.assertEqual(rules("Built a prototype cost dashboard.", ["DEM-004"]), set())

    def test_l005_team_work_stated_as_led(self):
        self.assertEqual(rules("Designed the deployment tool.", ["DEM-003"]), {"L005"})
        self.assertEqual(rules("Contributed to the platform team's deployment tool.", ["DEM-003"]), set())

    def test_l007_money_amount(self):
        self.assertIn("L007", rules("Saved $5,000 per month on 300+ jobs.", ["DEM-001"]))

    def test_l007_custom_pattern(self):
        config = {"sensitive_patterns": [{"name": "internal project code", "pattern": "PROJ-[A-Z]+"}]}
        self.assertEqual(rules("Migrated jobs for PROJ-ALPHA.", ["DEM-001"], config=config), {"L007"})

    def test_l008_language_versions_differ(self):
        self.assertEqual(rules("Migrated 300+ jobs.", ["DEM-001"], zh_text="迁移了 300+ 个作业。"), set())
        self.assertEqual(rules("Migrated 300+ jobs.", ["DEM-001"], zh_text="迁移了作业。"), {"L008"})


class NumberTests(unittest.TestCase):
    def test_extract(self):
        got = {(c.value, c.max, c.percent, c.at_least, c.approx) for c in extract(
            "From 2019-2026: 3,000+ jobs, 2PB+ of data, 15-20% lower cost, nearly 20% faster, 7 teams, S3 and EC2 in 2024."
        )}
        self.assertEqual(got, {
            (3000.0, None, False, True, False),
            (2.0, None, False, True, False),
            (15.0, 20.0, True, False, False),
            (20.0, None, True, False, True),
            (7.0, None, False, False, False),
        })


    def test_extract_chinese_and_scale_words(self):
        got = {(c.value, c.percent, c.at_least, c.approx) for c in extract(
            "由 3.2% 降至约 0.1%，18.7 万个文件，300 以上，超过 12 条，about 40 million events"
        )}
        self.assertEqual(got, {
            (3.2, True, False, False),
            (0.1, True, False, True),
            (187000.0, False, False, False),
            (300.0, False, True, False),
            (12.0, False, True, False),
            (40000000.0, False, False, True),
        })


class RenderTests(unittest.TestCase):
    def test_html_contains_claims_and_fact_ids(self):
        ws = load(EXAMPLE)
        resume_en = ws.resumes["resume/resume.en.yaml"]
        plain, annotated = to_html(resume_en), to_html(resume_en, annotate=True)
        self.assertIn("15-20%", plain)
        self.assertNotIn("WHC-001", plain)
        self.assertIn("WHC-001", annotated)

    @unittest.skipUnless(find_chrome(), "needs Chrome or Chromium")
    def test_pdf_matches_source(self):
        ws = load(EXAMPLE)
        with tempfile.TemporaryDirectory() as tmp:
            written, findings = render_all(ws, Path(tmp), pdf=True, annotate=False)
            self.assertEqual(findings, [])
            self.assertEqual(sum(p.suffix == ".pdf" for p in written), len(ws.resumes))


class DraftLoopTests(unittest.TestCase):
    ROLE = EXAMPLE / "roles" / "harbor-freight-data-platform"

    def setUp(self):
        self.ws = load(EXAMPLE)
        self.base = self.ws.resumes["resume/resume.en.yaml"]
        self.jd = (self.ROLE / "jd.md").read_text(encoding="utf-8")
        self.drafts = json.loads((self.ROLE / "replay.json").read_text(encoding="utf-8"))

    def test_bad_draft_is_rejected_then_fixed(self):
        drafter = ReplayDrafter(self.drafts)
        result = draft_resume(self.ws, self.base, self.jd, drafter)
        self.assertTrue(result.accepted)
        self.assertEqual(len(result.rounds), 2)
        self.assertEqual({f.rule for f in result.rounds[0]}, {"L003", "L004", "L005", "L006"})
        self.assertEqual(len(drafter.feedback), 1)
        self.assertIn("L004", drafter.feedback[0])
        self.assertEqual(result.resume.name, self.base.name)
        self.assertEqual(result.resume.experience[0].period, self.base.experience[0].period)

    def test_draft_that_never_passes_is_not_returned(self):
        drafter = ReplayDrafter([self.drafts[0]] * 3)
        result = draft_resume(self.ws, self.base, self.jd, drafter, max_rounds=3)
        self.assertFalse(result.accepted)
        self.assertIsNone(result.resume)
        self.assertEqual(len(result.rounds), 3)

    def test_unknown_employer_is_reported(self):
        bad = copy.deepcopy(self.drafts[1])
        bad["experience"][0]["employer"] = "Invented Corp"
        result = draft_resume(self.ws, self.base, self.jd, ReplayDrafter([bad]), max_rounds=1)
        self.assertIn("D001", {f.rule for f in result.rounds[0]})

    def test_prompt_holds_verified_facts_only(self):
        from career_ledger.draft import build_prompt

        prompt = build_prompt(self.ws, self.base, self.jd)
        self.assertIn("TRK-001", prompt)
        self.assertNotIn("TRK-004", prompt)  # pending


class AnswerTests(unittest.TestCase):
    def check(self, en: str, zh: str | None = None) -> set[str]:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "ledger" / "projects").mkdir(parents=True)
            (root / "answers").mkdir()
            dump = lambda data: yaml.safe_dump(data, allow_unicode=True)
            (root / "ledger" / "projects" / "demo.yaml").write_text(dump(LEDGER), encoding="utf-8")
            for language, text in (("en", en), ("zh", zh)):
                if text is not None:
                    answer = {"id": "a1", "question": "What did you do?", "text": text, "facts": ["DEM-001"]}
                    data = {"language": language, "project": "demo", "answers": [answer]}
                    (root / "answers" / f"demo.{language}.yaml").write_text(dump(data), encoding="utf-8")
            return {f.rule for f in run_all(load(root))}

    def test_answer_follows_the_same_rules(self):
        self.assertEqual(self.check("I migrated 300+ jobs and cut runtime by about 40%."), set())
        self.assertEqual(self.check("I migrated 900 jobs."), {"L004"})
        self.assertEqual(self.check("I migrated every job alone."), {"L006"})

    def test_answer_language_versions_must_match(self):
        self.assertEqual(self.check("I migrated 300+ jobs.", "我迁移了 300+ 个作业。"), set())
        self.assertEqual(self.check("I migrated 300+ jobs.", "我迁移了作业。"), {"L008"})


class IntakeTests(unittest.TestCase):
    REPLAY = EXAMPLE / "intake" / "route-eta.replay.json"

    def setUp(self):
        self.replay = json.loads(self.REPLAY.read_text(encoding="utf-8"))
        self.notes = (EXAMPLE / "intake" / "route-eta.notes.md").read_text(encoding="utf-8")

    def test_questions_are_asked_and_answers_go_back(self):
        interviewer = ReplayInterviewer(self.replay["turns"])
        answers = list(self.replay["answers"])
        result = run_intake(self.notes, interviewer, ask=lambda q: answers.pop(0))
        self.assertEqual(len(result.asked), 4)
        self.assertEqual(result.open_questions, [])
        self.assertEqual(result.findings, [])
        self.assertIn("I001", interviewer.feedback[0])  # the first turn states 4 hours without a metric
        self.assertIn("Median absolute error", interviewer.feedback[0])

    def test_without_answers_the_gap_is_reported(self):
        result = run_intake(self.notes, ReplayInterviewer(self.replay["turns"]), ask=None, max_rounds=1)
        self.assertEqual({f.rule for f in result.findings}, {"I001"})
        self.assertEqual(len(result.open_questions), 4)

    def test_facts_are_stored_as_pending_with_new_ids(self):
        result = run_intake(self.notes, ReplayInterviewer(self.replay["turns"][1:]), ask=None)
        project = to_project("route-eta", "Northwind Parcel", result.facts, {"ROU-001", "ROU-007", "TRK-001"})
        self.assertEqual([f.id for f in project.facts], ["ROU-008", "ROU-009", "ROU-010"])
        self.assertEqual({f.status for f in project.facts}, {"pending"})
        self.assertTrue(all(not f.evidence for f in project.facts))


class WorkspaceTests(unittest.TestCase):
    def test_example_workspace_is_clean(self):
        self.assertEqual(run_all(load(EXAMPLE)), [])
        self.assertEqual(main(["check", str(EXAMPLE)]), 0)

    def test_verified_fact_needs_evidence(self):
        bad = copy.deepcopy(LEDGER)
        bad["facts"][0]["evidence"] = []
        with self.assertRaises(WorkspaceError):
            rules("Migrated 300+ jobs.", ["DEM-001"], bad)

    def test_duplicate_fact_id(self):
        bad = copy.deepcopy(LEDGER)
        bad["facts"][1]["id"] = "DEM-001"
        with self.assertRaises(WorkspaceError):
            rules("Migrated 300+ jobs.", ["DEM-001"], bad)

    def test_unknown_key_is_rejected(self):
        bad = copy.deepcopy(LEDGER)
        bad["facts"][0]["statuss"] = "verified"
        with self.assertRaises(WorkspaceError):
            rules("Migrated 300+ jobs.", ["DEM-001"], bad)


if __name__ == "__main__":
    unittest.main()
