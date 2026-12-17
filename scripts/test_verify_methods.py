import importlib.util
from pathlib import Path
import tempfile
import unittest

spec = importlib.util.spec_from_file_location(
    "verify_artifacts",
    Path(__file__).with_name("verify-artifacts.py"),
)
mod = importlib.util.module_from_spec(spec)
spec.loader.exec_module(mod)


class ContractMethodInventoryTests(unittest.TestCase):
    def test_checked_in_contracts_match_documented_methods(self):
        errors = mod.verify_method_inventory(mod.ROOT)
        self.assertEqual(errors, [])

    def test_unreviewed_or_missing_method_is_rejected(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            (root / "guard" / "src").mkdir(parents=True)
            (root / "migration" / "src").mkdir(parents=True)
            (root / "guard" / "src" / "lib.rs").write_text(
                "pub fn __constructor() {}\npub fn profile() {}\npub fn profile_hash() {}\npub fn extend_life() {}\npub fn execute_exit() {}\npub fn admin_pause() {}\n",
                encoding="utf-8",
            )
            (root / "migration" / "src" / "lib.rs").write_text(
                "pub fn __constructor() {}\npub fn profile() {}\n",
                encoding="utf-8",
            )
            errors = mod.verify_method_inventory(root)
            err_text = "\n".join(errors)
            self.assertIn("admin_pause", err_text)
            self.assertIn("execute_migration", err_text)


if __name__ == "__main__":
    unittest.main()
