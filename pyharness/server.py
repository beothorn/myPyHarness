"""Local web UI (stdlib http.server). Bound to 127.0.0.1, protected by a random token."""
import collections
import json
import os
import secrets
import threading
import time
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlparse

from . import attachments as attachments_module, errors, i18n, keystore, llm, providers, status
from .agent import Agent, agents_md
from .sessions import SessionStore

UI = (Path(__file__).parent / "ui.html").read_text("utf-8")
MAX_SEND_BODY = attachments_module.MAX_TOTAL * 4 // 3 + 1_000_000  # base64 of the allowed attachments + the rest of the JSON
KEEP = {"user", "tool_call", "tool_result", "error", "info", "status"}  # events kept in the saved transcript


def page_csp(port):
    """CSP of the app page. Widgets live in iframes on the *other* loopback hostname (a different origin), hence frame-src."""
    return ("default-src 'self' 'unsafe-inline'; img-src 'self' data: blob:; font-src 'self' data:; media-src 'self' data: blob:; "
            f"frame-src http://127.0.0.1:{port} http://localhost:{port}")


# Model-written HTML (widgets) is served from a different origin than the app (localhost vs 127.0.0.1), so even though
# the frame keeps allow-same-origin (needed to load the bundled /vendor libraries) the browser never lets it touch the
# app page, its token or its API. The CSP below also blocks every network request except the local /vendor/ path.
# 'unsafe-eval' is needed by bundled libraries (Jspreadsheet's formula engine compiles expressions); widgets can already run
# arbitrary inline scripts, so it grants nothing new: the containment is the separate origin plus connect-src 'none'.
WIDGET_HEAD = """<!doctype html><html><head><meta charset="utf-8"><meta name="color-scheme" content="light dark"><style>
:root{--bg:#fff;--fg:#1f2328;--mut:#656d76;--bd:#d0d7de;--card:#f6f8fa;--acc:#0969da;--ok:#1a7f37;--bad:#cf222e}
@media(prefers-color-scheme:dark){:root{--bg:#0d1117;--fg:#e6edf3;--mut:#8d96a0;--bd:#30363d;--card:#161b22;--acc:#4493f8;--ok:#3fb950;--bad:#f85149;
--border_color:#30363d;--border_color_highlighted:#4493f8;--content_background:#161b22;--content_background_highlighted:#1f2a37;--content_color:#e6edf3;--content_color_highlighted:#fff;--cursor:#243447;--header_background:#21262d;--header_background_highlighted:#30363d;--header_color:#e6edf3;--header_color_highlighted:#fff;--menu_background:#21262d;--menu_background_highlighted:#30363d;--menu_color:#e6edf3;--menu_color_highlighted:#fff;--selection:rgba(68,147,248,.18)}}
/* (the --border_color ... --selection variables above theme Jspreadsheet, see jspreadsheet.themes.css) */
html,body{margin:0}body{display:flow-root;font:15px/1.5 system-ui,Segoe UI,sans-serif;color:var(--fg);background:transparent;overflow-wrap:anywhere}
pre{background:var(--card);border:1px solid var(--bd);border-radius:6px;padding:8px;overflow:auto}code{font-family:ui-monospace,Consolas,monospace;font-size:.92em}
table{border-collapse:collapse}td,th{border:1px solid var(--bd);padding:4px 8px}a{color:var(--acc)}
button{background:var(--card);color:var(--fg);border:1px solid var(--bd);border-radius:6px;padding:5px 12px;font:inherit;cursor:pointer}
</style><script>
(function(){var last=0;function send(){var h=document.body?Math.ceil(document.body.getBoundingClientRect().height)+2:0;
if(h&&h!==last){last=h;parent.postMessage({pyharness:"h",h:h},"*")}}
addEventListener("DOMContentLoaded",function(){new ResizeObserver(send).observe(document.body);send()});addEventListener("load",send);
window.harness={ask:function(t){parent.postMessage({pyharness:"ask",text:String(t)},"*")}}})();
</script></head><body>"""
CODE_HIGHLIGHT = """<link rel="stylesheet" href="/vendor/highlight/styles/github.min.css" media="(prefers-color-scheme: light)">
<link rel="stylesheet" href="/vendor/highlight/styles/github-dark.min.css" media="(prefers-color-scheme: dark)">
<script defer src="/vendor/highlight/highlight.min.js"></script>
<script defer src="/vendor/highlight/languages/dockerfile.min.js"></script>
<script>addEventListener("DOMContentLoaded", () => { if (window.hljs) hljs.highlightAll() });</script>"""
WIDGET_TAIL = "</body></html>"
MAX_WIDGETS = 300


def widget_csp(host, port):
    v = f"http://{host}/vendor/"
    return ("sandbox allow-scripts allow-same-origin; default-src 'none'; "
            f"script-src 'unsafe-inline' 'unsafe-eval' {v} https://cdnjs.cloudflare.com https://cdn.jsdelivr.net; "
            f"style-src 'unsafe-inline' {v}; img-src data: blob:; font-src data: {v}; media-src data: blob:; "
            f"connect-src 'none'; frame-ancestors http://127.0.0.1:{port} http://localhost:{port}")


# Bundled offline libraries (d3, three.js, Jspreadsheet CE ...). Served to widgets under /vendor/.
VENDOR_DIR = os.path.realpath(str(Path(__file__).parent / "vendor"))
VENDOR_TYPES = {".js": "text/javascript", ".css": "text/css", ".woff2": "font/woff2"}


def vendor_file(rel):
    """(bytes, mime, etag) for a bundled library file, or None. Only .js/.css/.woff2 and LICENSE files, never outside vendor/."""
    rel = unquote(rel)
    if not rel or "\0" in rel or "\\" in rel or rel.startswith("/") or ".." in rel.split("/"):
        return None
    full = os.path.realpath(os.path.join(VENDOR_DIR, rel))
    if os.path.commonpath([full, VENDOR_DIR]) != VENDOR_DIR or not os.path.isfile(full):
        return None
    name = os.path.basename(full)
    mime = VENDOR_TYPES.get(os.path.splitext(name)[1].lower())
    if mime is None and name.upper().startswith("LICENSE"):
        mime = "text/plain"
    if mime is None:
        return None
    with open(full, "rb") as f:
        data = f.read()
    st = os.stat(full)
    return data, mime, f'"{st.st_size:x}-{st.st_mtime_ns:x}"'


def browse(path):
    """List sub-folders of `path` (or the drive list on Windows when path is empty)."""
    if not path and os.name == "nt":
        drives = [f"{c}:\\" for c in "ABCDEFGHIJKLMNOPQRSTUVWXYZ" if os.path.exists(f"{c}:\\")]
        return {"path": "", "parent": None, "dirs": drives}
    path = os.path.realpath(path)
    if not os.path.isdir(path):
        raise ValueError("not a folder")
    parent = os.path.dirname(path)
    if parent == path:
        parent = "" if os.name == "nt" else None
    dirs = []
    try:
        for n in sorted(os.listdir(path), key=str.lower):
            if os.path.isdir(os.path.join(path, n)):
                dirs.append(os.path.join(path, n))
    except OSError as e:
        raise ValueError(str(e))
    return {"path": path, "parent": parent, "dirs": dirs}


class App:
    def __init__(self, root, model, effort, sessions_dir, lang=None, provider=None, registry=None):
        self.store = SessionStore(sessions_dir)
        prefs = self._prefs()
        self.lang = i18n.norm(lang or prefs.get("lang"))
        # every available provider, created once; `registry` ({id: Provider}) lets callers supply their own
        self.providers = registry if registry is not None else {pid: cls() for pid, cls in providers.REGISTRY.items()}
        for p in self.providers.values():
            p.lang = self.lang
        pid = provider or prefs.get("provider")
        if pid not in self.providers:
            pid = providers.DEFAULT if providers.DEFAULT in self.providers else next(iter(self.providers))
        self.events, self.lock = [], threading.RLock()
        self.approvals = {}
        self.busy = False
        self.started = False
        self.session = None
        self.transcript, self._abuf = [], ""
        self.token = secrets.token_urlsafe(24)
        self.models, self.models_error = None, None
        self.widgets = collections.OrderedDict()
        self.offer_agents = False
        self.agent = Agent(None, self.providers[pid], model, self.emit, self.approve, effort,
                           protect=[self.store.path], lang=self.lang)
        if root:
            self.agent.set_root(root)

    def tr(self, key, **kw):
        return i18n.t(self.lang, key, **kw)

    @property
    def provider(self):
        return self.agent.provider

    def register(self, provider):
        """Add (or replace) a provider; if it has the current one's id it becomes the current one."""
        provider.lang = self.lang
        was_current = self.provider is self.providers.get(provider.id) or self.provider.id == provider.id
        self.providers[provider.id] = provider
        if was_current:
            self.agent.provider = provider
            self.models = None

    def set_provider(self, pid):
        if pid not in self.providers:
            raise ValueError(self.tr("srv.unknown_provider"))
        if self.busy or self.started:
            raise ValueError(self.tr("srv.go_config"))
        with self.lock:
            self.agent.provider = self.providers[pid]
            self.models, self.models_error = None, None  # each provider offers its own models
        prefs = self._prefs()
        prefs["provider"] = pid
        self._save_prefs(prefs)

    def save_key(self, key):
        """Store an API key for the current provider and check it. Returns a warning to show, or None."""
        p = self.provider
        if p.credential != providers.API_KEY:
            raise ValueError(self.tr("srv.no_key_needed"))
        if not (key or "").strip():
            p.forget()
            self.models = None
            return None
        try:
            key = keystore.clean(key)
        except ValueError:
            raise ValueError(self.tr("srv.key_invalid"))
        warning = None
        try:
            p.verify_key(key)  # a wrong key fails here, not in the middle of the first chat; the stored key stays as it was
        except llm.LLMError as e:
            if "HTTP 401" in str(e):
                raise ValueError(self.tr("srv.key_rejected"))
            warning = self.tr("srv.key_unchecked", err=errors.describe(str(e), self.lang).splitlines()[0])
        p.set_key(key)
        self.models = None
        return warning

    def set_lang(self, lang):
        if lang not in i18n.LANGS:
            raise ValueError("unknown language")
        self.lang = self.agent.lang = lang
        for p in self.providers.values():
            p.lang = lang
        prefs = self._prefs()
        prefs["lang"] = lang
        self._save_prefs(prefs)

    # ---- events / transcript -------------------------------------------
    def _push(self, ev):
        with self.lock:
            self.events.append(ev)

    def _flush(self):
        if self._abuf:
            self.transcript.append({"type": "assistant", "text": self._abuf})
            self._abuf = ""

    def emit(self, ev):
        with self.lock:
            self.events.append(ev)
            t = ev["type"]
            if not self.started or t == "activity":
                return
            if t == "delta":
                self._abuf += ev["text"]
                return
            self._flush()
            if t in KEEP:
                self.transcript.append(ev)
            elif t == "done":
                self.save()

    def save(self):
        with self.lock:
            if not self.session or not self.transcript:
                return
            self._flush()
            s = self.session
            s.update(root=self.agent.sb.root, history=self.agent.history, transcript=self.transcript)
            try:
                self.store.save(s)
            except OSError as e:
                self._push({"type": "error", "text": self.tr("srv.save_failed", err=e)})

    def _enter(self, session):
        """Switch to `session` and replay its transcript to the UI."""
        with self.lock:
            self.session = session
            self.transcript = list(session.get("transcript", []))
            self.agent.history = list(session.get("history", []))
            self.started = True
            self._push({"type": "reset"})
            for ev in self.transcript:
                self._push(ev)

    # ---- actions ---------------------------------------------------------
    def approve(self, summary, banner=None):
        """Ask the user. `banner` is set for out-of-folder access: the UI shows the dialog in red with it on top."""
        aid = secrets.token_hex(6)
        slot = {"ev": threading.Event(), "allow": False}
        self.approvals[aid] = slot
        self.emit({"type": "approval", "id": aid, "text": summary, "danger": bool(banner), "banner": banner})
        while not slot["ev"].wait(0.5):
            if self.agent.cancel.is_set():
                break
        self.approvals.pop(aid, None)
        self.emit({"type": "approval_done", "id": aid, "allow": slot["allow"]})
        return slot["allow"]

    def status(self):
        a = self.agent
        p = self.provider
        return {"logged_in": p.logged_in(), "who": p.who(), "model": a.model,
                "provider": p.id, "credential": p.credential,
                "providers": [{"id": q.id, "credential": q.credential} for q in self.providers.values()],
                "root": a.sb.root if a.sb else None, "effort": a.effort, "offer_agents": self.offer_agents, "busy": self.busy,
                "lang": self.lang,
                "started": self.started, "title": (self.session or {}).get("title", "")}

    def load_models(self, force=False):
        """Fetch the account's model list once; pick a valid model/effort if the current one isn't offered."""
        with self.lock:
            if self.models is not None and not force:
                return
            try:
                self.models, self.models_error = self.provider.models(), None
            except Exception as e:
                self.models, self.models_error = [], f"{type(e).__name__}: {e}"
                return
            a = self.agent
            cur = next((m for m in self.models if m["slug"] == a.model), None)
            if self.models and not cur:
                cur = self.models[0]
                a.model = cur["slug"]
            if cur and a.effort not in cur["efforts"]:
                a.effort = cur["default_effort"]

    def set_model(self, slug, effort):
        self.load_models()
        m = next((m for m in self.models or [] if m["slug"] == slug), None)
        if not m:
            raise ValueError(self.tr("srv.model_na"))
        self.agent.model = slug
        self.agent.effort = effort if effort in m["efforts"] else m["default_effort"]

    def show_status(self):
        payload = err = None
        try:
            payload = self.provider.usage()
        except Exception as e:
            # a failed usage query is a red error with the parsed details, not a normal status card
            self.emit({"type": "error", "text": errors.describe(str(e), self.lang) if isinstance(e, llm.LLMError) else f"{type(e).__name__}: {e}"})
            return
        a = self.agent
        self.emit({"type": "status", "text": status.format_status(
            payload, err, self.provider.who(), a.model, a.effort, a.tokens, self.lang)})

    # ---- AGENTS.md offer -------------------------------------------------------
    def _prefs_file(self):
        return os.path.join(self.store.path, "prefs.json")

    def _prefs(self):
        try:
            with open(self._prefs_file(), encoding="utf-8") as f:
                d = json.load(f)
                return d if isinstance(d, dict) else {}
        except (OSError, ValueError):
            return {}

    def _save_prefs(self, prefs):
        try:
            os.makedirs(self.store.path, exist_ok=True)
            with open(self._prefs_file(), "w", encoding="utf-8") as f:
                json.dump(prefs, f)
        except OSError:
            pass

    def _declined(self):
        return self._prefs().get("agents_declined", [])

    def decline_agents(self):
        self.offer_agents = False
        root = self.agent.sb.root
        prefs = self._prefs()
        d = prefs.get("agents_declined", [])
        if root not in d:
            prefs["agents_declined"] = d + [root]
            self._save_prefs(prefs)

    def create_agents(self):
        self.offer_agents = False
        return self.start_turn(self.tr("agents.interview"), display=self.tr("srv.create_agents"))

    def add_widget(self, html):
        wid = secrets.token_urlsafe(16)  # unguessable: the id is the capability to fetch the widget
        with self.lock:
            self.widgets[wid] = html
            while len(self.widgets) > MAX_WIDGETS:
                self.widgets.popitem(last=False)
        return wid

    def check_ready(self, need_root=True):
        if self.busy:
            return self.tr("srv.busy")
        if not self.provider.logged_in():
            return self.tr("srv.login_first")
        if need_root and not self.agent.sb:
            return self.tr("srv.pick_dir")
        return None

    def new_session(self):
        self.save()
        root = self.agent.sb.root
        self.offer_agents = agents_md(root) is None and root not in self._declined()
        self._enter({"id": self.store.new_id(), "title": "", "created": time.time(),
                     "root": self.agent.sb.root, "history": [], "transcript": []})

    def resume(self, sid):
        s = self.store.load(sid)
        self.save()  # keep the current session before switching folders
        if not os.path.isdir(s.get("root", "")):
            raise ValueError(self.tr("srv.folder_gone"))
        self.agent.set_root(s["root"])
        self.offer_agents = False
        self._enter(s)

    def go_home(self):
        with self.lock:
            self.save()
            self.started = False
            self.offer_agents = False
            self.session, self.transcript = None, []
            self.agent.reset()
            self._push({"type": "reset"})

    def start_turn(self, text, display=None, attachments=None):
        """Start one agent turn. `attachments` are the browser's JSON items; ValueError (localised) if they are invalid."""
        if self.busy or not self.started or not (text or attachments):
            return False
        items = attachments_module.decode_request(attachments, self.lang) if attachments else None
        self.busy = True
        self.offer_agents = False  # any message means "let it go" for this session
        parts, meta = [], []
        try:
            if items:
                parts, meta = attachments_module.prepare(items, self.lang, self.agent.sb)
        except Exception:
            self.busy = False
            raise
        text = text or self.tr("srv.att_default_text")
        shown = display or text
        if not self.session.get("title"):
            self.session["title"] = shown[:60]
        ev = {"type": "user", "text": shown}
        if meta:
            ev["attachments"] = meta
        self.emit(ev)

        def go():
            try:
                self.agent.run(text, parts) if parts else self.agent.run(text)
            finally:
                self.busy = False

        threading.Thread(target=go, daemon=True).start()
        return True

    def start_login(self):
        if self.provider.credential != providers.OAUTH:
            return

        def go():
            try:
                self.provider.login(log=lambda m: self.emit({"type": "info", "text": m}))
                self.emit({"type": "info", "text": self.tr("srv.login_ok")})
            except Exception as e:
                self.emit({"type": "error", "text": self.tr("srv.login_fail", err=e)})

        threading.Thread(target=go, daemon=True).start()


def make_handler(app, port):
    allowed_hosts = {f"127.0.0.1:{port}", f"localhost:{port}"}

    class H(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def _send(self, code, body, ctype="application/json"):
            if not isinstance(body, bytes):
                body = body.encode() if isinstance(body, str) else json.dumps(body).encode()
            self.send_response(code)
            self.send_header("Content-Type", ctype + "; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Frame-Options", "DENY")
            self.send_header("Content-Security-Policy", page_csp(port))
            self.end_headers()
            self.wfile.write(body)

        def _guard(self, token):
            # Host check blocks DNS rebinding; token blocks other local web pages / users.
            if self.headers.get("Host") not in allowed_hosts:
                self._send(403, {"error": "bad host"})
                return False
            if not secrets.compare_digest(token or "", app.token):
                self._send(403, {"error": "bad token"})
                return False
            return True

        def do_GET(self):
            u = urlparse(self.path)
            q = parse_qs(u.query)
            if u.path == "/":
                if self._guard(q.get("t", [""])[0]):
                    self._send(200, UI.replace("__TOKEN__", app.token).replace("__LANG__", app.lang), "text/html")
                return
            if u.path.startswith("/vendor/"):
                # Public, static library code for the sandboxed widgets (opaque origin => CORS header needed for modules/fonts).
                if self.headers.get("Host") not in allowed_hosts:
                    return self._send(403, {"error": "bad host"})
                found = vendor_file(u.path[len("/vendor/"):])
                if not found:
                    return self._send(404, {"error": "not found"})
                data, mime, etag = found
                # Always revalidate (cheap 304 when unchanged) so an upgraded library is never served stale from the cache.
                if self.headers.get("If-None-Match") == etag:
                    self.send_response(304)
                    self.send_header("ETag", etag)
                    self.send_header("Cache-Control", "no-cache")
                    self.send_header("Access-Control-Allow-Origin", "*")
                    self.end_headers()
                    return
                self.send_response(200)
                self.send_header("Content-Type", mime + ("; charset=utf-8" if mime.startswith("text/") else ""))
                self.send_header("Content-Length", str(len(data)))
                self.send_header("ETag", etag)
                self.send_header("Cache-Control", "no-cache")
                self.send_header("Access-Control-Allow-Origin", "*")
                self.send_header("X-Content-Type-Options", "nosniff")
                self.end_headers()
                self.wfile.write(data)
                return
            if u.path.startswith("/widget/"):
                host = self.headers.get("Host")
                if host not in allowed_hosts:
                    return self._send(403, {"error": "bad host"})
                html = app.widgets.get(u.path[len("/widget/"):])
                if html is None:
                    return self._send(404, {"error": "not found"})
                head = WIDGET_HEAD
                if "<pre" in html.lower():
                    head = head.replace("</head>", CODE_HIGHLIGHT + "</head>")
                body = (head + html + WIDGET_TAIL).encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(body)))
                self.send_header("Cache-Control", "no-store")
                self.send_header("X-Content-Type-Options", "nosniff")
                self.send_header("Content-Security-Policy", widget_csp(host, port))
                self.end_headers()
                self.wfile.write(body)
                return
            if u.path not in ("/api/events", "/api/browse", "/api/sessions", "/api/models"):
                return self._send(404, {"error": "not found"})
            if not self._guard(self.headers.get("X-Token")):
                return
            if u.path == "/api/events":
                since = int(q.get("since", ["0"])[0])
                with app.lock:
                    evs = app.events[since:]
                self._send(200, {"events": evs, "next": since + len(evs), "status": app.status()})
            elif u.path == "/api/models":
                if not app.provider.logged_in():
                    return self._send(200, {"models": [], "error": app.tr("srv.login_first")})
                app.load_models(force=q.get("refresh") == ["1"])
                self._send(200, {"models": app.models, "error": app.models_error})
            elif u.path == "/api/sessions":
                self._send(200, {"sessions": app.store.list(), "folder": app.store.path})
            else:
                try:
                    cur = app.agent.sb.root if app.agent.sb else ""
                    self._send(200, browse(q.get("path", [cur])[0]))
                except ValueError as e:
                    self._send(400, {"error": str(e)})

        def do_POST(self):
            if not self._guard(self.headers.get("X-Token")):
                return
            p = urlparse(self.path).path
            n = int(self.headers.get("Content-Length") or 0)
            if n > (MAX_SEND_BODY if p == "/api/send" else 1_000_000):
                return self._send(413, {"error": app.tr("srv.att_request_big")})
            try:
                body = json.loads(self.rfile.read(n) or b"{}")
            except ValueError:
                return self._send(400, {"error": "bad json"})
            if p == "/api/send":
                text = str(body.get("text", "")).strip()
                try:
                    ok = app.start_turn(text, attachments=body.get("attachments"))
                except ValueError as e:
                    return self._send(400, {"error": str(e)})
                return self._send(200 if ok else 409, {"ok": ok})
            if p == "/api/approve":
                slot = app.approvals.get(body.get("id"))
                if slot:
                    slot["allow"] = bool(body.get("allow"))
                    slot["ev"].set()
                return self._send(200, {"ok": bool(slot)})
            if p == "/api/stop":
                app.agent.cancel.set()
                return self._send(200, {"ok": True})
            if p == "/api/login":
                app.start_login()
                return self._send(200, {"ok": True})
            if p == "/api/lang":
                try:
                    app.set_lang(body.get("lang"))
                except ValueError as e:
                    return self._send(400, {"error": str(e)})
                return self._send(200, {"ok": True})
            if p == "/api/provider":
                try:
                    app.set_provider(body.get("id"))
                except ValueError as e:
                    return self._send(409, {"error": str(e)})
                return self._send(200, {"ok": True})
            if p == "/api/key":
                if app.busy or app.started:
                    return self._send(409, {"error": app.tr("srv.go_config")})
                try:
                    warning = app.save_key(body.get("key"))
                except ValueError as e:
                    return self._send(400, {"error": str(e)})
                return self._send(200, {"ok": True, "warning": warning})
            if p == "/api/model":
                try:
                    app.set_model(body.get("model"), body.get("effort"))
                except ValueError as e:
                    return self._send(400, {"error": str(e)})
                return self._send(200, {"ok": True})
            if p == "/api/widget":
                html = body.get("html")
                if not isinstance(html, str):
                    return self._send(400, {"error": "html required"})
                return self._send(200, {"id": app.add_widget(html)})
            if p == "/api/agents":
                if not app.started or not app.agent.sb:
                    return self._send(409, {"error": app.tr("srv.no_session")})
                if body.get("action") == "create":
                    ok = app.create_agents()
                    return self._send(200 if ok else 409, {"ok": ok})
                app.decline_agents()
                return self._send(200, {"ok": True})
            if p == "/api/status":
                app.show_status()
                return self._send(200, {"ok": True})
            if p == "/api/setroot":
                path = os.path.realpath(str(body.get("path", "")))
                if app.busy or app.started:
                    return self._send(409, {"error": app.tr("srv.go_config")})
                if not os.path.isdir(path):
                    return self._send(400, {"error": app.tr("srv.not_folder")})
                if os.path.dirname(path) == path:
                    return self._send(400, {"error": app.tr("srv.not_root")})
                app.agent.set_root(path)
                return self._send(200, {"ok": True})
            if p in ("/api/start", "/api/resume"):
                resume = p == "/api/resume"
                err = app.check_ready(need_root=not resume)  # a resumed session brings its own folder
                if err:
                    return self._send(409, {"error": err})
                try:
                    app.resume(body.get("id")) if resume else app.new_session()
                except (ValueError, OSError, KeyError) as e:
                    return self._send(400, {"error": app.tr("srv.open_failed", err=e)})
                return self._send(200, {"ok": True})
            if p == "/api/home":
                if app.busy:
                    return self._send(409, {"error": app.tr("srv.busy")})
                app.go_home()
                return self._send(200, {"ok": True})
            self._send(404, {"error": "not found"})

    return H


def serve(root, model, effort, sessions_dir, port=8765, open_browser=True, lang=None, provider=None):
    app = App(root, model, effort, sessions_dir, lang, provider)
    try:
        httpd = ThreadingHTTPServer(("127.0.0.1", port), make_handler(app, port))
    except OSError:
        httpd = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(app, 0))
        port = httpd.server_address[1]
        httpd.RequestHandlerClass = make_handler(app, port)
    url = f"http://127.0.0.1:{port}/?t={app.token}"
    print(app.tr("srv.console", sessions=app.store.path, url=url))
    if open_browser:
        try:
            webbrowser.open(url)
        except Exception:
            pass
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        pass
