# Claude Code Harness Reverse-Engineering Findings & Local Ollama Shim

All findings below are verified against the extracted artifacts in `/workspace/hn/re/` from the 326 MB Bun single-file Linux ELF binary (`/usr/local/share/npm-global/lib/node_modules/@anthropic-ai/claude-code/bin/claude.exe`, `strings.txt` = 406,715 lines).

---

## 1. Confirmed Anthropic API Base URLs & Override Variables

### First-Party API Base URLs
Verified in `02_hosts.txt`, `25_firstparty.txt`, and `strings.txt`:

| Role | Confirmed Base URL | Evidence |
|---|---|---|
| Primary Production API (inference + first-party RPC/telemetry) | `https://api.anthropic.com` | `02_hosts.txt`, `25_firstparty.txt`, `strings.txt` L235601, L244476 |
| Staging API | `https://api-staging.anthropic.com` | `02_hosts.txt`, `strings.txt` L236026 |
| Console / OAuth / Billing / MCP Authorize | `https://platform.claude.com` | `02_hosts.txt`, `25_firstparty.txt` |
| Public Update / Binary Downloads CDN | `https://downloads.claude.ai` (also `releases.claude.com`) | `02_hosts.txt`, `25_firstparty.txt`, `strings.txt` L244476, L246826 |
| Docs / Web Portal | `https://code.claude.com`, `https://claude.ai`, `https://claude.com` | `02_hosts.txt`, `25_firstparty.txt` |
| Hosted MCP Proxy | `https://mcp-proxy.anthropic.com` | `02_hosts.txt`, `25_firstparty.txt` |

Non-inference paths confirmed on `https://api.anthropic.com` (`25_firstparty.txt`, `03_apipaths.txt`, `strings.txt`):
- `POST /api/event_logging/v2/batch` — first-party telemetry batch intake
- `/api/claude_cli/bootstrap` — startup bootstrap configuration (skipped when `CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC=1`)
- `/api/claude_code/policy_limits`, `/api/claude_code/settings`, `/api/claude_code_penguin_mode` — org policy & fast-mode status
- `/api/oauth/claude_cli/create_api_key`, `/api/oauth/claude_cli/roles`, `/api/oauth/cri` — OAuth/CLI key flows
- `/api/web/domain_info?domain=...` — domain check
- `/claudeai-rpc/anthropic.claudeai.buddy.v1.BuddyService/React` — Buddy RPC
- `/v1/environments/bridge`, `/v1/code/sessions`, `/v1/code/sessions/watch` — Remote Control / bridge endpoints

### Base URL Override Environment Variables
Verified in `01_envvars.txt` and `strings.txt`:

- **`ANTHROPIC_BASE_URL`** — **Confirmed primary override** (38 matches in `01_envvars.txt`; `strings.txt` L231176, L235601, L242276, L242651, L247026, L247401). Redirects first-party Messages API requests away from `https://api.anthropic.com`.
  - Side effects confirmed in `strings.txt` when set to a non-Anthropic host:
    - Disables Message Threads (`[tether] ANTHROPIC_BASE_URL names a host other than the Anthropic API. Message Threads stays off... Each request sends the whole conversation.` — L242651).
    - Skips remote managed settings and org Chrome policy fetches (`L247401`, `L248476`) and does not send the API key to Anthropic remote-settings endpoints (`L239851`).
- **`ANTHROPIC_API_URL`** — **Not present** (`0` occurrences across all 406,715 lines of `strings.txt`).
- **Provider-specific & runner `*_BASE_URL` overrides** (`01_envvars.txt`, `strings.txt` L231176, L242351, L243301, L247451, L258501):
  - `ANTHROPIC_FOUNDRY_BASE_URL` — Azure AI Foundry override (`<value>/v1/messages` instead of `https://<resource>.services.ai.azure.com/anthropic/v1/messages`)
  - `ANTHROPIC_BEDROCK_BASE_URL` — Amazon Bedrock gateway override
  - `ANTHROPIC_BEDROCK_MANTLE_BASE_URL` — Bedrock Mantle SDK `baseURL` override
  - `ANTHROPIC_AWS_BASE_URL` — Claude Platform on AWS SDK `baseURL` override
  - `CLAUDE_RUNNER_API_BASE_URL` — self-hosted runner API base URL
- **Related URL/transport overrides** (`01_envvars.txt`, `strings.txt`):
  - `ANTHROPIC_UNIX_SOCKET`, `CLAUDE_CODE_CUSTOM_OAUTH_URL`, `CLAUDE_CODE_CLIENT_DATA_URL`, `CLAUDE_CODE_MODEL_CATALOG_URL`, and SDK constructor `baseURL` / profile `base_url`.

---

## 2. Messages Endpoint Protocol Shape, Dialect & Streaming

### Protocol Dialect: Native Anthropic Messages API Only
- **Confirmed:** The harness speaks **only the native Anthropic Messages API** via the bundled Anthropic JavaScript/TypeScript SDK (`Anthropic/JS`, `strings.txt` L242701), plus cloud-provider Anthropic transports (Bedrock, Vertex, Foundry).
- **No OpenAI-compatible dialect exists on any code path.** Searches across all 406,715 lines of `strings.txt` for `chat/completions`, `/v1/chat`, `api.openai.com`, `OPENAI_BASE_URL`, and `OPENAI_API_KEY` returned **0 matches**. The 12 case-insensitive matches of `openai` in `strings.txt` are exclusively secret-scanner patterns (`openai-api-key`, `openai-legacy-api-key`), tokenizer warnings (`Do not use tiktoken`), Azure domain validation regexes, model name lists, and config-import guidance (`~/.codex/`).

### Request Shape
- **Endpoints:**
  - `POST /v1/messages` (and `POST /v1/messages?beta=true` when beta features are enabled — `strings.txt` L237551, L242701; `03_apipaths.txt`)
  - `POST /v1/messages/count_tokens` (and `?beta=true` — `strings.txt` L239551, L240751, L245726)
- **Headers:**
  - `x-api-key` (populated from `ANTHROPIC_API_KEY`; alternatively `Authorization: Bearer <token>` when using `ANTHROPIC_AUTH_TOKEN` or OAuth — `strings.txt` L242701, L246801, L252001)
  - `anthropic-version` (e.g., `2023-06-01`, with `2026-10-21` referenced in embedded SDK docs — `strings.txt` L231201, L236026, L252001)
  - `anthropic-beta` (comma-separated beta flags; suppressed by `CLAUDE_CODE_DISABLE_EXPERIMENTAL_BETAS=1` — `strings.txt` L235601, L242276, L250276)
  - `content-type: application/json` (optional gzip body compression if `CLAUDE_CODE_GZIP_REQUEST_BODIES` is enabled — `11_killswitch.txt`, `strings.txt` L242701)
- **JSON Request Body:**
  - `model` (string), `max_tokens` (int), `messages` (array of `{role, content}` where `content` is either a string or an array of polymorphic content blocks: `text`, `image`, `document`, `tool_use`, `tool_result`, `thinking`, `redacted_thinking`, `tool_reference`), `system` (string or array of `{type: "text", text, cache_control?}` blocks), `stream` (bool), plus optional `tools`, `tool_choice`, `temperature`, `top_p`, `top_k`, `stop_sequences`, `thinking`, `output_config`, `cache_control`, `metadata`.

### Streaming Format: Confirmed SSE
- **Confirmed Server-Sent Events (SSE)** with `Content-Type: text/event-stream; charset=utf-8` (`strings.txt` L247451, L248151).
- Standard Anthropic SSE event sequence verified in `strings.txt` (L242651, L247451, L382826, L384976, L387126–L387175):
  1. `event: message_start`
  2. `event: content_block_start`
  3. `event: content_block_delta` (delta types: `text_delta`, `input_json_delta`, `thinking_delta`, `signature_delta`, `citations_delta`)
  4. `event: content_block_stop`
  5. `event: message_delta` (carries `stop_reason`, `stop_sequence`, and `usage.output_tokens`)
  6. `event: message_stop`
  - Error event: `event: error` (`strings.txt` L247451).
- A non-streaming JSON fallback path also exists (`tengu_streaming_fallback_to_non_streaming`, `cli_nonstreaming_fallback_error` — `strings.txt` L248826).

---

## 3. Nonessential-Traffic & External Hosts (`02_hosts.txt`, Filtered to Real Domains Only)

Filtered from `/workspace/hn/re/02_hosts.txt` by removing malformed string-extraction fragments (`http://-c`, `http://.bot`, `https://H99`, etc.), RFC/placeholder `.invalid` and template hosts (`*.invalid`, `REGION-aiplatform-ENDPOINT`, `RESOURCE.services.ai.azure.com`, `d-1234567890.awsapps.com`, `vpce-0123-abcd...`, `proxy.internal`, `self-issued.me`), incomplete URL prefixes (`bedrock-.`, `sts-.`, `s3.`), and IP literals (`1.1.1.1`, `127.0.0.1`, AWS/GCP metadata IPs `169.254.169.254`, `169.254.170.2`). Trailing string-concatenation suffixes from binary extraction (e.g., `api-staging.anthropic.comno`) have been stripped to the real domain.

### A. Telemetry, Logging, Crash Reporting & Feature Flags
- `api.datadoghq.com` (DataDog MCP/API)
- `browser-intake-us5-datadoghq.com` (DataDog US5 browser intake; `22_datadog.txt` also lists regional variants: `browser-intake-datadoghq.com`, `browser-intake-datadoghq.eu`, `browser-intake-us3-datadoghq.com`, `browser-intake-ap1-datadoghq.com`, `browser-intake-ap2-datadoghq.com`, `browser-intake-ddog-gov.com`)
- `http-intake.logs.us5.datadoghq.com` (DataDog US5 HTTP log intake `/api/v2/logs`)
- `bun.report` (Bun runtime crash reporting)
- `featureflags.com`
- `telemetry.googleapis.com`

### B. Anthropic / Claude Non-Inference First-Party Domains
*(Note: `api.anthropic.com` also serves nonessential first-party traffic such as `/api/event_logging/v2/batch`, `/api/claude_cli/bootstrap`, and `/api/claude_code/*` unless overridden/disabled.)*
- `anthropic.com`
- `www.anthropic.com`
- `api-staging.anthropic.com`
- `clau.de` (shortlinks / Chrome bridge & UI links)
- `claude.ai`
- `claude.com`
- `claude.fedstart.com`
- `code.claude.com`
- `downloads.claude.ai` (auto-updater / release CDN)
- `mcp-proxy.anthropic.com`
- `microsoft365.mcp.claude.com`
- `platform.claude.com`
- `preview.claude.ai`
- `sandbox.claudemcpcontent.com`
- `slack.mcp.claude.com`
- `status.anthropic.com`
- `status.claude.com`
- `support.anthropic.com`
- `support.claude.com`

### C. Hosted MCP Connectors & Third-Party SaaS Integrations
- `api.bitbucket.org`
- `api.box.com`
- `app.corridor.dev`
- `bitbucket.org`
- `gitlab.com`
- `mcp.amplitude.com`
- `mcp.asana.com`
- `mcp.atlassian.com`
- `mcp.box.com`
- `mcp.figma.com`
- `mcp.intercom.com`
- `mcp.linear.app`
- `mcp.notion.com`
- `mcp.sentry.dev`
- `mcp.slack.com`
- `slack.com`

### D. Third-Party Cloud / Identity / Enterprise Auth Providers (3P Backends & OAuth)
- `accounts.google.com`
- `admin.googleapis.com`
- `aiplatform.eu.rep.googleapis.com`
- `aiplatform.googleapis.com`
- `aiplatform.us.rep.googleapis.com`
- `aws.amazon.com`
- `bedrock-mantle.us-east-1.api.aws`
- `claude.googleapis.com`
- `cloud.google.com`
- `cloudresourcemanager.googleapis.com`
- `cognitiveservices.azure.com`
- `dev.azure.com`
- `drivemcp.googleapis.com`
- `gmailmcp.googleapis.com`
- `id.atlassian.com`
- `login.chinacloudapi.cn`
- `login.microsoftonline.com`
- `login.microsoftonline.de`
- `login.microsoftonline.us`
- `login.partner.microsoftonline.cn`
- `login.windows-ppe.net`
- `oauth2.googleapis.com`
- `s3.amazonaws.com`
- `storage.googleapis.com`
- `sts.amazonaws.com`
- `www.googleapis.com`

### E. Package Registries, Update Checks & Runtime / Embedded Reference Domains
*(Includes registries queried for plugins/updates plus domains embedded in Bun, TLS CA/CRL/OCSP bundles, and bundled SDK docs.)*
- `formulae.brew.sh` (Homebrew update/package check)
- `pypi.org` (PyPI registry)
- `registry.npmjs.org` (npm registry / update check)
- `bun.com`, `bun.sh`, `debug.bun.sh`
- `fonts.googleapis.com`, `www.gstatic.com`
- `crl.certigna.fr`, `wwww.certigna.fr` *(sic in binary)*, `crl.d-trust.net`, `www.d-trust.net`, `crl.dhimyotis.com`, `ocsp.accv.es`, `www.accv.es`, `www.cert.fnmt.es`, `www.firmaprofesional.com` (embedded CA CRL/OCSP URLs)
- `a.co`, `aka.ms`, `crbug.com`, `dawn.googlesource.com`, `encoding.spec.whatwg.org`, `g-issues.chromium.org`, `git-scm.com`, `issues.chromium.org`, `jestjs.io`, `learn.microsoft.com`, `nodejs.org`, `openid.net`, `react-native.canny.io`, `react.dev`, `tavianator.com`, `tools.ietf.org`, `ugrep.com`, `vitest.dev`, `www.ibm.com`, `www.ietf.org`, `www.pcre.org`, `www.webrtc.org`, `zsh.sourceforge.net`

---

## 4. Historical shim at commit `6a1baf4`

The notes below describe the original translator. See [the gateway README](README.md)
for the current native Messages implementation, startup commands and tests.

### What the Shim Supports
- **Stdlib-only Python 3 HTTP/1.1 multi-threaded server** (`http.server.ThreadingHTTPServer`), runnable directly (`python3 /workspace/hn/re/ollama_shim.py`) or `python3 -m http.server`-style (`python3 -m ollama_shim [port] [--bind 0.0.0.0]`), listening on `0.0.0.0:8790` by default.
- **`POST /v1/messages`** (including query-string variants such as `/v1/messages?beta=true`) translated to Ollama `POST /api/chat` (default `http://host.docker.internal:11434/api/chat`, overrideable via `OLLAMA_URL` / `--ollama-url`).
- **Model override** via `OLLAMA_MODEL` env var (default `deepseek-v4.1-flash`).
- **Anthropic SSE streaming (`stream: true`)**: translates Ollama NDJSON chunks into chunked HTTP/1.1 `text/event-stream; charset=utf-8` emitting the full Anthropic lifecycle (`message_start`, `content_block_start`, `content_block_delta` with `text_delta`, `content_block_stop`, `message_delta`, `message_stop`), plus non-streaming JSON responses (`stream: false`).
- **System prompt translation**: converts top-level `system` (both plain string and array of `{type: "text", text}` blocks) into a leading Ollama `{"role": "system", ...}` message.
- **Tool block flattening with warnings**: flattens `tool_use` and `tool_result` content blocks in conversation history into bracketed plain-text representations (`[tool_use ...]`, `[tool_result ...]`) and logs a `WARN` entry whenever it does so.
- **Generation parameters**: maps `max_tokens` (`num_predict`), `temperature`, `top_p`, `top_k`, and `stop_sequences` (`stop`) into Ollama `options`.
- **Auxiliary conveniences**: transparent `Content-Encoding: gzip` request decompression, `POST /v1/messages/count_tokens` rough token estimation (`char/4`), and `GET /health` status endpoint.
- **Structured request logging**: logs every request to `/workspace/hn/re/shim.log` with timestamp, HTTP method, path, requested/resolved models, input/output token counts, warnings, and any dropped fields/headers.

### What the Shim Does NOT Support (Current Limitations)
- **Native structured tool calling**: the `tools` and `tool_choice` request fields are dropped (and logged as dropped); the shim does not translate Ollama `tool_calls` into Anthropic `tool_use` content blocks or `input_json_delta` SSE events. Consequently, Claude Code cannot execute local tools through the shim yet until tool schema & `tool_use` block translation is added.
- **Multimodal blocks (`image`, `document`)**: not translated to Ollama's `images` field; flattened to JSON text with a warning.
- **Extended thinking blocks (`thinking`, `redacted_thinking`) & signatures**: incoming `thinking` request config is dropped; Ollama `thinking` stream tokens are buffered and only used as a fallback if `content` is empty (no `thinking_delta` or cryptographic `signature_delta` emission).
- **Prompt caching (`cache_control`)**: ignored/dropped (no `cache_creation_input_tokens` / `cache_read_input_tokens` tracking).
- **Other Anthropic API endpoints**: `/v1/messages/batches`, `/v1/files`, `/v1/models`, `/v1/environments/bridge`, `/v1/code/*`, and `/api/*` telemetry/bootstrap endpoints are not implemented (return `404` and log the request).
- **Authentication / TLS**: ignores `x-api-key` / `Authorization` headers and serves plaintext HTTP on `0.0.0.0:8790` for local/container use only.
