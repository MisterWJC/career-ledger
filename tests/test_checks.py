"""Tests. Each rule has one workspace that breaks only that rule."""
import copy
import io
import json
import os
import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import yaml

from career_ledger.checks import run_all
from career_ledger.cli import main
from career_ledger.draft import Draft, ReplayDrafter, draft_resume
from career_ledger.intake import ReplayInterviewer, run_intake, to_project
from career_ledger.llm import CliSession, ModelError, detect, parse_json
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


# A stand-in for an agent CLI. It saves each prompt and prints the next recorded reply.
FAKE_CLI = """
import json, sys
from pathlib import Path
state, args = Path(sys.argv[1]), sys.argv[2:]
turn = len(list(state.glob("prompt.*")))
prompt = args[args.index("--prompt") + 1] if "--prompt" in args else sys.stdin.read()
(state / f"prompt.{turn}").write_text(prompt, encoding="utf-8")
reply = json.loads((state / "replies.json").read_text(encoding="utf-8"))[turn]
if "--out" in args:
    Path(args[args.index("--out") + 1]).write_text(reply, encoding="utf-8")
else:
    sys.stdout.write(reply)
"""


class BackendTests(unittest.TestCase):
    def setUp(self):
        self.ws = load(EXAMPLE)
        self.base = self.ws.resumes["resume/resume.en.yaml"]
        self.jd = (EXAMPLE / "roles/harbor-freight-data-platform/jd.md").read_text(encoding="utf-8")
        self.drafts = json.loads((EXAMPLE / "roles/harbor-freight-data-platform/replay.json").read_text(encoding="utf-8"))
        self.state = Path(self.enterContext(tempfile.TemporaryDirectory()))
        (self.state / "fake_cli.py").write_text(FAKE_CLI, encoding="utf-8")
        self.argv = [sys.executable, str(self.state / "fake_cli.py"), str(self.state)]

    def replies(self, *texts):
        (self.state / "replies.json").write_text(json.dumps(texts), encoding="utf-8")

    def prompt(self, turn):
        return (self.state / f"prompt.{turn}").read_text(encoding="utf-8")

    def test_cli_backend_runs_the_draft_loop(self):
        bad, good = (json.dumps(d) for d in self.drafts)
        self.replies(f"Here is the draft:\n```json\n{bad}\n```", good)
        result = draft_resume(self.ws, self.base, self.jd, CliSession(Draft, self.argv))
        self.assertTrue(result.accepted)
        self.assertEqual(len(result.rounds), 2)
        self.assertIn("JSON Schema", self.prompt(0))
        # The second process gets the whole transcript: the first draft and the linter findings.
        self.assertIn("<your_previous_output>", self.prompt(1))
        self.assertIn("The linter rejected the draft", self.prompt(1))

    def test_unusable_reply_gets_one_repair_attempt(self):
        good = json.dumps(self.drafts[1])
        self.replies("I cannot do that.", good)
        result = draft_resume(self.ws, self.base, self.jd, CliSession(Draft, self.argv))
        self.assertTrue(result.accepted)
        self.assertIn("Your last reply was not usable", self.prompt(1))

    def test_two_unusable_replies_stop_the_run(self):
        self.replies("no JSON here", '{"headline": 1}')
        with self.assertRaises(ModelError):
            CliSession(Draft, self.argv).start("system", "prompt")

    def test_prompt_as_argument_and_reply_in_a_file(self):
        self.replies(json.dumps(self.drafts[1]))
        session = CliSession(Draft, [*self.argv, "--prompt", "{prompt}", "--out", "{out}"])
        self.assertEqual(session.start("system", "the prompt").headline.facts, self.drafts[1]["headline"]["facts"])
        self.assertIn("the prompt", self.prompt(0))

    def test_failed_command_is_reported(self):
        with self.assertRaises(ModelError) as caught:
            CliSession(Draft, [sys.executable, "-c", "import sys; sys.exit('boom')"]).start("system", "prompt")
        self.assertIn("boom", str(caught.exception))
        with self.assertRaises(ModelError):
            CliSession(Draft, ["no-such-agent-cli"]).start("system", "prompt")

    def test_parse_json_reads_a_wrapped_object(self):
        self.assertEqual(parse_json('Sure.\n```json\n{"a": {"b": 1}}\n```\nDone.'), {"a": {"b": 1}})
        with self.assertRaises(ValueError):
            parse_json("no object")

    def test_detect_takes_the_first_available_backend(self):
        def which(*names):
            return lambda name: f"/bin/{name}" if name in names else None

        with mock.patch.dict(os.environ, {"ANTHROPIC_API_KEY": "placeholder"}):
            with mock.patch("career_ledger.llm.shutil.which", which("claude", "codex", "agy")):
                self.assertEqual(detect(), "claude-code")
            with mock.patch("career_ledger.llm.shutil.which", which("codex", "agy")):
                self.assertEqual(detect(), "codex")
            with mock.patch("career_ledger.llm.shutil.which", which("agy")):
                self.assertEqual(detect(), "antigravity")
            with mock.patch("career_ledger.llm.shutil.which", which()):
                self.assertEqual(detect(), "api")
        with mock.patch.dict(os.environ, clear=True), mock.patch("career_ledger.llm.shutil.which", which()):
            with self.assertRaises(ModelError):
                detect()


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


class VerifyTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(shutil.copytree(EXAMPLE, Path(self.enterContext(tempfile.TemporaryDirectory())) / "ws"))
        self.file = self.root / "ledger/projects/parcel-tracking.yaml"
        self.before = self.file.read_text(encoding="utf-8")

    def run_verify(self, *args):
        with mock.patch("sys.stdin", io.StringIO("")):  # not a terminal
            return main(["verify", str(self.root), *args])

    def test_pending_fact_becomes_verified_and_citable(self):
        self.assertEqual(load(self.root).facts["TRK-004"].status, "pending")
        code = self.run_verify("TRK-004", "--type", "query", "--ref", 'events per day, "week 45"', "--date", "2026-11-10", "--yes")
        self.assertEqual(code, 0)
        fact = load(self.root).facts["TRK-004"]
        self.assertEqual((fact.status, len(fact.evidence), fact.evidence[0].ref), ("verified", 1, 'events per day, "week 45"'))
        # Only the fact changes: one status line, and two new lines. The comment and the layout stay.
        after = self.file.read_text(encoding="utf-8")
        self.assertTrue(after.startswith("# Fictional project"))
        self.assertEqual(len(after.splitlines()) - len(self.before.splitlines()), 2)
        self.assertEqual(len(set(self.before.splitlines()) - set(after.splitlines())), 1)

    def test_more_evidence_on_a_verified_fact(self):
        self.assertEqual(self.run_verify("TRK-001", "--type", "document", "--ref", "design doc v3", "--yes"), 0)
        self.assertEqual([e.type for e in load(self.root).facts["TRK-001"].evidence], ["code", "document"])

    def test_without_a_terminal_and_without_yes_nothing_is_written(self):
        self.assertEqual(self.run_verify("TRK-004", "--type", "query", "--ref", "x"), 2)
        self.assertEqual(self.file.read_text(encoding="utf-8"), self.before)

    def test_unknown_fact_and_bad_date(self):
        self.assertEqual(self.run_verify("ZZZ-999", "--type", "code", "--ref", "x", "--yes"), 2)
        self.assertEqual(self.run_verify("TRK-004", "--type", "code", "--ref", "x", "--date", "12/04", "--yes"), 2)
        self.assertEqual(self.file.read_text(encoding="utf-8"), self.before)

    def test_fact_written_by_intake(self):
        # intake writes block-style YAML with list items at column 0, and with an empty evidence list left out
        turns = json.loads((EXAMPLE / "intake/route-eta.replay.json").read_text(encoding="utf-8"))["turns"]
        result = run_intake("notes", ReplayInterviewer(turns[-1:]), None)
        project = to_project("route-eta", "Northwind Parcel", result.facts, set())
        target = self.root / "ledger/projects/route-eta.yaml"
        dumped = yaml.safe_dump(project.model_dump(mode="json", exclude_defaults=True), allow_unicode=True, sort_keys=False)
        target.write_text(dumped, encoding="utf-8")
        last = project.facts[-1].id
        self.assertEqual(self.run_verify(last, "--type", "user_statement", "--ref", "interview notes", "--yes"), 0)
        facts = load(self.root).facts
        self.assertEqual(facts[last].status, "verified")
        self.assertEqual(facts[project.facts[0].id].status, "pending")

    def test_empty_evidence_list_and_an_edit_that_cannot_be_made(self):
        from career_ledger.schema import Evidence
        from career_ledger.verify import VerifyError, edit

        evidence = Evidence(type="code", ref="repo@abc", date="2026-01-01")
        text = "facts:\n  - id: AAA-001\n    status: pending\n    evidence: []\n  - id: AAA-002\n    status: pending\n"
        edited = yaml.safe_load(edit(text, "AAA-001", evidence))["facts"]
        self.assertEqual((edited[0]["status"], len(edited[0]["evidence"]), edited[1]["status"]), ("verified", 1, "pending"))
        with self.assertRaises(VerifyError):  # a flow-style fact has no "- id:" line of its own
            edit("facts: [{id: AAA-001, status: pending}]\n", "AAA-001", evidence)


class WorkspaceTests(unittest.TestCase):
    def test_example_workspace_is_clean(self):
        self.assertEqual(run_all(load(EXAMPLE)), [])
        self.assertEqual(main(["check", str(EXAMPLE)]), 0)

    def test_role_resume_is_not_compared_with_the_base_resume(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(shutil.copytree(EXAMPLE, Path(tmp) / "ws"))
            role = yaml.safe_load((root / "resume/resume.en.yaml").read_text(encoding="utf-8"))
            role["summary"] = role["summary"][:1]  # a role resume may drop and reorder claims
            role["experience"][0]["bullets"].reverse()
            (root / "resume/harbor-freight.en.yaml").write_text(yaml.safe_dump(role), encoding="utf-8")
            self.assertEqual(run_all(load(root)), [])
            # The same change in a file named resume.*.yaml is a language version, so L008 reports it.
            (root / "resume/harbor-freight.en.yaml").rename(root / "resume/resume.pt.yaml")
            self.assertEqual({f.rule for f in run_all(load(root))}, {"L008"})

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
