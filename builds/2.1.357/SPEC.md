# Claude Code Build Spec — `2.1.357`

Generated automatically by `scripts/extract_spec.py`.

## Binary Metadata
- **Version**: `2.1.357`
- **SHA-256**: `13a0a73b1ffac5dd027d6ae91715fe2d23f5c64d6a48ddf70b7012f9ece5dc62`
- **Size (bytes)**: `326443696`
- **Extracted strings lines**: `406715`

## Harness Recommendations
### Exports
- `export CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC="1"`
- `export DISABLE_TELEMETRY="1"`
- `export DISABLE_AUTOUPDATER="1"`
- `export CLAUDE_CODE_DISABLE_EXPERIMENTAL_BETAS="1"`
- `export CLAUDE_CODE_DISABLE_UNKNOWN_MODEL_WINDOW_ENFORCEMENT="1"`

### Unsets
- `unset CLAUDE_CODE_ENABLE_TELEMETRY`

### Non-`ANTHROPIC_BASE_URL` Hosts (Air-Gap Blocklist Candidates)
- `anthropic.com`
- `api-staging.anthropic.com`
- `api.datadoghq.com`
- `bridge-staging.claudeusercontent.com`
- `bridge.claudeusercontent.com`
- `browser-intake-us5-datadoghq.com`
- `clau.de`
- `claude.ai`
- `claude.com`
- `claude.fedstart.com`
- `code.claude.com`
- `downloads.claude.ai`
- `featureflags.com`
- `http-intake.logs.us5.datadoghq.com`
- `mcp.amplitude.com`
- `platform.claude.com`
- `sandbox.claudemcpcontent.com`
- `status.anthropic.com`
- `status.claude.com`
- `support.anthropic.com`
- `support.claude.com`
- `telemetry.googleapis.com`
- `www.anthropic.com`

## Hosts by Category
### Bridge / Realtime (WebSocket)
- `bridge-staging.claudeusercontent.com`
- `bridge.claudeusercontent.com`

### First-Party (Anthropic / Claude)
- `anthropic.com`
- `api-staging.anthropic.com`
- `api.anthropic.com`
- `clau.de`
- `claude.ai`
- `claude.com`
- `claude.fedstart.com`
- `code.claude.com`
- `downloads.claude.ai`
- `platform.claude.com`
- `sandbox.claudemcpcontent.com`
- `status.anthropic.com`
- `status.claude.com`
- `support.anthropic.com`
- `support.claude.com`
- `www.anthropic.com`

### Telemetry & Crash Reporting
- `api.datadoghq.com`
- `browser-intake-us5-datadoghq.com`
- `featureflags.com`
- `http-intake.logs.us5.datadoghq.com`
- `mcp.amplitude.com`
- `telemetry.googleapis.com`

### Hosted MCP Connectors
- `api.bitbucket.org`
- `api.box.com`
- `app.corridor.dev`
- `bitbucket.org`
- `mcp.asana.com`
- `mcp.atlassian.com`
- `mcp.box.com`
- `mcp.figma.com`
- `mcp.intercom.com`
- `mcp.linear.app`
- `mcp.notion.com`
- `mcp.sentry.dev`
- `mcp.slack.com`
- `microsoft365.mcp.claude.com`
- `slack.com`
- `slack.mcp.claude.com`

### Cloud / Enterprise Auth Backends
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

### Package Registries
- `formulae.brew.sh`
- `pypi.org`
- `registry.npmjs.org`

### Uncategorized (Review Required)
_none_

## Protocol & API Surface
- **OpenAI dialect present**: `False`
- **Anthropic API versions**: `2023-06-01`, `2026-10-21`
- **SSE events**: `content_block_delta`, `content_block_start`, `content_block_stop`, `error`, `message_delta`, `message_start`, `message_stop`, `ping`
- **SSE delta types**: `citations_delta`, `input_json_delta`, `signature_delta`, `text_delta`, `thinking_delta`

### Inference Paths
- `/v1/files`
- `/v1/messages`
- `/v1/messages/batches`
- `/v1/messages/count_tokens`
- `/v1/messages/threads`
- `/v1/messagesanthropic-retry-group-id`
- `/v1/models`

### Bridge / Session Paths
- `/v1/code/.well-known/verify`
- `/v1/code/channels`
- `/v1/code/channels/the`
- `/v1/code/environments`
- `/v1/code/github/import-tokencli_importtengu_cheerful_horizon`
- `/v1/code/github/post-review-commentbot_protected_tengu_sunny_wand`
- `/v1/code/local/memory/credential.pnp.data.json`
- `/v1/code/local/memory/local/enroll/v1`
- `/v1/code/local/memory/local/export410`
- `/v1/code/local/memory/local/import/check`
- `/v1/code/local/memory/local/import/creatememory`
- `/v1/code/local/memory/local/leave/v1`
- `/v1/code/local/memory/mountsthe`
- `/v1/code/mcp/ccr-artifacts`
- `/v1/code/mcp/chromevalidatepatternexecute`
- `/v1/code/mcp/coworkhttps:`
- `/v1/code/mcp/hearthbot/v1/code/local`
- `/v1/code/mcp/metarepr-digestit`
- `/v1/code/memory/channel`
- `/v1/code/runners/self-hosted/deregister`
- `/v1/code/runners/self-hosted/pools`
- `/v1/code/runners/self-hosted/pools/Return`
- `/v1/code/runners/self-hosted/runners`
- `/v1/code/runners/self-hosted/sessions/Path`
- `/v1/code/runners/self-hosted/spawn-hints/nack`
- `/v1/code/runners/self-hosted/spawn-hints/poll`
- `/v1/code/scm-connectors`
- `/v1/code/sessions`
- `/v1/code/sessions/972fb542-4a76-509d-9058-f6b954ee456c`
- `/v1/code/sessions/watch`
- `/v1/code/sessionstengu_recursive_puddletengu_dapper_dusk`
- `/v1/code/triggers`
- `/v1/code/triggers/userinfo_or_portccr-gateway`
- `/v1/code/ultrareview/Ultrareview`
- `/v1/code/webhook-triggers`
- `/v1/environments`
- `/v1/environments/bridge`

### First-Party Control / Telemetry Paths
- `/api/claude_cli/bootstrap`
- `/api/claude_cli_feedbackfeedback_notice_ask_v1/feedback`
- `/api/claude_code/metrics`
- `/api/claude_code/organizations/metrics_enabled`
- `/api/claude_code/policy_limits`
- `/api/claude_code/policy_limitspolicy_route_missing`
- `/api/claude_code/settingsclients`
- `/api/claude_code_grove`
- `/api/claude_code_penguin_modeedit_hook:`
- `/api/oauth/account/settings`
- `/api/oauth/claude_cli/roleshttps:`
- `/api/oauth/cri`
- `/api/oauth/file_uploadupload`
- `/api/oauth/files`
- `/api/oauth/local_pairing/attestu64be:`
- `/api/oauth/local_pairing/jwks.jsonpairing`
- `/api/oauth/operon/client_data`
- `/api/oauth/usage`
- `/api/oauth/usage:`
- `/api/oauth/validate`
- `/claudeai-rpc/anthropic.claudeai_edge.v1.VividSundaeService/Open`

## Environment Switches
Total detected (`ANTHROPIC_*`, `CLAUDE_*`, `DISABLE_*`, `OTEL_EXPORTER_*`): **335**

### Base URL Overrides
- `ANTHROPIC_AWS_BASE_URL`
- `ANTHROPIC_BASE_URL`
- `ANTHROPIC_BEDROCK_BASE_URL`
- `ANTHROPIC_BEDROCK_MANTLE_BASE_URL`
- `ANTHROPIC_FOUNDRY_BASE_URL`
- `ANTHROPIC_UNIX_SOCKET`
- `CLAUDE_CODE_CLIENT_DATA_URL`
- `CLAUDE_CODE_CUSTOM_OAUTH_URL`
- `CLAUDE_CODE_MODEL_CATALOG_URL`
- `CLAUDE_RUNNER_API_BASE_URL`
- `CLAUDE_RUNNER_GIT_MOUNT_URL`

### Kill Switches (`DISABLE_*` / `CLAUDE_CODE_DISABLE_*`)
- `CLAUDE_CODE_DISABLE_1M_CONTEXT`
- `CLAUDE_CODE_DISABLE_AGENT_PROGRESS_SUMMARIES`
- `CLAUDE_CODE_DISABLE_AGENT_VIEW`
- `CLAUDE_CODE_DISABLE_ALTERNATE_SCREEN`
- `CLAUDE_CODE_DISABLE_ARTIFACT`
- `CLAUDE_CODE_DISABLE_BEDROCK_CONTENT_TYPE_GUARD`
- `CLAUDE_CODE_DISABLE_BG_SHELL_PRESSURE_REAP`
- `CLAUDE_CODE_DISABLE_BUNDLED_SKILLS`
- `CLAUDE_CODE_DISABLE_EXPERIMENTAL_BETAS`
- `CLAUDE_CODE_DISABLE_HTTPS_AGENT_KEEPING`
- `CLAUDE_CODE_DISABLE_LEGACY_MODEL_REMAP`
- `CLAUDE_CODE_DISABLE_NESTED_SESSION_ID`
- `CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC`
- `CLAUDE_CODE_DISABLE_SELF_NAMED_CERT_DROP`
- `CLAUDE_CODE_DISABLE_SHIP`
- `CLAUDE_CODE_DISABLE_STREAM_DAMAGE_CHECK`
- `CLAUDE_CODE_DISABLE_UNKNOWN_MODEL_WINDOW_ENFORCEMENT`
- `CLAUDE_CODE_DISABLE_WEB_FETCH`
- `CLAUDE_CODE_DISABLE_WORKFLOWS`
- `DISABLE_AUTOUPDATER`
- `DISABLE_AUTO_COMPACT`
- `DISABLE_BUG_COMMAND`
- `DISABLE_COMPACT`
- `DISABLE_FEEDBACK_COMMAND`
- `DISABLE_L9`
- `DISABLE_PAGE_SKIPPING`
- `DISABLE_TELEMETRY`

### Opt-Ins / Telemetry (`CLAUDE_CODE_ENABLE_*` / `OTEL_EXPORTER_*`)
- `CLAUDE_CODE_ENABLE_APPEND_SUBAGENT_PROMPT`
- `CLAUDE_CODE_ENABLE_CFC`
- `CLAUDE_CODE_ENABLE_DEPRECATED_ADVISOR`
- `CLAUDE_CODE_ENABLE_EXPERIMENTAL_ADVISOR_TOOL`
- `CLAUDE_CODE_ENABLE_GATEWAY_MODEL_DISCOVERY`
- `CLAUDE_CODE_ENABLE_PROXY_AUTH_HELPER`
- `CLAUDE_CODE_ENABLE_TELEMETRY`
- `OTEL_EXPORTER_OTLP_ENDPOINT`
- `OTEL_EXPORTER_OTLP_PROTOCOL`
- `OTEL_EXPORTER_OTLP_TRACES_INSECURE`

## Identity Sources
- `/etc/machine-id`
- `/var/lib/dbus/machine-id`
- `IOPlatformUUID`
- `accountUuid`
- `deviceId`
- `device_id`
- `session_id`
- `wmic`

## Recognized Model Strings
- `claude-3-5-haiku-20241022-v1`
- `claude-3-5-sonnet-20240620endchecker`
- `claude-3-5-sonnet-20241022-v2`
- `claude-3-5-sonnet-latest`
- `claude-3-7-sonnet-20250219-v1`
- `claude-3-7-sonnet-latest`
- `claude-3-opus-20240229`
- `claude-haiku-3-5`
- `claude-haiku-4-5`
- `claude-haiku-4-5-20251001-v1`
- `claude-haiku-5-5us`
- `claude-opus-4`
- `claude-opus-4-0`
- `claude-opus-4-1`
- `claude-opus-4-1-20250805-v1`
- `claude-opus-4-20250514-v1`
- `claude-opus-4-5`
- `claude-opus-4-5-20251101-v1`
- `claude-opus-4-6`
- `claude-opus-4-7`
- `claude-opus-4-8`
- `claude-opus-5`
- `claude-opus-5-5`
- `claude-opus-5-6`
- `claude-sonnet-3`
- `claude-sonnet-4`
- `claude-sonnet-4-0`
- `claude-sonnet-4-20250514-v1`
- `claude-sonnet-4-5`
- `claude-sonnet-4-5-20250929-v1`
- `claude-sonnet-4-5-v1`
- `claude-sonnet-4-6`
- `claude-sonnet-5`
- `claude-sonnet-5-5us`
