"""Run the audit entry point on a tiny fictional task without a live CRM or model."""
import json
import os
import runpy
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

GRADER = Path(__file__).resolve().parents[1] / "tasks" / "audit-deal-stages" / "tests"
sys.path.insert(0, str(GRADER))
import judge_core
import multi_runtime


class DealReadTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = root = Path(tmp.name)
        self.enterContext(patch.dict(os.environ, {"TESTS_DIR": str(root), "OUTPUT_DIR": str(root)}, clear=True))
        expected = dict(seed={}, team_ids=[], renewal_ids=[], as_of="2025-01-01", stage_fix=["X"],
                        truth_stage={"X": "Ready"}, cat_fix=[], ns_fix=[], amt_fix=[], close_fix=[],
                        decoy_ids=[], min_words=1, private_patterns=[])
        (root / "expected.json").write_text(json.dumps(expected))
        (root / "manager_brief.md").write_text("Sample brief")
        rubric = {"gates": {"min_words": 1, "key_ids": [], "min_recall": 0},
                  "criteria": [{"id": "stage:X", "type": "deterministic", "weight": 1}]}
        (root / "rubric.json").write_text(json.dumps(rubric))
        (root / "judge_rubric.json").write_text('{"groups": [{"file": "manager_brief.md"}]}')
        self.enterContext(patch.multiple(
            multi_runtime, TESTS=root, LOG_DIR=root, OUTPUT=root, REWARD_PATH=root / "reward.txt",
            REPORT_PATH=root / "grading_report.json",
        ))
        self.run_cli = self.enterContext(patch.object(subprocess, "run"))
        self.dispatch = self.enterContext(patch.object(judge_core, "evaluate_group", return_value={}))
        self.enterContext(patch("builtins.print"))
        # The contract reads the task configuration at import time.
        self.enterContext(patch.dict(sys.modules))
        sys.modules.pop("audit_contract", None)

    def grade(self, response):
        self.run_cli.side_effect = [response]
        runpy.run_path(str(GRADER / "grader.py"), run_name="__main__")

    def test_failed_read_stops_before_any_judge_group(self):
        for response in (subprocess.TimeoutExpired("crm-cli", 120), OSError(),
                         subprocess.CompletedProcess([], 1, "[]", "failed"),
                         *(subprocess.CompletedProcess([], 0, s) for s in ("{", "{}", "[null]", "[{}]"))):
            with self.subTest(response=response):
                rewards = [self.root / name for name in ("reward.txt", "reward.json")]
                for path in rewards:
                    path.write_text("1")
                with self.assertRaises(SystemExit) as exit_code:
                    self.grade(response)
                self.assertEqual(exit_code.exception.code, 1)
                self.dispatch.assert_not_called()
                self.assertFalse(any(path.exists() for path in rewards))
                report = json.loads(multi_runtime.REPORT_PATH.read_text())
                self.assertIsNone(report["reward"])
                self.assertEqual(report["status"], "incomplete")

    def test_real_zero_and_success_still_reach_the_judge(self):
        for rows, score in [([], 0), ([{"deal_id": "X", "stage": "Open"}], 0),
                            ([{"deal_id": "X", "stage": "Ready"}], 1)]:
            with self.subTest(rows=rows):
                self.grade(subprocess.CompletedProcess([], 0, json.dumps(rows)))
                self.assertEqual(float(multi_runtime.REWARD_PATH.read_text()), score)
                self.assertEqual(json.loads(multi_runtime.REPORT_PATH.read_text())["errors"], [])
        self.assertEqual(self.dispatch.call_count, 3)


if __name__ == "__main__":
    unittest.main()
