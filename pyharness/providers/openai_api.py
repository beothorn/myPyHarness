"""Use the OpenAI API with an API key (billed per token, no ChatGPT plan needed)."""
import os
import re

from .. import __version__, i18n, keystore, llm
from .base import API_KEY, Provider

BASE_URL = "https://api.openai.com/v1"
ENV_VAR = "OPENAI_API_KEY"
_REASONING = re.compile(r"^(o\d|gpt-5)")                       # models that accept a reasoning effort
_CHAT = re.compile(r"^(gpt-|o\d|chatgpt-)")                    # models that can drive the agent
_NOT_CHAT = ("audio", "realtime", "tts", "transcribe", "image", "embedding", "moderation", "search", "instruct",
             "whisper", "dall-e", "babbage", "davinci", "omni-moderation", "computer-use", "deep-research",
             "live")  # "live"/"realtime" models are voice-session models: the Responses API answers them with a server error
_SNAPSHOT = re.compile(r"-\d{4}-\d{2}-\d{2}$")                  # dated copies of a model that also has a plain name


def reasons(model):
    return bool(_REASONING.match(model or ""))


def parse_models(data):
    """Chat-capable models from GET /v1/models, newest first. Reasoning models offer a reasoning level."""
    raw = data.get("data", []) if isinstance(data, dict) else []
    rows = []
    ids = {m.get("id") for m in raw if isinstance(m, dict)} if isinstance(raw, list) else set()
    for m in raw if isinstance(raw, list) else []:
        slug = m.get("id") if isinstance(m, dict) else None
        if not isinstance(slug, str) or not _CHAT.match(slug) or any(w in slug for w in _NOT_CHAT):
            continue
        if _SNAPSHOT.search(slug) and _SNAPSHOT.sub("", slug) in ids:
            continue
        efforts = ["low", "medium", "high"] if reasons(slug) else ["medium"]
        created = m.get("created") if isinstance(m.get("created"), (int, float)) else 0
        rows.append((created, {"slug": slug, "name": slug, "efforts": efforts, "default_effort": "medium"}))
    rows.sort(key=lambda r: (-r[0], r[1]["slug"]))
    return [r[1] for r in rows]


class OpenAIApiProvider(Provider):
    id = "openai_api"
    credential = API_KEY

    def __init__(self, store=None, base_url=None):
        self.store = store or keystore.KeyStore()
        self.base_url = base_url or BASE_URL
        self.lang = "en"

    # ---- the key -------------------------------------------------------------------------
    def key(self):
        return self.store.get(self.id) or os.environ.get(ENV_VAR) or None  # the file wins over the environment

    def logged_in(self):
        return bool(self.key())

    def who(self):
        k = self.key()
        return i18n.t(self.lang, "prov.key_who", last=k[-4:]) if k else ""

    def set_key(self, key):
        self.store.set(self.id, key)

    def forget(self):
        self.store.delete(self.id)

    # ---- requests ------------------------------------------------------------------------
    def _headers(self, accept="application/json", body=False, key=None):
        k = key or self.key()
        if not k:
            raise llm.LLMError("HTTP 401: " + '{"error":{"code":"missing_api_key","message":"No API key is set."}}')
        h = {"Authorization": f"Bearer {k}", "Accept": accept, "User-Agent": f"pyharness/{__version__}"}
        if body:
            h["Content-Type"] = "application/json"
        return h

    def verify_key(self, key):
        llm.get_json(self.base_url + "/models", lambda: self._headers(key=key))  # a cheap authenticated call

    def models(self):
        return parse_models(llm.get_json(self.base_url + "/models", self._headers))

    def stream(self, model, instructions, input_items, tools, on_delta, cancel, effort="medium", on_activity=None):
        body = llm.request_body(model, instructions, input_items, tools, effort if reasons(model) else None)
        return llm.stream(self.base_url + "/responses", lambda: self._headers("text/event-stream", body=True), body,
                          on_delta, cancel, on_activity)
