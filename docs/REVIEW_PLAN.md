# Post-rejection contract review plan

Baseline: `6462182`, confirmed by the maintainer as the rejected submission.
Prepared 23 November 2026. See the [cross-repository review plan](https://github.com/Mierkhat/frontend/blob/main/docs/REVIEW_PLAN.md)
for product scope, client/API fixes and the implementation sequence.

## Findings and implementation

The original guard checks exact shares, owner/recipient/domain, code/profile pins,
withdrawal and swap deltas, minimum wallet receipt, exclusive validity and replay.
The separate migration executable adds exact conversion budgets, proportional
destination deposits, destination-share floors and refunds. Both preserve donated
balances and recheck dependencies. Authorization is restricted to exact nested
transfers. Failed conditions roll back contract state; network fees and source
sequence remain outside that guarantee.

The withdrawal compiled-WASM suite already explicitly tests exclusive deadlines.
Add the equivalent migration boundary tests for timestamp equality and ledger
equality, comparing full ledger snapshots and demonstrating a valid boundary.
Rebuild unchanged pinned upstream and guard/migration WASM; run locked host tests,
formatting, artifact checksums and compatibility. Keep deployed executable hashes,
onchain identities and generated ABIs unchanged for this client/reliability pass.

Publish the concrete test additions and actual verification in a baseline-relative
change report. Existing October signed receipts and Freighter/fault tests belong
to the rejected baseline, not the new change list. Commit each verified step as
`dotmantissa <negativemantissa@gmail.com>` without co-author trailers and push at
the end of the coordinated work.

## Further development

External vault acceptance requires an exact independently operated compatible
profile and evidence of usefulness. Supporting strategies requires a separately
reviewed adapter covering unwind/queue behavior, strategy code/configuration,
fees, nested authorization, resource limits and failure-state tests. Simply
removing the current strategy rejection would weaken the supported boundary.

True TTL expiry/restoration and cold/restored headroom, further reset/fault
combinations, independent security review and a separately authorized mainnet
release remain gates. Self-issued testnet assets and a `reviewed` integration flag
do not establish yield, partnership or an audit. The hosting account is paused;
local validation is separate from production availability.

## Host-only readiness checklist for adding a testnet vault profile

Before touching the public testnet, all of the following deterministic host checks must pass and their outputs must be retained:

- [ ] **Upstream & guard builds:** Run `python3 scripts/build-upstream.py` and `./scripts/build-guard.sh`; retain `artifacts/upstream-build.json` and the rebuilt `mierkhat_guard.wasm` / `mierkhat_migration.wasm` SHA-256 digests.
- [ ] **Workspace & formatting gates:** Run `cargo test --workspace --locked` and `cargo fmt --all --check`; retain the full test summary.
- [ ] **Artifact, method & toolchain checks:** Run `python3 scripts/verify-artifacts.py` (including `--methods-only` public ABI inventory check) and `python3 scripts/check_toolchain_evidence.py`; retain the verification output.
- [ ] **Sibling compatibility:** Run `python3 scripts/check-compatibility.py` (and `python3 -B -m unittest discover -s scripts -p "test_*.py"`) to confirm deployment registry parity before any network submission.

Passing these host-only checks establishes local build and invariant readiness only; live testnet acceptance and cold-restoration remain separate network gates.

## Cold-restoration measurement worksheet

The archived-to-live restoration gate is **not yet reproduced** (target entries in [restoration-readiness.json](../evidence/restoration-readiness.json) were still live at observation time). Use this worksheet when measuring a true cold restoration on testnet:

| Phase | Required State / Precondition | Resource & Ledger Fields to Record | Evidence Artifact Required |
| :--- | :--- | :--- | :--- |
| **1. Baseline (live)** | Target contract instance and persistent `Balance` entries are live (`current_ledger <= liveUntilLedger`, e.g. `5401040` in [testnet-fixture.json](../evidence/testnet-fixture.json)). | `ledger`, `liveUntilLedger`, footprint keys, `instructions`, `disk_read_bytes`, `write_bytes`, `resource_fee`. | Baseline exit/migration receipt JSON + [restoration-readiness.json](../evidence/restoration-readiness.json). |
| **2. Expired (archived)** | Wait until `current_ledger > liveUntilLedger` so target entries transition to archived state on-chain (never simulated by overwriting a live record). | `observedAt`, `current_ledger`, expired entry keys (`contract_instance`, persistent `Balance`), TTL gap. | Read-only ledger entry lookup showing archived status before restoration. |
| **3. Rehydrated (restored)** | Submit `RestoreFootprint` and execute the guarded exit/migration on the restored entries. | Restoration tx `hash`, new `liveUntilLedger`, restored `instructions`, `disk_read_bytes`, `write_bytes`, `resource_fee`, and headroom margin vs. protocol limits. | Public restoration tx receipt + post-restoration exit/migration receipt JSON (no private keys). |
