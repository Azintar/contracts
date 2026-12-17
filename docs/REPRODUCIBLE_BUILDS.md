# Reproducible upstream builds

The Soroswap pair and factory depend on the local `soroswap-factory-interface` crate. Cargo includes path dependency identities in generated crate identifiers, which changes WASM function/type ordering when the absolute checkout path changes. The pinned sources, lockfiles and artifact sizes stayed identical, but builds in the original workstation directory, GitHub runner directory and an independent clean checkout produced different pair/factory hashes. Token, router and DeFindex vault bytes matched across those builds. This is a build-path finding, not evidence that different WASM bytes are interchangeable in a code-pinned deployment.

`build-upstream.py` builds unchanged pinned sources under the fixed absolute `/tmp/mierkhat-upstream-v1` directory. The directory must be owned by the current user with mode `0700`, and an owned no-follow file lock serializes builds. Source HEAD and clean Git state are checked before building. Locked dependency versions and Rust 1.91.0 remain fixed. The script writes build output and its generated manifest into the requesting project's ignored `artifacts/` directory.

`evidence/upstream-build.json` is the historical deployed build record and is preserved byte-for-byte. `evidence/upstream-reproducible.json` separately pins the canonical build outputs. Verification compares the newly generated manifest with the canonical record, checks the actual WASM bytes, and requires source repository/revision, Cargo lock and sizes to agree with the historical record. The guard and migration still have to reproduce their original deployed hashes. CI tests those executables with freshly built upstream WASM and publishes both build records with source/checksum provenance.

The canonical pair/factory outputs are distinct artifacts. CI does not update testnet code, runtime profile pins or the packed SDK, and no equivalence or onchain compatibility is inferred merely from equal sizes or common source. Any deployment of a different upstream executable needs a separately reviewed profile and network evidence. The current API/frontend continue to use the existing reviewed deployment registry.

## Compiler and CLI provenance

Verify each pinned tool and checksum before treating a local build artifact as reproducible:

| Tool | Pinned Version / Release | Checksum / Pin Location | Verification Command |
| :--- | :--- | :--- | :--- |
| Guard Rust | `1.93.0` (`wasm32v1-none`, `rustfmt`, `clippy`) | [rust-toolchain.toml](../rust-toolchain.toml), [toolchain.json](../evidence/toolchain.json) | `rustc +1.93.0 --version` |
| Upstream Rust | `1.91.0` (`rustc 1.91.0 (f8297e351 2025-10-28)`, `wasm32v1-none`) | [toolchain.json](../evidence/toolchain.json), [upstream-reproducible.json](../evidence/upstream-reproducible.json) | `rustc +1.91.0 --version` |
| Soroban SDK | `29.0.1` | [Cargo.lock](../Cargo.lock), [toolchain.json](../evidence/toolchain.json) | `cargo metadata --locked --format-version 1 \| grep soroban-sdk` |
| Stellar CLI | `28.1.0` (`stellar-cli-28.1.0-x86_64-unknown-linux-gnu.tar.gz`) | SHA-256 `c1680deee94301d33ada7a17f98411e642a4248c727afbd2e43050d345746462` in [toolchain.json](../evidence/toolchain.json), [OPERATIONS.md](OPERATIONS.md), [verify.yml](../.github/workflows/verify.yml) | `echo 'c1680deee94301d33ada7a17f98411e642a4248c727afbd2e43050d345746462  /tmp/mierkhat-stellar-cli.tar.gz' \| sha256sum --check && stellar --version` |

Note: `guard_rust`, `upstream_rust`, and `soroban_sdk` are pinned by toolchain channel and `Cargo.lock` rather than standalone tarball SHA-256s in `evidence/toolchain.json`.

## Byte-for-byte verification and mismatch troubleshooting

To verify an independently built upstream executable byte-for-byte:

1. **Check inputs:** Confirm [scripts/build-upstream.py](../scripts/build-upstream.py) uses `soroswap/core` commit `6eade008ee6794075ad941609e0fef0d1124d3eb`, `paltalabs/defindex` commit `a0fcabfae38f1c7b0c9c2f10ff51d225f8edc2f1`, Rust `1.91.0`, target `wasm32v1-none`, and checkout path `/tmp/mierkhat-upstream-v1`.
2. **Build and compare digests:**
   ```sh
   python3 scripts/build-upstream.py
   sha256sum artifacts/*.wasm
   python3 scripts/verify-artifacts.py
   ```
   `verify-artifacts.py` compares the generated `artifacts/upstream-build.json` against [upstream-reproducible.json](../evidence/upstream-reproducible.json) and checks `source_repo`, `source_commit`, `cargo_lock_sha256`, and `bytes` against [upstream-build.json](../evidence/upstream-build.json).

**Troubleshooting platform-specific mismatches:**
- **Absolute build path differs:** `soroswap-pair` and `soroswap-factory` depend on a local path crate (`soroswap-factory-interface`), so building outside `/tmp/mierkhat-upstream-v1` alters crate identifiers and WASM function/type ordering even when `bytes` and `cargo_lock_sha256` match. Rebuild via `scripts/build-upstream.py` under `/tmp/mierkhat-upstream-v1`.
- **Toolchain or `RUSTFLAGS` drift:** Confirm `rustc +1.91.0 --version` prints `rustc 1.91.0 (f8297e351 2025-10-28)` and `RUSTFLAGS='--check-cfg=cfg(feature,values("testutils"))'` is applied to Soroswap contracts.
- **Dirty checkout or lockfile change:** Inspect `git -C /tmp/mierkhat-upstream-v1/soroswap status --porcelain` and `git -C /tmp/mierkhat-upstream-v1/defindex status --porcelain`, and compare `cargo_lock_sha256` and `bytes` in `artifacts/upstream-build.json` against [upstream-reproducible.json](../evidence/upstream-reproducible.json).
