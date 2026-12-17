import copy
import importlib.util
import json
from pathlib import Path
import unittest

spec = importlib.util.spec_from_file_location("migration_example", Path(__file__).with_name("check_migration_example.py"))
example = importlib.util.module_from_spec(spec)
spec.loader.exec_module(example)
BASE = json.loads(example.EXAMPLE.read_text())
TYPES = example.TYPES.read_text()
DOC = example.DOC.read_text()


def mutated(path, value):
    data = copy.deepcopy(BASE)
    target = data
    for key in path[:-1]:
        target = target[key]
    target[path[-1]] = value
    return data


class ExampleTests(unittest.TestCase):
    def fails(self, data, text, doc=DOC, types=TYPES):
        with self.assertRaises(ValueError) as caught:
            example.verify(data, types, doc)
        self.assertIn(text, str(caught.exception))

    def test_committed_example_reconciles(self):
        example.verify(BASE, TYPES, DOC)

    def test_unbalanced_refund_or_deposit_fails(self):
        self.fails(mutated(["receipt", "refunds"], [0, 49999, 0]), "conservation")
        self.fails(mutated(["receipt", "deposited"], [1000000, 289999]), "conservation")

    def test_received_must_equal_withdrawal_plus_swap_output(self):
        self.fails(mutated(["receipt", "received"], 1350001), "received differs")

    def test_signed_floors_are_enforced(self):
        self.fails(mutated(["intent", "min_destination_shares"], 1200001), "below signed minimum")
        self.fails(mutated(["intent", "min_deposit"], [1, 290001]), "below")

    def test_unknown_or_missing_receipt_fields_fail(self):
        data = copy.deepcopy(BASE)
        data["receipt"]["payout"] = 1
        self.fails(data, "does not exist")
        data = copy.deepcopy(BASE)
        del data["receipt"]["converted"]
        self.fails(data, "not demonstrated")

    def test_field_removed_from_receipt_type_fails(self):
        self.fails(BASE, "does not exist", types=TYPES.replace("pub swapped_out: Vec<i128>,", ""))

    def test_owner_delta_must_match_share_and_refund_movement(self):
        self.fails(mutated(["owner_delta", "S"], 1350000), "owner_delta")

    def test_vector_length_must_follow_profile(self):
        self.fails(mutated(["receipt", "withdrawn"], [1000000]), "length")

    def test_amount_missing_from_documentation_fails(self):
        self.fails(BASE, "missing from docs", doc=DOC.replace("1,200,000", "1_200_000"))


if __name__ == "__main__":
    unittest.main()
