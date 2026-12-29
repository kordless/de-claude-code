#!/usr/bin/env python3
"""Exercise a live local gateway using a synthetic tool and a fresh one-time code."""

import argparse
import http.client
import json
import secrets
import sys
from contextlib import closing


TOOL = {
    "name": "get_code",
    "description": "Get the current verification code for a named slot.",
    "input_schema": {
        "type": "object",
        "properties": {"slot": {"type": "string", "enum": ["sample"]}},
        "required": ["slot"],
        "additionalProperties": False,
    },
}


class CheckFailed(Exception):
    pass


def events(response):
    data = []
    for line in response:
        line = line.rstrip(b"\r\n")
        if line.startswith(b"data:"):
            data.append(line[5:].lstrip(b" "))
        elif not line and data:
            yield json.loads(b"\n".join(data))
            data.clear()


def check_stream(response, code):
    if response.headers.get_content_type() != "text/event-stream":
        raise CheckFailed("expected a server-sent event stream")
    started = False
    reason = None
    text = []
    for event in events(response):
        kind = event["type"]
        if kind == "error":
            raise CheckFailed("gateway emitted a stream error")
        if kind == "ping":
            continue
        if not started:
            if kind != "message_start":
                raise CheckFailed("missing message_start")
            started = True
        elif kind == "content_block_delta" and event["delta"]["type"] == "text_delta":
            text.append(event["delta"]["text"])
        elif kind == "message_delta":
            reason = event["delta"].get("stop_reason") or reason
        elif kind == "message_stop":
            if reason != "end_turn":
                raise CheckFailed("expected end_turn before message_stop")
            if code not in "".join(text):
                raise CheckFailed("the assistant did not return the fresh tool result")
            return
    raise CheckFailed("stream ended without message_stop")


def submit(args, messages, code=None):
    request = {
        "model": args.model, "max_tokens": 2048, "tools": [TOOL],
        "messages": messages, "stream": code is not None,
    }
    headers = {"Content-Type": "application/json", "anthropic-version": "2023-06-01"}
    # Direct loopback HTTP, with no environment proxies or redirect handling.
    with closing(http.client.HTTPConnection("127.0.0.1", args.port, timeout=args.timeout)) as conn:
        conn.request("POST", "/v1/messages", json.dumps(request), headers)
        with conn.getresponse() as response:
            if response.status != 200:
                raise CheckFailed(f"gateway returned HTTP {response.status}")
            if code is None:
                return json.load(response)
            check_stream(response, code)


def run(args):
    messages = [{
        "role": "user",
        "content": "Call get_code once with slot 'sample'. Then reply with only the code it returns.",
    }]
    result = submit(args, messages)
    calls = [block for block in result["content"] if block["type"] == "tool_use"]
    if result["stop_reason"] != "tool_use" or len(calls) != 1:
        raise CheckFailed("expected one structured tool call. Check model tool support")
    call = calls[0]
    if not isinstance(call.get("id"), str) or not call["id"]:
        raise CheckFailed("missing tool call ID")
    if call["name"] != TOOL["name"] or call["input"] != {"slot": "sample"}:
        raise CheckFailed("incorrect tool name or arguments")
    print("PASS  structured tool_use with ID and arguments", flush=True)
    # Generate only after the call so the answer cannot come from the first prompt.
    code = secrets.token_hex(6)
    messages.append({"role": "assistant", "content": result["content"]})
    messages.append({"role": "user", "content": [
        {"type": "tool_result", "tool_use_id": call["id"], "content": code},
    ]})
    submit(args, messages, code)
    print("PASS  tool_result, streamed text, end_turn and message_stop")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.ArgumentDefaultsHelpFormatter)
    parser.add_argument("--port", type=int, default=8790, help="gateway port on 127.0.0.1")
    parser.add_argument("--model", default="local-test", help="requested name, usually overridden by the gateway")
    parser.add_argument("--timeout", type=int, default=300, help="socket timeout in seconds")
    args = parser.parse_args()
    if not 1 <= args.port <= 65535 or args.timeout <= 0:
        parser.error("use a valid port and a positive timeout")
    try:
        run(args)
    except CheckFailed as exc:
        sys.exit(f"FAIL  {exc}")
    except (OSError, http.client.HTTPException, ValueError, KeyError, TypeError, AttributeError) as exc:
        sys.exit(f"FAIL  connection or protocol error ({type(exc).__name__})")
