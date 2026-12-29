#!/usr/bin/env python3
"""Anthropic Messages API -> Ollama /api/chat translation shim (stdlib only).

Listens on 0.0.0.0:8790 by default and translates POST /v1/messages requests
from the Claude Code harness into Ollama /api/chat calls.

Usage (direct or python3 -m http.server-style):
    python3 ollama_shim.py
    python3 -m ollama_shim [port] [--bind 0.0.0.0]

Environment variables:
    OLLAMA_URL    Upstream Ollama chat endpoint
                  (default: http://host.docker.internal:11434/api/chat)
    OLLAMA_MODEL  Ollama model name (default: deepseek-v4.1-flash)
    SHIM_HOST     Bind address (default: 0.0.0.0)
    SHIM_PORT     Listen port (default: 8790)
    SHIM_LOG      Log file path (default: /workspace/hn/re/shim.log)
    OLLAMA_TIMEOUT Upstream socket timeout in seconds (default: 300)
"""

from __future__ import annotations

import argparse
import datetime as dt
import gzip
import http.server
import json
import os
import sys
import threading
import urllib.error
import urllib.parse
import urllib.request
import uuid
from typing import Any

DEFAULT_HOST = os.environ.get("SHIM_HOST", "0.0.0.0")
DEFAULT_PORT = int(os.environ.get("SHIM_PORT", "8790"))
DEFAULT_OLLAMA_URL = os.environ.get(
    "OLLAMA_URL", "http://host.docker.internal:11434/api/chat"
)
DEFAULT_OLLAMA_MODEL = os.environ.get("OLLAMA_MODEL", "deepseek-v4.1-flash")
DEFAULT_LOG_PATH = os.environ.get("SHIM_LOG", "/workspace/hn/re/shim.log")
DEFAULT_TIMEOUT = float(os.environ.get("OLLAMA_TIMEOUT", "300"))

# Top-level Anthropic /v1/messages fields that are translated to Ollama.
HANDLED_FIELDS = {
    "model",
    "messages",
    "system",
    "max_tokens",
    "stream",
    "temperature",
    "top_p",
    "top_k",
    "stop_sequences",
}

_LOG_LOCK = threading.Lock()


def log_line(level: str, message: str, log_path: str = DEFAULT_LOG_PATH) -> None:
    """Append a timestamped log line to shim.log and stderr."""
    ts = dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%fZ")
    entry = f"{ts} [{level}] {message}\n"
    with _LOG_LOCK:
        try:
            parent = os.path.dirname(log_path)
            if parent:
                os.makedirs(parent, exist_ok=True)
            with open(log_path, "a", encoding="utf-8") as fh:
                fh.write(entry)
                fh.flush()
        except OSError as exc:
            sys.stderr.write(f"{ts} [ERROR] Failed writing {log_path}: {exc}\n")
        sys.stderr.write(entry)
        sys.stderr.flush()


def _flatten_system(system_field: Any, warnings: list[str]) -> str:
    """Extract plain text from Anthropic's top-level system field."""
    if system_field is None:
        return ""
    if isinstance(system_field, str):
        return system_field
    if isinstance(system_field, list):
        parts: list[str] = []
        for idx, block in enumerate(system_field):
            if isinstance(block, str):
                parts.append(block)
            elif isinstance(block, dict):
                btype = block.get("type", "text")
                if btype == "text":
                    parts.append(str(block.get("text", "")))
                else:
                    warnings.append(
                        f"Flattened unsupported system block[{idx}] type={btype}"
                    )
                    parts.append(json.dumps(block, ensure_ascii=False))
                if "cache_control" in block:
                    warnings.append(f"Dropped system[{idx}].cache_control")
            else:
                parts.append(str(block))
        return "\n\n".join(p for p in parts if p)
    warnings.append(f"Coerced non-string/list system field of type {type(system_field).__name__}")
    return str(system_field)


def _flatten_tool_result_content(content: Any) -> str:
    """Flatten nested tool_result.content (str or list of content blocks)."""
    if content is None:
        return ""
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        pieces: list[str] = []
        for item in content:
            if isinstance(item, str):
                pieces.append(item)
            elif isinstance(item, dict):
                if item.get("type") == "text":
                    pieces.append(str(item.get("text", "")))
                else:
                    pieces.append(json.dumps(item, ensure_ascii=False))
            else:
                pieces.append(str(item))
        return "\n".join(pieces)
    return json.dumps(content, ensure_ascii=False)


def _flatten_content(content: Any, role: str, warnings: list[str]) -> str:
    """Flatten Anthropic message content (string or block list) into text."""
    if content is None:
        return ""
    if isinstance(content, str):
        return content
    if not isinstance(content, list):
        warnings.append(
            f"Coerced unexpected content type={type(content).__name__} in role={role}"
        )
        return str(content)

    parts: list[str] = []
    for idx, block in enumerate(content):
        if isinstance(block, str):
            parts.append(block)
            continue
        if not isinstance(block, dict):
            parts.append(str(block))
            continue

        btype = block.get("type", "")
        if btype == "text":
            parts.append(str(block.get("text", "")))
        elif btype == "tool_use":
            tool_id = block.get("id", "")
            tool_name = block.get("name", "unknown")
            tool_input = json.dumps(block.get("input", {}), ensure_ascii=False)
            warnings.append(
                f"Flattened tool_use block into text (role={role}, index={idx}, "
                f"id={tool_id}, name={tool_name})"
            )
            parts.append(
                f"[tool_use id={tool_id} name={tool_name}]\n{tool_input}\n[/tool_use]"
            )
        elif btype == "tool_result":
            tool_use_id = block.get("tool_use_id", "")
            is_error = bool(block.get("is_error", False))
            body = _flatten_tool_result_content(block.get("content"))
            warnings.append(
                f"Flattened tool_result block into text (role={role}, index={idx}, "
                f"tool_use_id={tool_use_id}, is_error={is_error})"
            )
            err_tag = " is_error=true" if is_error else ""
            parts.append(
                f"[tool_result tool_use_id={tool_use_id}{err_tag}]\n{body}\n[/tool_result]"
            )
        elif btype in ("thinking", "redacted_thinking"):
            warnings.append(
                f"Flattened {btype} block (role={role}, index={idx})"
            )
            thinking_text = block.get("thinking") or block.get("data") or ""
            if thinking_text:
                parts.append(f"[{btype}]\n{thinking_text}\n[/{btype}]")
        else:
            warnings.append(
                f"Flattened unsupported content block type={btype!r} (role={role}, index={idx})"
            )
            parts.append(f"[{btype or 'block'}] {json.dumps(block, ensure_ascii=False)}")

    return "\n".join(p for p in parts if p)


def translate_request(
    req_body: dict[str, Any], ollama_model: str
) -> tuple[dict[str, Any], list[str], list[str]]:
    """Translate an Anthropic /v1/messages JSON body into an Ollama /api/chat body.

    Returns (ollama_payload, dropped_fields, warnings).
    """
    warnings: list[str] = []
    dropped_fields = sorted(k for k in req_body.keys() if k not in HANDLED_FIELDS)

    ollama_messages: list[dict[str, str]] = []

    system_text = _flatten_system(req_body.get("system"), warnings)
    if system_text:
        ollama_messages.append({"role": "system", "content": system_text})

    for msg in req_body.get("messages", []) or []:
        if not isinstance(msg, dict):
            warnings.append(f"Skipped non-dict message entry: {type(msg).__name__}")
            continue
        role = str(msg.get("role", "user"))
        if role not in ("user", "assistant", "system"):
            warnings.append(f"Mapped non-standard role {role!r} to 'user'")
            role = "user"
        text = _flatten_content(msg.get("content"), role, warnings)
        ollama_messages.append({"role": role, "content": text})

    options: dict[str, Any] = {}
    if isinstance(req_body.get("max_tokens"), int):
        options["num_predict"] = req_body["max_tokens"]
    if isinstance(req_body.get("temperature"), (int, float)):
        options["temperature"] = req_body["temperature"]
    if isinstance(req_body.get("top_p"), (int, float)):
        options["top_p"] = req_body["top_p"]
    if isinstance(req_body.get("top_k"), int):
        options["top_k"] = req_body["top_k"]
    if isinstance(req_body.get("stop_sequences"), list) and req_body["stop_sequences"]:
        options["stop"] = [str(s) for s in req_body["stop_sequences"]]

    ollama_payload: dict[str, Any] = {
        "model": ollama_model,
        "messages": ollama_messages,
        "stream": bool(req_body.get("stream", False)),
    }
    if options:
        ollama_payload["options"] = options

    return ollama_payload, dropped_fields, warnings


def _map_stop_reason(done_reason: Any) -> str:
    if done_reason == "length":
        return "max_tokens"
    if done_reason == "stop":
        return "end_turn"
    return "end_turn"


def _format_sse(event_name: str, payload: dict[str, Any]) -> bytes:
    data = json.dumps(payload, ensure_ascii=False, separators=(",", ":"))
    return f"event: {event_name}\ndata: {data}\n\n".encode("utf-8")


def _estimate_tokens(req_body: dict[str, Any]) -> int:
    """Rough char/4 token estimate for /v1/messages/count_tokens or missing counts."""
    raw = json.dumps(
        {
            "system": req_body.get("system"),
            "messages": req_body.get("messages"),
            "tools": req_body.get("tools"),
        },
        ensure_ascii=False,
    )
    return max(1, len(raw) // 4)


class OllamaShimHandler(http.server.BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    server_version = "OllamaAnthropicShim/0.1"

    def log_message(self, format: str, *args: Any) -> None:
        # Suppress default stderr HTTP access log; we write structured entries via log_line().
        return

    @property
    def ollama_url(self) -> str:
        return getattr(self.server, "ollama_url", DEFAULT_OLLAMA_URL)

    @property
    def ollama_model(self) -> str:
        return getattr(self.server, "ollama_model", DEFAULT_OLLAMA_MODEL)

    @property
    def log_path(self) -> str:
        return getattr(self.server, "log_path", DEFAULT_LOG_PATH)

    @property
    def upstream_timeout(self) -> float:
        return getattr(self.server, "upstream_timeout", DEFAULT_TIMEOUT)

    def _read_json_body(self) -> tuple[dict[str, Any] | None, str | None]:
        content_length_hdr = self.headers.get("Content-Length")
        transfer_encoding = (self.headers.get("Transfer-Encoding") or "").lower()

        raw_bytes = b""
        if "chunked" in transfer_encoding:
            chunks: list[bytes] = []
            while True:
                line = self.rfile.readline()
                if not line:
                    break
                size_str = line.split(b";", 1)[0].strip()
                if not size_str:
                    break
                chunk_size = int(size_str, 16)
                if chunk_size == 0:
                    # consume trailing CRLF
                    self.rfile.readline()
                    break
                chunks.append(self.rfile.read(chunk_size))
                self.rfile.read(2)  # trailing CRLF
            raw_bytes = b"".join(chunks)
        elif content_length_hdr is not None:
            try:
                length = int(content_length_hdr)
            except ValueError:
                return None, f"Invalid Content-Length: {content_length_hdr!r}"
            raw_bytes = self.rfile.read(length) if length > 0 else b""

        if (self.headers.get("Content-Encoding") or "").lower() == "gzip" and raw_bytes:
            try:
                raw_bytes = gzip.decompress(raw_bytes)
            except OSError as exc:
                return None, f"Failed to decompress gzip body: {exc}"

        if not raw_bytes:
            return {}, None

        try:
            parsed = json.loads(raw_bytes.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            return None, f"Invalid JSON body: {exc}"

        if not isinstance(parsed, dict):
            return None, "Expected JSON object body"
        return parsed, None

    def _send_json(self, status: int, payload: dict[str, Any]) -> None:
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Connection", "close")
        self.end_headers()
        self.wfile.write(body)
        self.wfile.flush()

    def _send_anthropic_error(
        self, status: int, error_type: str, message: str
    ) -> None:
        self._send_json(
            status,
            {
                "type": "error",
                "error": {"type": error_type, "message": message},
            },
        )

    def _write_chunk(self, data: bytes) -> None:
        if not data:
            return
        header = f"{len(data):x}\r\n".encode("ascii")
        self.wfile.write(header + data + b"\r\n")
        self.wfile.flush()

    def _end_chunks(self) -> None:
        self.wfile.write(b"0\r\n\r\n")
        self.wfile.flush()

    def do_GET(self) -> None:
        parsed_path = urllib.parse.urlparse(self.path).path
        log_line(
            "INFO",
            f"method=GET path={self.path} model=- input_tokens=0 output_tokens=0 dropped=[]",
            self.log_path,
        )
        if parsed_path in ("/", "/health", "/healthz"):
            self._send_json(
                200,
                {
                    "status": "ok",
                    "ollama_url": self.ollama_url,
                    "ollama_model": self.ollama_model,
                },
            )
            return
        self._send_anthropic_error(404, "not_found_error", f"Unknown GET path: {parsed_path}")

    def do_POST(self) -> None:
        parsed_path = urllib.parse.urlparse(self.path).path
        req_body, err = self._read_json_body()
        if err is not None or req_body is None:
            log_line(
                "WARN",
                f"method=POST path={self.path} error={err!r} model=- input_tokens=0 output_tokens=0 dropped=[]",
                self.log_path,
            )
            self._send_anthropic_error(400, "invalid_request_error", err or "Bad request")
            return

        if parsed_path == "/v1/messages/count_tokens":
            est = _estimate_tokens(req_body)
            req_model = str(req_body.get("model", ""))
            log_line(
                "INFO",
                f"method=POST path={self.path} req_model={req_model} ollama_model={self.ollama_model} "
                f"input_tokens={est} output_tokens=0 dropped=[] note=estimated_count_tokens",
                self.log_path,
            )
            self._send_json(200, {"input_tokens": est})
            return

        if parsed_path != "/v1/messages":
            log_line(
                "WARN",
                f"method=POST path={self.path} req_model={req_body.get('model', '-')} "
                f"ollama_model={self.ollama_model} input_tokens=0 output_tokens=0 dropped=[] note=unhandled_path",
                self.log_path,
            )
            self._send_anthropic_error(
                404, "not_found_error", f"Unsupported endpoint: {parsed_path}"
            )
            return

        self._handle_messages(req_body)

    def _handle_messages(self, req_body: dict[str, Any]) -> None:
        req_model = str(req_body.get("model", ""))
        ollama_model = self.ollama_model
        is_stream = bool(req_body.get("stream", False))

        ollama_payload, dropped_fields, warnings = translate_request(
            req_body, ollama_model
        )

        # Record dropped Anthropic-specific headers if present.
        if self.headers.get("anthropic-beta"):
            dropped_fields.append("header:anthropic-beta")

        for warn in warnings:
            log_line("WARN", f"path={self.path} {warn}", self.log_path)

        req_bytes = json.dumps(ollama_payload, ensure_ascii=False).encode("utf-8")
        upstream_req = urllib.request.Request(
            self.ollama_url,
            data=req_bytes,
            headers={"Content-Type": "application/json"},
            method="POST",
        )

        msg_id = f"msg_{uuid.uuid4().hex[:24]}"
        input_tokens = 0
        output_tokens = 0

        try:
            with urllib.request.urlopen(
                upstream_req, timeout=self.upstream_timeout
            ) as upstream_resp:
                if is_stream:
                    input_tokens, output_tokens = self._stream_response(
                        upstream_resp, msg_id, req_model or ollama_model, req_body
                    )
                else:
                    input_tokens, output_tokens = self._non_stream_response(
                        upstream_resp, msg_id, req_model or ollama_model, req_body
                    )
        except urllib.error.HTTPError as exc:
            err_body = ""
            try:
                err_body = exc.read().decode("utf-8", errors="replace")[:500]
            except OSError:
                pass
            log_line(
                "ERROR",
                f"method=POST path={self.path} req_model={req_model} ollama_model={ollama_model} "
                f"stream={is_stream} status={exc.code} input_tokens=0 output_tokens=0 "
                f"dropped={dropped_fields} upstream_error={err_body!r}",
                self.log_path,
            )
            self._send_anthropic_error(
                502,
                "api_error",
                f"Upstream Ollama HTTP {exc.code}: {err_body}",
            )
            return
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            log_line(
                "ERROR",
                f"method=POST path={self.path} req_model={req_model} ollama_model={ollama_model} "
                f"stream={is_stream} input_tokens=0 output_tokens=0 "
                f"dropped={dropped_fields} upstream_error={exc!r}",
                self.log_path,
            )
            self._send_anthropic_error(
                502,
                "api_error",
                f"Failed to reach Ollama at {self.ollama_url}: {exc}",
            )
            return

        log_line(
            "INFO",
            f"method=POST path={self.path} req_model={req_model} ollama_model={ollama_model} "
            f"stream={is_stream} input_tokens={input_tokens} output_tokens={output_tokens} "
            f"dropped={dropped_fields}",
            self.log_path,
        )

    def _non_stream_response(
        self,
        upstream_resp: Any,
        msg_id: str,
        response_model: str,
        req_body: dict[str, Any],
    ) -> tuple[int, int]:
        raw = upstream_resp.read().decode("utf-8", errors="replace")
        data = json.loads(raw)
        message_obj = data.get("message") or {}
        text = str(message_obj.get("content") or "")
        if not text and message_obj.get("thinking"):
            text = str(message_obj["thinking"])
        input_tokens = int(data.get("prompt_eval_count") or _estimate_tokens(req_body))
        output_tokens = int(data.get("eval_count") or max(1, len(text) // 4))
        stop_reason = _map_stop_reason(data.get("done_reason"))

        response_payload = {
            "id": msg_id,
            "type": "message",
            "role": "assistant",
            "model": response_model,
            "content": [{"type": "text", "text": text}],
            "stop_reason": stop_reason,
            "stop_sequence": None,
            "usage": {
                "input_tokens": input_tokens,
                "output_tokens": output_tokens,
            },
        }
        self._send_json(200, response_payload)
        return input_tokens, output_tokens

    def _stream_response(
        self,
        upstream_resp: Any,
        msg_id: str,
        response_model: str,
        req_body: dict[str, Any],
    ) -> tuple[int, int]:
        est_input_tokens = _estimate_tokens(req_body)

        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream; charset=utf-8")
        self.send_header("Cache-Control", "no-cache")
        self.send_header("Transfer-Encoding", "chunked")
        self.send_header("Connection", "close")
        self.end_headers()

        # 1. message_start
        self._write_chunk(
            _format_sse(
                "message_start",
                {
                    "type": "message_start",
                    "message": {
                        "id": msg_id,
                        "type": "message",
                        "role": "assistant",
                        "model": response_model,
                        "content": [],
                        "stop_reason": None,
                        "stop_sequence": None,
                        "usage": {
                            "input_tokens": est_input_tokens,
                            "output_tokens": 0,
                        },
                    },
                },
            )
        )

        # 2. content_block_start (text block index 0)
        self._write_chunk(
            _format_sse(
                "content_block_start",
                {
                    "type": "content_block_start",
                    "index": 0,
                    "content_block": {"type": "text", "text": ""},
                },
            )
        )

        input_tokens = est_input_tokens
        output_tokens = 0
        stop_reason = "end_turn"
        emitted_any_content = False
        thinking_buf: list[str] = []

        # 3. content_block_delta for each Ollama NDJSON chunk
        try:
            for raw_line in upstream_resp:
                line = raw_line.decode("utf-8", errors="replace").strip()
                if not line:
                    continue
                try:
                    chunk = json.loads(line)
                except json.JSONDecodeError:
                    log_line("WARN", f"Skipped malformed Ollama stream line: {line[:200]!r}", self.log_path)
                    continue

                msg = chunk.get("message") or {}
                delta_text = msg.get("content") or ""
                thinking_delta = msg.get("thinking") or ""

                if thinking_delta:
                    thinking_buf.append(str(thinking_delta))

                if delta_text:
                    emitted_any_content = True
                    self._write_chunk(
                        _format_sse(
                            "content_block_delta",
                            {
                                "type": "content_block_delta",
                                "index": 0,
                                "delta": {"type": "text_delta", "text": str(delta_text)},
                            },
                        )
                    )

                if chunk.get("done"):
                    if chunk.get("prompt_eval_count") is not None:
                        input_tokens = int(chunk["prompt_eval_count"])
                    if chunk.get("eval_count") is not None:
                        output_tokens = int(chunk["eval_count"])
                    stop_reason = _map_stop_reason(chunk.get("done_reason"))
                    break
        except (OSError, TimeoutError) as exc:
            log_line("ERROR", f"Mid-stream Ollama error: {exc!r}", self.log_path)
            try:
                self._write_chunk(
                    _format_sse(
                        "error",
                        {
                            "type": "error",
                            "error": {
                                "type": "api_error",
                                "message": f"Upstream Ollama stream interrupted: {exc}",
                            },
                        },
                    )
                )
                self._end_chunks()
            except OSError:
                pass
            return input_tokens, output_tokens

        # Fallback if model emitted only thinking tokens with empty content
        if not emitted_any_content and thinking_buf:
            fallback_text = "".join(thinking_buf)
            self._write_chunk(
                _format_sse(
                    "content_block_delta",
                    {
                        "type": "content_block_delta",
                        "index": 0,
                        "delta": {"type": "text_delta", "text": fallback_text},
                    },
                )
            )
            if output_tokens == 0:
                output_tokens = max(1, len(fallback_text) // 4)

        # 4. content_block_stop
        self._write_chunk(
            _format_sse(
                "content_block_stop",
                {"type": "content_block_stop", "index": 0},
            )
        )

        # 5. message_delta
        self._write_chunk(
            _format_sse(
                "message_delta",
                {
                    "type": "message_delta",
                    "delta": {"stop_reason": stop_reason, "stop_sequence": None},
                    "usage": {"output_tokens": output_tokens},
                },
            )
        )

        # 6. message_stop
        self._write_chunk(
            _format_sse("message_stop", {"type": "message_stop"})
        )
        self._end_chunks()
        return input_tokens, output_tokens


class ShimHTTPServer(http.server.ThreadingHTTPServer):
    allow_reuse_address = True

    def __init__(
        self,
        server_address: tuple[str, int],
        ollama_url: str = DEFAULT_OLLAMA_URL,
        ollama_model: str = DEFAULT_OLLAMA_MODEL,
        log_path: str = DEFAULT_LOG_PATH,
        upstream_timeout: float = DEFAULT_TIMEOUT,
    ) -> None:
        super().__init__(server_address, OllamaShimHandler)
        self.ollama_url = ollama_url
        self.ollama_model = ollama_model
        self.log_path = log_path
        self.upstream_timeout = upstream_timeout


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Anthropic Messages API to Ollama /api/chat translation shim"
    )
    parser.add_argument(
        "port",
        nargs="?",
        type=int,
        default=DEFAULT_PORT,
        help=f"Listen port (default: {DEFAULT_PORT})",
    )
    parser.add_argument(
        "-b",
        "--bind",
        default=DEFAULT_HOST,
        help=f"Bind address (default: {DEFAULT_HOST})",
    )
    parser.add_argument(
        "--ollama-url",
        default=DEFAULT_OLLAMA_URL,
        help=f"Upstream Ollama /api/chat URL (default: {DEFAULT_OLLAMA_URL})",
    )
    parser.add_argument(
        "--model",
        default=DEFAULT_OLLAMA_MODEL,
        help=f"Ollama model name (default: {DEFAULT_OLLAMA_MODEL})",
    )
    parser.add_argument(
        "--log",
        default=DEFAULT_LOG_PATH,
        help=f"Log file path (default: {DEFAULT_LOG_PATH})",
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    server = ShimHTTPServer(
        (args.bind, args.port),
        ollama_url=args.ollama_url,
        ollama_model=args.model,
        log_path=args.log,
    )
    log_line(
        "INFO",
        f"Starting Ollama shim on http://{args.bind}:{args.port} -> "
        f"{args.ollama_url} (model={args.model}, log={args.log})",
        args.log,
    )
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        log_line("INFO", "Shutting down Ollama shim (KeyboardInterrupt)", args.log)
    finally:
        server.server_close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
