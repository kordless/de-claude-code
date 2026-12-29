#!/usr/bin/env python3
"""Additive recon pass #3 — reads strings.txt, writes ONLY new 3x_* files.

Nothing existing is edited or overwritten. Outputs:
  30_ids.txt           machine/device/install identity surface (broadened regexes)
  31_tengu_clean.txt   tengu_* events, de-glued (Bun packs the JS string table,
                       so strings(1) concatenates adjacent literals)
  32_killswitch_map.txt  every DISABLE_*/CLAUDE_CODE_* var with grep context
  33_bridge.txt        remote-control / bridge / sessions surface + context
  34_datadog_ctx.txt   datadog/1p telemetry intake context
  35_eventlogging.txt  /api/event_logging + statsig/otel exporter context
"""
import os, re, sys

OUT = os.path.dirname(os.path.abspath(__file__))
S = os.path.join(OUT, "strings.txt")

# ---------------------------------------------------------------- 30_ids
# 27_ids.txt was empty because it demanded quoted camelCase ending in
# Id/Guid/Key. Widen to snake_case, dotted props, and registry/wmi sources.
id_pats = [
    r'"[a-zA-Z_]*(?:device|machine|install|hardware|host|user)[a-zA-Z_]*(?:_?[Ii]d|_?[Gg]uid|_?[Uu]uid|_?[Hh]ash|_?[Kk]ey)"',
    r'\b(?:machineGuid|machineId|deviceId|installId|installationId|hardwareId|hostId|userId|distinctId|distinct_id|anonymousId|device_id|machine_id|install_id|hardware_id|host_id|user_id|session_id|organization_uuid|userID|accountUuid)\b',
    r'\b(?:MachineGuid|MachineId|MachineName)\b',
    r'SOFTWARE\\Microsoft\\Cryptography',
    r'/etc/machine-id', r'/var/lib/dbus/machine-id',
    r'\b(?:wmic|Get-WmiObject|Win32_ComputerSystemProduct|Win32_OperatingSystem|ioreg|IOPlatformUUID|dmidecode)\b',
    r'\bos\.(?:hostname|userInfo|platform|release|arch|cpus|totalmem|networkInterfaces|homedir|type)\b',
    r'\bprocess\.env\.(?:USERNAME|USER|LOGNAME|HOSTNAME|COMPUTERNAME)\b',
]
with open(os.path.join(OUT, "30_ids.txt"), "w", encoding="utf-8") as fh:
    for pat in id_pats:
        rx = re.compile(pat)
        hits = set()
        with open(S, encoding="utf-8", errors="replace") as sf:
            for line in sf:
                for m in rx.findall(line):
                    hits.add(m if isinstance(m, str) else m[0])
        fh.write(f"=== /{pat}/  ({len(hits)} unique)\n")
        for h in sorted(hits)[:60]:
            fh.write(f"  {h}\n")
        fh.write("\n")

# ------------------------------------------------------- 31_tengu_clean
# Prefer exact double-quoted literals; fall back to boundary-de-glued bare
# tokens. A tengu event never contains an uppercase letter, so any uppercase
# char or a non-tengu suffix marks the glue point.
quoted = re.compile(r'"(tengu_[a-z0-9_]+)"')
bare = re.compile(r'tengu_[a-z0-9_]+')
events = {}
with open(S, encoding="utf-8", errors="replace") as sf:
    for line in sf:
        for m in quoted.findall(line):
            events[m] = events.get(m, 0) + 1
        # de-glue: split a run wherever a new "tengu_" begins
        for tok in bare.findall(line):
            parts = tok.split("tengu_")
            for p in parts:
                if not p:
                    continue
                cand = "tengu_" + p
                # trim glued non-event suffix: events are snake_case words;
                # cut at the first segment that stops looking like an event
                # word by keeping only the longest prefix seen quoted OR
                # that ends at a natural boundary.
                events.setdefault(cand, events.get(cand, 0))

# Second pass: keep a bare token only if some other line quotes a prefix of
# it, or it is itself quoted. Otherwise strip to the shortest form that
# appears quoted elsewhere.
quoted_set = {e for e, c in events.items() if c > 0}
clean = set(quoted_set)
for e, c in events.items():
    if c > 0:
        continue
    if e in quoted_set:
        continue
    # find longest quoted prefix at a word boundary
    best = None
    for q in quoted_set:
        if e.startswith(q) and (len(e) == len(q) or e[len(q)] == "_"):
            if best is None or len(q) > len(best):
                best = q
    clean.add(best if best else e)

with open(os.path.join(OUT, "31_tengu_clean.txt"), "w", encoding="utf-8") as fh:
    fh.write(f"# quoted_literals={len(quoted_set)} total_candidates={len(events)} kept={len(clean)}\n")
    for e in sorted(clean):
        fh.write(e + "\n")

# --------------------------------------------------- 32_killswitch_map
# For each kill-switch-ish var, show surrounding line context (truncated).
keys = re.compile(r'\b(?:DISABLE_[A-Z0-9_]+|CLAUDE_CODE_DISABLE_[A-Z0-9_]+|CLAUDE_CODE_ENABLE_[A-Z0-9_]+)\b')
telemetry_terms = re.compile(r'telemetry|tengu|event_logging|statsig|datadog|otlp|otel|analytics|metrics|sentry|amplitude|posthog|bootstrap|nonessential', re.I)
vars_seen = {}
with open(S, encoding="utf-8", errors="replace") as sf:
    for line in sf:
        for m in keys.findall(line):
            vars_seen.setdefault(m, []).append(line.rstrip("\n"))
with open(os.path.join(OUT, "32_killswitch_map.txt"), "w", encoding="utf-8") as fh:
    for v in sorted(vars_seen):
        lines = vars_seen[v]
        tele = [l for l in lines if telemetry_terms.search(l)]
        fh.write(f"\n### {v}  ({len(lines)} lines, {len(tele)} telemetry-adjacent)\n")
        shown = tele[:6] if tele else lines[:3]
        for l in shown:
            fh.write("  " + l[:400] + "\n")

# ------------------------------------------------------------ 33_bridge
bridge_rx = re.compile(r'/v1/environments/bridge|/v1/code/sessions|mcp-proxy\.anthropic\.com|claudeai-rpc|BuddyService|ANTHROPIC_BASE_URL', re.I)
with open(S, encoding="utf-8", errors="replace") as sf, \
     open(os.path.join(OUT, "33_bridge.txt"), "w", encoding="utf-8") as fh:
    for i, line in enumerate(sf, 1):
        if bridge_rx.search(line):
            fh.write(f"L{i}: {line[:600]}")

# --------------------------------------------------- 34/35 telemetry ctx
def ctx_dump(rx, dest, cap=200):
    n = 0
    with open(S, encoding="utf-8", errors="replace") as sf, \
         open(os.path.join(OUT, dest), "w", encoding="utf-8") as fh:
        for i, line in enumerate(sf, 1):
            if rx.search(line):
                fh.write(f"L{i}: {line[:600]}")
                n += 1
                if n >= cap:
                    return

ctx_dump(re.compile(r'datadoghq|http-intake|browser-intake|DD-|DATADOG', re.I), "34_datadog_ctx.txt")
ctx_dump(re.compile(r'/api/event_logging|statsig|otlp|otel-exporter|OTEL_EXPORTER|sentry\.io|amplitude|posthog', re.I), "35_eventlogging.txt")

print("done -> 30_ids 31_tengu_clean 32_killswitch_map 33_bridge 34_datadog_ctx 35_eventlogging")
