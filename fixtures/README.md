# `mierkhat-fixtures` — Real-WASM Integration Test Crate

`mierkhat-fixtures` exercises `mierkhat-guard` and `mierkhat-migration` against compiled Soroban WASM executables for DeFindex and Soroswap using `soroban-sdk` `testutils`.

The exit fixtures run entirely in the Soroban host. They verify controlled ledger changes and receipt fields; they are host coverage, not a new testnet observation. If an assertion fails, its message includes 16-hex-character prefixes of the SHA-256 hashes for the guard and each loaded upstream executable.

## Prerequisite artifact arrangement (fresh checkout)

`artifacts/` and `target/` are gitignored, so a fresh checkout does **not** contain the compiled WASM binaries embedded at compile time by [src/tests.rs](src/tests.rs) and [src/tests/migrations.rs](src/tests/migrations.rs):

| Required artifact | Embedded by | Produced by |
| --- | --- | --- |
| `artifacts/defindex_vault.wasm` | `src/tests.rs` (`contractimport!`) | `./scripts/build-upstream.py` |
| `artifacts/soroswap_factory.wasm` | `src/tests.rs` (`contractimport!`) | `./scripts/build-upstream.py` |
| `artifacts/soroswap_router.wasm` | `src/tests.rs` (`contractimport!`) | `./scripts/build-upstream.py` |
| `artifacts/soroswap_pair.wasm` | `src/tests.rs` (`contractimport!`) | `./scripts/build-upstream.py` |
| `target/wasm32v1-none/release/mierkhat_guard.wasm` | `src/tests.rs` (`include_bytes!`) | `./scripts/build-guard.sh` |
| `target/wasm32v1-none/release/mierkhat_migration.wasm` | `src/tests/migrations.rs` (`include_bytes!`) | `./scripts/build-guard.sh` |

## Toolchain and resource requirements

- **Guard & migration build**: Rust `1.93.0` with target `wasm32v1-none` (`rust-toolchain.toml`) and Stellar CLI `28.1.0`.
- **Upstream build**: Rust `1.91.0` under `/tmp/mierkhat-upstream-v1` (see `docs/REPRODUCIBLE_BUILDS.md`).
- **Host execution**: Tests run in the Soroban host with `env.cost_estimate().budget().reset_unlimited()` so multi-contract WASM cross-calls complete without host budget exhaustion.

## Fixture-only invocation and expected reports

Run only the fixture crate after building both upstream and guard/migration artifacts:

```bash
cargo test -p mierkhat-fixtures --locked
```

- **Normal path (artifacts present)**: Runs 19 integration tests (14 withdrawal cases in `src/tests.rs` + 5 migration cases in `src/tests/migrations.rs`) and prints `test result: ok. 19 passed; 0 failed`.
- **Missing-artifact error path (fresh checkout without `artifacts/*.wasm`)**: Running `cargo test -p mierkhat-fixtures --locked` before `./scripts/build-upstream.py` and `./scripts/build-guard.sh` fails at compile time inside `soroban_sdk::contractimport!` / `include_bytes!` because `artifacts/defindex_vault.wasm` does not exist.

## Host-only exit resource benchmark

After building the fixture artifacts, reproduce the setup-versus-exit measurements for the one-asset/one-swap and two-asset/two-swap routes with:

```bash
cargo test -p mierkhat-fixtures host_exit_resource_benchmark_one_and_two_asset_routes -- --nocapture
```

The test writes `.tooling/host-exit-benchmark.json`. For each scenario, `deployment_and_setup_resources_debug` records the guard registration/constructor invocation, while `exit_invocation_resources_debug` records the guarded `execute_exit` and nested calls after resetting the host budget. Upstream mock deployments, liquidity, and vault-deposit setup are fixture preparation, not included in the guard setup measurement. The benchmark uses locally built fixture WASMs under Soroban's mock host. It is not a signed transaction and does not establish resource usage for the currently deployed executable. The benchmark does not change the guard's public entry points, authorization checks, or amount bounds.
