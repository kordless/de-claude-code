#!/usr/bin/env python3
"""Extract a deterministic Build Spec Sheet (spec.json, SPEC.md, hosts.blocklist)
from a Claude Code binary or pre-dumped strings.txt. Python 3.10+, stdlib only.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import shutil
import subprocess
from pathlib import Path

SCHEMA_VERSION = 1

DEFAULT_BINARY_CANDIDATES = (
    "/usr/local/share/npm-global/lib/node_modules/@anthropic-ai/claude-code/bin/claude.exe",
    "/usr/local/lib/node_modules/@anthropic-ai/claude-code/bin/claude.exe",
)

# Real TLDs we accept when filtering noisy Bun-packed string fragments.
KNOWN_TLDS = {
    "ai", "app", "aws", "bot", "ca", "cn", "co", "com", "de", "dev", "es", "eu",
    "fr", "gov", "info", "io", "me", "ms", "net", "org", "sh", "us",
}

# Known non-domain / placeholder / RFC hosts to skip from active egress lists.
IGNORED_HOSTS = {
    "localhost", "example.com", "example.org", "example.net", "proxy.internal",
    "self-issued.me", "www.example.com",
}

# Known embedded CA CRL/OCSP, runtime, and SDK documentation hosts (static noise, not active app egress).
RUNTIME_CA_DOC_SUFFIXES = (
    "w3.org", "schema.org", "json-schema.org", "unicode.org", "spdx.org",
    "opensource.org", "github.com", "githubusercontent.com", "github.io",
    "mozilla.org", "wikipedia.org", "ietf.org", "whatwg.org", "chromium.org",
    "googlesource.com", "bun.sh", "bun.com", "nodejs.org", "react.dev",
    "jestjs.io", "vitest.dev", "git-scm.com", "pcre.org", "webrtc.org",
    "sourceforge.net", "tavianator.com", "ugrep.com", "learn.microsoft.com",
    "aka.ms", "a.co", "crbug.com", "ibm.com", "openid.net", "canny.io",
    "gstatic.com", "fonts.googleapis.com", "docs.expo.dev", "docs.google.com",
    "certigna.fr", "d-trust.net", "dhimyotis.com", "accv.es", "cert.fnmt.es",
    "firmaprofesional.com", "apple.com", "gnu.org", "mit.edu", "apache.org",
    "python.org", "rust-lang.org", "typescriptlang.org", "npmjs.com",
    "stackoverflow.com", "mdn.io", "tc39.es", "ecma-international.org",
    "semver.org", "yaml.org", "toml.io", "creativecommons.org", "eff.org",
    "iana.org", "iso.org", "rfc-editor.org", "openssl.org", "letsencrypt.org",
    "digicert.com", "verisign.com", "globalsign.com", "sectigo.com", "entrust.net",
    "identrust.com", "usertrust.com", "comodoca.com", "starfieldtech.com",
    "godaddy.com", "amazontrust.com", "pki.goog", "microsoft.com",
    "docs.anthropic.com", "docs.claude.com", "modelcontextprotocol.io",
    "docs.aws.amazon.com", "api.githubcopilot.com", "schemastore.org",
)

# Hosts that are known real third-party SaaS / hosted MCP integrations.
MCP_CONNECTOR_HOSTS = {
    "api.bitbucket.org", "api.box.com", "app.corridor.dev", "bitbucket.org",
    "gitlab.com", "slack.com",
}

CLOUD_AUTH_SUFFIXES = (
    "googleapis.com", "amazonaws.com", "api.aws", "aws.amazon.com", "azure.com",
    "microsoftonline.com", "microsoftonline.de", "microsoftonline.us",
    "microsoftonline.cn", "chinacloudapi.cn", "windows-ppe.net",
    "accounts.google.com", "cloud.google.com", "id.atlassian.com",
)

REGISTRIES = {
    "registry.npmjs.org", "pypi.org", "formulae.brew.sh",
}

TELEMETRY_CRASH_MARKERS = (
    "datadoghq.", "sentry.io", "bun.report", "featureflags.com",
    "telemetry.googleapis.com", "statsig", "amplitude.com", "posthog.com",
    "segment.io",
)

FIRST_PARTY_SUFFIXES = (
    "anthropic.com", "claude.ai", "claude.com", "claudemcpcontent.com",
    "claude.fedstart.com", "clau.de",
)

# Note: intentionally no leading \b because Bun packs strings adjacently
# (e.g. "abac3a64bwss://bridge.claudeusercontent.comapi.interface.feedback").
URL_RX = re.compile(
    r"(https?|wss?)://([a-zA-Z0-9](?:[a-zA-Z0-9-]{0,61}[a-zA-Z0-9])?(?:\.[a-zA-Z0-9](?:[a-zA-Z0-9-]{0,61}[a-zA-Z0-9])?)+)"
)
# Strip Bun string-concatenation tails glued onto a TLD (e.g. .comno, .comapi.interface.feedback).
GLUED_TLD_RX = re.compile(
    r"^([a-z0-9-]+(?:\.[a-z0-9-]+)*\.(?:com|org|net|io|ai|dev|sh|de|eu|us|gov|aws|fr|es|cn|co|me|ms|app|bot))(?:[a-z]{1,16}(?:\.[a-z0-9-]+)*)?$"
)

ENV_VAR_RX = re.compile(
    r"\b((?:ANTHROPIC|CLAUDE|CLAUDE_CODE|DISABLE|OTEL_EXPORTER)_[A-Z0-9_]{2,64})\b"
)
UPPER_ENV_CLEAN_RX = re.compile(r"^([A-Z][A-Z0-9_]{1,63}[A-Z0-9])$")

API_PATH_RX = re.compile(
    r"(/(?:v1|api|claudeai-rpc)/[a-zA-Z0-9_.:-]+(?:/[a-zA-Z0-9_.:-]+){0,5})"
)

SSE_EVENTS_KNOWN = (
    "message_start", "content_block_start", "content_block_delta",
    "content_block_stop", "message_delta", "message_stop", "ping", "error",
)

DELTA_TYPES_KNOWN = (
    "text_delta", "input_json_delta", "thinking_delta",
    "signature_delta", "citations_delta",
)

IDENTITY_PATTERNS = {
    "/etc/machine-id": re.compile(r"/etc/machine-id"),
    "/var/lib/dbus/machine-id": re.compile(r"/var/lib/dbus/machine-id"),
    "IOPlatformUUID": re.compile(r"\bIOPlatformUUID\b"),
    "wmic": re.compile(r"\bwmic\b"),
    "MachineGuid": re.compile(r"\bMachineGuid\b"),
    "Win32_ComputerSystemProduct": re.compile(r"\bWin32_ComputerSystemProduct\b"),
    "deviceId": re.compile(r"\bdeviceId\b"),
    "device_id": re.compile(r"\bdevice_id\b"),
    "machine_id": re.compile(r"\bmachine_id\b"),
    "install_id": re.compile(r"\binstall_id\b"),
    "accountUuid": re.compile(r"\baccountUuid\b"),
    "session_id": re.compile(r"\bsession_id\b"),
    "os.hostname": re.compile(r"\bos\.hostname\b"),
    "os.userInfo": re.compile(r"\bos\.userInfo\b"),
}

MODEL_RX = re.compile(
    r"\b(claude-(?:opus|sonnet|haiku|instant|[0-9])(?:-[a-z0-9]+){1,4})\b"
)

ANTHROPIC_VERSION_RX = re.compile(r"\b(202[3-9]-[01][0-9]-[0-3][0-9])\b")
OPENAI_DIALECT_RX = re.compile(r"/v1/chat/completions|\bOPENAI_BASE_URL\b|\bOPENAI_API_KEY\b")


def discover_binary() -> Path | None:
    for candidate in DEFAULT_BINARY_CANDIDATES:
        p = Path(candidate)
        if p.is_file():
            return p
    which = shutil.which("claude")
    if which:
        resolved = Path(which).resolve()
        if resolved.is_file():
            return resolved
    return None


def detect_version(binary: Path | None) -> str:
    exe = shutil.which("claude") or (str(binary) if binary else None)
    if exe:
        try:
            out = subprocess.check_output([exe, "--version"], text=True, stderr=subprocess.STDOUT, timeout=5)
            m = re.search(r"(\d+\.\d+\.\d+(?:[-+][A-Za-z0-9.]+)?)", out)
            if m:
                return m.group(1)
        except (OSError, subprocess.SubprocessError):
            pass
    return "unknown"


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        while chunk := fh.read(1024 * 1024):
            h.update(chunk)
    return h.hexdigest()


def iter_strings(strings_path: Path | None, binary_path: Path | None):
    """Yield lines from an existing strings dump or extract printable ASCII runs from binary."""
    if strings_path is not None:
        with strings_path.open("r", encoding="utf-8", errors="replace") as fh:
            for line in fh:
                yield line
        return
    if binary_path is None:
        raise ValueError("Provide either --strings or --binary (or have `claude` installed)")
    strings_bin = shutil.which("strings")
    if strings_bin:
        proc = subprocess.Popen(
            [strings_bin, "-n", "8", str(binary_path)],
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            text=True,
            encoding="utf-8",
            errors="replace",
        )
        assert proc.stdout is not None
        try:
            for line in proc.stdout:
                yield line
        finally:
            proc.wait()
        return
    # Pure-Python fallback when GNU strings(1) is unavailable.
    ascii_rx = re.compile(rb"[\x20-\x7e]{8,}")
    carry = b""
    with binary_path.open("rb") as fh:
        while chunk := fh.read(4 * 1024 * 1024):
            data = carry + chunk
            matches = list(ascii_rx.finditer(data))
            if matches and matches[-1].end() == len(data):
                carry = matches.pop().group(0)
            else:
                carry = b""
            for m in matches:
                yield m.group(0).decode("ascii") + "\n"
    if len(carry) >= 8:
        yield carry.decode("ascii") + "\n"


def normalize_host(raw: str) -> str | None:
    host = raw.strip().lower().rstrip(".")
    if not host or "." not in host:
        return None
    if host.endswith((".invalid", ".local", ".internal", ".example", ".example.com", ".example.org", ".example.net")):
        return None
    if host in IGNORED_HOSTS or host.startswith("example."):
        return None
    # Reject template placeholders like REGION-aiplatform-ENDPOINT or d-1234567890.awsapps.com
    if any(tok in host for tok in ("region-", "resource.", "1234567890", "0123-abcd", "vpce-")):
        return None
    tld = host.rsplit(".", 1)[-1]
    if tld not in KNOWN_TLDS or any(ch.isdigit() for ch in tld):
        m = GLUED_TLD_RX.match(host)
        if not m:
            return None
        host = m.group(1)
        tld = host.rsplit(".", 1)[-1]
        if tld not in KNOWN_TLDS or any(ch.isdigit() for ch in tld):
            return None
    # Re-check ignored suffixes after ungluing
    if host in IGNORED_HOSTS or host.endswith((".example.com", ".example.org", ".example.net", ".invalid")):
        return None
    # Reject single-letter or malformed labels like "-c" or "h99"
    labels = host.split(".")
    if len(labels) < 2 or any(not l or l.startswith("-") or l.endswith("-") for l in labels):
        return None
    if len(labels[-2]) < 2:
        return None
    return host


def host_matches_suffix(host: str, suffixes: tuple[str, ...]) -> bool:
    return any(host == s or host.endswith("." + s) for s in suffixes)


def categorize_host(scheme: str, host: str) -> str:
    if scheme in ("ws", "wss") or host.endswith(".claudeusercontent.com") or host == "bridge.claudeusercontent.com":
        return "bridge_realtime"
    if any(m in host for m in TELEMETRY_CRASH_MARKERS):
        return "telemetry_crash"
    if host.startswith("mcp.") or ".mcp.claude.com" in host or host in MCP_CONNECTOR_HOSTS:
        return "mcp_connectors"
    if host in REGISTRIES:
        return "registries"
    if host_matches_suffix(host, RUNTIME_CA_DOC_SUFFIXES):
        return "runtime_ca_docs"
    if host_matches_suffix(host, FIRST_PARTY_SUFFIXES):
        return "first_party"
    if host_matches_suffix(host, CLOUD_AUTH_SUFFIXES):
        return "cloud_auth"
    return "uncategorized"


def clean_api_path(raw: str) -> str | None:
    path = raw.rstrip("/.")
    if len(path) < 5 or len(path) > 72:
        return None
    if any(c in path for c in ("..", "//")):
        return None
    if path.startswith("/claudeai-rpc/"):
        return path
    if re.search(r"[a-z][A-Z]", path):
        return None
    return path


def extract_spec(
    lines,
    *,
    version: str,
    binary_path: Path | None = None,
) -> dict:
    host_schemes: dict[str, set[str]] = {}
    env_vars: set[str] = set()
    api_paths: set[str] = set()
    sse_events: set[str] = set()
    delta_types: set[str] = set()
    identity_sources: set[str] = set()
    models: set[str] = set()
    anthropic_versions: set[str] = set()
    openai_dialect_present = False
    line_count = 0

    for line in lines:
        line_count += 1
        for scheme, raw_host in URL_RX.findall(line):
            host = normalize_host(raw_host)
            if host:
                host_schemes.setdefault(host, set()).add(scheme.lower())

        for var in ENV_VAR_RX.findall(line):
            if UPPER_ENV_CLEAN_RX.match(var) and "__" not in var:
                env_vars.add(var)

        if "/v1/" in line or "/api/" in line or "/claudeai-rpc/" in line:
            for p in API_PATH_RX.findall(line):
                cleaned = clean_api_path(p)
                if cleaned:
                    api_paths.add(cleaned)

        for ev in SSE_EVENTS_KNOWN:
            if ev in line:
                sse_events.add(ev)
        for dt_name in DELTA_TYPES_KNOWN:
            if dt_name in line:
                delta_types.add(dt_name)

        if "anthropic-version" in line or "2023-06-01" in line:
            for v in ANTHROPIC_VERSION_RX.findall(line):
                anthropic_versions.add(v)

        if not openai_dialect_present and OPENAI_DIALECT_RX.search(line):
            openai_dialect_present = True

        for name, rx in IDENTITY_PATTERNS.items():
            if name not in identity_sources and rx.search(line):
                identity_sources.add(name)

        if "claude-" in line:
            for m in MODEL_RX.findall(line):
                if len(m) <= 36:
                    models.add(m)

    hosts_by_cat: dict[str, list[str]] = {
        "first_party": [],
        "bridge_realtime": [],
        "telemetry_crash": [],
        "mcp_connectors": [],
        "cloud_auth": [],
        "registries": [],
        "runtime_ca_docs": [],
        "uncategorized": [],
    }
    for host in sorted(host_schemes):
        schemes = host_schemes[host]
        preferred_scheme = "wss" if "wss" in schemes else ("ws" if "ws" in schemes else "https")
        cat = categorize_host(preferred_scheme, host)
        hosts_by_cat[cat].append(host)

    sorted_env = sorted(env_vars)
    base_url_overrides = sorted(
        v for v in sorted_env
        if v.endswith("_BASE_URL") or v.endswith("_URL") or v == "ANTHROPIC_UNIX_SOCKET"
    )
    kill_switches = sorted(
        v for v in sorted_env
        if v.startswith("DISABLE_") or v.startswith("CLAUDE_CODE_DISABLE_")
    )
    opt_ins = sorted(
        v for v in sorted_env
        if v.startswith("CLAUDE_CODE_ENABLE_") or v.startswith("OTEL_EXPORTER_")
    )

    inference_paths = sorted(
        p for p in api_paths
        if p.startswith("/v1/messages") or p in ("/v1/models", "/v1/files")
    )
    bridge_paths = sorted(
        p for p in api_paths
        if p.startswith("/v1/environments") or p.startswith("/v1/code/")
    )
    control_paths = sorted(
        p for p in api_paths
        if p.startswith("/api/event_logging")
        or p.startswith("/api/claude_")
        or p.startswith("/api/oauth/")
        or p.startswith("/claudeai-rpc/")
    )

    recommended_exports: dict[str, str] = {}
    for var in (
        "CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC",
        "DISABLE_TELEMETRY",
        "DISABLE_AUTOUPDATER",
        "CLAUDE_CODE_DISABLE_EXPERIMENTAL_BETAS",
        "CLAUDE_CODE_DISABLE_UNKNOWN_MODEL_WINDOW_ENFORCEMENT",
    ):
        if var in env_vars:
            recommended_exports[var] = "1"

    recommended_unsets = [
        var for var in ("CLAUDE_CODE_ENABLE_TELEMETRY",)
        if var in env_vars
    ]

    non_base_url_hosts = sorted(
        set(hosts_by_cat["bridge_realtime"])
        | set(hosts_by_cat["telemetry_crash"])
        | {h for h in hosts_by_cat["first_party"] if h != "api.anthropic.com"}
    )

    binary_meta: dict[str, object] = {
        "version": version,
        "path": str(binary_path) if binary_path else None,
        "sha256": sha256_file(binary_path) if (binary_path and binary_path.is_file()) else None,
        "size_bytes": binary_path.stat().st_size if (binary_path and binary_path.is_file()) else None,
        "strings_lines": line_count,
    }

    return {
        "schema_version": SCHEMA_VERSION,
        "binary": binary_meta,
        "hosts": hosts_by_cat,
        "env_vars": {
            "base_url_overrides": base_url_overrides,
            "kill_switches": kill_switches,
            "opt_ins": opt_ins,
            "all_count": len(sorted_env),
            "all": sorted_env,
        },
        "api_paths": {
            "inference": inference_paths,
            "bridge_sessions": bridge_paths,
            "first_party_control": control_paths,
        },
        "protocol": {
            "anthropic_versions": sorted(anthropic_versions),
            "sse_events": sorted(sse_events),
            "delta_types": sorted(delta_types),
            "openai_dialect_present": openai_dialect_present,
        },
        "identity_sources": sorted(identity_sources),
        "models": sorted(models),
        "harness_recommendations": {
            "required_exports": recommended_exports,
            "required_unsets": recommended_unsets,
            "non_base_url_hosts": non_base_url_hosts,
        },
    }


def render_spec_md(spec: dict) -> str:
    b = spec["binary"]
    h = spec["hosts"]
    e = spec["env_vars"]
    a = spec["api_paths"]
    p = spec["protocol"]
    r = spec["harness_recommendations"]

    def bullets(items: list[str], empty: str = "_none_") -> str:
        return "\n".join(f"- `{x}`" for x in items) if items else empty

    lines = [
        f"# Claude Code Build Spec — `{b['version']}`",
        "",
        "Generated automatically by `scripts/extract_spec.py`.",
        "",
        "## Binary Metadata",
        f"- **Version**: `{b['version']}`",
        f"- **SHA-256**: `{b['sha256'] or 'n/a'}`",
        f"- **Size (bytes)**: `{b['size_bytes'] if b['size_bytes'] is not None else 'n/a'}`",
        f"- **Extracted strings lines**: `{b['strings_lines']}`",
        "",
        "## Harness Recommendations",
        "### Exports",
        *(f"- `export {k}=\"{v}\"`" for k, v in r["required_exports"].items()),
        "",
        "### Unsets",
        *(f"- `unset {k}`" for k in r["required_unsets"]),
        "",
        "### Non-`ANTHROPIC_BASE_URL` Hosts (Air-Gap Blocklist Candidates)",
        bullets(r["non_base_url_hosts"]),
        "",
        "## Hosts by Category",
        "### Bridge / Realtime (WebSocket)",
        bullets(h["bridge_realtime"]),
        "",
        "### First-Party (Anthropic / Claude)",
        bullets(h["first_party"]),
        "",
        "### Telemetry & Crash Reporting",
        bullets(h["telemetry_crash"]),
        "",
        "### Hosted MCP Connectors",
        bullets(h["mcp_connectors"]),
        "",
        "### Cloud / Enterprise Auth Backends",
        bullets(h["cloud_auth"]),
        "",
        "### Package Registries",
        bullets(h["registries"]),
        "",
        "### Uncategorized (Review Required)",
        bullets(h["uncategorized"]),
        "",
        "## Protocol & API Surface",
        f"- **OpenAI dialect present**: `{p['openai_dialect_present']}`",
        f"- **Anthropic API versions**: {', '.join(f'`{v}`' for v in p['anthropic_versions']) or '_none_'}",
        f"- **SSE events**: {', '.join(f'`{v}`' for v in p['sse_events']) or '_none_'}",
        f"- **SSE delta types**: {', '.join(f'`{v}`' for v in p['delta_types']) or '_none_'}",
        "",
        "### Inference Paths",
        bullets(a["inference"]),
        "",
        "### Bridge / Session Paths",
        bullets(a["bridge_sessions"]),
        "",
        "### First-Party Control / Telemetry Paths",
        bullets(a["first_party_control"]),
        "",
        "## Environment Switches",
        f"Total detected (`ANTHROPIC_*`, `CLAUDE_*`, `DISABLE_*`, `OTEL_EXPORTER_*`): **{e['all_count']}**",
        "",
        "### Base URL Overrides",
        bullets(e["base_url_overrides"]),
        "",
        "### Kill Switches (`DISABLE_*` / `CLAUDE_CODE_DISABLE_*`)",
        bullets(e["kill_switches"]),
        "",
        "### Opt-Ins / Telemetry (`CLAUDE_CODE_ENABLE_*` / `OTEL_EXPORTER_*`)",
        bullets(e["opt_ins"]),
        "",
        "## Identity Sources",
        bullets(spec["identity_sources"]),
        "",
        "## Recognized Model Strings",
        bullets(spec["models"]),
        "",
    ]
    return "\n".join(lines)


def render_blocklist(spec: dict) -> str:
    b = spec["binary"]
    hosts = spec["harness_recommendations"]["non_base_url_hosts"]
    header = [
        f"# Air-gap hosts blocklist for Claude Code {b['version']}",
        "# Generated by scripts/extract_spec.py — use with /etc/hosts or container --add-host.",
        "# Covers hosts NOT redirected by ANTHROPIC_BASE_URL (bridge, telemetry, non-API first-party).",
        "",
    ]
    return "\n".join(header + [f"0.0.0.0 {h}" for h in hosts] + [""])


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--binary", type=Path, default=None, help="Path to Claude Code binary")
    parser.add_argument("--strings", type=Path, default=None, help="Existing strings.txt to reuse")
    parser.add_argument("--version", default=None, help="Override detected Claude Code version")
    parser.add_argument("--out-dir", type=Path, default=Path("builds"), help="Base output directory")
    args = parser.parse_args(argv)

    binary = args.binary if args.binary is not None else discover_binary()
    version = args.version or detect_version(binary)

    spec = extract_spec(
        iter_strings(args.strings, binary),
        version=version,
        binary_path=binary,
    )

    dest = args.out_dir / version
    dest.mkdir(parents=True, exist_ok=True)
    (dest / "spec.json").write_text(json.dumps(spec, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    (dest / "SPEC.md").write_text(render_spec_md(spec), encoding="utf-8")
    (dest / "hosts.blocklist").write_text(render_blocklist(spec), encoding="utf-8")

    print(
        f"Wrote build spec for {version} -> {dest} "
        f"(strings={spec['binary']['strings_lines']}, "
        f"kill_switches={len(spec['env_vars']['kill_switches'])}, "
        f"bridge_hosts={len(spec['hosts']['bridge_realtime'])}, "
        f"uncategorized_hosts={len(spec['hosts']['uncategorized'])})"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
