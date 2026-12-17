import importlib.util
import io
import json
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

spec = importlib.util.spec_from_file_location(
    "build_upstream",
    Path(__file__).with_name("build-upstream.py"),
)
mod = importlib.util.module_from_spec(spec)
spec.loader.exec_module(mod)


class BuildUpstreamPlanTests(unittest.TestCase):
    def test_plan_only_reports_pins_and_phases_without_running_subprocesses(self):
        buf = io.StringIO()
        with patch.object(mod.subprocess, "run") as mock_run, \
             patch.object(sys, "argv", ["build-upstream.py", "--plan", "--json"]), \
             patch("sys.stdout", buf):
            rc = mod.main()
        self.assertEqual(rc, 0)
        mock_run.assert_not_called()
        plan = json.loads(buf.getvalue())
        self.assertTrue(plan["planOnly"])
        self.assertIn("1.91.0", plan["toolchain"])
        self.assertEqual(plan["target"], "wasm32v1-none")
        self.assertIn("soroswap", plan["pins"])
        self.assertIn("defindex", plan["pins"])
        self.assertEqual(len(plan["phases"]), 4)

    def test_invalid_commit_pin_raises_value_error(self):
        bad_pins = {
            "soroswap": ("https://github.com/soroswap/core.git", "not-a-sha"),
            "defindex": mod.PINS["defindex"],
        }
        with self.assertRaises(ValueError):
            mod.build_plan(pins=bad_pins)


if __name__ == "__main__":
    unittest.main()
