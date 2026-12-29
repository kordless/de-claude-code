#!/usr/bin/env python3
"""Compare two Claude Code build spec.json files and flag actionable deltas.
Python 3.10+, stdlib only.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path


def diff_lists(old: list[str], new: list[str]) -> tuple[list[str], list[str]]:
    old_set, new_set = set(old), set(new)
    return sorted(new_set - old_set), sorted(old_set - new_set)


def compare_specs(old: dict, new: dict) -> dict:
    risks: list[str] = []
    sections: dict[str, dict[str, list[str]]] = {}

    host_cats = sorted(set(old["hosts"]) | set(new["hosts"]))
    for cat in host_cats:
        added, removed = diff_lists(old["hosts"].get(cat, []), new["hosts"].get(cat, []))
        if added or removed:
            sections[f"hosts.{cat}"] = {"added": added, "removed": removed}
        if added and cat in ("bridge_realtime", "telemetry_crash", "first_party", "uncategorized"):
            risks.append(f"New `{cat}` host(s) not covered by ANTHROPIC_BASE_URL: {', '.join(added)}")

    for key in ("base_url_overrides", "kill_switches", "opt_ins"):
        added, removed = diff_lists(old["env_vars"].get(key, []), new["env_vars"].get(key, []))
        if added or removed:
            sections[f"env_vars.{key}"] = {"added": added, "removed": removed}
        if key == "kill_switches" and removed:
            risks.append(f"Removed kill switch(es): {', '.join(removed)}")
        if key == "opt_ins" and added:
            risks.append(f"New telemetry/opt-in env var(s): {', '.join(added)}")

    for key in ("inference", "bridge_sessions", "first_party_control"):
        added, removed = diff_lists(old["api_paths"].get(key, []), new["api_paths"].get(key, []))
        if added or removed:
            sections[f"api_paths.{key}"] = {"added": added, "removed": removed}
        if key == "inference" and (added or removed):
            risks.append(f"Inference API paths changed (+{len(added)} / -{len(removed)}) — review ollama_shim.py")

    for key in ("anthropic_versions", "sse_events", "delta_types"):
        added, removed = diff_lists(old["protocol"].get(key, []), new["protocol"].get(key, []))
        if added or removed:
            sections[f"protocol.{key}"] = {"added": added, "removed": removed}
            risks.append(f"Protocol `{key}` changed (+{len(added)} / -{len(removed)}) — verify ollama_shim.py")

    old_oai = bool(old["protocol"].get("openai_dialect_present"))
    new_oai = bool(new["protocol"].get("openai_dialect_present"))
    if old_oai != new_oai:
        risks.append(f"`openai_dialect_present` flipped from {old_oai} to {new_oai}")

    for key in ("identity_sources", "models"):
        added, removed = diff_lists(old.get(key, []), new.get(key, []))
        if added or removed:
            sections[key] = {"added": added, "removed": removed}
        if key == "identity_sources" and added:
            risks.append(f"New identity/fingerprint source(s): {', '.join(added)}")

    return {
        "old_version": old["binary"]["version"],
        "new_version": new["binary"]["version"],
        "old_sha256": old["binary"].get("sha256"),
        "new_sha256": new["binary"].get("sha256"),
        "risks": risks,
        "sections": sections,
    }


def render_diff_md(diff: dict) -> str:
    lines = [
        f"# Claude Code Build Diff: `{diff['old_version']}` -> `{diff['new_version']}`",
        "",
        f"- **Previous SHA-256**: `{diff['old_sha256'] or 'n/a'}`",
        f"- **New SHA-256**: `{diff['new_sha256'] or 'n/a'}`",
        "",
    ]

    if diff["risks"]:
        lines.append("## Action Required / Risks")
        for r in diff["risks"]:
            lines.append(f"- {r}")
        lines.append("")
    else:
        lines.append("## Action Required / Risks")
        lines.append("- None detected.")
        lines.append("")

    if not diff["sections"]:
        lines.append("## Section Changes")
        lines.append("No tracked surface changes between these two specs.")
        lines.append("")
        return "\n".join(lines)

    lines.append("## Section Changes")
    for name, delta in diff["sections"].items():
        lines.append(f"### `{name}`")
        for item in delta["added"]:
            lines.append(f"- `+` `{item}`")
        for item in delta["removed"]:
            lines.append(f"- `-` `{item}`")
        lines.append("")

    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("old_spec", type=Path, help="Baseline spec.json")
    parser.add_argument("new_spec", type=Path, help="New build spec.json")
    parser.add_argument("--out", type=Path, default=None, help="Write Markdown report to file")
    parser.add_argument("--fail-on-risk", action="store_true", help="Exit 1 if any risks were flagged")
    args = parser.parse_args(argv)

    old = json.loads(args.old_spec.read_text(encoding="utf-8"))
    new = json.loads(args.new_spec.read_text(encoding="utf-8"))
    diff = compare_specs(old, new)
    report = render_diff_md(diff)

    if args.out is not None:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(report, encoding="utf-8")
        print(f"Wrote diff report -> {args.out} (risks={len(diff['risks'])}, sections={len(diff['sections'])})")
    else:
        sys.stdout.write(report)

    if args.fail_on_risk and diff["risks"]:
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
