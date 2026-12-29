#!/usr/bin/env python3
"""Local Claude Code gateway to Ollama's native Messages API. Python 3.10+."""

from __future__ import annotations

import argparse
import datetime as dt
import fnmatch
import gzip
import http.client as http
import http.server as server
import io
import json
import math
import os
import re
import sys
import threading
import time
import urllib.parse as url
import zlib
from contextlib import closing

DEFAULT_HOST = os.getenv("SHIM_HOST", "127.0.0.1")
DEFAULT_PORT = int(os.getenv("SHIM_PORT", "8790"))
DEFAULT_OLLAMA_URL = os.getenv("OLLAMA_URL", "http://host.docker.internal:11434")
DEFAULT_OLLAMA_MODEL = os.getenv("OLLAMA_MODEL", "deepseek-v4.1-flash")
DEFAULT_MODEL_MAP = os.getenv("OLLAMA_MODEL_MAP", "")
DEFAULT_LOG_PATH = os.getenv("SHIM_LOG", "")
DEFAULT_TIMEOUT = float(os.getenv("OLLAMA_TIMEOUT", "300"))
MAX_BODY = 32 * 1024 * 1024
MAX_EVENT = 8 * 1024 * 1024
LOG_LOCK = threading.Lock()


def parse_model_map(spec: str | list[str] | dict[str, str] | None) -> list[tuple[str, str]]:
    """Parse model routing rules from CSV ('haiku=qwen3.5:4b,opus=gemma4:12b'),
    repeatable CLI args, or a JSON object string/dict.
    """
    if not spec:
        return []
    if isinstance(spec, dict):
        items = list(spec.items())
    else:
        raw_entries = [spec] if isinstance(spec, str) else list(spec)
        items = []
        for entry in raw_entries:
            if isinstance(entry, tuple) and len(entry) == 2:
                items.append(entry)
                continue
            text = entry.strip()
            if not text:
                continue
            if text.startswith("{"):
                parsed = json.loads(text)
                if not isinstance(parsed, dict):
                    raise ValueError("JSON model map must be an object of {pattern: ollama_model}")
                items.extend(parsed.items())
            else:
                for part in text.split(","):
                    part = part.strip()
                    if not part:
                        continue
                    key, sep, value = part.partition("=")
                    if not sep:
                        raise ValueError(f"Expected pattern=model in model map entry: {part!r}")
                    items.append((key, value))
    rules: list[tuple[str, str]] = []
    for key, value in items:
        if not isinstance(key, str) or not isinstance(value, str):
            raise ValueError("Model map keys and values must be strings")
        k, v = key.strip(), value.strip()
        if not k or not v:
            raise ValueError(f"Empty pattern or target model in model map: {key!r}={value!r}")
        rules.append((k, v))
    return rules


def resolve_model(requested: object, default_model: str,
                  model_map: list[tuple[str, str]]) -> str:
    """Resolve an incoming Anthropic model ID to a local Ollama model tag."""
    if not model_map or not isinstance(requested, str) or not requested.strip():
        return default_model
    req = requested.strip().lower()
    # 1. Exact case-insensitive match wins first.
    for pattern, target in model_map:
        if pattern.lower() == req:
            return target
    # 2. Glob (if wildcards present) or case-insensitive substring match in order.
    for pattern, target in model_map:
        pat = pattern.lower()
        if ("*" in pat or "?" in pat) and fnmatch.fnmatchcase(req, pat):
            return target
        if pat in req:
            return target
    return default_model


def messages_endpoint(value: str) -> url.SplitResult:
    """Accept a server root, a native endpoint or the previous /api/chat setting."""
    target = url.urlsplit(value)
    if (target.scheme not in ("http", "https") or not target.hostname
            or target.username is not None or target.query or target.fragment
            or target.port == 0):
        raise ValueError("Expected an HTTP(S) Ollama URL without credentials or query")
    path = target.path.rstrip("/")
    for suffix in ("/api/chat", "/v1/messages", "/v1"):
        if path.endswith(suffix):
            path = path[:-len(suffix)]
            break
    return target._replace(path=path + "/v1/messages")


def encode(obj: object) -> bytes:
    return json.dumps(obj, separators=(",", ":"), allow_nan=False).encode()


def decode(raw: bytes) -> dict:
    obj = json.loads(raw.decode("utf-8"))
    if not isinstance(obj, dict):
        raise ValueError("Expected a JSON object")
    return obj


def error(message: str, kind: str = "api_error") -> dict:
    return {"type": "error", "error": {"type": kind, "message": message}}


def estimate_tokens(payload: dict) -> int:
    subset = {k: payload.get(k) for k in ("system", "messages", "tools")}
    return max(1, len(json.dumps(subset, ensure_ascii=False)) // 4)


class TooLarge(ValueError):
    pass


def read_exact(stream, size: int) -> bytes:
    data = stream.read(size)
    if len(data) != size:
        raise ValueError("Incomplete HTTP request")
    return data


def read_body(stream, headers) -> dict:
    """Support gzip and chunked requests. Cap both wire bytes and decoded bytes."""
    lengths = headers.get_all("Content-Length", [])
    transfer = ",".join(headers.get_all("Transfer-Encoding", [])).strip().lower()
    if transfer:
        if transfer != "chunked" or lengths:
            raise ValueError("Invalid transfer encoding")
        body = bytearray()
        while True:
            line = stream.readline(8192)
            size = line.partition(b";")[0].strip()
            if not line.endswith(b"\r\n") or not re.fullmatch(rb"[0-9a-fA-F]{1,16}", size):
                raise ValueError("Invalid chunk header")
            n = int(size, 16)
            if n == 0:
                http.parse_headers(stream)
                break
            if len(body) + n > MAX_BODY:
                raise TooLarge
            body.extend(read_exact(stream, n))
            if read_exact(stream, 2) != b"\r\n":
                raise ValueError("Invalid chunk terminator")
    else:
        if len(lengths) != 1 or not re.fullmatch(r"[0-9]+", lengths[0]):
            raise ValueError("Missing or invalid Content-Length")
        n = int(lengths[0])
        if n > MAX_BODY:
            raise TooLarge
        body = read_exact(stream, n)

    encoding = headers.get("Content-Encoding", "identity").lower()
    if encoding == "gzip":
        with gzip.GzipFile(fileobj=io.BytesIO(body)) as compressed:
            body = compressed.read(MAX_BODY + 1)
        if len(body) > MAX_BODY:
            raise TooLarge
    elif encoding != "identity":
        raise ValueError("Unsupported encoding")
    return decode(body)


def events(upstream):
    """Read complete SSE records independently of HTTP chunk boundaries."""
    name = b""
    data = []
    size = 0
    while True:
        line = upstream.readline(MAX_EVENT + 1)
        if not line:
            raise ValueError("Stream ended before message_stop")
        size += len(line)
        if size > MAX_EVENT:
            raise TooLarge
        line = line.rstrip(b"\r\n")
        if line:
            key, _, value = line.partition(b":")
            if key == b"event":
                name = value.strip()
            elif key == b"data":
                data.append(value.removeprefix(b" "))
            continue
        if data:
            event = decode(b"\n".join(data))
            kind = event.get("type")
            if not isinstance(kind, str) or not re.fullmatch(r"[a-zA-Z0-9_.-]+", kind):
                raise ValueError("Invalid SSE event")
            if name and name != kind.encode():
                raise ValueError("Conflicting SSE event types")
            yield event
        elif name:
            raise ValueError("Missing SSE data")
        else:
            yield None  # Forward comment heartbeats without exposing their contents.
        name, data, size = b"", [], 0


def validated_events(upstream):
    """Forward content immediately. Commit the stop reason only on message_stop."""
    started = False
    saw_tool = False
    open_blocks = set()
    terminal = None
    for event in events(upstream):
        if event is None:
            yield None
            continue
        kind = event["type"]
        if kind == "error":
            yield event if isinstance(event.get("error"), dict) else error("Ollama stream error")
            return
        if "error" in event:
            raise ValueError("Upstream error")
        if kind == "ping":
            yield event
            continue
        if kind == "message_start":
            if started or not isinstance(event.get("message"), dict):
                raise ValueError("Invalid message_start")
            started = True
        elif not started:
            raise ValueError("Missing message_start")
        elif kind == "message_stop":
            if terminal is None or open_blocks:
                raise ValueError("Premature message_stop")
            yield terminal
            yield event
            return
        elif terminal is not None:
            raise ValueError("Unexpected event after final message_delta")
        elif kind in ("content_block_start", "content_block_delta", "content_block_stop"):
            index = event.get("index")
            if type(index) is not int or index < 0:
                raise ValueError("Invalid block index")
            if kind == "content_block_start":
                if index in open_blocks or not isinstance(event.get("content_block"), dict):
                    raise ValueError("Invalid content block")
                if event["content_block"].get("type") == "tool_use":
                    saw_tool = True
                open_blocks.add(index)
            elif index not in open_blocks:
                raise ValueError("Missing content_block_start")
            elif kind == "content_block_stop":
                open_blocks.remove(index)
            elif not isinstance(event.get("delta"), dict):
                raise ValueError("Invalid content block delta")
        elif kind == "message_delta":
            delta = event.get("delta")
            if not isinstance(delta, dict):
                raise ValueError("Invalid message_delta")
            if delta.get("stop_reason"):
                if open_blocks or not isinstance(delta["stop_reason"], str):
                    raise ValueError("Invalid stop reason or incomplete block")
                if delta["stop_reason"] == "tool_use" and not saw_tool:
                    raise ValueError("Missing tool call")
                terminal = event
                continue
        yield event


class ShimHTTPServer(server.ThreadingHTTPServer):
    def __init__(self, server_address, ollama_url=DEFAULT_OLLAMA_URL,
                 ollama_model=DEFAULT_OLLAMA_MODEL, log_path=DEFAULT_LOG_PATH,
                 upstream_timeout=DEFAULT_TIMEOUT, model_map=None):
        self.endpoint = messages_endpoint(ollama_url)
        self.ollama_url = self.endpoint.geturl()
        self.ollama_model = ollama_model
        if not ollama_model or not ollama_model.strip():
            raise ValueError("Set OLLAMA_MODEL to an installed model")
        self.model_map = parse_model_map(model_map)
        if not math.isfinite(upstream_timeout) or upstream_timeout <= 0:
            raise ValueError("Timeout must be positive")
        self.upstream_timeout = upstream_timeout
        self.log_path = log_path
        super().__init__(server_address, OllamaShimHandler)

    def resolve_model(self, requested):
        return resolve_model(requested, self.ollama_model, self.model_map)

    def audit(self, **fields):
        stamp = dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")
        line = json.dumps({"time": stamp, **fields})
        with LOG_LOCK:
            print(line, file=sys.stderr, flush=True)
            if self.log_path:
                try:
                    os.makedirs(os.path.dirname(self.log_path) or ".", exist_ok=True)
                    with open(self.log_path, "a", encoding="utf-8") as log:
                        print(line, file=log)
                except OSError:
                    print("Cannot append to SHIM_LOG", file=sys.stderr)


class OllamaShimHandler(server.BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    server_version = "DeClaude/1"
    timeout = 60
    response_started = False

    def end_headers(self):
        self.response_started = True
        super().end_headers()

    def log_message(self, format, *args):
        # The default access log includes raw query strings.
        pass

    def send_json(self, status, body, retry_after=None):
        data = encode(body)
        self.close_connection = True
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Connection", "close")
        if retry_after and "\r" not in retry_after and "\n" not in retry_after:
            self.send_header("Retry-After", retry_after)
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        if self.path.partition("?")[0] in ("/", "/health", "/healthz"):
            info = {"status": "ok", "ollama_model": self.server.ollama_model,
                    "ollama_url": self.server.ollama_url}
            if self.server.model_map:
                info["model_map"] = dict(self.server.model_map)
            self.send_json(200, info)
        else:
            self.send_json(404, error("Unknown endpoint", "not_found_error"))

    def do_POST(self):
        path = self.path.partition("?")[0]
        if path not in ("/v1/messages", "/v1/messages/count_tokens"):
            self.send_json(404, error("Unknown endpoint", "not_found_error"))
            return
        try:
            body = read_body(self.rfile, self.headers)
            if not isinstance(body.get("stream", False), bool):
                raise ValueError("Expected boolean stream")
            if not isinstance(body.get("messages"), list):
                raise ValueError("Expected messages")
            requested_model = body.get("model")
            resolved_model = self.server.resolve_model(requested_model)
            body["model"] = resolved_model
            request = encode(body)
        except TooLarge:
            self.send_json(413, error("Request exceeds 32 MiB", "request_too_large"))
            return
        except (ValueError, EOFError, gzip.BadGzipFile, zlib.error, http.HTTPException, RecursionError):
            self.send_json(400, error("Invalid Messages request", "invalid_request_error"))
            return

        if path.endswith("/count_tokens"):
            self.send_json(200, {"input_tokens": estimate_tokens(body)})
            return
        started = time.monotonic()
        self.stats = {"model": resolved_model, "stream": body.get("stream", False)}
        if self.server.model_map and isinstance(requested_model, str):
            self.stats["requested_model"] = requested_model
        try:
            self.proxy(request, body.get("stream", False))
        except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
            self.stats["result"] = "disconnected"
        finally:
            self.server.audit(**self.stats, ms=round(1000 * (time.monotonic() - started)))

    def proxy(self, request, stream):
        endpoint = self.server.endpoint
        transport = http.HTTPSConnection if endpoint.scheme == "https" else http.HTTPConnection
        # A new connection and a fixed header list avoid redirects, env proxies,
        # client auth/cookies, hop-by-hop headers and client-controlled routes.
        headers = {"Content-Type": "application/json", "anthropic-version": "2023-06-01",
                   "Accept": "text/event-stream" if stream else "application/json"}
        self.stats["result"] = "upstream_error"
        try:
            with closing(transport(endpoint.hostname, endpoint.port,
                                   timeout=self.server.upstream_timeout)) as conn:
                conn.request("POST", endpoint.path, body=request, headers=headers)
                with conn.getresponse() as upstream:
                    self.stats["upstream_status"] = upstream.status
                    if 400 <= upstream.status < 600:
                        raw = upstream.read(65536)
                        try:
                            payload = decode(raw)
                            if payload.get("type") != "error" or not isinstance(payload.get("error"), dict):
                                raise ValueError
                        except (ValueError, RecursionError):
                            payload = error(f"Ollama returned HTTP {upstream.status}")
                        self.send_json(upstream.status, payload, upstream.getheader("Retry-After"))
                        return
                    if upstream.status != 200:
                        raise ValueError("Unexpected HTTP status")
                    if stream:
                        if upstream.headers.get_content_type() != "text/event-stream":
                            raise ValueError("Expected SSE from Ollama")
                        self.relay_stream(upstream)
                        return
                    raw = upstream.read(MAX_BODY + 1)
                    if len(raw) > MAX_BODY or upstream.length:
                        raise ValueError("Oversized or truncated response")
                    response = decode(raw)
                    if (response.get("type") != "message" or "error" in response
                            or not isinstance(response.get("content"), list)
                            or not isinstance(response.get("stop_reason"), str)
                            or not response["stop_reason"]):
                        raise ValueError("Invalid message")
                    if response["stop_reason"] == "tool_use" and not any(
                        isinstance(b, dict) and b.get("type") == "tool_use" for b in response["content"]
                    ):
                        raise ValueError("Missing tool call")
                    self.usage(response)
                    self.send_json(200, response)
                    self.stats["result"] = "ok"
        except (http.HTTPException, OSError, ValueError, RecursionError) as exc:
            if self.response_started:
                self.stats["result"] = "disconnected"
            elif isinstance(exc, TimeoutError):
                self.send_json(504, error("Ollama timed out"))
            else:
                self.send_json(502, error("Ollama unavailable or invalid /v1/messages response"))

    def usage(self, payload):
        counts = payload.get("usage")
        if isinstance(counts, dict):
            for key in ("input_tokens", "output_tokens"):
                if type(counts.get(key)) is int:
                    self.stats[key] = counts[key]

    def send_event(self, event):
        if event is None:
            record = b": ping\n\n"
        else:
            record = b"event: " + event["type"].encode() + b"\ndata: " + encode(event) + b"\n\n"
        self.wfile.write(b"%x\r\n" % len(record) + record + b"\r\n")
        self.wfile.flush()

    def relay_stream(self, upstream):
        self.close_connection = True
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream; charset=utf-8")
        self.send_header("Cache-Control", "no-cache")
        self.send_header("Transfer-Encoding", "chunked")
        self.send_header("Connection", "close")
        self.end_headers()
        # Once the HTTP status is sent, a failure must be an SSE error.
        try:
            for event in validated_events(upstream):
                if event:
                    if event["type"] == "message_start":
                        self.usage(event["message"])
                    elif event["type"] == "message_delta":
                        self.usage(event)
                    elif event["type"] == "message_stop":
                        self.stats["result"] = "ok"
                self.send_event(event)
        except (http.HTTPException, OSError, ValueError, RecursionError):
            self.send_event(error("Invalid or interrupted Ollama stream"))
        self.wfile.write(b"0\r\n\r\n")


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.ArgumentDefaultsHelpFormatter)
    parser.add_argument("port", nargs="?", type=int, default=DEFAULT_PORT, help="Listen port")
    parser.add_argument("-b", "--bind", default=DEFAULT_HOST, help="Bind address")
    parser.add_argument("--ollama-url", default=DEFAULT_OLLAMA_URL, help="Ollama server URL")
    parser.add_argument("--model", default=DEFAULT_OLLAMA_MODEL, help="Default/fallback Ollama model")
    parser.add_argument("--model-map", action="append", default=None,
                        help="Map Claude model names/tiers to Ollama tags (e.g. haiku=qwen3.5:4b,sonnet=gemma4-64k,opus=gemma4:12b; repeatable or JSON)")
    parser.add_argument("--log", default=DEFAULT_LOG_PATH, help="Optional JSONL log path")
    parser.add_argument("--timeout", type=float, default=DEFAULT_TIMEOUT, help="Socket timeout in seconds")
    args = parser.parse_args(argv)
    raw_map = args.model_map if args.model_map is not None else DEFAULT_MODEL_MAP
    try:
        instance = ShimHTTPServer((args.bind, args.port), args.ollama_url,
                                  args.model, args.log, args.timeout, model_map=raw_map)
    except (ValueError, OSError, OverflowError) as exc:
        parser.error(str(exc))
    with instance:
        startup = {"listen": instance.server_address, "model": instance.ollama_model,
                   "upstream": instance.ollama_url}
        if instance.model_map:
            startup["model_map"] = dict(instance.model_map)
        instance.audit(**startup)
        try:
            instance.serve_forever()
        except KeyboardInterrupt:
            pass


if __name__ == "__main__":
    main()
