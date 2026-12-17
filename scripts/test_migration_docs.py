import json
from pathlib import Path
import re
import unittest

ROOT = Path(__file__).resolve().parents[1]
DOC = (ROOT / "docs/MIGRATIONS.md").read_text()
TYPES = (ROOT / "migration/src/types.rs").read_text()
LIB = (ROOT / "migration/src/lib.rs").read_text()
TESTS = (ROOT / "fixtures/src/tests/migrations.rs").read_text()


class MigrationDocumentationTests(unittest.TestCase):
    def test_every_documented_error_code_matches_the_contract(self):
        codes = {name: int(code) for name, code in re.findall(r"(\w+) = (\d+),", TYPES)}
        documented = 0
        for names, numbers in re.findall(r"^\| ((?:`\w+`(?:, )?)+) \| ([\d, ]+) \|", DOC, re.M):
            for name, number in zip(re.findall(r"\w+", names), numbers.split(", ")):
                self.assertEqual(codes[name], int(number), name)
                documented += 1
        for name, number in re.findall(r"`(\w+)` (\d{4})\b", DOC):
            self.assertEqual(codes[name], int(number), name)
            documented += 1
        self.assertGreaterEqual(documented, 12)

    def test_every_error_is_documented(self):
        for name in re.findall(r"^\s+(\w+) = \d+,", TYPES, re.M):
            self.assertIn(name, DOC)

    def test_event_topic_and_root_method_match_the_executable(self):
        self.assertIn('Symbol::new(&env, "migrate_v1")', LIB)
        self.assertIn("`migrate_v1`", DOC)
        self.assertIn("pub fn execute_migration", LIB)

    def test_referenced_tests_and_rollback_fixture_exist(self):
        for name in re.findall(r"`(\w+)` in \[migrations\.rs\]", DOC):
            self.assertRegex(TESTS, r"fn " + name + r"\(")
        for link in re.findall(r"\]\((\.\./evidence/[\w.-]+|examples/[\w.-]+|\.\./fixtures/[\w./-]+)\)", DOC):
            self.assertTrue((ROOT / "docs" / link).resolve().is_file(), link)
        rollback = json.loads((ROOT / "evidence/testnet-migration-rollback.json").read_text())
        self.assertTrue(rollback["everyEntryEqual"])
        self.assertEqual(len(rollback["before"]), 31)
        self.assertIn("1012", DOC)


if __name__ == "__main__":
    unittest.main()
