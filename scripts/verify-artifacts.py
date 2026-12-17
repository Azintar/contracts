#!/usr/bin/env python3
"""Verify upstream, guard, and migration WASM artifacts and contract method inventories."""

import argparse
import hashlib
import json
import pathlib
import re
import sys

ROOT = pathlib.Path(__file__).resolve().parents[1]

DOCUMENTED_CONTRACT_METHODS = {
    "guard": {"__constructor", "profile", "profile_hash", "extend_life", "execute_exit"},
    "migration": {"__constructor", "profile", "profile_hash", "extend_life", "execute_migration"},
}


def extract_pub_methods(source_path: pathlib.Path) -> set[str]:
    text = source_path.read_text(encoding="utf-8")
    return set(re.findall(r"^\s*pub\s+fn\s+([A-Za-z0-9_]+)\s*\(", text, re.MULTILINE))


def verify_method_inventory(root: pathlib.Path = ROOT) -> list[str]:
    errors: list[str] = []
    contract_sources = {
        "guard": root / "guard" / "src" / "lib.rs",
        "migration": root / "migration" / "src" / "lib.rs",
    }
    for name, expected_methods in DOCUMENTED_CONTRACT_METHODS.items():
        src = contract_sources[name]
        if not src.exists():
            errors.append(f"[{name}] Missing contract source for method inventory check: {src}")
            continue
        observed = extract_pub_methods(src)
        unexpected = sorted(observed - expected_methods)
        missing = sorted(expected_methods - observed)
        if unexpected:
            errors.append(f"[{name}] Unreviewed public entry point(s) in {src}: {unexpected}")
        if missing:
            errors.append(f"[{name}] Missing documented public entry point(s) in {src}: {missing}")
    return errors


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--methods-only", action="store_true", help="Only verify contract public method inventories")
    args = parser.parse_args()

    method_errors = verify_method_inventory(ROOT)
    if method_errors:
        for err in method_errors:
            print(f"ERROR: {err}", file=sys.stderr)
        return 1
    if args.methods_only:
        print("PASS: guard and migration public method inventories match documented interfaces")
        return 0

    manifest = json.loads((ROOT / "artifacts/upstream-build.json").read_text())
    expected = json.loads((ROOT / "evidence/upstream-reproducible.json").read_text())
    assert manifest == expected, "Rebuilt upstream artifacts differ from canonical source/lock/hash pins"
    historical = json.loads((ROOT / "evidence/upstream-build.json").read_text())
    assert set(manifest["artifacts"]) == set(historical["artifacts"])
    for name, record in manifest["artifacts"].items():
        for key in ["source_repo", "source_commit", "cargo_lock_sha256", "bytes"]:
            assert record[key] == historical["artifacts"][name][key], f"Unreviewed upstream source or lock: {name}/{key}"
    for name, record in manifest["artifacts"].items():
        file = ROOT / "artifacts" / f"{name}.wasm"
        assert hashlib.sha256(file.read_bytes()).hexdigest() == record["sha256"], name
    fixture = json.loads((ROOT / "evidence/testnet-fixture.json").read_text())
    wasm = ROOT / "target/wasm32v1-none/release/mierkhat_guard.wasm"
    assert hashlib.sha256(wasm.read_bytes()).hexdigest() == fixture["bundle"]["guardWasmHash"], "Guard differs from deployed proof artifact"
    assert {"contract": 1012} in fixture["rollback"]["observedDiagnosticErrors"]
    assert {"contract": 1008} in fixture["replayProof"]["observedDiagnosticErrors"]
    assert fixture["rollback"]["beforeDigest"] == fixture["rollback"]["afterDigest"]
    assert fixture["replayProof"]["atMostOneCommitted"]
    assert fixture["replayProof"]["markerLiveUntilLedger"] > fixture["replayProof"]["validBeforeLedger"]
    print("PASS: canonical upstream source/lock/WASM pins, guard matches deployed proof, rollback/replay evidence shape")

    migration_file = ROOT / "evidence/testnet-migration-routes.json"
    if migration_file.exists():
        migration = json.loads(migration_file.read_text())
        migration_wasm = ROOT / "target/wasm32v1-none/release/mierkhat_migration.wasm"
        migration_hash = hashlib.sha256(migration_wasm.read_bytes()).hexdigest()
        assert len(migration["bundles"]) == 2 and migration.get("verifiedAt")
        for bundle in migration["bundles"]:
            assert bundle["guardWasmHash"] == migration_hash and bundle["environment"] == "testnet"
            assert bundle["profile"]["vault"]["address"] != bundle["migration"]["destination"]["address"]
        print("PASS: separate immutable migration artifact matches both verified testnet profiles")
    return 0


if __name__ == "__main__":
    sys.exit(main())
