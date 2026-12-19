"""Regression tests for the job verdict. These fixtures never run a guest."""
import contextlib
import io
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import hosted


class HostedTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.lab = Path(tmp.name)
        (self.lab / "verified").write_text("base candidate")
        self.checker = self.lab / "checker"
        self.checker.mkdir()
        self.plan = [{"test_type": "TEST_" + name, "test_arg": arg, "main_result": "success"}
                     for name, arg in zip(hosted.TESTS, ["", "root", "", "", "base", ""])]
        self.summary = self.checker / "results_0.json"
        self.summary.write_text(json.dumps({"commit": "candidate", "tests": self.plan}))
        for i in range(101, 107):
            data = dict.fromkeys(["main_result", *hosted.PROBES.get(i, [])], "success")
            (self.checker / f"result-{i}.json").write_text(json.dumps(data))
        self.output = io.StringIO()
        capture = contextlib.redirect_stdout(self.output)
        capture.__enter__()
        self.addCleanup(capture.__exit__, None, None, None)

    def test_complete_results(self):
        hosted.results(self.lab)
        self.assertEqual(self.output.getvalue().count("| PASS |"), 6)

    def test_wrong_baseline(self):
        self.plan[4]["test_arg"] = "different"
        self.summary.write_text(json.dumps({"commit": "candidate", "tests": self.plan}))
        with self.assertRaises(SystemExit):
            hosted.results(self.lab)

    def test_missing_result(self):
        (self.checker / "result-105.json").unlink()
        with self.assertRaises(SystemExit):
            hosted.results(self.lab)
        self.assertIn("NOT RUN", self.output.getvalue())

    def test_secondary_failure(self):
        (self.checker / "result-103.json").write_text(
            '{"main_result": "success", "file_manually_modified": "failure"}')
        with self.assertRaises(SystemExit):
            hosted.results(self.lab)

    def test_missing_second_restore(self):
        (self.checker / "result-103.json").write_text(
            '{"main_result":"success","removal":"success","chat_verified_0":"success"}')
        with self.assertRaises(SystemExit):
            hosted.results(self.lab)
        self.assertIn("Unverified chat_verified_1", self.output.getvalue())

    def test_install_blocks_following_tests_and_keeps_logs_private(self):
        (self.checker / "result-102.json").write_text('{"main_result": "failure"}')
        (self.lab / "private.log").write_text("secret-marker No space left on device")
        with self.assertRaises(SystemExit):
            hosted.results(self.lab)
        output = self.output.getvalue()
        self.assertIn("No space left", output)
        self.assertNotIn("secret-marker", output)
        self.assertEqual(output.count("BLOCKED by install"), 4)

    def test_moving_candidate(self):
        with patch.dict("os.environ", CANDIDATE="reviewed"), patch.object(hosted, "git", return_value="new"):
            with self.assertRaisesRegex(ValueError, "Candidate moved"):
                hosted.plan(self.lab)

    def test_unreviewed_package_changes(self):
        with patch.dict("os.environ", CANDIDATE="head"), patch.object(
                hosted, "git", side_effect=["base", "head", "old", "new", "manifest.toml\nscripts/install"]
        ), patch.object(hosted, "validate", return_value=("1.2.3", "a" * 64)), patch.object(
                hosted, "update", return_value="new"):
            with self.assertRaisesRegex(ValueError, "beyond the manifest"):
                hosted.plan(self.lab)

    def test_upgrade_without_ldap_fixture(self):
        (self.checker / "result-105.json").write_text('{"main_result":"success","chat_seed":"failure"}')
        with self.assertRaises(SystemExit):
            hosted.results(self.lab)
        self.assertIn("Failed chat_seed. Unverified chat_verified_0", self.output.getvalue())


if __name__ == "__main__":
    unittest.main()
