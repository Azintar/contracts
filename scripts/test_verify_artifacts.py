import hashlib
import importlib.util
import json
from pathlib import Path
import tempfile
import unittest

spec = importlib.util.spec_from_file_location(
    "verify_artifacts",
    Path(__file__).with_name("verify-artifacts.py"),
)
mod = importlib.util.module_from_spec(spec)
spec.loader.exec_module(mod)


def _sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _create_synthetic_repo(tmp: Path) -> tuple[Path, bytes, bytes]:
    (tmp / "artifacts").mkdir(parents=True)
    (tmp / "evidence").mkdir(parents=True)
    (tmp / "target" / "wasm32v1-none" / "release").mkdir(parents=True)

    upstream_bytes = b"\x00asm\x01\x00\x00\x00upstream"
    guard_bytes = b"\x00asm\x01\x00\x00\x00guard"
    (tmp / "artifacts" / "defindex_vault.wasm").write_bytes(upstream_bytes)
    (tmp / "target" / "wasm32v1-none" / "release" / "mierkhat_guard.wasm").write_bytes(guard_bytes)

    manifest = {
        "toolchain": "rustc 1.91.0 (f8297e351 2025-10-28)",
        "target": "wasm32v1-none",
        "artifacts": {
            "defindex_vault": {
                "source_repo": "https://github.com/paltalabs/defindex.git",
                "source_commit": "a0fcabfae38f1c7b0c9c2f10ff51d225f8edc2f1",
                "sha256": _sha256(upstream_bytes),
                "bytes": len(upstream_bytes),
                "cargo_lock_sha256": "0" * 64,
            }
        },
    }
    (tmp / "artifacts" / "upstream-build.json").write_text(json.dumps(manifest))
    (tmp / "evidence" / "upstream-reproducible.json").write_text(json.dumps(manifest))
    (tmp / "evidence" / "upstream-build.json").write_text(json.dumps(manifest))

    fixture = {
        "bundle": {"guardWasmHash": _sha256(guard_bytes)},
        "rollback": {
            "observedDiagnosticErrors": [{"contract": 1012}],
            "beforeDigest": "abc",
            "afterDigest": "abc",
        },
        "replayProof": {
            "observedDiagnosticErrors": [{"contract": 1008}],
            "atMostOneCommitted": True,
            "markerLiveUntilLedger": 200,
            "validBeforeLedger": 100,
        },
    }
    (tmp / "evidence" / "testnet-fixture.json").write_text(json.dumps(fixture))
    return tmp, upstream_bytes, guard_bytes


class VerifyArtifactsTests(unittest.TestCase):
    def test_valid_artifacts_pass_and_return_structured_json(self):
        with tempfile.TemporaryDirectory() as td:
            root, _, _ = _create_synthetic_repo(Path(td))
            res = mod.verify_artifacts(root)
            self.assertTrue(res["ok"])
            self.assertEqual(res["errors"], [])
            statuses = {a["role"]: a["status"] for a in res["artifacts"]}
            self.assertEqual(statuses["upstream:defindex_vault"], "ok")
            self.assertEqual(statuses["guard"], "ok")

    def test_changed_bytes_explains_expected_and_observed_sha256_and_role(self):
        with tempfile.TemporaryDirectory() as td:
            root, upstream_bytes, _ = _create_synthetic_repo(Path(td))
            tampered = b"\x00asm\x01\x00\x00\x00tampered"
            (root / "artifacts" / "defindex_vault.wasm").write_bytes(tampered)
            res = mod.verify_artifacts(root)
            self.assertFalse(res["ok"])
            err_text = "\n".join(res["errors"])
            self.assertIn("[upstream:defindex_vault]", err_text)
            self.assertIn(_sha256(upstream_bytes), err_text)
            self.assertIn(_sha256(tampered), err_text)

    def test_missing_file_reports_failure_in_json(self):
        with tempfile.TemporaryDirectory() as td:
            root, _, _ = _create_synthetic_repo(Path(td))
            (root / "target" / "wasm32v1-none" / "release" / "mierkhat_guard.wasm").unlink()
            res = mod.verify_artifacts(root)
            self.assertFalse(res["ok"])
            guard_rec = next(a for a in res["artifacts"] if a["role"] == "guard")
            self.assertEqual(guard_rec["status"], "missing")
            self.assertTrue(any("[guard] Missing executable" in e for e in res["errors"]))

    def test_orphaned_artifact_is_detected(self):
        with tempfile.TemporaryDirectory() as td:
            root, _, _ = _create_synthetic_repo(Path(td))
            (root / "artifacts" / "orphan_extra.wasm").write_bytes(b"orphan")
            res = mod.verify_artifacts(root)
            self.assertFalse(res["ok"])
            orphan_rec = next(a for a in res["artifacts"] if a["role"] == "upstream:orphan_extra")
            self.assertEqual(orphan_rec["status"], "orphaned")
            self.assertTrue(any("Orphaned executable" in e for e in res["errors"]))


if __name__ == "__main__":
    unittest.main()
