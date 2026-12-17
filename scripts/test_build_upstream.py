import importlib.util
import io
import json
import hashlib
import subprocess
import tempfile
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

spec = importlib.util.spec_from_file_location(
    "build_upstream",
    Path(__file__).with_name("build-upstream.py"),
)
mod = importlib.util.module_from_spec(spec)
spec.loader.exec_module(mod)


class BuildUpstreamPlanTests(unittest.TestCase):
    def test_plan_only_reports_pins_and_phases_without_running_subprocesses(self):
        buf = io.StringIO()
        with patch.object(mod.subprocess, "run") as mock_run, \
             patch.object(sys, "argv", ["build-upstream.py", "--plan", "--json"]), \
             patch("sys.stdout", buf):
            rc = mod.main()
        self.assertEqual(rc, 0)
        mock_run.assert_not_called()
        plan = json.loads(buf.getvalue())
        self.assertTrue(plan["planOnly"])
        self.assertIn("1.91.0", plan["toolchain"])
        self.assertEqual(plan["target"], "wasm32v1-none")
        self.assertIn("soroswap", plan["pins"])
        self.assertIn("defindex", plan["pins"])
        self.assertEqual(len(plan["phases"]), 4)

    def test_invalid_commit_pin_raises_value_error(self):
        bad_pins = {
            "soroswap": ("https://github.com/soroswap/core.git", "not-a-sha"),
            "defindex": mod.PINS["defindex"],
        }
        with self.assertRaises(ValueError):
            mod.build_plan(pins=bad_pins)


def _git(repo: Path, *args: str) -> str:
    return subprocess.check_output(["git", *args], cwd=repo, text=True).strip()


def _init_repo(repo: Path) -> str:
    repo.mkdir(parents=True, exist_ok=True)
    _git(repo, "init")
    _git(repo, "config", "user.name", "Test")
    _git(repo, "config", "user.email", "test@example.com")
    (repo / "README.md").write_text("pinned\n", encoding="utf-8")
    _git(repo, "add", ".")
    _git(repo, "commit", "-m", "init")
    return _git(repo, "rev-parse", "HEAD")


class BuildUpstreamTests(unittest.TestCase):
    def test_offline_prerequisite_checks_detect_missing_commit(self):
        with tempfile.TemporaryDirectory() as tmp:
            build_root = Path(tmp) / "upstream"
            soroswap_sha = _init_repo(build_root / "soroswap")
            _init_repo(build_root / "defindex")
            missing_sha = "f" * 40
            pins = {
                "soroswap": ("https://example.com/soroswap.git", soroswap_sha),
                "defindex": ("https://example.com/defindex.git", missing_sha),
            }

            with self.assertRaises(SystemExit) as ctx:
                build_upstream.check_offline_git_objects(build_root, pins)
            self.assertIn(missing_sha, str(ctx.exception))
            self.assertIn("defindex", str(ctx.exception))

    def test_offline_prerequisite_checks_pass_when_commits_exist(self):
        with tempfile.TemporaryDirectory() as tmp:
            build_root = Path(tmp) / "upstream"
            soroswap_sha = _init_repo(build_root / "soroswap")
            defindex_sha = _init_repo(build_root / "defindex")
            pins = {
                "soroswap": ("https://example.com/soroswap.git", soroswap_sha),
                "defindex": ("https://example.com/defindex.git", defindex_sha),
            }
            build_upstream.check_offline_git_objects(build_root, pins)

    def test_reuse_verified_artifacts_and_force_rebuild_on_pin_change(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "repo"
            output = root / "artifacts"
            output.mkdir(parents=True)
            pins = {
                "soroswap": ("https://example.com/soroswap.git", "a" * 40),
                "defindex": ("https://example.com/defindex.git", "b" * 40),
            }
            manifest = {"toolchain": build_upstream.TOOLCHAIN, "target": build_upstream.TARGET, "artifacts": {}}
            for name, repo_key in build_upstream.EXPECTED_ARTIFACT_REPOS.items():
                payload = f"wasm:{name}".encode()
                (output / f"{name}.wasm").write_bytes(payload)
                manifest["artifacts"][name] = {
                    "source_repo": pins[repo_key][0],
                    "source_commit": pins[repo_key][1],
                    "sha256": hashlib.sha256(payload).hexdigest(),
                    "bytes": len(payload),
                    "cargo_lock_sha256": "0" * 64,
                }
            (output / "upstream-build.json").write_text(json.dumps(manifest), encoding="utf-8")

            with patch.object(build_upstream, "run", side_effect=AssertionError("should reuse without building")):
                reused = build_upstream.build_upstream(root=root, pins=pins, reuse=True)
            self.assertEqual(reused, manifest)

            changed_pins = {
                "soroswap": ("https://example.com/soroswap.git", "c" * 40),
                "defindex": pins["defindex"],
            }
            self.assertIsNone(build_upstream.can_reuse_verified_artifacts(output, changed_pins))
            with (
                patch.object(build_upstream, "acquire_canonical_build_dir", side_effect=RuntimeError("rebuild triggered")),
                self.assertRaisesRegex(RuntimeError, "rebuild triggered"),
            ):
                build_upstream.build_upstream(root=root, pins=changed_pins, reuse=True)


if __name__ == "__main__":
    unittest.main()
