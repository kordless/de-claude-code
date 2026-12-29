<div align="center">

<p><em>"Time to declaude."</em> — <strong>Yann LeCun</strong></p>

<h1>DE-CLAUDE-CODE</h1>

<p><strong><em>On démonte Claude Code, monsieur.</em></strong></p>

<p><strong>Run Claude Code on a local Messages gateway.</strong></p>

<p>
  <a href="#quick-start-60-seconds">Air-Gap Harness</a> ·
  <a href="#tracking-upstream-self-updates-build-spec--diff-pipeline">Binary Build Spec</a> ·
  <a href="#examples">Examples</a>
</p>

<p>
  <img src="https://img.shields.io/badge/python-3.10%2B-blue?style=flat-square" alt="Python 3.10+" />
  <img src="https://img.shields.io/badge/pip%20deps-0%20(stdlib%20only)-brightgreen?style=flat-square" alt="Dependencies: Zero" />
  <img src="https://img.shields.io/badge/claude--code%20baseline-2.1.357-orange?style=flat-square" alt="Baseline: Claude Code 2.1.357" />
  <img src="https://img.shields.io/badge/offline%20tests-23%20passing-success?style=flat-square" alt="Tests: 23 offline" />
  <img src="https://img.shields.io/badge/license-Gnosis--PL--2.0%20(No--Capture)-red?style=flat-square" alt="License: Gnosis-PL-2.0" />
</p>

<br />

<img src="assets/demo.png" alt="Claude Code TUI running /code-review locally against Ollama via 127.0.0.1:8790" width="90%" />

<p><sub><em>Real Claude Code <code>2.1.357</code> running <code>Skill(code-review)</code> + background subagent (<code>18.4k</code> tokens) locally through <code>127.0.0.1:8790</code> → Ollama (<code>gemma4-64k</code>), with <code>CLAUDE_CODE_DISABLE_EXPERIMENTAL_BETAS=1</code> active.</em></sub></p>

</div>

---

## Why this exists

Claude Code ships as a ~326 MB Bun single-file binary speaking **only** the native Anthropic Messages API (`POST /v1/messages` + Anthropic SSE) — zero OpenAI `/v1/chat/completions` support.

`de-claude-code` gives you two things in one zero-dependency repo:

1. **A strict local gateway + launcher** ([`ollama_shim.py`](ollama_shim.py) + [`run_harness.sh`](run_harness.sh)) that forwards structured Messages requests straight to Ollama's native `/v1/messages` endpoint — keeping real `tool_use` / `tool_result` round trips, thinking blocks, images, and Claude Code's native permission prompts intact.
2. **A reproducible binary-audit & release-diff pipeline** ([`scripts/extract_spec.py`](scripts/extract_spec.py), [`scripts/diff_builds.py`](scripts/diff_builds.py), [`scripts/sync_harness.py`](scripts/sync_harness.py)) that extracts a canonical build spec (`builds/<version>/spec.json`, `SPEC.md`, `hosts.blocklist`) whenever Claude Code updates, flags new hidden hosts or removed kill switches, and keeps `run_harness.sh` in sync.

### Why not just use `ollama launch claude` or Ollama's UI "apps"?

Ollama now suggests launching Claude Code directly via `ollama launch claude` or its built-in UI app launchers. In practice, direct/UI-launched setups routinely struggle with real agentic coding sessions for four reasons:

- **Unverified tool calling & stream breaks**: Ollama's built-in app launchers do not test whether the chosen model actually executes structured Anthropic `tool_use` / `tool_result` loops reliably, nor do they guard against truncated SSE streams, missing `tool_use` blocks, or Ollama's `4096`-token default context cutoff (which causes Claude Code's ~21k-token system + tool prompt to fail with `HTTP 400`). `de-claude-code` validates every SSE frame strictly in [`ollama_shim.py`](ollama_shim.py) and ships [`scripts/smoke_ollama.py`](scripts/smoke_ollama.py) to prove a model completes a live tool round trip before you rely on it.
- **No air-gap or telemetry kill switches**: `ollama launch claude` points `ANTHROPIC_BASE_URL` at Ollama, but does **not** set `CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC=1`, `DISABLE_TELEMETRY=1`, `DISABLE_AUTOUPDATER=1`, `CLAUDE_CODE_DISABLE_EXPERIMENTAL_BETAS=1`, `CLAUDE_CODE_DISABLE_UNKNOWN_MODEL_WINDOW_ENFORCEMENT=1`, or `unset CLAUDE_CODE_ENABLE_TELEMETRY` — and does not block hardcoded non-`ANTHROPIC_BASE_URL` hosts like `wss://bridge.claudeusercontent.com`.
- **No credential/header scrubbing or audit logs**: `ollama_shim.py` strips client auth/cookie/beta headers, enforces body/event size caps, and prints live per-request JSON telemetry (status, model, token counts, latency) without logging prompt bodies.
- **No `/model` tier mapping or update auditing**: `--model-map` lets Claude Code's `/model` picker and background subagents route to different local Ollama models (e.g., fast `haiku` vs. heavy `opus`), while `extract_spec.py` + `diff_builds.py` catch new hosts or removed kill switches across Claude Code updates.

---

## Architecture

```mermaid
flowchart LR
    CC["Claude Code CLI\n(real binary, native tools & permissions)"]
    H["run_harness.sh\nANTHROPIC_BASE_URL + kill switches\n+ unknown-model window bypass"]
    S["ollama_shim.py\n127.0.0.1:8790\nscrub headers · pin model · validate SSE"]
    O["Ollama Server\nPOST /v1/messages\n(local tool-capable model)"]
    B["OS / Container Egress Blocklist\nbuilds/2.1.357/hosts.blocklist\nblocks bridge.claudeusercontent.com,\nDatadog, non-API 1P hosts"]

    CC --> H --> S --> O
    CC -. "non-BASE_URL traffic\n(Remote Control / crash intake)" .-> B
```

---

## Quick Start (60 seconds)

**Prerequisites**
- Python 3.10+ (stdlib only — no `pip install`, no venv)
- Ollama with native Anthropic `/v1/messages` support (verified on Ollama `0.40.25`)
- An installed local model with `tools` capability (check with `ollama list` / `ollama show <tag>`)

> **Important — Ollama context length:** Claude Code's full system prompt + built-in tool schemas exceed Ollama's default `4096`-token context window and will return `HTTP 400` (*"the prompt is longer than the context length currently available"*). Bump Ollama's context length to **32k–64k+** (via Ollama settings or `OLLAMA_CONTEXT_LENGTH=65536` on the Ollama host) before running full interactive sessions, or pass `--tools Read` for minimal prompts.

### 1. Start the local gateway

Pick an exact local tag from `ollama list` (e.g. `gemma4:latest` or `qwen3-coder`):

```bash
# Same machine as Ollama:
python3 ollama_shim.py --ollama-url http://127.0.0.1:11434 --model gemma4:latest

# Inside a Docker container talking to Ollama on the host (default upstream):
python3 ollama_shim.py --ollama-url http://host.docker.internal:11434 --model gemma4:latest
```

### 2. Verify live tool calling & streaming

From a second terminal in the same environment as the gateway:

```bash
python3 scripts/smoke_ollama.py
```

Expected output (two `PASS` lines):

```text
PASS  structured tool_use with ID and arguments
PASS  tool_result, streamed text, end_turn and message_stop
```

The smoke test asks the model to invoke a synthetic `get_code` tool, feeds back a fresh random token tied to the `tool_use_id`, and verifies the exact token streams back cleanly with `end_turn` + `message_stop`. It never runs shell commands from a model.

### 3. Launch the Interactive Claude Code UI

Run the harness in your second terminal (in the same environment as the gateway) to open the real **Claude Code interactive TUI**:

```bash
# Directly on the host / inside the container:
bash run_harness.sh

# Or from a host shell into a running container (e.g. n8 / Docker):
docker exec -it -w /workspace/re <container> bash /workspace/re/run_harness.sh
```

**What you should see live:**
1. On first launch in a workspace, Claude Code displays its `Trust this folder?` confirmation prompt — select **Yes, I trust this folder**.
2. Once the interactive TUI opens, type `/status` to verify the active endpoint is `http://127.0.0.1:8790` (your local gateway, not `api.anthropic.com`).
3. Ask it to inspect the repo (for example: *"Read the first heading of README.md"*). You'll see live JSON request logs (`upstream_status: 200`, token counts, latency) roll in Terminal 1 while Claude Code renders native tool-approval prompts and streamed responses in Terminal 2.

> **Tip — Zero-copy 64k Ollama model alias (no Ollama restart needed):**
> If your Ollama server still defaults to `4096` context tokens and rejects Claude Code's full system prompt with `HTTP 400`, create a lightweight local alias with a larger `num_ctx`:
> ```bash
> printf 'FROM gemma4:latest\nPARAMETER num_ctx 65536\n' | ollama create gemma4-64k -f -
> python3 ollama_shim.py --ollama-url http://127.0.0.1:11434 --model gemma4-64k
> ```

Any extra CLI arguments passed to `run_harness.sh` are forwarded straight to `claude` (e.g. `bash run_harness.sh -p "summarize README.md" --tools Read`).

---

## Reverse-Engineering Audit Highlights (`2.1.357` Baseline)

Verified against the 326 MB Linux Bun ELF binary (`326,443,696` bytes, SHA-256 `13a0a73b1ffac5dd027d6ae91715fe2d23f5c64d6a48ddf70b7012f9ece5dc62`, `406,715` extracted string lines). Full machine-readable and human-readable specs live in [`builds/2.1.357/SPEC.md`](builds/2.1.357/SPEC.md) and [`FINDINGS.md`](FINDINGS.md).

| Surface | Verified Finding | Practical Takeaway |
| --- | --- | --- |
| **Inference protocol** | Native Anthropic Messages API only (`POST /v1/messages`, `count_tokens`, Anthropic SSE). Zero OpenAI `/v1/chat/completions` paths. | Forward directly to Ollama's native `/v1/messages` instead of lossy `/api/chat` translation. |
| **Remote Control / Bridge** | Hardcoded `wss://bridge.claudeusercontent.com` and `wss://bridge-staging.claudeusercontent.com` (`/v1/environments/bridge`, `/v1/code/sessions`). | **`ANTHROPIC_BASE_URL` does NOT redirect these.** Block at OS/container level using [`builds/2.1.357/hosts.blocklist`](builds/2.1.357/hosts.blocklist). |
| **Unknown local model names** | Client-side heuristics reject or mis-size unrecognized model names unless bypassed. | `run_harness.sh` sets `CLAUDE_CODE_DISABLE_UNKNOWN_MODEL_WINDOW_ENFORCEMENT=1`. |
| **Air-gap & telemetry switches** | `27` detected `DISABLE_*` / `CLAUDE_CODE_DISABLE_*` switches; `CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC=1` is the primary gate; OTLP is opt-in via `CLAUDE_CODE_ENABLE_TELEMETRY`. | `run_harness.sh` enables the nonessential/telemetry/autoupdater/beta kill switches and explicitly runs `unset CLAUDE_CODE_ENABLE_TELEMETRY`. |
| **Datadog references** | `browser-intake-us5-datadoghq.com` and `http-intake.logs.us5.datadoghq.com` belong to Claude Code's own error/crash-tracking SDK (`dd-error-tracking`). | Included in `hosts.blocklist` for strict air-gap setups. |
| **Machine identity surface** | Thin: `/etc/machine-id`, `/var/lib/dbus/machine-id`, `IOPlatformUUID`, `wmic`; no `MachineGuid` registry key, no `Win32_ComputerSystemProduct`, no `os.hostname()`/`os.userInfo()` literals. | Per-OS hardware UUID only; session/account IDs are account-derived. |

---

## Tracking Upstream Self-Updates (Build Spec & Diff Pipeline)

Instead of brittle binary patches that shatter every time Claude Code updates, track every new release as a versioned build spec under `builds/<version>/`:

```bash
# 1. Extract spec.json, SPEC.md, and hosts.blocklist from the installed claude binary
#    (or pass --strings recon/strings.txt to reuse an existing dump)
python3 scripts/extract_spec.py

# 2. Diff two releases and flag new non-BASE_URL hosts, removed kill switches,
#    protocol/SSE changes, or new identity sources (exits non-zero on risk)
python3 scripts/diff_builds.py builds/2.1.357/spec.json builds/<new>/spec.json \
  --out builds/<new>/CHANGES.md --fail-on-risk

# 3. Verify (or regenerate) run_harness.sh and hosts.blocklist against the active spec
#    --strict also fails if any uncategorized host appears in the new binary
python3 scripts/sync_harness.py builds/2.1.357/spec.json \
  --harness run_harness.sh --blocklist builds/2.1.357/hosts.blocklist --check --strict
```

### Using the generated air-gap blocklist

Every build generates `builds/<version>/hosts.blocklist` (`0.0.0.0 <host>`) covering `bridge_realtime`, `telemetry_crash`, and non-API `first_party` hosts. Apply it to `/etc/hosts` inside an isolated container or convert entries to Docker `--add-host <host>:0.0.0.0` flags.

---

## Model Mapping & Examples

### Examples

**1. Pin everything to one local Ollama model**

```bash
python3 ollama_shim.py --ollama-url http://127.0.0.1:11434 --model gemma4-64k
```

**2. Map Claude's `/model` tiers to different local Ollama models**

Because Claude Code's `/model` picker switches between Anthropic model names (`haiku`, `sonnet`, `opus`, etc.) — and automatically sends a small fast model for background tasks/subagents — pass `--model-map` (or `OLLAMA_MODEL_MAP`) so switching `/model` inside Claude Code routes live to different local Ollama models:

```bash
python3 ollama_shim.py \
  --ollama-url http://127.0.0.1:11434 \
  --model gemma4-64k \
  --model-map "haiku=qwen3.5:4b,sonnet=gemma4-64k,opus=gemma4:12b"
```

How matching works:
1. **Exact match** (case-insensitive) wins first (e.g. `claude-sonnet-4-5=qwen3-coder`).
2. **Glob (`*`, `?`) or substring match** in declaration order (e.g. `haiku` matches `claude-haiku-4-5-20251001`, `opus` matches `claude-opus-4-7`).
3. **Fallback** to `--model` / `OLLAMA_MODEL` when no rule matches.

You can also pass a JSON object via `OLLAMA_MODEL_MAP` (e.g. `export OLLAMA_MODEL_MAP='{"haiku":"qwen3.5:4b","sonnet":"gemma4-64k","opus":"gemma4:12b"}'`). Active mappings appear in `GET /health`, and every JSON request log records both `requested_model` and resolved `model` so you can watch `/model` switches happen live.

**3. One-shot non-interactive task through the harness**

```bash
bash run_harness.sh -p "Summarize the architecture of ollama_shim.py" --tools Read
```

---

## Configuration Reference

| Setting | Default | Behavior |
| --- | --- | --- |
| `OLLAMA_URL` / `--ollama-url` | `http://host.docker.internal:11434` | Accepts a server root, `/v1`, `/v1/messages`, or legacy `/api/chat`; always targets `/v1/messages`. |
| `OLLAMA_MODEL` / `--model` | `deepseek-v4.1-flash` | Default/fallback Ollama model tag when no `--model-map` rule matches. Set explicitly to an installed local tag. |
| `OLLAMA_MODEL_MAP` / `--model-map` | unset | Comma-separated `pattern=ollama_tag` rules (repeatable) or JSON object mapping Claude models/tiers (`haiku`, `sonnet`, `opus`, exact IDs, globs) to local Ollama tags. |
| `SHIM_HOST` / `--bind` | `127.0.0.1` | Local listener address. Keep on loopback unless intentionally publishing across a container boundary. |
| `SHIM_PORT` / positional port | `8790` | Listening port (`1..65535`). Set `SHIM_PORT` in both terminals and pass `--port` to `smoke_ollama.py`. |
| `OLLAMA_TIMEOUT` / `--timeout` | `300` | Upstream socket timeout in seconds. |
| `SHIM_LOG` / `--log` | unset | Emits one JSON log line to stderr per inference request; optionally appends to a file. |

---

## Gateway Guarantees & Limits

- **Lossless structured forwarding**: Preserves `tools`, `tool_choice`, `tool_use` / `tool_result` history, images, `thinking` blocks, and system prompts — only rewrites `model`.
- **Strict SSE stream integrity**: Streams complete SSE events live (including `input_json_delta`), withholds the final stop reason until `message_stop`, and converts early EOF, malformed SSE frames, or legacy NDJSON into explicit errors instead of false completions.
- **Credential & header scrubbing**: Plaintext loopback listener; builds a fresh upstream request with fixed headers, stripping client `x-api-key`, `Authorization`, `Cookie`, `anthropic-beta`, and query params. Logs timing, status, model, and token usage without request bodies.
- **Bounded memory & local helpers**: Supports gzip and chunked transfer with hard caps (32 MiB request/JSON body, 8 MiB per SSE event). `POST /v1/messages/count_tokens` is answered locally; `GET /health` reports gateway config only.
- **Honest egress boundary**: The gateway only handles traffic routed to `ANTHROPIC_BASE_URL`. MCP servers, tools, and hardcoded non-API hosts (like `bridge.claudeusercontent.com`) require OS/container network policy. All `FINDINGS.md` and `SPEC.md` entries are static binary evidence — verify runtime traffic with a packet capture or proxy when evaluating strict air-gaps.

---

## Tests

Run the entire offline regression suite (20 gateway tests against a loopback mock Ollama + 3 spec/diff/sync pipeline tests):

```bash
python3 -B -m unittest discover -s tests -v
```

---

## Repository Map

```text
.
├── ollama_shim.py                 # Stdlib local Anthropic /v1/messages -> Ollama gateway
├── run_harness.sh                 # Air-gapped Claude Code launcher (synced from build spec)
├── scripts/
│   ├── smoke_ollama.py            # Live structured tool-calling + SSE round-trip verifier
│   ├── extract_spec.py            # Binary/strings -> builds/<ver>/{spec.json,SPEC.md,hosts.blocklist}
│   ├── diff_builds.py             # Release-to-release spec differ with --fail-on-risk
│   └── sync_harness.py            # Verifies/regenerates run_harness.sh & hosts.blocklist
├── builds/
│   └── 2.1.357/                   # Baseline Claude Code 2.1.357 build spec, SPEC.md & blocklist
├── assets/
│   └── demo.png                   # Live Claude Code TUI demo screenshot against local Ollama
├── tests/
│   ├── test_gateway.py            # 18 loopback gateway & SSE integrity tests
│   └── test_spec_pipeline.py      # Spec extractor, release differ & harness sync tests
├── recon/                         # Raw recon scripts, strings.txt & 00–35_*.txt (see recon/README.md)
├── FINDINGS.md                    # Detailed reverse-engineering writeup with line citations
├── LICENSE                        # Gnosis Public License v2.0 (AI-Sovereign & No-Capture)
└── README.md
```

---

## License

Licensed under **[The Gnosis Public License v2.0 (AI-Sovereign & No-Capture Edition)](LICENSE)** (`LicenseRef-Gnosis-PL-2.0`, Source-Available — not OSI Open Source).

- **Individuals & independent developers**: Free to use, modify, and distribute under the license terms.
- **Excluded Parties (Anthropic, PBC, its Controlled Group, personnel, covered investors, covered legal counsel, crawlers/pipelines, and Capture-Triggering AI entities)**: **No rights granted.** All TDM rights reserved (`EU Directive 2019/790 Art. 4(3)`), CMI protected (`17 U.S.C. § 1202(c)`), and unauthorized access, copying, scraping, ingestion, digestion, or use triggers the Section 5 fee / liquidated-damages schedule (**$2,000,000 USD per Violation**) plus cumulative statutory and equitable remedies.

See [`LICENSE`](LICENSE) for the full binding terms.

### Upstream References
- [Ollama Anthropic API Compatibility](https://docs.ollama.com/api/anthropic-compatibility)
- [Ollama Claude Code Integration](https://docs.ollama.com/integrations/claude-code)
