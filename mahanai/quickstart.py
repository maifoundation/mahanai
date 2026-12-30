"""Zero-API-key first run: detect a local Ollama and wire it up automatically."""
from __future__ import annotations

import os
from dataclasses import dataclass

import httpx

DEFAULT_OLLAMA_HOST = "http://localhost:11434"
RECOMMENDED_MODEL = "qwen2.5-coder:7b"

# Best-first substrings for picking a default coding model among those installed.
# Tool-calling capable families come first (file edits need tool calls).
_PREFERRED = (
    "qwen2.5-coder", "qwen3-coder", "qwen3", "llama3.1", "llama3.2", "llama3.3",
    "mistral-nemo", "deepseek-coder", "codellama", "gemma", "mistral", "phi",
)


@dataclass
class OllamaStatus:
    reachable: bool
    host: str
    models: list[str]

    @property
    def ready(self) -> bool:
        return self.reachable and bool(self.models)


def ollama_host() -> str:
    raw = os.environ.get("OLLAMA_HOST", "").strip() or DEFAULT_OLLAMA_HOST
    if not raw.startswith(("http://", "https://")):
        raw = "http://" + raw
    return raw.rstrip("/")


def openai_base_url(host: str) -> str:
    """Ollama's OpenAI-compatible endpoint lives at ``<host>/v1``."""
    return host.rstrip("/") + "/v1"


def detect_ollama(host: str | None = None, timeout: float = 1.5) -> OllamaStatus:
    host = host or ollama_host()
    try:
        r = httpx.get(host + "/api/tags", timeout=timeout)
        r.raise_for_status()
        names = [m["name"] for m in r.json().get("models", []) if m.get("name")]
        return OllamaStatus(True, host, names)
    except (httpx.HTTPError, ValueError, KeyError):
        return OllamaStatus(False, host, [])


def pick_default_model(models: list[str]) -> str | None:
    if not models:
        return None
    for pref in _PREFERRED:
        for m in models:
            if pref in m.lower() and "embed" not in m.lower():
                return m
    for m in models:
        if "embed" not in m.lower():
            return m
    return None


def configure_ollama(status: OllamaStatus, *, max_models: int = 12) -> str:
    """Persist installed Ollama models as providers and make the best one default.

    Returns the chosen default model name. No credentials are involved: Ollama
    ignores the API key, so a placeholder is stored.
    """
    from urllib.parse import urlparse

    from mahanai.config import save_default_model, save_ollama_provider

    chosen = pick_default_model(status.models)
    if chosen is None:
        raise ValueError("no usable Ollama model installed")
    parsed = urlparse(status.host)
    address = parsed.hostname or "localhost"
    port = parsed.port or (443 if parsed.scheme == "https" else 11434)
    url = openai_base_url(status.host)
    ordered = [chosen] + [m for m in status.models if m != chosen and "embed" not in m.lower()]
    for name in ordered[:max_models]:
        save_ollama_provider(name, address, port, "ollama", url)
    save_default_model(chosen)
    return chosen
