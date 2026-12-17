#!/usr/bin/env bash
set -euo pipefail

contract_root="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)"
required_target="${GUARD_REQUIRED_TARGET:-wasm32v1-none}"
double_build=false
manifest_path="${GUARD_MANIFEST_PATH:-}"

usage() {
  cat <<'EOF'
Usage: scripts/build-guard.sh [--double-build] [--manifest <path>] [--help]

Options:
  --double-build     Run two isolated builds and compare artifact hashes/sizes.
  --manifest <path>  Write the local build artifact manifest to <path>.
  -h, --help         Show this help message.
EOF
}

while [ "$#" -gt 0 ]; do
  case "$1" in
    --double-build)
      double_build=true
      shift
      ;;
    --manifest)
      if [ "$#" -lt 2 ]; then
        echo "Missing value for --manifest" >&2
        exit 2
      fi
      manifest_path="$2"
      shift 2
      ;;
    -h|--help)
      usage
      exit 0
      ;;
    *)
      echo "Unknown option: $1" >&2
      usage >&2
      exit 2
      ;;
  esac
done

resolve_stellar_cli() {
  if [ -n "${STELLAR_BIN:-}" ]; then
    if [ ! -x "$STELLAR_BIN" ]; then
      echo "Configured STELLAR_BIN is not executable: $STELLAR_BIN" >&2
      return 1
    fi
    printf '%s\n' "$STELLAR_BIN"
    return 0
  fi

  if [ -x "$contract_root/../.tooling/stellar/stellar" ]; then
    printf '%s\n' "$contract_root/../.tooling/stellar/stellar"
    return 0
  fi

  local found
  found="$(command -v stellar 2>/dev/null || true)"
  if [ -z "$found" ]; then
    echo "Missing Stellar CLI. Install pinned Stellar CLI 28.1.0 before building." >&2
    return 1
  fi
  printf '%s\n' "$found"
}

check_toolchain_prerequisites() {
  local cli
  cli="$(resolve_stellar_cli)"

  case "$("$cli" --version 2>/dev/null | head -n 1)" in
    'stellar 28.1.0 '*) ;;
    *)
      echo "Install pinned Stellar CLI 28.1.0 before building." >&2
      return 1
      ;;
  esac

  if ! command -v rustc >/dev/null 2>&1; then
    echo "Missing prerequisite: 'rustc' not found in PATH." >&2
    return 1
  fi

  if ! command -v cargo >/dev/null 2>&1; then
    echo "Missing prerequisite: 'cargo' not found in PATH." >&2
    return 1
  fi

  if command -v rustup >/dev/null 2>&1; then
    if ! rustup target list --installed 2>/dev/null | grep -Fxq "$required_target"; then
      echo "Missing Rust target '$required_target'. Install it with: rustup target add $required_target" >&2
      return 1
    fi
  elif ! rustc --print target-libdir --target "$required_target" >/dev/null 2>&1; then
    echo "Missing Rust target '$required_target' for active rustc." >&2
    return 1
  fi

  printf '%s\n' "$cli"
}

write_manifest() {
  local target_dir="$1"
  local out_manifest="$2"
  local compiler_version
  local cli_version
  compiler_version="$(rustc --version | head -n 1)"
  cli_version="$("$guard_cli" --version | head -n 1)"

  mkdir -p "$(dirname "$out_manifest")"
  python3 - "$target_dir" "$required_target" "$compiler_version" "$cli_version" "$out_manifest" <<'PY'
import hashlib
import json
import pathlib
import sys

target_dir = pathlib.Path(sys.argv[1])
target = sys.argv[2]
compiler = sys.argv[3]
stellar_cli = sys.argv[4]
out_path = pathlib.Path(sys.argv[5])

release_dir = target_dir / target / "release"
artifacts = []
for name in ("mierkhat_guard.wasm", "mierkhat_migration.wasm"):
    artifact_path = release_dir / name
    if not artifact_path.is_file():
        raise SystemExit(f"Missing expected build artifact for manifest: {artifact_path}")
    data = artifact_path.read_bytes()
    artifacts.append({
        "name": name,
        "file": str(pathlib.Path("target") / target / "release" / name),
        "bytes": len(data),
        "sha256": hashlib.sha256(data).hexdigest(),
    })

manifest = {
    "compiler": compiler,
    "stellar_cli": stellar_cli,
    "target": target,
    "artifacts": artifacts,
}
out_path.write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
PY
}

build_into_target_dir() {
  local out_dir="$1"
  CARGO_TARGET_DIR="$out_dir" "$guard_cli" contract build --manifest-path Cargo.toml --package mierkhat-guard --locked --optimize=false
  CARGO_TARGET_DIR="$out_dir" "$guard_cli" contract build --manifest-path Cargo.toml --package mierkhat-migration --locked --optimize=false
}

compare_build_dirs() {
  local dir_a="$1"
  local dir_b="$2"
  python3 - "$dir_a" "$dir_b" "$required_target" <<'PY'
import hashlib
import pathlib
import sys

dir_a = pathlib.Path(sys.argv[1]) / sys.argv[3] / "release"
dir_b = pathlib.Path(sys.argv[2]) / sys.argv[3] / "release"

for name in ("mierkhat_guard.wasm", "mierkhat_migration.wasm"):
    path_a = dir_a / name
    path_b = dir_b / name
    if not path_a.is_file() or not path_b.is_file():
        sys.stderr.write(f"First mismatched artifact: {name} (missing in build1={not path_a.is_file()}, build2={not path_b.is_file()})\n")
        sys.exit(1)
    bytes_a = path_a.read_bytes()
    bytes_b = path_b.read_bytes()
    sha_a = hashlib.sha256(bytes_a).hexdigest()
    sha_b = hashlib.sha256(bytes_b).hexdigest()
    if sha_a != sha_b or len(bytes_a) != len(bytes_b):
        sys.stderr.write(
            f"First mismatched artifact: {name} "
            f"(build1: {len(bytes_a)} bytes sha256={sha_a}; "
            f"build2: {len(bytes_b)} bytes sha256={sha_b})\n"
        )
        sys.exit(1)
    print(f"MATCH {name}: {len(bytes_a)} bytes sha256={sha_a}")
PY
}

guard_cli="$(check_toolchain_prerequisites)"
cd "$contract_root"

if [ "$double_build" = true ]; then
  tmp_root="$(mktemp -d "${TMPDIR:-/tmp}/mierkhat-double-build.XXXXXX")"
  trap 'rm -rf "$tmp_root"' EXIT
  build_into_target_dir "$tmp_root/build1"
  build_into_target_dir "$tmp_root/build2"
  compare_build_dirs "$tmp_root/build1" "$tmp_root/build2"
  if [ -n "$manifest_path" ]; then
    write_manifest "$tmp_root/build1" "$manifest_path"
  fi
  exit 0
fi

active_target_dir="${CARGO_TARGET_DIR:-$contract_root/target}"
build_into_target_dir "$active_target_dir"

if [ -z "$manifest_path" ]; then
  manifest_path="$active_target_dir/$required_target/release/guard-build-manifest.json"
fi
write_manifest "$active_target_dir" "$manifest_path"
