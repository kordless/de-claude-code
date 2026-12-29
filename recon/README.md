# Recon Artifacts (`recon/`)

Raw static-analysis dumps and extraction scripts from the reverse-engineering passes on the **Claude Code `2.1.357`** Linux binary.

## Provenance

- **Target binary**: `/usr/local/share/npm-global/lib/node_modules/@anthropic-ai/claude-code/bin/claude.exe`
- **Format**: 326 MB Bun single-file Linux ELF (`326,443,696` bytes)
- **SHA-256**: `13a0a73b1ffac5dd027d6ae91715fe2d23f5c64d6a48ddf70b7012f9ece5dc62`
- **Base extraction**: One `strings -n 8` pass producing [`strings.txt`](strings.txt) (`406,715` lines, ~19 MB). Every `00–35_*.txt` file below was derived from `strings.txt` (plus one filesystem check for `10_bin_files.txt`).

> **Note**: For ongoing tracking across future Claude Code releases, use the structured build-spec pipeline in [`../scripts/extract_spec.py`](../scripts/extract_spec.py) and [`../builds/`](../builds/) rather than re-running these exploratory passes. These files are preserved as auditable static evidence backing [`../FINDINGS.md`](../FINDINGS.md).

---

## Pass 1 — Broad Surface Discovery ([`recon.sh`](recon.sh))

First-pass `strings` + `grep` sweep mapping environment variables, hosts, API routes, telemetry hooks, security/VM checks, kill switches, and built-in tools.

| File | Purpose |
| --- | --- |
| `strings.txt` | Complete `strings -n 8` dump of the `2.1.357` binary (`406,715` lines). Input to all downstream passes. |
| `00_stats.txt` | Line count of `strings.txt` and `ls -la` metadata for the target binary. |
| `01_envvars.txt` | Frequency-ranked `ANTHROPIC_*` and `CLAUDE_*` environment variable identifiers. |
| `02_hosts_raw.txt` | Raw `http(s)://` host matches before filtering docs/schemas/placeholders. |
| `02_hosts.txt` | Filtered external host list (drops `docs`, `github`, `w3.org`, `schema`, `localhost`, `example`, etc.). |
| `03_apipaths.txt` | Top 80 frequency-ranked `/v1/...` API path literals. |
| `04_telemetry.txt` | Lines matching telemetry/analytics/metrics/Statsig/Sentry/Datadog/OTLP/beacon terms (capped at 120). |
| `05_device.txt` | Lines matching device/machine/hardware ID, fingerprint, hostname, or username terms (capped at 120). |
| `06_netprobe.txt` | Proxy and TLS/certificate-pinning references (`HTTPS_PROXY`, `NO_PROXY`, proxy client checks). |
| `07_exec.txt` | Debugger, `ptrace`, `LD_PRELOAD`, `/proc/self/maps`, and injection-detection references. |
| `08_security.txt` | Host security posture strings (BitLocker, Secure Boot, SELinux, AppArmor, Defender, firewall). |
| `09_vm.txt` | Virtualization and container detection strings (Docker, KVM, QEMU, VMware, VirtualBox, `/.dockerenv`). |
| `10_bins.txt` | Embedded `*.bin` filename references found inside the binary. |
| `10_bin_files.txt` | Filesystem scan (`find / -xdev -name '*.bin' -size +64k`) from the container where Pass 1 ran. |
| `11_killswitch.txt` | Frequency-ranked `DISABLE_*` and `CLAUDE_CODE_*` opt-out / feature-gate variables. |
| `12_tools.txt` | Frequency counts of quoted built-in tool names (`Bash`, `Read`, `Write`, `Edit`, `Glob`, `Grep`, etc.). |

---

## Pass 2 — Telemetry, First-Party & Model Narrowing ([`recon2.sh`](recon2.sh))

Focused follow-up pass isolating telemetry event catalogs, Datadog intake hosts, Chrome bridge URLs, privacy consent flows, first-party Anthropic domains, and model IDs.

| File | Purpose |
| --- | --- |
| `20_events.txt` | Unique double-quoted `snake_case` event identifier candidates. |
| `20_count.txt` | Line counts for `20_events.txt` and `21_tengu.txt`. |
| `21_tengu.txt` | Raw `tengu_*` telemetry event prefix matches (many concatenated due to Bun's packed JS string table). |
| `22_datadog.txt` | Lines referencing `datadoghq`, `http-intake`, or `browser-intake` endpoints. |
| `23_chrome_bridge.txt` | `chrome_bridge_*` symbols and `https://clau.de...` shortlink/bridge URLs. |
| `24_consent.txt` | Privacy consent and opt-out strings (capped at 40). |
| `25_firstparty.txt` | First-party `https://*.claude.*` and `https://api.anthropic.com...` endpoint URLs. |
| `26_models.txt` | `claude-*` model identifier strings found in the binary. |
| `27_ids.txt` | Narrow quoted camelCase device/machine ID check (empty — superseded by `30_ids.txt`). |

---

## Pass 3 — Additive Deep-Dive ([`recon3.py`](recon3.py))

Python stdlib pass reading `strings.txt` to inspect context around kill switches, Remote Control / bridge WebSockets, Datadog error tracking, OTLP/Sentry event logging, and broadened OS identity sources.

| File | Purpose |
| --- | --- |
| `30_ids.txt` | Broadened machine/device/OS identity surface (`/etc/machine-id`, `/var/lib/dbus/machine-id`, `IOPlatformUUID`, `wmic`; confirms no `MachineGuid` or `os.hostname()`/`os.userInfo()` literals). |
| `31_tengu_clean.txt` | Attempted boundary de-gluing of `tengu_*` events from Bun's packed string table (5,366 candidates; still partially glued because Bun omits delimiters `strings` sees). |
| `32_killswitch_map.txt` | Every `DISABLE_*`, `CLAUDE_CODE_DISABLE_*`, and `CLAUDE_CODE_ENABLE_*` variable with surrounding context and telemetry-adjacency counts. Source of `CLAUDE_CODE_DISABLE_UNKNOWN_MODEL_WINDOW_ENFORCEMENT=1` and `unset CLAUDE_CODE_ENABLE_TELEMETRY`. |
| `33_bridge.txt` | Context around Remote Control / bridge / cloud-session endpoints (`/v1/environments/bridge`, `/v1/code/sessions`, `ANTHROPIC_BASE_URL`). Source of the hardcoded `wss://bridge.claudeusercontent.com` finding. |
| `34_datadog_ctx.txt` | Context for Datadog strings, confirming they belong to Claude Code's own crash/error-tracking SDK (`dd-error-tracking`) rather than user analytics. |
| `35_eventlogging.txt` | Context for `/api/event_logging`, Statsig, OpenTelemetry (`OTEL_EXPORTER_OTLP_*`), Sentry (`*.ingest.us.sentry.io`), and the outbound env-scrub regex. |
