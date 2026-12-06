"""The available model providers. To add one, write a Provider subclass and list it in REGISTRY."""
from .base import API_KEY, NONE, OAUTH, Provider  # noqa: F401
from .codex import CodexProvider
from .openai_api import OpenAIApiProvider

REGISTRY = {p.id: p for p in (CodexProvider, OpenAIApiProvider)}
DEFAULT = CodexProvider.id


def create(provider_id):
    """A new provider object; an unknown id falls back to the default."""
    return REGISTRY.get(provider_id, REGISTRY[DEFAULT])()
