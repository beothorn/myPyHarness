"""What the harness needs from a model provider.

A provider owns everything that differs between back ends: how you sign in, which models exist, how a request is
authenticated and where it is sent. The agent and the web UI only talk to this interface, so supporting another
back end (another vendor, a local model server) means writing one more class and registering it in
providers/__init__.py: nothing else changes.
"""

OAUTH, API_KEY, NONE = "oauth", "api_key", "none"  # how a provider is signed in (drives the setup page)


class Provider:
    id = ""               # stable identifier: saved in preferences and sent by the UI
    credential = NONE     # OAUTH: interactive sign-in. API_KEY: the user pastes a key. NONE: nothing needed (local server)
    lang = "en"           # language of messages; set by the app

    # ---- who is signed in --------------------------------------------------------------
    def logged_in(self):
        """True when a request can be made (signed in, key present, or nothing needed)."""
        return True

    def who(self):
        """Short human-readable identity (e-mail, masked key), or ''."""
        return ""

    def login(self, log=print):
        """Interactive sign-in (OAUTH providers)."""
        raise NotImplementedError

    def set_key(self, key):
        """Store an API key (API_KEY providers)."""
        raise NotImplementedError

    def verify_key(self, key):
        """Check a key before it is stored. Raises llm.LLMError (HTTP 401 for a rejected key); no-op by default."""

    def forget(self):
        """Remove the stored credentials."""
        raise NotImplementedError

    # ---- the model ---------------------------------------------------------------------
    def models(self):
        """[{slug, name, efforts: [...], default_effort}], best first. Raises llm.LLMError."""
        raise NotImplementedError

    def stream(self, model, instructions, input_items, tools, on_delta, cancel, effort="medium", on_activity=None):
        """Run one model turn. Returns (output_items, usage). Raises llm.LLMError / llm.Cancelled."""
        raise NotImplementedError

    def usage(self):
        """Plan/rate-limit information as a dict (see status.py), or None when the provider has none."""
        return None
