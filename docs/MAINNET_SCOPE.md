# Mainnet scope and integration candidates

As of 28 October 2026, Mierkhat has no approved mainnet vault addresses and cannot sign mainnet transactions. The current six withdrawal profiles and two migration profiles target two self-issued-asset testnet vaults. They exercise selection and transaction mechanics; they do not establish support for externally operated yield vaults.

The proposed initial research shortlist is DeFindex vaults using Blend Fixed-pool USDC and XLM strategies, with USDC and XLM as possible redemption outputs where exact routes and liquidity can be verified. These are candidates, not selected vaults, partnerships or release commitments. DeFindex's [current deployment list](https://docs.defindex.io/contract-deployments) identifies strategy instances and a vault executable hash; strategy addresses must not be substituted for individual vault addresses.

The current guard rejects configured strategies. A strategy-aware adapter/profile must account for strategy identities and executable changes, withdrawal/unwind behavior, fee/report effects, nested authorization and resource limits. Removing that rejection would not establish compatibility. Each selected production vault needs an exact address, reviewed code/configuration pins, liquidity measurements, positive and rejecting tests, and independent security review before activation.

## Existing DeFindex functionality

DeFindex's [vault methods](https://docs.defindex.io/advanced-documentation/direct-contract-calls/vault-methods) and [published API](https://api.defindex.io/api-json) return underlying assets on redemption and expose per-asset minimums; the inspected withdrawal API has no desired output-token field. Manager-controlled rebalance swaps already exist in its [contract](https://github.com/defindex-io/stellar-contracts/blob/main/vault/src/lib.rs). Its [atomic vault migration](https://docs.defindex.io/integration-guide/migrating-positions/defindex-to-defindex) requires matching assets and order in the two vaults.

Mierkhat's implemented flows include selected-token exits and partial cross-asset migration between the two testnet vaults, with exact source share spending and minimum destination share receipt. That observation does not establish ecosystem-wide novelty or buyer demand. Integrators must still identify a useful gap versus their existing contract composition, routing, authorization policies and recovery tools. A convenience feature alone is not evidence of a defensible business.

Independent review, external compatible-vault acceptance, partner pilots and a separately authorized production release remain requirements. No mainnet deployment or switch is implied by this research.

## Current scope and unsupported status

- **Current deployed scope**: Testnet only (`Test SDF Network ; September 2015`). Mainnet is disabled. The checked-in immutable programs cover six withdrawal output profiles and two cross-asset migration profiles targeting two self-issued-asset, strategy-free testnet vaults (`MKA`/`MKB` and `MKOUT`).
- **Strategy-bearing vaults are not supported**: Both current immutable contracts explicitly reject any vault asset whose `strategies` vector is non-empty (`Error::DependencyChanged`):
  - [guard/src/lib.rs](../guard/src/lib.rs#L131): `actual.address == r.asset && actual.strategies.is_empty()`
  - [migration/src/lib.rs](../migration/src/lib.rs#L131): `actual.address == r.asset && actual.strategies.is_empty()` (source vault) and [migration/src/lib.rs](../migration/src/lib.rs#L202): `configured.address == a.asset && configured.strategies.is_empty()` (destination vault).
- **Unverified integration behavior**: No strategy-bearing vault adapter, strategy-unwind route, or mainnet DeFindex/Blend integration has been implemented, tested against live strategy executables, or independently audited. Those behaviors remain explicitly **unverified**.

## Compatibility review outline for strategy-bearing vaults

Before any proposed strategy-bearing vault integration can be considered, a separate design and review must investigate and verify each of the following:

1. **Strategy identities and executable pins**: Pin every strategy contract address and executable WASM hash alongside the vault address/hash, and fail closed if a vault adds, removes, or upgrades a strategy.
2. **Withdrawal, unwind, and queue mechanics**: Verify whether redemptions unwind synchronously in one transaction or enqueue asynchronous claims, and ensure guard invariants hold if partial liquidity or withdrawal queues occur.
3. **Fee, yield, and share-price effects**: Account for strategy performance/management fees, accrued yield between quote and execution, and rounding direction on share-to-asset conversions.
4. **Nested authorization and invocation tree**: Enumerate all sub-invocations (`vault -> strategy -> underlying pool`) and enforce strict `require_auth_for_args` bounds without granting blanket authority.
5. **Resource and footprint headroom**: Measure CPU instructions, memory, read/write entries, and event bytes against current protocol limits (matching the `>= 20%` headroom discipline used for strategy-free routes).
6. **Positive and rejecting test suite**: Author compiled-WASM integration tests covering normal unwinds, strategy executable changes, insufficient liquidity, and rollback behavior, followed by independent security review.

### Reproducible local check (strategy-free enforcement)

You can verify the strategy-free enforcement in the checked-in contracts locally:

```bash
grep -n "strategies.is_empty()" guard/src/lib.rs migration/src/lib.rs
```

## Mainnet non-goals checklist for SDK and contracts reviewers

The current deployment scope is **testnet only** (`Test SDF Network ; September 2015`, two self-issued-asset strategy-free vaults, six withdrawal profiles, and two migration profiles). Reviewers must **not** interpret any of the following checked-in artifacts, flags, or test results as mainnet authorization or production readiness:

| Assumption or disabled path | Actual status in checked-in repo | What reviewers must NOT infer |
| --- | --- | --- |
| Mainnet addresses & signing | `MAINNET_SCOPE.md` records zero approved mainnet vault addresses; `evidence/testnet-fixture.json` has `bundle.enabled: false` and `bundle.reviewed: false`. | Presence of withdrawal/migration profiles or SDK helpers does not authorize or enable mainnet transactions. |
| Strategy-bearing vaults | `guard/src/lib.rs` and `migration/src/lib.rs` reject non-empty `strategies` (`Error::DependencyChanged`), and no strategy adapter is implemented. | Testnet strategy-free passes do not verify Blend/DeFindex strategy unwinds, queues, fees, or nested auth; strategy integration remains **unverified**. |
| Reproducible build parity | `scripts/build-guard.sh` builds `mierkhat_guard.wasm` and `mierkhat_migration.wasm` deterministically for testnet pins. | Reproducible WASM bytes or passing unit tests do not substitute for independent security review or mainnet deployment sign-off. |
| Testnet evidence & host fixtures | `evidence/*.json` captures self-issued testnet runs (`MKA`/`MKB`/`MKOUT`) and local mock host simulations (`host-fixture.json`). | Testnet token mechanics have no monetary value and do not prove mainnet liquidity, slippage safety, or external vault compatibility. |

### Reproducible local check (disabled mainnet / review gates)

Inspect the checked-in fixture flags locally to verify that the bundle remains unreviewed and disabled:

```bash
python3 -c 'import json; b=json.load(open("evidence/testnet-fixture.json"))["bundle"]; print({k: b[k] for k in ("environment", "enabled", "reviewed", "networkPassphrase")})'
```
