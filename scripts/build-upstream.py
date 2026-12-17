#!/usr/bin/env python3
"""Build unchanged pinned upstream sources and record exact artifact provenance."""
import argparse
import fcntl
import hashlib
import json
import os
import pathlib
import shutil
import stat
import subprocess

ROOT = pathlib.Path(__file__).resolve().parents[1]
# Cargo hashes path dependencies into crate identifiers. A fixed absolute source path
# keeps function/type ordering stable across local and hosted builds.
BUILD_ROOT = pathlib.Path('/tmp/mierkhat-upstream-v1')
TOOLCHAIN = 'rustc 1.91.0 (f8297e351 2025-10-28)'
TARGET = 'wasm32v1-none'
PINS = {
    'soroswap': ('https://github.com/soroswap/core.git', '6eade008ee6794075ad941609e0fef0d1124d3eb'),
    'defindex': ('https://github.com/paltalabs/defindex.git', 'a0fcabfae38f1c7b0c9c2f10ff51d225f8edc2f1'),
}
EXPECTED_ARTIFACT_REPOS = {
    'soroswap_token': 'soroswap',
    'soroswap_pair': 'soroswap',
    'soroswap_factory': 'soroswap',
    'soroswap_router': 'soroswap',
    'defindex_vault': 'defindex',
}


def run(*args, **kw):
    subprocess.run(args, check=True, **kw)


def acquire_canonical_build_dir(build_root=BUILD_ROOT, lock_path=pathlib.Path('/tmp/mierkhat-upstream-v1.lock')):
    lock_fd = os.open(str(lock_path), os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600)
    if os.fstat(lock_fd).st_uid != os.getuid():
        raise SystemExit('Canonical build lock belongs to another user')
    fcntl.flock(lock_fd, fcntl.LOCK_EX)
    try:
        build_root.mkdir(mode=0o700)
    except FileExistsError:
        info = build_root.lstat()
        if not stat.S_ISDIR(info.st_mode) or info.st_uid != os.getuid() or stat.S_IMODE(info.st_mode) != 0o700:
            raise SystemExit('Unsafe canonical build directory')
    return lock_fd


def check_offline_git_objects(build_root, pins):
    """Verify every pinned commit object exists locally before starting any build."""
    for name, (_url, rev) in pins.items():
        checkout = build_root / name
        if not (checkout / '.git').exists() and not checkout.exists():
            raise SystemExit(f'Missing offline upstream checkout for {name} (expected commit {rev} at {checkout})')
        probe = subprocess.run(
            ['git', '-C', str(checkout), 'cat-file', '-e', f'{rev}^{{commit}}'],
            capture_output=True,
            text=True,
            check=False,
        )
        if probe.returncode != 0:
            raise SystemExit(f'Missing pinned Git object for {name}: {rev} (in {checkout})')


def can_reuse_verified_artifacts(output_dir, pins, toolchain=TOOLCHAIN, target=TARGET):
    """Return the parsed manifest if all artifacts match (toolchain, target, pins, sha256)."""
    manifest_path = output_dir / 'upstream-build.json'
    if not manifest_path.is_file():
        return None
    try:
        manifest = json.loads(manifest_path.read_text(encoding='utf-8'))
    except (OSError, json.JSONDecodeError):
        return None

    if manifest.get('toolchain') != toolchain or manifest.get('target') != target:
        return None
    artifacts = manifest.get('artifacts')
    if not isinstance(artifacts, dict) or set(artifacts.keys()) != set(EXPECTED_ARTIFACT_REPOS.keys()):
        return None

    for artifact_name, repo_key in EXPECTED_ARTIFACT_REPOS.items():
        record = artifacts.get(artifact_name)
        if not isinstance(record, dict):
            return None
        expected_url, expected_rev = pins[repo_key]
        if record.get('source_repo') != expected_url or record.get('source_commit') != expected_rev:
            return None
        wasm_path = output_dir / f'{artifact_name}.wasm'
        if not wasm_path.is_file():
            return None
        data = wasm_path.read_bytes()
        if len(data) != record.get('bytes') or hashlib.sha256(data).hexdigest() != record.get('sha256'):
            return None
    return manifest


def build_upstream(
    *,
    root=ROOT,
    build_root=BUILD_ROOT,
    lock_path=pathlib.Path('/tmp/mierkhat-upstream-v1.lock'),
    pins=PINS,
    toolchain=TOOLCHAIN,
    target=TARGET,
    offline=False,
    reuse=False,
):
    output = root / 'artifacts'
    if reuse:
        cached = can_reuse_verified_artifacts(output, pins, toolchain=toolchain, target=target)
        if cached is not None:
            return cached

    if offline:
        check_offline_git_objects(build_root, pins)

    lock_fd = acquire_canonical_build_dir(build_root=build_root, lock_path=lock_path)
    try:
        for name, (url, rev) in pins.items():
            checkout = build_root / name
            if not checkout.exists():
                if offline:
                    raise SystemExit(f'Missing offline upstream checkout for {name} (expected commit {rev} at {checkout})')
                checkout.parent.mkdir(exist_ok=True)
                run('git', 'clone', url, str(checkout))
            run('git', '-C', str(checkout), 'checkout', '--detach', rev)
            if subprocess.check_output(['git', '-C', str(checkout), 'status', '--porcelain']).strip():
                raise SystemExit('Refusing modified upstream source: ' + name)

        artifacts = {}
        for name in ['token', 'pair', 'factory', 'router']:
            directory = build_root / 'soroswap/contracts' / name
            # Old contract macros declare testutils in consumers; new rustc check-cfg needs this declaration.
            env = {**os.environ, 'RUSTFLAGS': '--check-cfg=cfg(feature,values("testutils"))'}
            run('cargo', '+1.91.0', 'build', '--locked', '--release', '--target', target, '--manifest-path', str(directory / 'Cargo.toml'), env=env)
            source = directory / f'target/{target}/release' / (('soroban_token_contract' if name == 'token' else 'soroswap_' + name) + '.wasm')
            # Upstream contractimport paths predate wasm32v1-none. This is an exact copy, not a WASM optimizer.
            historical = directory / 'target/wasm32-unknown-unknown/release'
            historical.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(source, historical / source.name)
            shutil.copyfile(source, historical / (source.stem + '.optimized.wasm'))
            artifacts['soroswap_' + name] = (source, 'soroswap', directory / 'Cargo.lock')

        directory = build_root / 'defindex/apps/contracts'
        run('cargo', '+1.91.0', 'build', '--locked', '--release', '--target', target, '--manifest-path', str(directory / 'Cargo.toml'), '-p', 'defindex-vault')
        artifacts['defindex_vault'] = (directory / f'target/{target}/release/defindex_vault.wasm', 'defindex', directory / 'Cargo.lock')

        output.mkdir(exist_ok=True)
        manifest = {'toolchain': toolchain, 'target': target, 'artifacts': {}}
        for name, (source, repo, lock) in artifacts.items():
            data = source.read_bytes()
            shutil.copyfile(source, output / (name + '.wasm'))
            manifest['artifacts'][name] = {
                'source_repo': pins[repo][0],
                'source_commit': pins[repo][1],
                'sha256': hashlib.sha256(data).hexdigest(),
                'bytes': len(data),
                'cargo_lock_sha256': hashlib.sha256(lock.read_bytes()).hexdigest(),
            }
        (output / 'upstream-build.json').write_text(json.dumps(manifest, indent=2) + '\n', encoding='utf-8')
        return manifest
    finally:
        os.close(lock_fd)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--offline', action='store_true', help='Verify pinned Git objects exist locally before building')
    parser.add_argument('--reuse', action='store_true', help='Reuse verified artifacts when revision, toolchain, target, and hashes match')
    args = parser.parse_args()
    manifest = build_upstream(offline=args.offline, reuse=args.reuse)
    print(json.dumps(manifest, indent=2))


if __name__ == '__main__':
    main()
