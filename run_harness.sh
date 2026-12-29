#!/usr/bin/env bash
set -euo pipefail

port="${SHIM_PORT:-8790}"
if ! [[ "$port" =~ ^[0-9]{1,5}$ ]] || (( 10#$port < 1 || 10#$port > 65535 )); then
    echo 'SHIM_PORT must be in 1..65535' >&2
    exit 2
fi

export ANTHROPIC_BASE_URL="http://127.0.0.1:$port"
export ANTHROPIC_AUTH_TOKEN="ollama"
export ANTHROPIC_API_KEY=""
export CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC="1"
export DISABLE_TELEMETRY="1"
export DISABLE_AUTOUPDATER="1"
export CLAUDE_CODE_DISABLE_EXPERIMENTAL_BETAS="1"
export CLAUDE_CODE_DISABLE_UNKNOWN_MODEL_WINDOW_ENFORCEMENT="1"
unset CLAUDE_CODE_ENABLE_TELEMETRY

exec claude "$@"
