#!/usr/bin/env python3
"""myPyHarness entry point.  Usage:  python harness.py [--cli] [--login] [--dir PATH] [--lang en|pt_br|de]"""
import argparse
import getpass
import os
import sys

from pyharness import __version__, i18n, providers
from pyharness.agent import Agent
from pyharness.auth import AuthError
from pyharness.server import serve
from pyharness.sessions import FOLDER

DEFAULT_MODEL = os.environ.get("HARNESS_MODEL")  # None = pick from the account's model list


def sign_in(provider, lang):
    """Make sure `provider` can make requests: browser sign-in, or ask for the API key (not echoed, never in argv)."""
    tr = lambda key, **kw: i18n.t(lang, key, **kw)
    provider.lang = lang
    if provider.logged_in():
        return
    if provider.credential == providers.OAUTH:
        print(tr("cli.login_start"))
        provider.login()
    elif provider.credential == providers.API_KEY:
        try:
            provider.set_key(getpass.getpass(tr("cli.key_prompt")))
        except ValueError:
            sys.exit(tr("srv.key_invalid"))
        print(tr("cli.key_saved"))


def run_cli(root, model, effort, lang, provider_id):
    tr = lambda key, **kw: i18n.t(lang, key, **kw)
    provider = providers.create(provider_id)
    sign_in(provider, lang)

    def emit(e):
        t = e["type"]
        if t == "delta":
            print(e["text"], end="", flush=True)
        elif t == "message_end":
            print()
        elif t == "tool_call":
            print(f"  > {e['name']} {str(e['args'])[:200]}")
        elif t == "tool_result":
            print(f"    {e['output'][:300]!r}")
        elif t in ("info", "error"):
            print(f"[{t}] {e['text']}")

    def approve(summary, banner=None):
        print(tr("cli.approval"))
        if banner:
            print("!" * 60 + "\n" + tr("cli.warning") + banner + "\n" + "!" * 60)
        print(summary)
        return input(tr("cli.allow")).strip().lower() in ("s", "y", "j")

    if not model:
        try:
            models = provider.models()
            print(tr("cli.models", list=", ".join(m["slug"] for m in models)))
            model = models[0]["slug"]
        except Exception as e:
            sys.exit(tr("cli.no_models", err=e))
    agent = Agent(root, provider, model, emit, approve, effort, html=False, lang=lang)
    print(tr("cli.start", root=agent.sb.root, model=model))
    while True:
        try:
            text = input(tr("cli.prompt")).strip()
        except (EOFError, KeyboardInterrupt):
            break
        if text in ("/quit", "/exit"):
            break
        if text == "/reset":
            agent.reset()
        elif text:
            agent.run(text)


def main():
    ap = argparse.ArgumentParser(description="Minimal Codex agent harness")
    ap.add_argument("--dir", default=None, help="project folder (CLI: defaults to the current directory; web UI: pre-selects it)")
    ap.add_argument("--model", default=DEFAULT_MODEL, help="default: the first model your account offers")
    ap.add_argument("--effort", default="medium", choices=["low", "medium", "high"])
    ap.add_argument("--lang", default=None, choices=list(i18n.LANGS), help="interface/answer language (web UI remembers the last choice)")
    ap.add_argument("--version", action="version", version=f"myPyHarness {__version__}")
    ap.add_argument("--cli", action="store_true", help="terminal chat instead of the web UI")
    ap.add_argument("--provider", default=None, choices=list(providers.REGISTRY),
                    help="codex = ChatGPT account (default), openai_api = OpenAI API key (the web UI remembers the last choice)")
    ap.add_argument("--login", action="store_true", help="sign in (ChatGPT account) or save the API key, then exit")
    ap.add_argument("--logout", action="store_true", help="forget the credentials of the chosen provider")
    ap.add_argument("--port", type=int, default=8765)
    ap.add_argument("--no-browser", action="store_true")
    a = ap.parse_args()
    lang = i18n.norm(a.lang)
    root = os.path.abspath(a.dir) if a.dir else None
    if root and not os.path.isdir(root):
        sys.exit(i18n.t(lang, "cli.not_dir", root=root))
    try:
        if a.logout:
            providers.create(a.provider).forget()
            print(i18n.t(lang, "cli.logged_out"))
        elif a.login:
            p = providers.create(a.provider)
            if p.credential == providers.API_KEY:
                p.forget()  # --login on a key provider asks for a (new) key
            sign_in(p, lang)
        elif a.cli:
            run_cli(root or os.getcwd(), a.model, a.effort, lang, a.provider)
        else:
            sessions_dir = os.path.join(os.getcwd(), FOLDER)  # inside the directory harness was launched from
            serve(root, a.model, a.effort, sessions_dir, a.port, not a.no_browser, a.lang, a.provider)
    except AuthError as e:
        sys.exit(i18n.t(lang, "cli.auth_error", err=e))


if __name__ == "__main__":
    main()
