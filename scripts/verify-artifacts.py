#!/usr/bin/env python3
"""Verify upstream, guard, and migration WASM artifacts against pinned manifests."""

import argparse
import hashlib
import json
import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parents[1]


def _sha256_file(path: pathlib.Path) -> tuple[str, int]:
    data = path.read_bytes()
    return hashlib.sha256(data).hexdigest(), len(data)


def verify_artifacts(root: pathlib.Path = ROOT) -> dict:
    errors: list[str] = []
    artifact_records: list[dict] = []
    checks = {
        "upstreamManifestMatch": False,
        "upstreamArtifactsSynced": False,
        "guardMatch": False,
        "rollbackEvidenceOk": False,
        "replayProofOk": False,
        "migrationMatch": None,
    }

    manifest_path = root / "artifacts" / "upstream-build.json"
    expected_path = root / "evidence" / "upstream-reproducible.json"
    historical_path = root / "evidence" / "upstream-build.json"

    manifest = None
    if not manifest_path.exists():
        errors.append(f"[upstream-manifest] Missing manifest file: {manifest_path}")
    else:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))

    if not expected_path.exists():
        errors.append(f"[upstream-expected] Missing expected manifest file: {expected_path}")
    elif manifest is not None:
        expected = json.loads(expected_path.read_text(encoding="utf-8"))
        if manifest != expected:
            errors.append(
                "Rebuilt upstream manifest (artifacts/upstream-build.json) differs from canonical source/lock/hash pins (evidence/upstream-reproducible.json)."
            )
        else:
            checks["upstreamManifestMatch"] = True

    if not historical_path.exists():
        errors.append(f"[upstream-historical] Missing historical manifest file: {historical_path}")
    elif manifest is not None:
        historical = json.loads(historical_path.read_text(encoding="utf-8"))
        m_arts = manifest.get("artifacts", {})
        h_arts = historical.get("artifacts", {})
        if set(m_arts) != set(h_arts):
            missing_in_manifest = sorted(set(h_arts) - set(m_arts))
            extra_in_manifest = sorted(set(m_arts) - set(h_arts))
            errors.append(
                f"[upstream-manifest] Artifact keys differ from evidence/upstream-build.json: missing={missing_in_manifest}, extra={extra_in_manifest}"
            )
        for name in sorted(set(m_arts) & set(h_arts)):
            for key in ("source_repo", "source_commit", "cargo_lock_sha256", "bytes"):
                if m_arts[name].get(key) != h_arts[name].get(key):
                    errors.append(
                        f"[upstream:{name}] Unreviewed upstream {key}: expected {h_arts[name].get(key)!r}, observed {m_arts[name].get(key)!r}"
                    )

    # Check upstream manifest entries <-> artifacts/*.wasm in both directions (#107, #109)
    artifacts_dir = root / "artifacts"
    declared_names = set((manifest or {}).get("artifacts", {}).keys())
    on_disk_wasm = (
        {p.stem: p for p in artifacts_dir.glob("*.wasm") if p.is_file()}
        if artifacts_dir.exists()
        else {}
    )

    orphaned = sorted(set(on_disk_wasm) - declared_names)
    for name in orphaned:
        obs_sha, obs_bytes = _sha256_file(on_disk_wasm[name])
        errors.append(
            f"[upstream:{name}] Orphaned executable {on_disk_wasm[name]} has no entry in artifacts/upstream-build.json (observed sha256={obs_sha})."
        )
        artifact_records.append({
            "role": f"upstream:{name}",
            "name": f"{name}.wasm",
            "path": str(on_disk_wasm[name]),
            "status": "orphaned",
            "expectedSha256": None,
            "observedSha256": obs_sha,
            "bytes": obs_bytes,
        })

    if manifest is not None:
        all_upstream_ok = len(orphaned) == 0
        for name, record in sorted(manifest.get("artifacts", {}).items()):
            file_path = artifacts_dir / f"{name}.wasm"
            expected_sha = record.get("sha256")
            if not file_path.exists():
                all_upstream_ok = False
                errors.append(
                    f"[upstream:{name}] Missing artifact file {file_path} declared in artifacts/upstream-build.json (expected sha256={expected_sha})."
                )
                artifact_records.append({
                    "role": f"upstream:{name}",
                    "name": f"{name}.wasm",
                    "path": str(file_path),
                    "status": "missing",
                    "expectedSha256": expected_sha,
                    "observedSha256": None,
                    "bytes": None,
                })
                continue

            obs_sha, obs_bytes = _sha256_file(file_path)
            if obs_sha != expected_sha:
                all_upstream_ok = False
                errors.append(
                    f"[upstream:{name}] SHA-256 mismatch for {file_path}: expected {expected_sha}, observed {obs_sha}."
                )
                artifact_records.append({
                    "role": f"upstream:{name}",
                    "name": f"{name}.wasm",
                    "path": str(file_path),
                    "status": "mismatch",
                    "expectedSha256": expected_sha,
                    "observedSha256": obs_sha,
                    "bytes": obs_bytes,
                })
            else:
                artifact_records.append({
                    "role": f"upstream:{name}",
                    "name": f"{name}.wasm",
                    "path": str(file_path),
                    "status": "ok",
                    "expectedSha256": expected_sha,
                    "observedSha256": obs_sha,
                    "bytes": obs_bytes,
                })
        checks["upstreamArtifactsSynced"] = all_upstream_ok

    # Verify guard WASM and fixture rollback/replay evidence (#107, #109)
    fixture_path = root / "evidence" / "testnet-fixture.json"
    guard_wasm = root / "target" / "wasm32v1-none" / "release" / "mierkhat_guard.wasm"
    if not fixture_path.exists():
        errors.append(f"[guard-fixture] Missing fixture file: {fixture_path}")
    else:
        fixture = json.loads(fixture_path.read_text(encoding="utf-8"))
        expected_guard = (fixture.get("bundle") or {}).get("guardWasmHash")
        if not guard_wasm.exists():
            errors.append(
                f"[guard] Missing executable {guard_wasm} referenced by evidence/testnet-fixture.json (expected sha256={expected_guard})."
            )
            artifact_records.append({
                "role": "guard",
                "name": "mierkhat_guard.wasm",
                "path": str(guard_wasm),
                "status": "missing",
                "expectedSha256": expected_guard,
                "observedSha256": None,
                "bytes": None,
            })
        else:
            obs_guard, obs_guard_bytes = _sha256_file(guard_wasm)
            if obs_guard != expected_guard:
                errors.append(
                    f"[guard] SHA-256 mismatch for {guard_wasm}: expected {expected_guard}, observed {obs_guard}."
                )
                artifact_records.append({
                    "role": "guard",
                    "name": "mierkhat_guard.wasm",
                    "path": str(guard_wasm),
                    "status": "mismatch",
                    "expectedSha256": expected_guard,
                    "observedSha256": obs_guard,
                    "bytes": obs_guard_bytes,
                })
            else:
                checks["guardMatch"] = True
                artifact_records.append({
                    "role": "guard",
                    "name": "mierkhat_guard.wasm",
                    "path": str(guard_wasm),
                    "status": "ok",
                    "expectedSha256": expected_guard,
                    "observedSha256": obs_guard,
                    "bytes": obs_guard_bytes,
                })

        rollback = fixture.get("rollback") or {}
        if {"contract": 1012} in rollback.get("observedDiagnosticErrors", []) and rollback.get("beforeDigest") == rollback.get("afterDigest"):
            checks["rollbackEvidenceOk"] = True
        else:
            errors.append("[guard-fixture] Rollback evidence failed diagnostic 1012 or digest invariance check.")

        replay = fixture.get("replayProof") or {}
        if (
            {"contract": 1008} in replay.get("observedDiagnosticErrors", [])
            and replay.get("atMostOneCommitted")
            and replay.get("markerLiveUntilLedger", 0) > replay.get("validBeforeLedger", 0)
        ):
            checks["replayProofOk"] = True
        else:
            errors.append("[guard-fixture] Replay proof evidence failed diagnostic 1008 or marker TTL check.")

    # Verify migration WASM if migration evidence exists
    migration_file = root / "evidence" / "testnet-migration-routes.json"
    if migration_file.exists():
        migration = json.loads(migration_file.read_text(encoding="utf-8"))
        migration_wasm = root / "target" / "wasm32v1-none" / "release" / "mierkhat_migration.wasm"
        bundles = migration.get("bundles") or []
        expected_mig = bundles[0].get("guardWasmHash") if bundles else None
        if not migration_wasm.exists():
            checks["migrationMatch"] = False
            errors.append(
                f"[migration] Missing executable {migration_wasm} referenced by evidence/testnet-migration-routes.json (expected sha256={expected_mig})."
            )
            artifact_records.append({
                "role": "migration",
                "name": "mierkhat_migration.wasm",
                "path": str(migration_wasm),
                "status": "missing",
                "expectedSha256": expected_mig,
                "observedSha256": None,
                "bytes": None,
            })
        else:
            mig_sha, mig_bytes = _sha256_file(migration_wasm)
            mig_ok = len(bundles) == 2 and bool(migration.get("verifiedAt"))
            for bundle in bundles:
                if bundle.get("guardWasmHash") != mig_sha or bundle.get("environment") != "testnet":
                    mig_ok = False
                    errors.append(
                        f"[migration] SHA-256 mismatch for {migration_wasm}: expected {bundle.get('guardWasmHash')}, observed {mig_sha}."
                    )
                if bundle.get("profile", {}).get("vault", {}).get("address") == bundle.get("migration", {}).get("destination", {}).get("address"):
                    mig_ok = False
                    errors.append("[migration] Source and destination vault addresses must differ.")
            checks["migrationMatch"] = mig_ok
            artifact_records.append({
                "role": "migration",
                "name": "mierkhat_migration.wasm",
                "path": str(migration_wasm),
                "status": "ok" if mig_ok else "mismatch",
                "expectedSha256": expected_mig,
                "observedSha256": mig_sha,
                "bytes": mig_bytes,
            })

    return {
        "ok": len(errors) == 0,
        "artifacts": artifact_records,
        "checks": checks,
        "errors": errors,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=pathlib.Path, default=ROOT, help="Repository root containing artifacts/, evidence/, target/")
    parser.add_argument("--json", action="store_true", help="Emit structured JSON verification output")
    args = parser.parse_args()

    result = verify_artifacts(args.root)
    if args.json:
        print(json.dumps(result, indent=2))
    else:
        if result["ok"]:
            print("PASS: canonical upstream source/lock/WASM pins, guard matches deployed proof, rollback/replay evidence shape")
            if result["checks"]["migrationMatch"]:
                print("PASS: separate immutable migration artifact matches both verified testnet profiles")
        else:
            for err in result["errors"]:
                print(f"ERROR: {err}", file=sys.stderr)

    return 0 if result["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
