# de-claude-code

Run Claude Code against a specific Ollama model through a local Python gateway.
The gateway forwards structured requests to Ollama's native `/v1/messages`
endpoint. Claude Code retains its own tool execution and permission prompts.

## Run it

Use Python 3.10 or newer, a running Ollama server with native Messages support
and an installed model that supports tools. The gateway has no pip dependencies.

In the first terminal, use the exact local model tag from `ollama list`. For example,
if `qwen3-coder` is already installed on this machine, run

```bash
python3 ollama_shim.py --ollama-url http://127.0.0.1:11434 --model qwen3-coder
```

When Claude Code and the gateway run inside one container and Ollama runs on
the host, replace `127.0.0.1:11434` above with `host.docker.internal:11434`.
The host needs to be reachable from that container. Run the following from a
second terminal in the same environment as the gateway.

```bash
python3 scripts/smoke_ollama.py
bash run_harness.sh
```

The smoke test requests a synthetic tool call. It supplies a newly generated
value as the result and verifies that it comes back in a completed text stream.
It never executes model-supplied commands. A model that ignores tools or
fails to repeat the value will fail the test. Use `/status` in Claude Code
to confirm the active endpoint. The launcher passes CLI arguments through.

## Configuration

| Setting | Default | Behavior |
| --- | --- | --- |
| `OLLAMA_URL` or `--ollama-url` | `http://host.docker.internal:11434` | A server root, `/v1`, `/v1/messages` or legacy `/api/chat` URL. All target `/v1/messages`. |
| `OLLAMA_MODEL` or `--model` | `deepseek-v4.1-flash` | Overrides every requested model, including secondary calls. The response reports the upstream model. |
| `SHIM_HOST` or `--bind` | `127.0.0.1` | Local listener. Keep it on loopback. |
| `SHIM_PORT` or positional port | `8790` | Set `SHIM_PORT` in both terminals and pass the same `--port` to the smoke test for a custom port. |
| `OLLAMA_TIMEOUT` or `--timeout` | `300` | Upstream socket timeout in seconds. |
| `SHIM_LOG` or `--log` | unset | A JSON line goes to stderr for each inference request. Optionally append to a file. |

The original Docker hostname and model remain defaults for existing installations.
Choose an installed local model explicitly if local inference is required.
An Ollama server on localhost can also route requests to cloud models.

## Protocol and limits

- The JSON body retains tool schemas, tool choice, structured history, images,
  thinking blocks and other fields. Only `model` changes. Ollama and the
  selected model determine support for each field, including forced tool choice.
- Streaming forwards complete SSE events as they arrive, including partial tool
  arguments. The gateway releases the final stop reason only after `message_stop`.
  Early EOF, malformed events and midstream errors produce an SSE error.
  HTTP errors preserve upstream 4xx/5xx codes and `Retry-After`. Invalid
  responses, including the older NDJSON dialect, fail explicitly.
- `POST /v1/messages/count_tokens` gives a local character-based estimate.
  `GET /health` reports gateway configuration only. Use the smoke test for inference.
- Requests support gzip and chunked transfer. The request limit is 32 MiB both
  before and after decompression. JSON replies are limited to 32 MiB and
  each incoming SSE event to 8 MiB.
- The listener uses plaintext HTTP without authentication. It builds a fresh
  upstream request with fixed headers, omitting client credentials, cookies,
  beta headers and query parameters. The configured upstream receives the
  request body, including prompts, metadata and any tool results. Gateway logs
  record timing, status, configured model and usage without request bodies.
- The launcher's traffic flags and the gateway cover different concerns. Other
  Claude Code connections, MCP servers and tools can use their own network
  paths. The gateway provides no machine-wide egress control. The strings
  listed in [FINDINGS.md](FINDINGS.md) are static evidence. Confirm actual
  connections separately when evaluating network behavior.
- `run_harness.sh` sets `CLAUDE_CODE_DISABLE_UNKNOWN_MODEL_WINDOW_ENFORCEMENT=1`
  (so unknown local Ollama model names are not rejected by client-side context
  window heuristics) and unsets `CLAUDE_CODE_ENABLE_TELEMETRY` (OTLP opt-in).
  For a strict air-gap, note that Remote Control uses a separate hardcoded host
  (`wss://bridge.claudeusercontent.com`, see `33_bridge.txt`) which is not
  redirected by `ANTHROPIC_BASE_URL` and requires OS/firewall egress blocking.
- **Ollama context length**: Claude Code's full system prompt and built-in tool
  schemas exceed Ollama's default 4096-token context window (returning HTTP 400).
  Set a larger context length on the Ollama server (e.g., 32k–64k+ via Ollama
  settings or `OLLAMA_CONTEXT_LENGTH=65536`), or restrict tools with `--tools`.

## Regression tests

```bash
python3 -B -m unittest discover -s tests -p 'test_gateway.py' -v
```

These tests use a loopback stand-in for Ollama. See the upstream
[Anthropic compatibility](https://docs.ollama.com/api/anthropic-compatibility)
and [Claude Code setup](https://docs.ollama.com/integrations/claude-code) guides.

## Build spec sheets & release diffing

Track upstream Claude Code updates as versioned specs under `builds/<version>/`:

```bash
# 1. Extract spec.json, SPEC.md, and hosts.blocklist from the installed claude binary
python3 scripts/extract_spec.py

# 2. Diff two builds and flag new non-base-URL hosts, removed kill switches, or protocol changes
python3 scripts/diff_builds.py builds/<old>/spec.json builds/<new>/spec.json --fail-on-risk

# 3. Verify (or sync) run_harness.sh and hosts.blocklist against the active build spec
python3 scripts/sync_harness.py builds/2.1.357/spec.json --check --strict
```
