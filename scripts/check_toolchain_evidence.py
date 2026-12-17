#!/usr/bin/env python3
"""Validate build toolchain evidence schema without mutating historical records."""

import argparse
import json
from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_TOOLCHAIN_PATH = ROOT / "evidence" / "toolchain.json"
REQUIRED_VERSION_FIELDS = ("guard_rust", "upstream_rust", "soroban_sdk", "stellar_cli")
REQUIRED_SHA256_FIELDS = ("stellar_cli_release_archive_sha256", "guard_wasm_sha256")
RECOMMENDED_PROVENANCE_FIELDS = ("migration_wasm_sha256", "source_commit", "source_scope")


def validate_toolchain_record(data: dict) -> dict:
    errors: list[str] = []
    warnings: list[str] = []

    if not isinstance(data, dict):
        return {
            "ok": False,
            "errors": ["Toolchain record must be a JSON object."],
            "warnings": [],
        }

    for field in REQUIRED_VERSION_FIELDS:
        val = data.get(field)
        if not isinstance(val, str) or not val.strip():
            errors.append(f"Missing or empty required version field: {field}")

    for field in REQUIRED_SHA256_FIELDS:
        val = data.get(field)
        if not isinstance(val, str) or re.fullmatch(r"[0-9a-f]{64}", val) is None:
            errors.append(f"Invalid or missing 64-char hex SHA-256 field: {field} ({val!r})")

    for field in RECOMMENDED_PROVENANCE_FIELDS:
        if not data.get(field):
            warnings.append(
                f"Historical record lacks '{field}' provenance field; verify separately if auditing newer releases."
            )

    return {
        "ok": len(errors) == 0,
        "errors": errors,
        "warnings": warnings,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--file", type=Path, default=DEFAULT_TOOLCHAIN_PATH, help="Path to toolchain.json")
    parser.add_argument("--json", action="store_true", help="Emit JSON report")
    args = parser.parse_args()

    data = json.loads(args.file.read_text(encoding="utf-8"))
    report = validate_toolchain_record(data)
    if args.json:
        print(json.dumps(report, indent=2))
    else:
        print(f"Toolchain schema check ({args.file}): ok={report['ok']}")
        for w in report["warnings"]:
            print(f"  NOTE: {w}")
        for e in report["errors"]:
            print(f"  ERROR: {e}", file=sys.stderr)
    return 0 if report["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
