#!/usr/bin/env python3
"""Render a concise GitHub Actions contract verification summary."""
import argparse
import sys


def stage_status(job_result: str, step_outcome: str | None = None, blocked_by: str | None = None) -> str:
    if blocked_by:
        return f"blocked ({blocked_by})"
    if step_outcome in ("success", "failure", "cancelled", "skipped"):
        if step_outcome == "skipped" and job_result != "success":
            return f"blocked (earlier stage {job_result})"
        return step_outcome
    return job_result


def render_summary(
    *,
    security: str,
    compatibility: str,
    application: str,
    upstream_build: str | None = None,
    guard_build: str | None = None,
    host_tests: str | None = None,
    artifact_verify: str | None = None,
) -> str:
    build_failed = upstream_build == "failure" or guard_build == "failure"
    artifact_status = stage_status(
        application,
        artifact_verify,
        "upstream/guard build failed" if build_failed else None,
    )
    host_status = stage_status(
        application,
        host_tests,
        "upstream/guard build failed" if build_failed else None,
    )

    rows = [
        ("Security checks", security),
        ("Compatibility checks", compatibility),
        ("Artifact verification", artifact_status),
        ("Host tests", host_status),
    ]
    lines = [
        "### Contract Verification Summary",
        "",
        "| Stage | Status |",
        "| --- | --- |",
    ]
    for name, status in rows:
        lines.append(f"| {name} | {status} |")
    return "\n".join(lines) + "\n"


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--security", required=True)
    parser.add_argument("--compatibility", required=True)
    parser.add_argument("--application", required=True)
    parser.add_argument("--upstream-build", default="")
    parser.add_argument("--guard-build", default="")
    parser.add_argument("--host-tests", default="")
    parser.add_argument("--artifact-verify", default="")
    args = parser.parse_args()

    summary = render_summary(
        security=args.security,
        compatibility=args.compatibility,
        application=args.application,
        upstream_build=args.upstream_build or None,
        guard_build=args.guard_build or None,
        host_tests=args.host_tests or None,
        artifact_verify=args.artifact_verify or None,
    )
    sys.stdout.write(summary)
    if args.security != "success" or args.compatibility != "success" or args.application != "success":
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
