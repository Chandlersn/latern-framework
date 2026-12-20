"""JSON-lines process adapter for the Lantern ProjectionPlugin.

The adapter keeps the process boundary small.  A host sends one JSON object per
line and receives one JSON object per line.  It supports ``describe`` and
``project`` operations.  A process can use deterministic facts or the optional
Agnes provider selected by the request or command-line default.
"""

from __future__ import annotations

import argparse
import json
import sys
from collections.abc import Mapping

from .framework import AgnesClient, ProjectionPlugin, ProjectionRequest


MAX_LINE_BYTES = 2 * 1024 * 1024


def _error(code, message, request_id=None):
    response = {"ok": False, "error": {"code": code, "message": message}}
    if request_id is not None:
        response["id"] = request_id
    return response


def _provider(payload, *, default_provider, default_model, default_timeout,
              default_max_tokens):
    provider = payload.get("provider", default_provider)
    if provider in (None, "none", "facts"):
        return None
    if provider != "agnes":
        raise ValueError("provider must be none or agnes")
    return AgnesClient(
        model=payload.get("model", default_model),
        timeout=payload.get("timeout", default_timeout),
        max_tokens=payload.get("max_tokens", default_max_tokens),
    )


def handle(payload, *, plugin=None, default_provider="none", default_model=None,
           default_timeout=60, default_max_tokens=1024):
    """Handle one decoded JSON request and return one JSON-compatible reply."""
    if not isinstance(payload, Mapping):
        return _error("invalid_request", "request must be a JSON object")
    request_id = payload.get("id")
    operation = payload.get("operation")
    plugin = plugin or ProjectionPlugin()
    if operation == "describe":
        return {"ok": True, "id": request_id, "operation": "describe",
                "manifest": plugin.describe()}
    if operation != "project":
        return _error("invalid_operation", "operation must be describe or project", request_id)
    request_payload = payload.get("request")
    try:
        request = ProjectionRequest.from_payload(request_payload)
        model = _provider(
            payload,
            default_provider=default_provider,
            default_model=default_model,
            default_timeout=default_timeout,
            default_max_tokens=default_max_tokens,
        )
        response = plugin.project(request, model=model)
        return {"ok": True, "id": request_id, "operation": "project",
                "response": response.to_dict()}
    except (KeyError, OSError, PermissionError, RuntimeError, TypeError, ValueError) as error:
        return _error("projection_failed", str(error), request_id)
    except Exception:
        # Provider implementations must not be able to turn a process error
        # into an accidental traceback or credential disclosure on stdout.
        return _error("projection_failed", "projection provider failed", request_id)


def serve(stream_in=None, stream_out=None, *, plugin=None, default_provider="none",
          default_model=None, default_timeout=60, default_max_tokens=1024):
    """Serve JSON-lines requests until EOF and return the number of replies."""
    stream_in = sys.stdin if stream_in is None else stream_in
    stream_out = sys.stdout if stream_out is None else stream_out
    count = 0
    for raw in stream_in:
        if isinstance(raw, bytes):
            if len(raw) > MAX_LINE_BYTES:
                reply = _error("request_too_large", "request exceeds the size limit")
            else:
                try:
                    raw = raw.decode("utf-8")
                except UnicodeDecodeError:
                    reply = _error("invalid_encoding", "request must be UTF-8")
                else:
                    reply = _decode_and_handle(
                        raw, plugin=plugin, default_provider=default_provider,
                        default_model=default_model, default_timeout=default_timeout,
                        default_max_tokens=default_max_tokens,
                    )
        else:
            if len(raw.encode("utf-8")) > MAX_LINE_BYTES:
                reply = _error("request_too_large", "request exceeds the size limit")
            else:
                reply = _decode_and_handle(
                    raw, plugin=plugin, default_provider=default_provider,
                    default_model=default_model, default_timeout=default_timeout,
                    default_max_tokens=default_max_tokens,
                )
        stream_out.write(json.dumps(reply, ensure_ascii=False, separators=(",", ":")) + "\n")
        stream_out.flush()
        count += 1
    return count


def _decode_and_handle(raw, **kwargs):
    try:
        payload = json.loads(raw)
    except (json.JSONDecodeError, UnicodeDecodeError):
        return _error("invalid_json", "request must be one valid JSON object per line")
    return handle(payload, **kwargs)


def build_parser():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--provider", choices=("none", "agnes"), default="none",
                        help="default model provider for project requests")
    parser.add_argument("--model", help="default Agnes model identifier")
    parser.add_argument("--timeout", type=float, default=60,
                        help="default provider timeout in seconds")
    parser.add_argument("--max-tokens", type=int, default=1024,
                        help="default provider output limit")
    return parser


def main(argv=None):
    args = build_parser().parse_args(argv)
    serve(default_provider=args.provider, default_model=args.model,
          default_timeout=args.timeout, default_max_tokens=args.max_tokens)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
