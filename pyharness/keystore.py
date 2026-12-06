"""API keys, kept in a file next to harness.py (api_keys.json, listed in .gitignore).

One JSON object {provider id: key}. The file is written atomically with owner-only permissions where the OS has
them. The agent can never read it: the sandbox blocks this path (tools.Sandbox.blocked) and shell commands that
mention it are refused.
"""
import json
import os
import threading
from pathlib import Path

FILE_NAME = "api_keys.json"
PATH = Path(__file__).resolve().parent.parent / FILE_NAME


def clean(key):
    """The key as typed/pasted, stripped; ValueError if it cannot be a key."""
    key = (key or "").strip() if isinstance(key, str) else ""
    if not key or len(key) > 400 or not key.isprintable() or any(c.isspace() for c in key):
        raise ValueError("invalid key")
    return key


class KeyStore:
    def __init__(self, path=PATH):
        self.path = Path(path)
        self.lock = threading.Lock()

    def _read(self):
        try:
            d = json.loads(self.path.read_text("utf-8"))
            return d if isinstance(d, dict) else {}
        except (OSError, ValueError):
            return {}

    def get(self, name):
        v = self._read().get(name)
        return v if isinstance(v, str) and v else None

    def set(self, name, key):
        key = clean(key)
        with self.lock:
            data = self._read()
            data[name] = key
            self._write(data)

    def delete(self, name):
        with self.lock:
            data = self._read()
            if data.pop(name, None) is not None:
                self._write(data)

    def _write(self, data):
        tmp = self.path.with_name(self.path.name + ".tmp")
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)  # never world-readable, not even briefly
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(data, f)
        os.replace(tmp, self.path)
