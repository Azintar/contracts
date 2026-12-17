import hashlib
import json
import os
from pathlib import Path
import stat
import subprocess
import tempfile
import unittest


REPO_ROOT = Path(__file__).resolve().parents[1]
BUILD_GUARD = REPO_ROOT / "scripts" / "build-guard.sh"


def write_executable(path: Path, content: str) -> None:
    path.write_text(content, encoding="utf-8")
    path.chmod(path.stat().st_mode | stat.S_IXUSR)


def make_fake_toolchain(bin_dir: Path, *, stellar_version: str = "stellar 28.1.0 (pinned)", has_target: bool = True, mismatch_on_second_migration: bool = False) -> Path:
    counter_file = bin_dir / "migration_count"
    write_executable(
        bin_dir / "stellar",
        f"""#!/usr/bin/env python3
import os, pathlib, sys
if len(sys.argv) > 1 and sys.argv[1] == "--version":
    print({stellar_version!r})
    sys.exit(0)
args = sys.argv[1:]
pkg = args[args.index("--package") + 1]
target_dir = pathlib.Path(os.environ.get("CARGO_TARGET_DIR", "target"))
out_dir = target_dir / "wasm32v1-none" / "release"
out_dir.mkdir(parents=True, exist_ok=True)
name = pkg.replace("-", "_") + ".wasm"
payload = ("deterministic:" + pkg).encode()
if {mismatch_on_second_migration!r} and pkg == "mierkhat-migration":
    cfile = pathlib.Path({str(counter_file)!r})
    n = int(cfile.read_text()) + 1 if cfile.exists() else 1
    cfile.write_text(str(n))
    if n >= 2:
        payload = b"mismatched-migration-wasm"
(out_dir / name).write_bytes(payload)
""",
    )
    write_executable(
        bin_dir / "rustc",
        """#!/usr/bin/env bash
if [ "${1:-}" = "--version" ]; then
  echo "rustc 1.93.0 (synthetic)"
  exit 0
fi
exit 0
""",
    )
    write_executable(
        bin_dir / "cargo",
        """#!/usr/bin/env bash
exit 0
""",
    )
    targets = "wasm32v1-none\nx86_64-unknown-linux-gnu\n" if has_target else "x86_64-unknown-linux-gnu\n"
    write_executable(
        bin_dir / "rustup",
        f"""#!/usr/bin/env python3
import sys
if len(sys.argv) >= 3 and sys.argv[1] == "target" and sys.argv[2] == "list":
    sys.stdout.write({targets!r})
""",
    )
    return bin_dir / "stellar"


class BuildGuardTests(unittest.TestCase):
    def run_guard(self, args, bin_dir: Path, extra_env=None):
        env = os.environ.copy()
        env["PATH"] = f"{bin_dir}:{env.get('PATH', '')}"
        env["STELLAR_BIN"] = str(bin_dir / "stellar")
        if extra_env:
            env.update(extra_env)
        return subprocess.run(
            ["bash", str(BUILD_GUARD), *args],
            cwd=REPO_ROOT,
            env=env,
            capture_output=True,
            text=True,
            check=False,
        )

    def test_missing_target_fails_before_writing_artifacts(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            bin_dir = tmp_path / "bin"
            bin_dir.mkdir()
            make_fake_toolchain(bin_dir, has_target=False)
            target_dir = tmp_path / "target"
            manifest_path = tmp_path / "manifest.json"

            res = self.run_guard(
                ["--manifest", str(manifest_path)],
                bin_dir,
                {"CARGO_TARGET_DIR": str(target_dir)},
            )
            self.assertNotEqual(res.returncode, 0)
            self.assertIn("Missing Rust target 'wasm32v1-none'", res.stderr)
            self.assertFalse(target_dir.exists())
            self.assertFalse(manifest_path.exists())

    def test_wrong_stellar_version_fails_cleanly(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            bin_dir = tmp_path / "bin"
            bin_dir.mkdir()
            make_fake_toolchain(bin_dir, stellar_version="stellar 27.0.0 (old)")
            target_dir = tmp_path / "target"

            res = self.run_guard([], bin_dir, {"CARGO_TARGET_DIR": str(target_dir)})
            self.assertNotEqual(res.returncode, 0)
            self.assertIn("Install pinned Stellar CLI 28.1.0", res.stderr)
            self.assertFalse(target_dir.exists())

    def test_manifest_emits_compatible_entries_across_rebuilds(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            bin_dir = tmp_path / "bin"
            bin_dir.mkdir()
            make_fake_toolchain(bin_dir)
            target_dir = tmp_path / "target"
            m1_path = tmp_path / "manifest1.json"
            m2_path = tmp_path / "manifest2.json"

            res1 = self.run_guard(["--manifest", str(m1_path)], bin_dir, {"CARGO_TARGET_DIR": str(target_dir)})
            self.assertEqual(res1.returncode, 0, res1.stderr)
            res2 = self.run_guard(["--manifest", str(m2_path)], bin_dir, {"CARGO_TARGET_DIR": str(target_dir)})
            self.assertEqual(res2.returncode, 0, res2.stderr)

            m1 = json.loads(m1_path.read_text(encoding="utf-8"))
            m2 = json.loads(m2_path.read_text(encoding="utf-8"))
            self.assertEqual(m1, m2)
            self.assertEqual(m1["target"], "wasm32v1-none")
            self.assertEqual(m1["compiler"], "rustc 1.93.0 (synthetic)")
            self.assertEqual(
                [a["name"] for a in m1["artifacts"]],
                ["mierkhat_guard.wasm", "mierkhat_migration.wasm"],
            )
            expected_guard_sha = hashlib.sha256(b"deterministic:mierkhat-guard").hexdigest()
            self.assertEqual(m1["artifacts"][0]["sha256"], expected_guard_sha)

    def test_double_build_succeeds_when_deterministic_and_reports_first_mismatch(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            bin_ok = tmp_path / "bin_ok"
            bin_ok.mkdir()
            make_fake_toolchain(bin_ok)

            ok_res = self.run_guard(["--double-build"], bin_ok)
            self.assertEqual(ok_res.returncode, 0, ok_res.stderr)
            self.assertIn("MATCH mierkhat_guard.wasm", ok_res.stdout)
            self.assertIn("MATCH mierkhat_migration.wasm", ok_res.stdout)

            bin_bad = tmp_path / "bin_bad"
            bin_bad.mkdir()
            make_fake_toolchain(bin_bad, mismatch_on_second_migration=True)

            bad_res = self.run_guard(["--double-build"], bin_bad)
            self.assertNotEqual(bad_res.returncode, 0)
            self.assertIn("First mismatched artifact: mierkhat_migration.wasm", bad_res.stderr)


if __name__ == "__main__":
    unittest.main()
