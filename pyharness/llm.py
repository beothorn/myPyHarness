"""The Responses API wire protocol (streaming over server-sent events), shared by every provider that speaks it.

This module knows nothing about accounts or keys: a provider hands in the request headers (a callable, so a token
can be refreshed between attempts) and an optional `on_unauthorized` hook. See pyharness/providers/.
"""
import json
import time
import urllib.error
import urllib.request


class LLMError(Exception):
    pass


class Cancelled(Exception):
    pass

NO_RETRY = ("usage_limit_reached", "insufficient_quota")


def get_json(url, headers, on_unauthorized=None, timeout=20):
    """GET `url` as JSON. `headers` is a callable returning the request headers. A 401 is retried once after
    `on_unauthorized()` (e.g. a token refresh) if it is given."""
    for attempt in range(2):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers=headers()), timeout=timeout) as r:
                return json.loads(r.read().decode("utf-8"))
        except urllib.error.HTTPError as e:
            if e.code == 401 and attempt == 0 and on_unauthorized:
                on_unauthorized()
                continue
            raise LLMError(f"HTTP {e.code}: {e.read().decode('utf-8', 'replace')[:4000]}")
        except urllib.error.URLError as e:
            raise LLMError(f"Network error: {e.reason}")
        except ValueError:
            raise LLMError("Invalid JSON from server")


def request_body(model, instructions, input_items, tools, effort=None):
    """Body of a streamed Responses request. `effort=None` for models that do not reason."""
    body = {"model": model, "instructions": instructions, "input": input_items, "tools": tools,
            "tool_choice": "auto", "parallel_tool_calls": False, "store": False, "stream": True}
    if effort:
        body["include"] = ["reasoning.encrypted_content"]
        body["reasoning"] = {"effort": effort}
    return body


def stream(url, headers, body, on_delta, cancel, on_activity=None, on_unauthorized=None):
    """POST `body` (a dict from request_body) to `url` and stream the answer. Returns (output_items, usage).
    `headers` is a callable returning the request headers (it is called again for every attempt)."""
    body = json.dumps(body).encode("utf-8")

    resp = None
    for attempt in range(3):
        if on_activity:
            on_activity("retry" if attempt else "request")
        req = urllib.request.Request(url, data=body, headers=headers(), method="POST")
        try:
            resp = urllib.request.urlopen(req, timeout=120)
            break
        except urllib.error.HTTPError as e:
            text = e.read().decode("utf-8", "replace")[:4000]
            if e.code == 401 and attempt == 0 and on_unauthorized:
                on_unauthorized()
                continue
            # a spent usage limit or quota will not clear in a few seconds: report it at once instead of retrying
            if e.code in (429, 500, 502, 503, 504) and attempt < 2 and not any(k in text for k in NO_RETRY):
                time.sleep(2 * (attempt + 1))
                continue
            raise LLMError(f"HTTP {e.code}: {text}")
        except urllib.error.URLError as e:
            if attempt < 2:
                time.sleep(2 * (attempt + 1))
                continue
            raise LLMError(f"Network error: {e.reason}")
    if resp is None:
        raise LLMError("No response")

    items, usage, completed, data = [], None, False, []
    with resp:
        for raw in resp:
            if cancel.is_set():
                raise Cancelled()
            line = raw.decode("utf-8", "replace").rstrip("\r\n")
            if line.startswith("data:"):
                data.append(line[5:].lstrip())
                continue
            if line or not data:
                continue
            payload, data = "\n".join(data), []
            if payload == "[DONE]":
                break
            try:
                ev = json.loads(payload)
            except ValueError:
                continue
            t = ev.get("type", "")
            if t == "response.in_progress" and on_activity:
                on_activity("processing")
            elif t == "response.output_text.delta":
                on_delta(ev.get("delta", ""))
            elif t == "response.output_item.done":
                items.append(ev["item"])
            elif t == "response.completed":
                usage = (ev.get("response") or {}).get("usage")
                completed = True
                break
            elif t in ("response.failed", "error"):
                err = (ev.get("response") or {}).get("error") or ev.get("error") or ev
                raise LLMError(f"Model error: {err.get('message', err) if isinstance(err, dict) else err}")
            elif t == "response.incomplete":
                completed = True
                break
    if not completed and not items:
        raise LLMError("Stream ended without a response.")
    return items, usage
