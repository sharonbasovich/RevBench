"""Exercise the outbound grader with a synthetic CRM and a fixed judge."""
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tasks" / "draft-outbound-first-touch" / "tests"))
import llm_grader as grader


class ContactReadTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = root = Path(tmp.name)
        self.check = {"id": "count", "type": "crm_contacts_added", "account": "A", "min": 1, "weight": 1}
        (root / "world_fixture.json").write_text('{"stages": [], "deals": []}')
        (root / "rubric.json").write_text('{"criteria": [{"id": "note", "weight": 1}]}')
        self.enterContext(patch.dict(os.environ, JUDGE_MODELS="mock"))
        self.enterContext(patch.multiple(
            grader, TESTS=root, LOG_DIR=root, OUTPUT=root / "out", INSTRUCTION=root / "instruction",
            EVENTS=root / "events", PEOPLE=root / "people", live_deals=lambda: [], fetch_state=lambda _: None,
        ))
        self.run_cli = self.enterContext(patch.object(subprocess, "run"))
        self.judge = self.enterContext(patch.object(
            grader, "ask_judge", return_value='{"criteria":[{"id":"note","verdict":"PASS"}]}'
        ))
        self.enterContext(patch("builtins.print"))

    def grade(self, response):
        (self.root / "deterministic_checks.json").write_text(json.dumps({"checks": [self.check]}))
        self.run_cli.side_effect = [response]
        return grader.main()

    def test_unreadable_contacts_cannot_shrink_the_denominator(self):
        for response in (subprocess.TimeoutExpired("crm-cli", 120), OSError(),
                         subprocess.CompletedProcess([], 1, "[]"),
                         *(subprocess.CompletedProcess([], 0, s) for s in ("{", "{}", "[null]"))):
            with self.subTest(response=response):
                rewards = [self.root / name for name in ("reward.txt", "reward.json")]
                for path in rewards:
                    path.write_text("1")
                self.assertNotEqual(self.grade(response), 0)
                self.judge.assert_not_called()
                self.assertFalse(any(path.exists() for path in rewards))
                report = json.loads((self.root / "grading_report.json").read_text())
                self.assertEqual(report["status"], "incomplete")
                self.assertIsNone(report["reward"])

    def test_empty_and_matching_lists_are_both_graded(self):
        for rows, score in [([], 0.5), ([{"account_id": "A", "contact_id": "c1"}], 1.0)]:
            with self.subTest(rows=rows):
                self.assertEqual(self.grade(subprocess.CompletedProcess([], 0, json.dumps(rows))), 0)
                self.assertEqual(float((self.root / "reward.txt").read_text()), score)
        self.assertEqual(self.judge.call_count, 2)

    def test_active_person_check_requires_a_read_too(self):
        self.check.update(type="crm_contact", email="reader@example.test")
        self.assertNotEqual(self.grade(subprocess.TimeoutExpired("crm-cli", 120)), 0)
        self.judge.assert_not_called()

    def test_inactive_condition_needs_no_read(self):
        self.check["when"] = "E1_delivered"
        self.assertEqual(self.grade(OSError()), 0)
        self.run_cli.assert_not_called()
        self.assertEqual(float((self.root / "reward.txt").read_text()), 1.0)


if __name__ == "__main__":
    unittest.main()
