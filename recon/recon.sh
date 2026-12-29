#!/bin/bash
# Harness recon — writes results to /workspace/hn/re/ so Ghost can read them from the host
set -u
BIN=/usr/local/share/npm-global/lib/node_modules/@anthropic-ai/claude-code/bin/claude.exe
OUT=/workspace/hn/re
mkdir -p "$OUT"

echo "[*] dumping strings (one pass, reused for all greps)..."
strings -n 8 "$BIN" > "$OUT/strings.txt"
wc -l "$OUT/strings.txt" > "$OUT/00_stats.txt"
ls -la "$BIN" >> "$OUT/00_stats.txt"

echo "[*] env var surface..."
grep -oE '\b(ANTHROPIC|CLAUDE)_[A-Z0-9_]{3,}\b' "$OUT/strings.txt" | sort | uniq -c | sort -rn > "$OUT/01_envvars.txt"

echo "[*] endpoints..."
grep -oE 'https?://[a-zA-Z0-9.-]+' "$OUT/strings.txt" | sort -u > "$OUT/02_hosts_raw.txt"
grep -viE 'docs|github|schema|w3\.org|xml|example|localhost|mozilla|wikipedia|json-schema|opensource|spdx|unicode' \
  "$OUT/02_hosts_raw.txt" > "$OUT/02_hosts.txt"

echo "[*] api paths..."
grep -oE '/v1/[a-z0-9_/-]{3,40}' "$OUT/strings.txt" | sort | uniq -c | sort -rn | head -80 > "$OUT/03_apipaths.txt"

echo "[*] telemetry terms..."
grep -iE 'telemetry|analytics|/metrics|statsig|amplitude|segment\.io|sentry|datadog|posthog|otlp|beacon|track\(' \
  "$OUT/strings.txt" | sort -u | head -120 > "$OUT/04_telemetry.txt"

echo "[*] device/fingerprint terms..."
grep -iE 'machineguid|machine_id|device_id|deviceId|fingerprint|hwid|hardware_id|os_version|hostname|username' \
  "$OUT/strings.txt" | sort -u | head -120 > "$OUT/05_device.txt"

echo "[*] network/proxy probes..."
grep -iE 'clash|sing-box|singbox|v2ray|shadowsocks|proxy_url|HTTPS_PROXY|NO_PROXY|tls.?pin|certificate.?pin' \
  "$OUT/strings.txt" | sort -u | head -80 > "$OUT/06_netprobe.txt"

echo "[*] exec/injection detection..."
grep -iE 'ptrace|LD_PRELOAD|/proc/self/maps|debugger|inject|hook_|frida|gdb|lldb' \
  "$OUT/strings.txt" | sort -u | head -80 > "$OUT/07_exec.txt"

echo "[*] security posture checks..."
grep -iE 'bitlocker|secure.?boot|selinux|apparmor|defender|firewall|code.?integrity|test.?signing' \
  "$OUT/strings.txt" | sort -u | head -80 > "$OUT/08_security.txt"

echo "[*] vm/container detection..."
grep -iE 'vmware|virtualbox|qemu|parallels|hypervisor|xen|docker|lxc|kvm|/\.dockerenv|container' \
  "$OUT/strings.txt" | sort -u | head -80 > "$OUT/09_vm.txt"

echo "[*] encrypted blob hunt..."
grep -oE '[a-zA-Z0-9_-]{4,40}\.bin\b' "$OUT/strings.txt" | sort -u | head -40 > "$OUT/10_bins.txt"
find / -xdev -name '*.bin' -size +64k -not -path '/proc/*' -not -path '/sys/*' 2>/dev/null \
  | xargs -r ls -la 2>/dev/null | head -40 > "$OUT/10_bin_files.txt"

echo "[*] opt-out / kill switch surface..."
grep -oE '\b(DISABLE|CLAUDE_CODE)_[A-Z0-9_]{4,}\b' "$OUT/strings.txt" | sort | uniq -c | sort -rn > "$OUT/11_killswitch.txt"

echo "[*] tool names..."
grep -oE '"(Bash|Read|Write|Edit|Glob|Grep|WebFetch|WebSearch|Task|TodoWrite|NotebookEdit)"' "$OUT/strings.txt" \
  | sort | uniq -c | sort -rn > "$OUT/12_tools.txt"

echo "[+] done -> $OUT"
ls -la "$OUT"
