"""End-to-end HTTP tests using a real gateway and a loopback Ollama stand-in."""

import gzip
import http.client
import http.server
import json
import os
import subprocess
import sys
from pathlib import Path
import tempfile
import threading
import unittest

import ollama_shim as shim


TOOL = {
    "name": "lookup",
    "description": "Return the value of a key.",
    "input_schema": {
        "type": "object",
        "properties": {"key": {"type": "string"}},
        "required": ["key"],
    },
}
CALL = {"type": "tool_use", "id": "toolu_01", "name": "lookup", "input": {"key": "π"}}
RESULT = {"type": "tool_result", "tool_use_id": CALL["id"], "content": "3.14159"}
PROMPT = {"role": "user", "content": "Look up π."}


def request_body(**changes):
    return {
        "model": "client-model",
        "max_tokens": 128,
        "system": [{"type": "text", "text": "Use the lookup tool."}],
        "tools": [TOOL],
        "messages": [PROMPT],
        **changes,
    }


def assistant(content, reason="end_turn"):
    return {
        "id": "msg_1",
        "type": "message",
        "role": "assistant",
        "model": "local-test",
        "content": content,
        "stop_reason": reason,
        "stop_sequence": None,
        "usage": {"input_tokens": 40, "output_tokens": 8},
    }


def events_for(block, deltas, reason):
    start = assistant([], None)
    start["usage"]["output_tokens"] = 0
    return [
        {"type": "message_start", "message": start},
        {"type": "content_block_start", "index": 0, "content_block": block},
        *({"type": "content_block_delta", "index": 0, "delta": d} for d in deltas),
        {"type": "content_block_stop", "index": 0},
        {"type": "message_delta", "delta": {"stop_reason": reason, "stop_sequence": None},
         "usage": {"output_tokens": 8}},
        {"type": "message_stop"},
    ]


def text_events():
    return events_for({"type": "text", "text": ""}, [
        {"type": "text_delta", "text": "π = "},
        {"type": "text_delta", "text": "3.14159"},
    ], "end_turn")


def encode_sse(events):
    return "".join(
        f"event: {event['type']}\r\ndata: {json.dumps(event, ensure_ascii=False)}\r\n\r\n"
        for event in events
    ).encode()


def decode_sse(body):
    return [json.loads(line[5:]) for line in body.decode().splitlines() if line.startswith("data:")]


class MockOllama(http.server.BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_POST(self):
        payload = self.rfile.read(int(self.headers["Content-Length"]))
        self.server.requests.append((self.path, self.headers, json.loads(payload)))
        reply = self.server.reply
        if callable(reply):
            reply = reply(json.loads(payload))
        status, mime, body, headers = reply
        self.send_response(status)
        self.send_header("Content-Type", mime)
        chunked = headers.get("Transfer-Encoding") == "chunked"
        if not chunked:
            self.send_header("Content-Length", str(len(body)))
        for name, value in headers.items():
            self.send_header(name, value)
        self.end_headers()
        if hasattr(self.server, "first_delta_read"):
            split = self.server.split
            self.wfile.write(body[:split])
            self.wfile.flush()
            self.server.live = self.server.first_delta_read.wait(timeout=2)
            body = body[split:]
        if chunked:
            for start in range(0, len(body), 7):
                part = body[start:start + 7]
                self.wfile.write(b"%x\r\n" % len(part) + part + b"\r\n")
            self.wfile.write(b"0\r\n\r\n")
        else:
            self.wfile.write(body)


class GatewayTest(unittest.TestCase):
    def serve(self, server):
        thread = threading.Thread(target=server.serve_forever, args=(0.01,), daemon=True)
        thread.start()
        self.addCleanup(server.server_close)
        self.addCleanup(thread.join, 2)
        self.addCleanup(server.shutdown)
        return server

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.upstream = self.serve(http.server.ThreadingHTTPServer(("127.0.0.1", 0), MockOllama))
        self.upstream.requests = []
        self.upstream.reply = (500, "application/json", b'{"error":"unexpected request"}', {})
        self.gateway = self.serve(shim.ShimHTTPServer(
            ("127.0.0.1", 0),
            ollama_url=f"http://127.0.0.1:{self.upstream.server_port}/api/chat",
            ollama_model="local-test",
            log_path=os.path.join(tmp.name, "gateway.log"),
            upstream_timeout=3,
        ))

    def post(self, payload, path="/v1/messages", compressed=False):
        body = json.dumps(payload, ensure_ascii=False).encode()
        headers = {
            "Content-Type": "application/json",
            "anthropic-version": "2023-06-01",
            "Authorization": "Bearer test-only-secret",
            "x-api-key": "test-only-secret",
            "Cookie": "session=test-only-secret",
            "X-Custom-Token": "test-only-secret",
        }
        if compressed:
            headers["Content-Encoding"] = "gzip"
            body = gzip.compress(body)
        client = http.client.HTTPConnection(*self.gateway.server_address, timeout=5)
        try:
            client.request("POST", path, body, headers)
            response = client.getresponse()
            return response.status, response.headers, response.read()
        finally:
            client.close()

    def stream(self, events):
        self.upstream.reply = (200, "text/event-stream; charset=utf-8", encode_sse(events), {})
        status, headers, raw = self.post(request_body(stream=True))
        self.assertEqual(status, 200)
        self.assertEqual(headers.get_content_type(), "text/event-stream")
        return decode_sse(raw)

    def test_tool_roundtrip_preserves_history_and_strips_secrets(self):
        req = request_body(tool_choice={"type": "tool", "name": "lookup"}, stream=False)
        reply = assistant([CALL], "tool_use")
        self.upstream.reply = (200, "application/json", json.dumps(reply).encode(), {})
        status, _, body = self.post(req, "/v1/messages?beta=true", compressed=True)
        self.assertEqual(status, 200)
        self.assertEqual(json.loads(body), reply)
        path, headers, sent = self.upstream.requests[0]
        self.assertEqual(path.partition("?")[0], "/v1/messages")
        self.assertEqual(sent, dict(req, model="local-test"))
        self.assertNotIn("test-only-secret", str(headers))

        followup = request_body(messages=[
            PROMPT, {"role": "assistant", "content": [CALL]}, {"role": "user", "content": [RESULT]},
        ])
        final = assistant([{"type": "text", "text": "3.14159"}])
        self.upstream.reply = (200, "application/json", json.dumps(final).encode(), {})
        status, _, body = self.post(followup)
        self.assertEqual(status, 200)
        self.assertEqual(json.loads(body), final)
        self.assertEqual(self.upstream.requests[1][2], dict(followup, model="local-test"))

    def test_streamed_tool_produces_structured_arguments(self):
        events = events_for(dict(CALL, input={}), [
            {"type": "input_json_delta", "partial_json": '{"key":'},
            {"type": "input_json_delta", "partial_json": '"π"}'},
        ], "tool_use")
        got = self.stream(events)
        self.assertEqual(got, events)
        pieces = [x["delta"]["partial_json"] for x in got if x["type"] == "content_block_delta"]
        self.assertEqual(json.loads("".join(pieces)), CALL["input"])
        self.assertEqual(self.upstream.requests[0][2]["tools"], [TOOL])

    def test_normal_text_stream(self):
        events = text_events()
        self.assertEqual(self.stream(events), events)

    def test_first_delta_arrives_before_generation_finishes(self):
        events = text_events()
        self.upstream.reply = (200, "text/event-stream", encode_sse(events), {})
        # Withhold the rest until the client sees the first text, or until timeout.
        self.upstream.split = len(encode_sse(events[:3]))
        self.upstream.first_delta_read = threading.Event()
        client = http.client.HTTPConnection(*self.gateway.server_address, timeout=5)
        try:
            client.request("POST", "/v1/messages", json.dumps(request_body(stream=True)),
                           {"Content-Type": "application/json"})
            response = client.getresponse()
            received = []
            for line in response:
                received.extend(decode_sse(line))
                if received and received[-1] == events[2]:
                    self.upstream.first_delta_read.set()
            self.assertEqual(received, events)
            self.assertTrue(self.upstream.live, "gateway buffered the stream until EOF")
        finally:
            self.upstream.first_delta_read.set()
            client.close()

    def assert_stream_failed(self, events):
        received = self.stream(events)
        types = [e["type"] for e in received]
        self.assertNotIn("message_stop", types)
        self.assertEqual(types.count("error"), 1)
        self.assertEqual(types[-1], "error")
        self.assertTrue(received[-1]["error"]["message"])
        self.assertNotIn("message_delta", types)

    def test_stream_error_is_not_reported_as_completion(self):
        error = {"type": "error", "error": {"type": "api_error", "message": "out of memory"}}
        self.assert_stream_failed(text_events()[:3] + [error])

    def test_eof_in_text_block_is_an_error(self):
        self.assert_stream_failed(text_events()[:3])

    def test_missing_message_stop_is_an_error(self):
        self.assert_stream_failed(text_events()[:-1])

    def test_count_tokens_stays_local(self):
        status, _, body = self.post(request_body(), "/v1/messages/count_tokens?beta=true")
        self.assertEqual(status, 200)
        self.assertGreater(json.loads(body)["input_tokens"], 0)
        self.assertEqual(self.upstream.requests, [])

    def test_rate_limit_preserves_status_and_retry_after(self):
        error = {"type": "error", "error": {"type": "rate_limit_error", "message": "slow down"}}
        self.upstream.reply = (429, "application/json", json.dumps(error).encode(), {"Retry-After": "17"})
        status, headers, body = self.post(request_body(stream=True))
        self.assertEqual(status, 429)
        self.assertEqual(headers["Retry-After"], "17")
        self.assertEqual(json.loads(body)["type"], "error")

    def test_wrong_dialect_and_200_error_are_rejected(self):
        for stream, mime, data in [
            (False, "application/json", b'{"error":"overloaded"}'),
            (True, "application/json", b'{"error":"overloaded"}'),
            (True, "application/x-ndjson", b'{"done":true}'),
            (False, "application/json", b'{"done":true,"message":{"content":"wrong API"}}'),
            (False, "application/json", json.dumps(assistant([], "tool_use")).encode()),
        ]:
            with self.subTest(mime=mime, data=data):
                self.upstream.reply = (200, mime, data, {})
                status, _, body = self.post(request_body(stream=stream))
                self.assertEqual(status, 502)
                self.assertEqual(json.loads(body)["type"], "error")

    def test_bad_streams_cannot_finish_successfully(self):
        events = text_events()
        missing_tool = events_for({"type": "text", "text": ""}, [], "tool_use")
        for broken in [events[1:], events[:-2] + events[-1:], events[:3] + events[-2:],
                       missing_tool, events[:-1] + [{"type": "error", "error": {
                           "type": "api_error", "message": "failed after final delta"}}]]:
            with self.subTest(broken=broken):
                self.assert_stream_failed(broken)

    def test_malformed_event_stops_stream(self):
        events = text_events()
        stream = encode_sse(events[:3]) + b"event: content_block_delta\ndata: {bad}\n\n" + encode_sse(events[3:])
        self.upstream.reply = (200, "text/event-stream", stream, {})
        status, _, raw = self.post(request_body(stream=True))
        self.assertEqual(status, 200)
        got = decode_sse(raw)
        self.assertEqual(got[:-1], events[:3])
        self.assertEqual(got[-1]["type"], "error")

    def test_chunked_in_both_directions_with_ping(self):
        events = [{"type": "ping"}, *text_events()]
        wire = b": heartbeat\n\n" + encode_sse(events)
        self.upstream.reply = (200, "text/event-stream", wire, {"Transfer-Encoding": "chunked"})
        client = http.client.HTTPConnection(*self.gateway.server_address, timeout=5)
        self.addCleanup(client.close)
        data = gzip.compress(json.dumps(request_body(stream=True)).encode())
        client.request("POST", "/v1/messages", iter([data[:5], data[5:]]),
                       {"Content-Encoding": "gzip", "Content-Type": "application/json"}, encode_chunked=True)
        response = client.getresponse()
        self.assertEqual(response.status, 200)
        self.assertEqual(decode_sse(response.read()), events)

    def test_multiple_tools_and_thinking_stay_structured(self):
        thinking = events_for({"type": "thinking", "thinking": ""},
                              [{"type": "thinking_delta", "thinking": "fixture"}], "end_turn")
        events = thinking[:-2]
        for index in (1, 2):
            tool = events_for(dict(CALL, id=f"call_{index}", input={}),
                              [{"type": "input_json_delta", "partial_json": '{"key":"value"}'}], "tool_use")
            events.extend(dict(e, index=index) for e in tool[1:-2])
        events += tool[-2:]
        self.assertEqual(self.stream(events), events)

    def test_unknown_route_and_redirect_never_forward_credentials(self):
        self.assertEqual(self.post(request_body(), "/v1/files")[0], 404)
        self.assertFalse(self.upstream.requests)
        self.upstream.reply = (307, "text/plain", b"", {"Location": "/different"})
        self.assertEqual(self.post(request_body())[0], 502)
        self.assertEqual(len(self.upstream.requests), 1)

    def test_invalid_requests_are_rejected_locally(self):
        for payload in ([], {"messages": {}}, request_body(stream="true")):
            self.assertEqual(self.post(payload)[0], 400)
        self.assertFalse(self.upstream.requests)

    def test_native_endpoint_normalization(self):
        for suffix in ("", "/", "/v1/", "/v1/messages", "/api/chat/"):
            target = shim.messages_endpoint("http://localhost:11434/prefix" + suffix)
            self.assertEqual(target.geturl(), "http://localhost:11434/prefix/v1/messages")
        for invalid in ("abc", "ftp://host", "https://user:pass@host", "http://host/?token=value"):
            with self.assertRaises(ValueError):
                shim.messages_endpoint(invalid)

    def test_smoke_script_roundtrip_with_mock_model(self):
        def reply(request):
            if len(request["messages"]) == 1:
                call = dict(CALL, name="get_code", input={"slot": "sample"})
                return 200, "application/json", json.dumps(assistant([call], "tool_use")).encode(), {}
            result = request["messages"][-1]["content"][0]
            events = events_for({"type": "text", "text": ""},
                                [{"type": "text_delta", "text": result["content"]}], "end_turn")
            return 200, "text/event-stream", encode_sse(events), {}

        self.upstream.reply = reply
        script = Path(__file__).resolve().parents[1] / "scripts" / "smoke_ollama.py"
        result = subprocess.run([sys.executable, "-B", str(script), "--port", str(self.gateway.server_port)],
                                capture_output=True, text=True, timeout=10)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.count("PASS"), 2)
        history = self.upstream.requests[1][2]["messages"]
        self.assertEqual(history[1]["content"][0]["id"], history[2]["content"][0]["tool_use_id"])

    def test_model_map_routes_claude_tiers_to_local_ollama_models(self):
        rules = shim.parse_model_map(
            "haiku=qwen3.5:4b,sonnet=gemma4-64k,opus=gemma4:12b,claude-sonnet-4-5=exact-sonnet"
        )
        mapped = self.serve(shim.ShimHTTPServer(
            ("127.0.0.1", 0),
            ollama_url=f"http://127.0.0.1:{self.upstream.server_port}",
            ollama_model="fallback-model",
            model_map=rules,
            upstream_timeout=3,
        ))
        self.upstream.reply = (200, "application/json", json.dumps(assistant([{"type": "text", "text": "ok"}])).encode(), {})

        def send_to_mapped(model_name):
            client = http.client.HTTPConnection(*mapped.server_address, timeout=5)
            try:
                client.request("POST", "/v1/messages",
                               json.dumps(request_body(model=model_name)),
                               {"Content-Type": "application/json"})
                resp = client.getresponse()
                resp.read()
                self.assertEqual(resp.status, 200)
            finally:
                client.close()

        send_to_mapped("claude-haiku-4-5-20251001")
        send_to_mapped("claude-sonnet-4-6")
        send_to_mapped("claude-sonnet-4-5")
        send_to_mapped("claude-opus-4-7")
        send_to_mapped("unmapped-custom-model")

        routed = [req[2]["model"] for req in self.upstream.requests]
        self.assertEqual(routed, [
            "qwen3.5:4b",
            "gemma4-64k",
            "exact-sonnet",
            "gemma4:12b",
            "fallback-model",
        ])

        # Verify /health exposes the active model_map
        client = http.client.HTTPConnection(*mapped.server_address, timeout=5)
        try:
            client.request("GET", "/health")
            resp = client.getresponse()
            health = json.loads(resp.read())
            self.assertEqual(resp.status, 200)
            self.assertEqual(health["model_map"]["haiku"], "qwen3.5:4b")
            self.assertEqual(health["model_map"]["opus"], "gemma4:12b")
        finally:
            client.close()

    def test_model_map_parsing_json_and_validation(self):
        parsed = shim.parse_model_map('{"haiku": "qwen3.5:4b", "fable*": "gemma4:12b"}')
        self.assertEqual(shim.resolve_model("fable-5-2", "default", parsed), "gemma4:12b")
        self.assertEqual(shim.resolve_model("claude-haiku-4-5", "default", parsed), "qwen3.5:4b")
        for bad in ("no-equals-sign", "=missing-key", "missing-val=", "[1,2,3]"):
            with self.assertRaises(ValueError):
                shim.parse_model_map(bad)


if __name__ == "__main__":
    unittest.main()
