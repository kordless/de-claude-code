#!/usr/bin/env python3
"""Validate or sync run_harness.sh and hosts.blocklist against a build spec.json.
Python 3.10+, stdlib only.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

PREFERRED_EXPORT_ORDER = (
    "CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC",
    "DISABLE_TELEMETRY",
    "DISABLE_AUTOUPDATER",
    "CLAUDE_CODE_DISABLE_EXPERIMENTAL_BETAS",
    "CLAUDE_CODE_DISABLE_UNKNOWN_MODEL_WINDOW_ENFORCEMENT",
)


def render_harness(spec: dict) -> str:
    rec = spec["harness_recommendations"]
    exports = rec.get("required_exports", {})
    unsets = rec.get("required_unsets", [])

    ordered_keys = [k for k in PREFERRED_EXPORT_ORDER if k in exports]
    ordered_keys += sorted(k for k in exports if k not in ordered_keys)

    lines = [
        "#!/usr/bin/env bash",
        "set -euo pipefail",
        "",
        'port="${SHIM_PORT:-8790}"',
        'if ! [[ "$port" =~ ^[0-9]{1,5}$ ]] || (( 10#$port < 1 || 10#$port > 65535 )); then',
        "    echo 'SHIM_PORT must be in 1..65535' >&2",
        "    exit 2",
        "fi",
        "",
        'export ANTHROPIC_BASE_URL="http://127.0.0.1:$port"',
        'export ANTHROPIC_AUTH_TOKEN="ollama"',
        'export ANTHROPIC_API_KEY=""',
    ]
    for key in ordered_keys:
        lines.append(f'export {key}="{exports[key]}"')
    for key in sorted(unsets):
        lines.append(f"unset {key}")
    lines.extend(["", 'exec claude "$@"', ""])
    return "\n".join(lines)


def render_blocklist(spec: dict) -> str:
    version = spec["binary"]["version"]
    hosts = spec["harness_recommendations"].get("non_base_url_hosts", [])
    header = [
        f"# Air-gap hosts blocklist for Claude Code {version}",
        "# Generated from spec.json — use with /etc/hosts or container --add-host.",
        "# Covers hosts NOT redirected by ANTHROPIC_BASE_URL (bridge, telemetry, non-API first-party).",
        "",
    ]
    return "\n".join(header + [f"0.0.0.0 {h}" for h in hosts] + [""])


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("spec", type=Path, help="Path to builds/<version>/spec.json")
    parser.add_argument("--harness", type=Path, default=Path("run_harness.sh"), help="Harness script path")
    parser.add_argument("--blocklist", type=Path, default=None, help="Optional hosts.blocklist path to sync")
    parser.add_argument("--check", action="store_true", help="Verify without writing; exit 1 on drift")
    parser.add_argument("--strict", action="store_true", help="Also exit 1 if spec contains uncategorized hosts")
    args = parser.parse_args(argv)

    spec = json.loads(args.spec.read_text(encoding="utf-8"))
    issues: list[str] = []

    uncategorized = spec["hosts"].get("uncategorized", [])
    if args.strict and uncategorized:
        issues.append(f"Uncategorized hosts require review: {', '.join(uncategorized)}")

    expected_harness = render_harness(spec)
    current_harness = args.harness.read_text(encoding="utf-8") if args.harness.exists() else ""
    if current_harness != expected_harness:
        if args.check:
            issues.append(f"{args.harness} is out of sync with {args.spec}")
        else:
            args.harness.write_text(expected_harness, encoding="utf-8")
            print(f"Updated {args.harness} from {args.spec}")

    if args.blocklist is not None:
        expected_bl = render_blocklist(spec)
        current_bl = args.blocklist.read_text(encoding="utf-8") if args.blocklist.exists() else ""
        if current_bl != expected_bl:
            if args.check:
                issues.append(f"{args.blocklist} is out of sync with {args.spec}")
            else:
                args.blocklist.parent.mkdir(parents=True, exist_ok=True)
                args.blocklist.write_text(expected_bl, encoding="utf-8")
                print(f"Updated {args.blocklist} from {args.spec}")

    if issues:
        for issue in issues:
            print(f"FAIL: {issue}", file=sys.stderr)
        return 1

    print(f"OK: harness matches spec {spec['binary']['version']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
