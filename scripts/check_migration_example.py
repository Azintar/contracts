#!/usr/bin/env python3
"""Reconcile docs/examples/migration-example.json with the migration receipt layout.

The example is synthetic. This check proves its quantities are internally
consistent, that every receipt field it names exists in `MigrationReceipt`, and
that each amount is shown in docs/MIGRATIONS.md. It does not execute the contract.
"""
import json
from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[1]
EXAMPLE = ROOT / "docs/examples/migration-example.json"
DOC = ROOT / "docs/MIGRATIONS.md"
TYPES = ROOT / "migration/src/types.rs"


def check(condition, message):
    if not condition:
        raise ValueError(message)


def struct_fields(source, name):
    body = re.search(r"pub struct " + name + r"\s*\{(.*?)\n\}", source, re.S)
    check(body, f"{name} not found")
    return re.findall(r"pub\s+(\w+)\s*:", body[1])


def verify(example, types_source, doc_text):
    profile, intent, receipt, delta = (example[k] for k in ("profile", "intent", "receipt", "owner_delta"))
    source, dest, refund = profile["source_assets"], profile["destination_assets"], profile["refund_assets"]
    settlement = profile["settlement"]
    check(settlement in source and settlement in dest, "Settlement must be a source and destination asset here")

    receipt_fields = struct_fields(types_source, "MigrationReceipt")
    intent_fields = struct_fields(types_source, "MigrationIntent") + ["exit." + f for f in struct_fields(types_source, "ExitIntent")]
    for field in receipt:
        check(field in receipt_fields, f"Receipt field {field} does not exist in MigrationReceipt")
    for field in intent:
        check(field in intent_fields, f"Intent field {field} does not exist")
    for field in receipt_fields:
        if field in ("destination", "intent_id", "intent_hash", "profile_hash", "owner", "ledger", "timestamp"):
            continue  # identities and ledger context, not quantities
        check(field in receipt, f"Quantity field {field} is not demonstrated")

    # Vector lengths follow the profile ordering.
    for name, size in (("withdrawn", len(source)), ("swapped_out", len(source)), ("converted", len(dest)),
                       ("deposited", len(dest)), ("refunds", len(refund))):
        check(len(receipt[name]) == size, f"{name} length differs from its asset list")
    for name, size in (("exit.min_withdraw", len(source)), ("exit.min_swap", len(source)),
                       ("convert_inputs", len(dest)), ("min_deposit", len(dest))):
        check(len(intent[name]) == size, f"{name} length differs from its asset list")
    check(receipt["refund_assets"] == refund, "Receipt refund assets differ from profile")
    check(all(isinstance(v, int) and v >= 0 for n in ("withdrawn", "swapped_out", "converted", "deposited", "refunds") for v in receipt[n]), "Amounts must be non-negative integers")

    # The settlement token is the only internal settlement quantity.
    si = source.index(settlement)
    check(receipt["received"] == sum(receipt["swapped_out"]) + receipt["withdrawn"][si], "received differs from swap output plus settlement withdrawal")
    check(receipt["swapped_out"][si] == 0 and intent["exit.min_swap"][si] == 0, "Settlement is never swapped")
    check(receipt["received"] >= intent["exit.min_receive"], "received below signed minimum")
    check(receipt["destination_shares"] >= intent["min_destination_shares"], "destination shares below signed minimum")
    check(receipt["shares_spent"] == intent["exit.shares"], "shares spent differs from intent")

    spent = sum(intent["convert_inputs"])
    check(spent <= receipt["received"], "conversion input exceeds received settlement")
    for i, asset in enumerate(dest):
        check(receipt["deposited"][i] >= intent["min_deposit"][i], f"deposit of {asset} below signed minimum")
        if asset == settlement:
            check(intent["convert_inputs"][i] == 0 and receipt["converted"][i] == 0, "Settlement is not converted")
        else:
            check(receipt["converted"][i] >= intent["min_deposit"][i], f"conversion of {asset} below deposit minimum")

    # Per-token conservation: everything released or converted is deposited or refunded.
    refunds = dict(zip(refund, receipt["refunds"]))
    for i, asset in enumerate(source):
        if asset != settlement:
            check(refunds[asset] == 0, f"{asset} must be fully swapped")
    for i, asset in enumerate(dest):
        if asset == settlement:
            check(receipt["received"] - spent == receipt["deposited"][i] + refunds[asset], f"{asset} conservation fails")
        else:
            check(receipt["converted"][i] == receipt["deposited"][i] + refunds[asset], f"{asset} conservation fails")

    # Owner deltas equal share movement and refunds only.
    expected = {"SRC": -receipt["shares_spent"], "DST": receipt["destination_shares"], **refunds}
    check(delta == expected, f"owner_delta {delta} differs from {expected}")
    check(set(delta) <= set(example["tokens"]), "owner_delta uses an undeclared denomination")

    amounts = {v for n in ("withdrawn", "swapped_out", "converted", "deposited", "refunds") for v in receipt[n] if v}
    amounts |= {receipt[k] for k in ("shares_spent", "received", "destination_shares")}
    amounts |= {v for n in ("convert_inputs", "min_deposit") for v in intent[n] if v}
    for amount in sorted(amounts):
        check(f"{amount:,}" in doc_text, f"{amount:,} is missing from docs/MIGRATIONS.md")


def main():
    verify(json.loads(EXAMPLE.read_text()), TYPES.read_text(), DOC.read_text())
    print("PASS: migration example reconciles with receipt fields and documentation")


if __name__ == "__main__":
    try:
        main()
    except ValueError as error:
        sys.exit(f"FAIL: {error}")
