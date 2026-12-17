import importlib.util
import json
from pathlib import Path
import unittest

spec = importlib.util.spec_from_file_location(
    "check_toolchain_evidence",
    Path(__file__).with_name("check_toolchain_evidence.py"),
)
mod = importlib.util.module_from_spec(spec)
spec.loader.exec_module(mod)


class ToolchainEvidenceTests(unittest.TestCase):
    def test_checked_in_toolchain_record_passes_and_notes_historical_gaps(self):
        data = json.loads(mod.DEFAULT_TOOLCHAIN_PATH.read_text(encoding="utf-8"))
        res = mod.validate_toolchain_record(data)
        self.assertTrue(res["ok"])
        self.assertEqual(res["errors"], [])
        self.assertTrue(any("migration_wasm_sha256" in w for w in res["warnings"]))

    def test_incomplete_or_bad_digest_record_fails(self):
        bad = {
            "guard_rust": "1.93.0",
            "upstream_rust": "1.91.0",
            "soroban_sdk": "29.0.1",
            "stellar_cli_release_archive_sha256": "not-a-sha",
            "guard_wasm_sha256": "1234",
        }
        res = mod.validate_toolchain_record(bad)
        self.assertFalse(res["ok"])
        self.assertTrue(any("stellar_cli" in e for e in res["errors"]))
        self.assertTrue(any("guard_wasm_sha256" in e for e in res["errors"]))


if __name__ == "__main__":
    unittest.main()
