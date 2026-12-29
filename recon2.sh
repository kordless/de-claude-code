#!/bin/bash
set -u
S=/workspace/hn/re/strings.txt
OUT=/workspace/hn/re

# telemetry event names — the double-quoted snake_case identifiers
grep -oE '"[a-z][a-z0-9]{2,}(_[a-z0-9]{2,}){1,4}"' "$S" \
  | tr -d '"' | sort -u > "$OUT/20_events.txt"
wc -l < "$OUT/20_events.txt" > "$OUT/20_count.txt"

# tengu_* is Claude Code's telemetry prefix
grep -oE 'tengu_[a-z0-9_]+' "$S" | sort -u > "$OUT/21_tengu.txt"
wc -l < "$OUT/21_tengu.txt" >> "$OUT/20_count.txt"

# datadog endpoints
grep -iE 'datadoghq|http-intake|browser-intake' "$S" | sort -u > "$OUT/22_datadog.txt"

# chrome bridge surface
grep -oE 'chrome_bridge_[a-z_]+' "$S" | sort -u > "$OUT/23_chrome_bridge.txt"
grep -oE 'https?://clau\.de[^"'"'"' ]*' "$S" | sort -u >> "$OUT/23_chrome_bridge.txt"

# privacy / consent endpoints
grep -iE 'privacy.consent|privacy_consents|opt_out|opt-out|consent' "$S" | sort -u | head -40 > "$OUT/24_consent.txt"

# the actual first-party API hosts only
grep -oE 'https://(api|api-staging|platform|downloads|claude|code)\.[a-z.]*claude[a-z.]*' "$S" | sort -u > "$OUT/25_firstparty.txt"
grep -oE 'https://api\.anthropic\.com[^"'"'"' ]*' "$S" | sort -u >> "$OUT/25_firstparty.txt"

# models
grep -oE 'claude-[a-z0-9.-]{3,30}' "$S" | sort -u > "$OUT/26_models.txt"

# how it identifies the machine — precise terms only
grep -oE '"[a-zA-Z]*(device|machine|install|hardware)[a-zA-Z]*(Id|ID|_id|Guid|Key)"' "$S" \
  | sort -u > "$OUT/27_ids.txt"

echo done
wc -l "$OUT"/2*.txt "$OUT"/27_ids.txt 2>/dev/null
