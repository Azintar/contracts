#!/usr/bin/env python3
"""Build unchanged pinned upstream sources and record exact artifact provenance."""
import argparse
import fcntl
import hashlib
import json
import os
import pathlib
import re
import shutil
import stat
import subprocess
import sys

ROOT = pathlib.Path(__file__).resolve().parents[1]
# Cargo hashes path dependencies into crate identifiers. A fixed absolute source path
# keeps function/type ordering stable across local and hosted builds.
BUILD_ROOT = pathlib.Path("/tmp/mierkhat-upstream-v1")
TOOLCHAIN = "rustc 1.91.0 (f8297e351 2025-10-28)"
TARGET = "wasm32v1-none"
PINS = {
    "soroswap": (
        "https://github.com/soroswap/core.git",
        "6eade008ee6794075ad941609e0fef0d1124d3eb",
    ),
    "defindex": (
        "https://github.com/paltalabs/defindex.git",
        "a0fcabfae38f1c7b0c9c2f10ff51d225f8edc2f1",
    ),
}
SOROSWAP_CONTRACTS = ["token", "pair", "factory", "router"]


def validate_pins(pins: dict[str, tuple[str, str]]) -> None:
    for name, (url, rev) in pins.items():
        if not isinstance(url, str) or not url.startswith("https://"):
            raise ValueError(f"Invalid upstream repository URL for {name}: {url!r}")
        if not isinstance(rev, str) or re.fullmatch(r"[0-9a-f]{40}", rev) is None:
            raise ValueError(f"Upstream pin for {name} must be a 40-char hex commit SHA, got {rev!r}")


def build_plan(
    pins: dict[str, tuple[str, str]] = PINS,
    toolchain: str = TOOLCHAIN,
    target: str = TARGET,
) -> dict:
    """Return the pinned build phases without fetching, checking out, or compiling."""
    validate_pins(pins)
    phases = [
        {
            "phase": "fetch_and_verify_pins",
            "repositories": [
                {"name": name, "repository": url, "commit": rev}
                for name, (url, rev) in pins.items()
            ],
        },
        {
            "phase": "compile_soroswap",
            "repository": pins["soroswap"][0],
            "commit": pins["soroswap"][1],
            "toolchain": toolchain,
            "target": target,
            "artifacts": [f"soroswap_{name}" for name in SOROSWAP_CONTRACTS],
        },
        {
            "phase": "compile_defindex",
            "repository": pins["defindex"][0],
            "commit": pins["defindex"][1],
            "toolchain": toolchain,
            "target": target,
            "artifacts": ["defindex_vault"],
        },
        {
            "phase": "record_provenance",
            "manifest": "artifacts/upstream-build.json",
        },
    ]
    return {
        "planOnly": True,
        "toolchain": toolchain,
        "target": target,
        "pins": {name: {"repository": url, "commit": rev} for name, (url, rev) in pins.items()},
        "phases": phases,
    }


def print_plan(plan: dict, as_json: bool = False) -> None:
    if as_json:
        print(json.dumps(plan, indent=2))
        return
    print(f"Upstream build plan (toolchain: {plan['toolchain']}, target: {plan['target']}):")
    for name, info in plan["pins"].items():
        print(f"  Pin {name}: {info['repository']} @ {info['commit']}")
    for idx, phase in enumerate(plan["phases"], start=1):
        detail = phase.get("artifacts") or phase.get("manifest") or [r["name"] for r in phase.get("repositories", [])]
        print(f"  Phase {idx}: {phase['phase']} -> {detail}")


def run(*args, **kw):
    subprocess.run(args, check=True, **kw)


def execute_build(root: pathlib.Path = ROOT) -> dict:
    plan = build_plan()
    print_plan(plan, as_json=False)

    lock_fd = os.open("/tmp/mierkhat-upstream-v1.lock", os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600)
    if os.fstat(lock_fd).st_uid != os.getuid():
        raise SystemExit("Canonical build lock belongs to another user")
    fcntl.flock(lock_fd, fcntl.LOCK_EX)
    try:
        BUILD_ROOT.mkdir(mode=0o700)
    except FileExistsError:
        info = BUILD_ROOT.lstat()
        if not stat.S_ISDIR(info.st_mode) or info.st_uid != os.getuid() or stat.S_IMODE(info.st_mode) != 0o700:
            raise SystemExit("Unsafe canonical build directory")

    for name, (url, rev) in PINS.items():
        checkout = BUILD_ROOT / name
        if not checkout.exists():
            checkout.parent.mkdir(exist_ok=True)
            run("git", "clone", url, str(checkout))
        run("git", "-C", str(checkout), "checkout", "--detach", rev)
        if subprocess.check_output(["git", "-C", str(checkout), "status", "--porcelain"]).strip():
            raise SystemExit("Refusing modified upstream source: " + name)

    artifacts = {}
    for name in SOROSWAP_CONTRACTS:
        directory = BUILD_ROOT / "soroswap/contracts" / name
        # Old contract macros declare testutils in consumers; new rustc check-cfg needs this declaration.
        env = {**os.environ, "RUSTFLAGS": '--check-cfg=cfg(feature,values("testutils"))'}
        run(
            "cargo", "+1.91.0", "build", "--locked", "--release",
            "--target", TARGET, "--manifest-path", str(directory / "Cargo.toml"), env=env,
        )
        source = directory / "target/wasm32v1-none/release" / (
            ("soroban_token_contract" if name == "token" else "soroswap_" + name) + ".wasm"
        )
        # Upstream contractimport paths predate wasm32v1-none. This is an exact copy, not a WASM optimizer.
        historical = directory / "target/wasm32-unknown-unknown/release"
        historical.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(source, historical / source.name)
        shutil.copyfile(source, historical / (source.stem + ".optimized.wasm"))
        artifacts["soroswap_" + name] = (source, "soroswap", directory / "Cargo.lock")

    directory = BUILD_ROOT / "defindex/apps/contracts"
    run(
        "cargo", "+1.91.0", "build", "--locked", "--release",
        "--target", TARGET, "--manifest-path", str(directory / "Cargo.toml"), "-p", "defindex-vault",
    )
    artifacts["defindex_vault"] = (
        directory / "target/wasm32v1-none/release/defindex_vault.wasm",
        "defindex",
        directory / "Cargo.lock",
    )

    output = root / "artifacts"
    output.mkdir(exist_ok=True)
    manifest = {"toolchain": TOOLCHAIN, "target": TARGET, "artifacts": {}}
    for name, (source, repo, lock) in artifacts.items():
        data = source.read_bytes()
        shutil.copyfile(source, output / (name + ".wasm"))
        manifest["artifacts"][name] = {
            "source_repo": PINS[repo][0],
            "source_commit": PINS[repo][1],
            "sha256": hashlib.sha256(data).hexdigest(),
            "bytes": len(data),
            "cargo_lock_sha256": hashlib.sha256(lock.read_bytes()).hexdigest(),
        }
    (output / "upstream-build.json").write_text(json.dumps(manifest, indent=2) + "\n")
    print(json.dumps(manifest, indent=2))
    return manifest


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--plan", "--plan-only", dest="plan_only", action="store_true",
                        help="Print pinned repositories, commits, toolchain, and phases without fetching or compiling")
    parser.add_argument("--json", action="store_true", help="Emit JSON output in --plan mode")
    args = parser.parse_args()

    if args.plan_only:
        plan = build_plan()
        print_plan(plan, as_json=args.json)
        return 0

    execute_build()
    return 0


if __name__ == "__main__":
    sys.exit(main())
