from pathlib import Path
import importlib.util
import io
import unittest
from unittest.mock import patch


SCRIPT = Path(__file__).with_name("verify_summary.py")
spec = importlib.util.spec_from_file_location("verify_summary", SCRIPT)
verify_summary = importlib.util.module_from_spec(spec)
spec.loader.exec_module(verify_summary)


class VerifySummaryTests(unittest.TestCase):
    def test_all_stages_succeed(self):
        out = io.StringIO()
        with (
            patch(
                "sys.argv",
                [
                    "verify_summary.py",
                    "--security",
                    "success",
                    "--compatibility",
                    "success",
                    "--application",
                    "success",
                    "--upstream-build",
                    "success",
                    "--guard-build",
                    "success",
                    "--host-tests",
                    "success",
                    "--artifact-verify",
                    "success",
                ],
            ),
            patch("sys.stdout", out),
        ):
            code = verify_summary.main()
        self.assertEqual(code, 0)
        text = out.getvalue()
        self.assertIn("| Artifact verification | success |", text)
        self.assertIn("| Compatibility checks | success |", text)
        self.assertIn("| Host tests | success |", text)

    def test_earlier_build_failure_marks_later_stages_blocked(self):
        out = io.StringIO()
        with (
            patch(
                "sys.argv",
                [
                    "verify_summary.py",
                    "--security",
                    "success",
                    "--compatibility",
                    "failure",
                    "--application",
                    "failure",
                    "--upstream-build",
                    "failure",
                    "--guard-build",
                    "skipped",
                    "--host-tests",
                    "skipped",
                    "--artifact-verify",
                    "skipped",
                ],
            ),
            patch("sys.stdout", out),
        ):
            code = verify_summary.main()
        self.assertEqual(code, 1)
        text = out.getvalue()
        self.assertIn("| Compatibility checks | failure |", text)
        self.assertIn("| Artifact verification | blocked (upstream/guard build failed) |", text)
        self.assertIn("| Host tests | blocked (upstream/guard build failed) |", text)


if __name__ == "__main__":
    unittest.main()
