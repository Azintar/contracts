from pathlib import Path
import json
import tomllib
import unittest


REPO_ROOT = Path(__file__).resolve().parents[1]

EXPECTED_RELEASE_PROFILE = {
    "opt-level": "z",
    "overflow-checks": True,
    "lto": True,
    "codegen-units": 1,
    "panic": "abort",
    "strip": "symbols",
}


def verify_toolchain_pins(toolchain_toml: dict, toolchain_evidence: dict, upstream_evidence: dict) -> None:
    tc = toolchain_toml.get("toolchain", {})
    channel = tc.get("channel")
    targets = tc.get("targets", [])
    expected_channel = toolchain_evidence.get("guard_rust")
    expected_target = upstream_evidence.get("target")

    if channel != expected_channel:
        raise ValueError(f"Toolchain channel mismatch: {channel!r} != {expected_channel!r}")
    if expected_target not in targets:
        raise ValueError(f"Missing target {expected_target!r} in rust-toolchain.toml targets {targets!r}")


def verify_release_profile(cargo_toml: dict, toolchain_evidence: dict, build_report: dict | None = None) -> None:
    profile = cargo_toml.get("profile", {}).get("release", {})
    for key, expected in EXPECTED_RELEASE_PROFILE.items():
        actual = profile.get(key)
        if actual != expected:
            raise ValueError(f"Release profile mismatch for {key!r}: {actual!r} != {expected!r}")

    sdk_dep = cargo_toml.get("workspace", {}).get("dependencies", {}).get("soroban-sdk")
    expected_sdk = f"={toolchain_evidence.get('soroban_sdk')}"
    if sdk_dep != expected_sdk:
        raise ValueError(f"soroban-sdk workspace pin mismatch: {sdk_dep!r} != {expected_sdk!r}")

    if build_report is not None:
        if build_report.get("target") != "wasm32v1-none":
            raise ValueError(f"Build report target mismatch: {build_report.get('target')!r}")
        if build_report.get("profile_release") != EXPECTED_RELEASE_PROFILE:
            raise ValueError("Build report release profile settings do not match expected invariants")


class ToolchainAndProfilePinTests(unittest.TestCase):
    def test_repo_toolchain_pins_match_reproducibility_evidence(self):
        toolchain_toml = tomllib.loads((REPO_ROOT / "rust-toolchain.toml").read_text(encoding="utf-8"))
        toolchain_evidence = json.loads((REPO_ROOT / "evidence" / "toolchain.json").read_text(encoding="utf-8"))
        upstream_evidence = json.loads((REPO_ROOT / "evidence" / "upstream-reproducible.json").read_text(encoding="utf-8"))

        verify_toolchain_pins(toolchain_toml, toolchain_evidence, upstream_evidence)

    def test_toolchain_pin_mismatch_is_caught_offline(self):
        toolchain_evidence = json.loads((REPO_ROOT / "evidence" / "toolchain.json").read_text(encoding="utf-8"))
        upstream_evidence = json.loads((REPO_ROOT / "evidence" / "upstream-reproducible.json").read_text(encoding="utf-8"))

        bad_channel = {"toolchain": {"channel": "1.90.0", "targets": ["wasm32v1-none"]}}
        with self.assertRaisesRegex(ValueError, "Toolchain channel mismatch"):
            verify_toolchain_pins(bad_channel, toolchain_evidence, upstream_evidence)

        bad_target = {"toolchain": {"channel": toolchain_evidence["guard_rust"], "targets": ["wasm32-unknown-unknown"]}}
        with self.assertRaisesRegex(ValueError, "Missing target 'wasm32v1-none'"):
            verify_toolchain_pins(bad_target, toolchain_evidence, upstream_evidence)

    def test_repo_release_profile_and_build_report_invariants(self):
        cargo_toml = tomllib.loads((REPO_ROOT / "Cargo.toml").read_text(encoding="utf-8"))
        toolchain_evidence = json.loads((REPO_ROOT / "evidence" / "toolchain.json").read_text(encoding="utf-8"))
        synthetic_report = {
            "target": "wasm32v1-none",
            "profile_release": dict(EXPECTED_RELEASE_PROFILE),
        }

        verify_release_profile(cargo_toml, toolchain_evidence, synthetic_report)

    def test_release_profile_mismatch_is_caught_without_touching_wasm(self):
        cargo_toml = tomllib.loads((REPO_ROOT / "Cargo.toml").read_text(encoding="utf-8"))
        toolchain_evidence = json.loads((REPO_ROOT / "evidence" / "toolchain.json").read_text(encoding="utf-8"))

        drifted_cargo = {
            "workspace": cargo_toml["workspace"],
            "profile": {"release": {**cargo_toml["profile"]["release"], "lto": False}},
        }
        with self.assertRaisesRegex(ValueError, "Release profile mismatch for 'lto'"):
            verify_release_profile(drifted_cargo, toolchain_evidence)

        bad_report = {
            "target": "wasm32v1-none",
            "profile_release": {**EXPECTED_RELEASE_PROFILE, "opt-level": "3"},
        }
        with self.assertRaisesRegex(ValueError, "Build report release profile settings do not match"):
            verify_release_profile(cargo_toml, toolchain_evidence, bad_report)


if __name__ == "__main__":
    unittest.main()
