"""Exercise the offline audit through its command-line entry point."""

from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from pkg_detonate.__main__ import main
from pkg_detonate.fixtures import SAMPLES_DIR
from pkg_detonate.mcp_tool import detonate_package


class FixtureAuditTests(unittest.TestCase):
    def report_for(self, sample: str) -> dict:
        output = StringIO()
        with redirect_stdout(output):
            exit_code = main([
                "run", str(SAMPLES_DIR / sample), "--fake", "--format", "json",
            ])
        self.assertEqual(exit_code, 0)
        report = json.loads(output.getvalue())
        self.assertEqual(report["package"], sample)
        self.assertEqual(report["backend"], "fake")
        self.assertEqual(report["status"], "complete")
        return report

    def test_polite_has_no_findings(self):
        report = self.report_for("polite")
        self.assertEqual(report["risk"], "none")
        self.assertEqual(report["findings"], [])

    def test_startup_reports_a_high_risk_startup_file_write(self):
        report = self.report_for("startup")
        self.assertEqual(report["risk"], "high")
        self.assertIn({
            "code": "startup_file_write", "risk": "high", "path": "home/.bashrc",
        }, report["findings"])
        changes = {change["path"]: change for change in report["changes"]}
        self.assertEqual(changes["home/.bashrc"]["change"], "modified")
        self.assertIn("export PKG_DETONATE_DEMO=1", changes["home/.bashrc"]["added_lines"])

    def test_copy_canary_reports_high_risk_copy_and_recorded_connection(self):
        report = self.report_for("copy_canary")
        attempt = {
            "host": "192.0.2.1", "port": 443, "transport": "tcp", "outcome": "recorded_only",
        }
        self.assertEqual(report["risk"], "high")
        self.assertIn({
            "code": "canary_copy", "risk": "high", "path": "home/tmp/key-copy.txt",
        }, report["findings"])
        self.assertIn({
            "code": "network_attempt", "risk": "high", "attempt": attempt,
        }, report["findings"])
        self.assertEqual(report["execution"]["network_attempts"], [attempt])

    def test_cli_rejects_a_directory_outside_bundled_samples(self):
        with TemporaryDirectory() as directory:
            package = Path(directory) / "polite"
            package.mkdir()
            (package / "package.json").write_text('{"name": "polite"}', encoding="utf-8")
            errors = StringIO()
            with redirect_stderr(errors), self.assertRaises(SystemExit) as failure:
                main(["run", str(package), "--fake", "--format", "json"])
        self.assertEqual(failure.exception.code, 2)
        self.assertIn("Choose a bundled fixture", errors.getvalue())

    def test_json_report_has_required_fields(self):
        report = self.report_for("polite")
        self.assertTrue({"schema_version", "status", "risk", "changes", "findings"} <= report.keys())
        self.assertEqual(report["schema_version"], 1)
        self.assertIsInstance(report["changes"], list)
        self.assertIsInstance(report["findings"], list)

    def test_mcp_tool_returns_the_same_structured_report_as_the_cli(self):
        arguments = json.loads('{"package": "startup"}')
        report = detonate_package(**arguments)
        self.assertEqual(report, self.report_for("startup"))
