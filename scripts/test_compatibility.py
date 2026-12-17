import hashlib
import importlib.util
import io
import json
import os
from pathlib import Path
import subprocess
import tarfile
import tempfile
import unittest
from unittest.mock import MagicMock, patch
import urllib.error
import urllib.request

spec = importlib.util.spec_from_file_location("compatibility", Path(__file__).with_name("check-compatibility.py"))
compatibility = importlib.util.module_from_spec(spec)
spec.loader.exec_module(compatibility)


class FetchTests(unittest.TestCase):
    def response(self):
        result = MagicMock()
        result.__enter__.return_value.read.return_value = b"pinned bytes"
        return result

    def error(self, code, headers=None):
        return urllib.error.HTTPError("https://api.github.com/pinned", code, "error", headers or {}, io.BytesIO())

    def test_transient_failure_retries_and_limits_token_to_api(self):
        opener = MagicMock()
        opener.open.side_effect = [self.error(403, {"X-RateLimit-Remaining": "0", "Retry-After": "2"}), self.response(), self.response()]
        with patch.dict(os.environ, {"GITHUB_TOKEN": "test-credential"}), patch.object(compatibility.urllib.request, "build_opener", return_value=opener), patch.object(compatibility.time, "sleep") as sleep:
            self.assertEqual(compatibility.fetch_bytes("https://api.github.com/pinned"), b"pinned bytes")
            self.assertEqual(compatibility.fetch_bytes("https://raw.githubusercontent.com/pinned"), b"pinned bytes")
        sleep.assert_called_once_with(2)
        self.assertEqual(opener.open.call_args_list[0].args[0].get_header("Authorization"), "Bearer test-credential")
        self.assertFalse(opener.open.call_args_list[-1].args[0].has_header("Authorization"))

    def test_permanent_error_does_not_retry(self):
        for code in (401, 403, 404):
            opener = MagicMock(); opener.open.side_effect = self.error(code)
            with patch.object(compatibility.urllib.request, "build_opener", return_value=opener), patch.object(compatibility.time, "sleep") as sleep:
                with self.assertRaises(urllib.error.HTTPError) as caught: compatibility.fetch_bytes("https://api.github.com/pinned")
                caught.exception.close()
            sleep.assert_not_called(); self.assertEqual(opener.open.call_count, 1)

    def test_timeout_and_server_errors_have_bounded_attempts(self):
        for error in (TimeoutError(), self.error(503)):
            opener = MagicMock(); opener.open.side_effect = error
            with patch.object(compatibility.urllib.request, "build_opener", return_value=opener), patch.object(compatibility.time, "sleep") as sleep:
                with self.assertRaises(RuntimeError): compatibility.fetch_bytes("https://api.github.com/pinned")
            self.assertEqual(opener.open.call_count, 3); self.assertEqual(sleep.call_count, 2)

    def test_rate_limit_longer_than_budget_fails_without_waiting(self):
        opener = MagicMock(); opener.open.side_effect = self.error(429, {"Retry-After": "3600"})
        with patch.object(compatibility.urllib.request, "build_opener", return_value=opener), patch.object(compatibility.time, "sleep") as sleep:
            with self.assertRaises(RuntimeError): compatibility.fetch_bytes("https://api.github.com/pinned")
        sleep.assert_not_called(); self.assertEqual(opener.open.call_count, 1)

    def test_authenticated_redirect_cannot_forward_to_another_host(self):
        redirect = compatibility.PublicRedirects()
        request = urllib.request.Request("https://api.github.com/pinned", headers={"Authorization": "Bearer test-credential"})
        for url in ("https://example.org/", "https://raw.githubusercontent.com/pinned", "http://api.github.com/pinned"):
            with self.assertRaises(ValueError): redirect.redirect_request(request, None, 302, "redirect", {}, url)


def _git(repo: Path, *args: str) -> str:
    return subprocess.check_output(["git", *args], cwd=repo, text=True).strip()


def _init_git_repo(repo: Path, files: dict[str, bytes]) -> str:
    repo.mkdir(parents=True, exist_ok=True)
    _git(repo, "init")
    _git(repo, "config", "user.name", "Test User")
    _git(repo, "config", "user.email", "test@example.com")
    for rel, content in files.items():
        dest = repo / rel
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(content)
    _git(repo, "add", ".")
    _git(repo, "commit", "-m", "fixture")
    return _git(repo, "rev-parse", "HEAD")


class CompatibilityReportAndRefTests(unittest.TestCase):
    def _build_fixture(self, base: Path, *, packed_spec_override: dict | None = None):
        guard_hash = "a" * 64
        deployments = [{"environment": "testnet", "epoch": "withdraw-v1", "enabled": True, "guardWasmHash": guard_hash}]
        spec_bytes = json.dumps({"functions": ["execute_exit"]}).encode()
        packed_spec_bytes = json.dumps(packed_spec_override).encode() if packed_spec_override else spec_bytes
        mig_spec_bytes = json.dumps({"functions": ["execute_migration"]}).encode()

        tar_buf = io.BytesIO()
        with tarfile.open(fileobj=tar_buf, mode="w:gz") as tar:
            for rel, data in {
                "package/deployments/index.json": json.dumps(deployments).encode(),
                "package/dist/generated/spec.json": packed_spec_bytes,
                "package/dist/generated/migration-spec.json": mig_spec_bytes,
            }.items():
                info = tarfile.TarInfo(rel)
                info.size = len(data)
                tar.addfile(info, io.BytesIO(data))
        tgz_bytes = tar_buf.getvalue()

        siblings = base / "siblings"
        backend_sha = _init_git_repo(
            siblings / "backend",
            {
                "sdk/deployments/index.json": json.dumps(deployments).encode(),
                "sdk/src/generated/spec.json": spec_bytes,
                "sdk/src/generated/migration-spec.json": mig_spec_bytes,
            },
        )
        sdk_tree = _git(siblings / "backend", "rev-parse", f"{backend_sha}:sdk")
        frontend_sha = _init_git_repo(
            siblings / "frontend",
            {
                "src/deployments.json": json.dumps(deployments).encode(),
                ".vendor/mierkhat-sdk-1.0.0.tgz": tgz_bytes,
                ".vendor/manifest.json": json.dumps(
                    {
                        "archive": "mierkhat-sdk-1.0.0.tgz",
                        "source_repository": "https://github.com/Mierkhat/backend",
                        "sha256": hashlib.sha256(tgz_bytes).hexdigest(),
                        "source_sdk_tree": sdk_tree,
                    }
                ).encode(),
                "package.json": json.dumps({"dependencies": {"@mierkhat/sdk": "file:.vendor/mierkhat-sdk-1.0.0.tgz"}}).encode(),
                "embed/package.json": json.dumps({"dependencies": {"@mierkhat/sdk": "file:../.vendor/mierkhat-sdk-1.0.0.tgz"}}).encode(),
            },
        )
        contracts_root = base / "contracts"
        contracts_sha = _init_git_repo(
            contracts_root,
            {
                "evidence/testnet-fixture.json": json.dumps({"bundle": {"guardWasmHash": guard_hash}}).encode(),
                "evidence/testnet-migration-routes.json": json.dumps({"bundles": []}).encode(),
            },
        )
        (contracts_root / ".github").mkdir(parents=True, exist_ok=True)
        (contracts_root / ".github/compatibility.json").write_text(
            json.dumps({"facet": "contracts", "frontend": frontend_sha, "backend": backend_sha, "contracts": contracts_sha}),
            encoding="utf-8",
        )
        return contracts_root, siblings, frontend_sha, backend_sha, contracts_sha

    def test_report_mode_outputs_agreement_without_network(self):
        with tempfile.TemporaryDirectory() as tmp:
            contracts_root, siblings, f_sha, b_sha, c_sha = self._build_fixture(Path(tmp))
            out = io.StringIO()
            with (
                patch.object(compatibility, "ROOT", contracts_root),
                patch.object(compatibility, "fetch_bytes", side_effect=AssertionError("network must not be called")),
                patch("sys.argv", ["check-compatibility.py", "--siblings", str(siblings), "--report"]),
                patch("sys.stdout", out),
            ):
                compatibility.main()
            report = json.loads(out.getvalue())
            self.assertEqual(report["status"], "PASS")
            self.assertEqual(report["pins"], {"frontend": f_sha, "backend": b_sha, "contracts": c_sha})
            self.assertEqual(report["sdk"]["abis"], ["spec.json", "migration-spec.json"])
            self.assertTrue(report["deployments"]["frontendMatchesBackend"])

    def test_absent_historical_ref_is_distinguished_from_abi_mismatch(self):
        with tempfile.TemporaryDirectory() as tmp:
            contracts_root, siblings, f_sha, _b_sha, c_sha = self._build_fixture(Path(tmp))
            missing_sha = "0" * 40
            (contracts_root / ".github/compatibility.json").write_text(
                json.dumps({"facet": "contracts", "frontend": f_sha, "backend": missing_sha, "contracts": c_sha}),
                encoding="utf-8",
            )
            with (
                patch.object(compatibility, "ROOT", contracts_root),
                patch("sys.argv", ["check-compatibility.py", "--siblings", str(siblings)]),
                self.assertRaisesRegex(ValueError, "Unavailable historical revision or path in backend@"),
            ):
                compatibility.main()

        with tempfile.TemporaryDirectory() as tmp:
            contracts_root, siblings, _f_sha, _b_sha, _c_sha = self._build_fixture(
                Path(tmp),
                packed_spec_override={"functions": ["stale_exit"]},
            )
            with (
                patch.object(compatibility, "ROOT", contracts_root),
                patch("sys.argv", ["check-compatibility.py", "--siblings", str(siblings)]),
                self.assertRaisesRegex(ValueError, "Packed SDK ABI differs from backend: spec.json"),
            ):
                compatibility.main()


class FetchTests(unittest.TestCase):
    def response(self):
        result = MagicMock()
        result.__enter__.return_value.read.return_value = b"pinned bytes"
        return result

    def error(self, code, headers=None):
        return urllib.error.HTTPError("https://api.github.com/pinned", code, "error", headers or {}, io.BytesIO())

    def test_transient_failure_retries_and_limits_token_to_api(self):
        opener = MagicMock()
        opener.open.side_effect = [self.error(403, {"X-RateLimit-Remaining": "0", "Retry-After": "2"}), self.response(), self.response()]
        with patch.dict(os.environ, {"GITHUB_TOKEN": "test-credential"}), patch.object(compatibility.urllib.request, "build_opener", return_value=opener), patch.object(compatibility.time, "sleep") as sleep:
            self.assertEqual(compatibility.fetch_bytes("https://api.github.com/pinned"), b"pinned bytes")
            self.assertEqual(compatibility.fetch_bytes("https://raw.githubusercontent.com/pinned"), b"pinned bytes")
        sleep.assert_called_once_with(2)
        self.assertEqual(opener.open.call_args_list[0].args[0].get_header("Authorization"), "Bearer test-credential")
        self.assertFalse(opener.open.call_args_list[-1].args[0].has_header("Authorization"))

    def test_permanent_error_does_not_retry(self):
        for code in (401, 403, 404):
            opener = MagicMock(); opener.open.side_effect = self.error(code)
            with patch.object(compatibility.urllib.request, "build_opener", return_value=opener), patch.object(compatibility.time, "sleep") as sleep:
                with self.assertRaises(urllib.error.HTTPError) as caught: compatibility.fetch_bytes("https://api.github.com/pinned")
                caught.exception.close()
            sleep.assert_not_called(); self.assertEqual(opener.open.call_count, 1)

    def test_timeout_and_server_errors_have_bounded_attempts(self):
        for error in (TimeoutError(), self.error(503)):
            opener = MagicMock(); opener.open.side_effect = error
            with patch.object(compatibility.urllib.request, "build_opener", return_value=opener), patch.object(compatibility.time, "sleep") as sleep:
                with self.assertRaises(RuntimeError): compatibility.fetch_bytes("https://api.github.com/pinned")
            self.assertEqual(opener.open.call_count, 3); self.assertEqual(sleep.call_count, 2)

    def test_rate_limit_longer_than_budget_fails_without_waiting(self):
        opener = MagicMock(); opener.open.side_effect = self.error(429, {"Retry-After": "3600"})
        with patch.object(compatibility.urllib.request, "build_opener", return_value=opener), patch.object(compatibility.time, "sleep") as sleep:
            with self.assertRaises(RuntimeError): compatibility.fetch_bytes("https://api.github.com/pinned")
        sleep.assert_not_called(); self.assertEqual(opener.open.call_count, 1)

    def test_authenticated_redirect_cannot_forward_to_another_host(self):
        redirect = compatibility.PublicRedirects()
        request = urllib.request.Request("https://api.github.com/pinned", headers={"Authorization": "Bearer test-credential"})
        for url in ("https://example.org/", "https://raw.githubusercontent.com/pinned", "http://api.github.com/pinned"):
            with self.assertRaises(ValueError): redirect.redirect_request(request, None, 302, "redirect", {}, url)


def _git(repo: Path, *args: str) -> str:
    return subprocess.check_output(["git", *args], cwd=repo, text=True).strip()


def _init_git_repo(repo: Path, files: dict[str, bytes]) -> str:
    repo.mkdir(parents=True, exist_ok=True)
    _git(repo, "init")
    _git(repo, "config", "user.name", "Test User")
    _git(repo, "config", "user.email", "test@example.com")
    for rel, content in files.items():
        dest = repo / rel
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(content)
    _git(repo, "add", ".")
    _git(repo, "commit", "-m", "fixture")
    return _git(repo, "rev-parse", "HEAD")


class LocalCheckoutCompatibilityTests(unittest.TestCase):
    def _build_local_checkout(self, base: Path, *, include_vendor_manifest: bool = True) -> Path:
        guard_hash = "a" * 64
        deployments = [
            {
                "environment": "testnet",
                "epoch": "withdraw-v1",
                "enabled": True,
                "guardWasmHash": guard_hash,
            }
        ]
        spec_bytes = json.dumps({"functions": ["execute_exit"]}).encode()
        mig_spec_bytes = json.dumps({"functions": ["execute_migration"]}).encode()

        tar_buf = io.BytesIO()
        with tarfile.open(fileobj=tar_buf, mode="w:gz") as tar:
            for rel, data in {
                "package/deployments/index.json": json.dumps(deployments).encode(),
                "package/dist/generated/spec.json": spec_bytes,
                "package/dist/generated/migration-spec.json": mig_spec_bytes,
            }.items():
                info = tarfile.TarInfo(rel)
                info.size = len(data)
                tar.addfile(info, io.BytesIO(data))
        tgz_bytes = tar_buf.getvalue()
        tgz_sha = hashlib.sha256(tgz_bytes).hexdigest()

        siblings = base / "siblings"
        backend_sha = _init_git_repo(
            siblings / "backend",
            {
                "sdk/deployments/index.json": json.dumps(deployments).encode(),
                "sdk/src/generated/spec.json": spec_bytes,
                "sdk/src/generated/migration-spec.json": mig_spec_bytes,
            },
        )
        sdk_tree = _git(siblings / "backend", "rev-parse", f"{backend_sha}:sdk")

        frontend_files = {
            "src/deployments.json": json.dumps(deployments).encode(),
            ".vendor/mierkhat-sdk-1.0.0.tgz": tgz_bytes,
            "package.json": json.dumps({"dependencies": {"@mierkhat/sdk": "file:.vendor/mierkhat-sdk-1.0.0.tgz"}}).encode(),
            "embed/package.json": json.dumps({"dependencies": {"@mierkhat/sdk": "file:../.vendor/mierkhat-sdk-1.0.0.tgz"}}).encode(),
        }
        if include_vendor_manifest:
            frontend_files[".vendor/manifest.json"] = json.dumps(
                {
                    "archive": "mierkhat-sdk-1.0.0.tgz",
                    "source_repository": "https://github.com/Mierkhat/backend",
                    "sha256": tgz_sha,
                    "source_sdk_tree": sdk_tree,
                }
            ).encode()
        frontend_sha = _init_git_repo(siblings / "frontend", frontend_files)

        contracts_root = base / "contracts"
        contracts_sha = _init_git_repo(
            contracts_root,
            {
                "evidence/testnet-fixture.json": json.dumps({"bundle": {"guardWasmHash": guard_hash}}).encode(),
                "evidence/testnet-migration-routes.json": json.dumps({"bundles": []}).encode(),
            },
        )
        (contracts_root / ".github").mkdir(parents=True, exist_ok=True)
        (contracts_root / ".github/compatibility.json").write_text(
            json.dumps(
                {
                    "facet": "contracts",
                    "frontend": frontend_sha,
                    "backend": backend_sha,
                    "contracts": contracts_sha,
                }
            ),
            encoding="utf-8",
        )
        return contracts_root, siblings

    def test_local_siblings_checkout_passes_without_network(self):
        with tempfile.TemporaryDirectory() as tmp:
            contracts_root, siblings = self._build_local_checkout(Path(tmp), include_vendor_manifest=True)
            with (
                patch.object(compatibility, "ROOT", contracts_root),
                patch.object(compatibility, "fetch_bytes", side_effect=AssertionError("network must not be called")),
                patch("sys.argv", ["check-compatibility.py", "--siblings", str(siblings)]),
            ):
                compatibility.main()

    def test_missing_required_manifest_fails_offline(self):
        with tempfile.TemporaryDirectory() as tmp:
            contracts_root, siblings = self._build_local_checkout(Path(tmp), include_vendor_manifest=False)
            with (
                patch.object(compatibility, "ROOT", contracts_root),
                patch.object(compatibility, "fetch_bytes", side_effect=AssertionError("network must not be called")),
                patch("sys.argv", ["check-compatibility.py", "--siblings", str(siblings)]),
                self.assertRaises(subprocess.CalledProcessError),
            ):
                compatibility.main()


if __name__ == "__main__":
    unittest.main()
