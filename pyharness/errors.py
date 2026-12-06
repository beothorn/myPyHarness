"""Turn raw API failures ("HTTP 429: {json}") into a short, readable, translated message."""
import json
import re
import time

from . import status
from .i18n import t


def parse_http_error(text):
    """-> (http status code or None, parsed JSON object or None) from text like 'LLMError: HTTP 429: {...}'."""
    m = re.search(r"HTTP (\d{3})\b:?\s*(.*)", str(text), re.S)
    if not m:
        return None, None
    rest = m.group(2).strip()
    for cand in (rest, rest[rest.find("{"): rest.rfind("}") + 1] if "{" in rest else ""):
        try:
            data = json.loads(cand)
        except ValueError:
            continue
        if isinstance(data, dict):
            return int(m.group(1)), data
    return int(m.group(1)), None


def _num(x):
    try:
        return float(x)
    except (TypeError, ValueError):
        return None


def describe(text, lang="en", now=None):
    """Readable message for an API failure; any other text is returned unchanged."""
    code, data = parse_http_error(text)
    if code is None:
        return str(text)
    now = time.time() if now is None else now
    err = data.get("error") if data and isinstance(data.get("error"), dict) else {}
    src = {**(data or {}), **err}  # fields may sit at the top level or inside "error"
    typ = src.get("type") or src.get("code")
    msg = src.get("message") or src.get("detail") or (data.get("error") if data and isinstance(data.get("error"), str) else None)
    if not data:  # not JSON (or cut off): show what the server said, shortened
        msg = re.sub(r"\s+", " ", str(text).split(":", 2)[-1]).strip()[:300] or None
    if typ == "usage_limit_reached":
        title = t(lang, "err.usage_limit")
    elif code == 401:
        title = t(lang, "err.unauthorized")
    elif code == 429:
        title = t(lang, "err.rate_limited")
    else:
        title = t(lang, "err.http", code=code)
    lines = [title]
    meta = []
    if src.get("plan_type"):
        meta.append(t(lang, "st.plan", plan=src["plan_type"]))
    mins = _num(src.get("limit_window_minutes"))
    if mins:
        meta.append(status._label(mins, lang))
    if meta:
        lines.append("• " + " · ".join(meta))
    reset = _num(src.get("resets_at"))
    after = _num(src.get("resets_in_seconds"))
    if reset is None and after is not None:
        reset = now + after
    if reset:
        lines.append("• " + t(lang, "err.resets", when=status._remaining(reset, lang, now)))
    if typ and typ != "usage_limit_reached":
        lines.append("• " + t(lang, "err.type", type=typ))
    if msg:
        lines.append(t(lang, "err.server_says", msg=str(msg)[:400]))
    if typ == "usage_limit_reached" or code == 429:
        lines.append(t(lang, "err.hint_limit"))
    elif code == 401:
        lines.append(t(lang, "err.hint_login"))
    return "\n".join(lines)
