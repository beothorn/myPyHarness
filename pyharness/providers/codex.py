"""Sign in with a ChatGPT account (the Codex CLI's public OAuth flow) and use the Codex back end."""
import uuid

from .. import __version__, llm, status
from ..auth import Auth
from .base import OAUTH, Provider

BASE_URL = "https://chatgpt.com/backend-api/codex"
CLIENT_VERSIONS = ("99.0.0", "0.130.0")  # the models endpoint filters by client version


def parse_models(data):
    """[{slug, name, efforts, default_effort}] from the /models payload, best first."""
    raw = data.get("models", []) if isinstance(data, dict) else data
    out = []
    for m in raw if isinstance(raw, list) else []:
        if not isinstance(m, dict):
            continue
        slug = m.get("slug") or m.get("id") or m.get("model")
        if not isinstance(slug, str) or m.get("visibility") in ("hide", "hidden", "none"):
            continue
        efforts = []
        for lv in m.get("supported_reasoning_levels") or m.get("supported_reasoning_efforts") or []:
            e = lv.get("effort") if isinstance(lv, dict) else lv
            if isinstance(e, str) and e not in efforts:
                efforts.append(e)
        efforts = efforts or ["low", "medium", "high"]
        d = m.get("default_reasoning_level") or m.get("default_reasoning_effort")
        if d not in efforts:
            d = "medium" if "medium" in efforts else efforts[0]
        pr = m.get("priority")
        out.append({"slug": slug, "name": m.get("display_name") or slug, "efforts": efforts,
                    "default_effort": d, "_p": pr if isinstance(pr, (int, float)) else 999})
    out.sort(key=lambda x: x["_p"])
    for m in out:
        del m["_p"]
    return out


class CodexProvider(Provider):
    id = "codex"
    credential = OAUTH

    def __init__(self, auth=None):
        self.auth = auth or Auth()

    # the OAuth object speaks the same language as the rest of the app
    @property
    def lang(self):
        return self.auth.lang

    @lang.setter
    def lang(self, value):
        self.auth.lang = value

    def logged_in(self):
        return self.auth.logged_in()

    def who(self):
        return self.auth.who()

    def login(self, log=print):
        self.auth.login(log=log)

    def forget(self):
        self.auth.logout()

    # ---- requests ------------------------------------------------------------------------
    def _headers(self, accept="application/json", session=False):
        token, account = self.auth.token()
        h = {"Authorization": f"Bearer {token}", "Accept": accept, "OpenAI-Beta": "responses=experimental",
             "originator": "codex_cli_rs", "User-Agent": f"pyharness/{__version__}"}
        if account:
            h["chatgpt-account-id"] = account
        if session:
            h["Content-Type"] = "application/json"
            h["session_id"] = str(uuid.uuid4())
        return h

    def get_json(self, url, extra_headers=None):
        return llm.get_json(url, lambda: {**self._headers(), **(extra_headers or {})},
                            lambda: self.auth.refresh(force=True))

    def models(self):
        last, data = None, None
        for ver in CLIENT_VERSIONS:
            try:
                data = self.get_json(f"{BASE_URL}/models?client_version={ver}")
                break
            except llm.LLMError as e:
                last = e
        if data is None:
            raise last
        return parse_models(data)

    def stream(self, model, instructions, input_items, tools, on_delta, cancel, effort="medium", on_activity=None):
        body = llm.request_body(model, instructions, input_items, tools, effort)
        return llm.stream(BASE_URL + "/responses", lambda: self._headers("text/event-stream", session=True), body,
                          on_delta, cancel, on_activity, lambda: self.auth.refresh(force=True))

    def usage(self):
        return status.fetch_usage(self)
