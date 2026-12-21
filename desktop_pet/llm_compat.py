"""Runtime LLM provider profile shared by chat and helper model calls.

DeepSeek's official API is the default.  Selecting the ``openai_compatible``
profile keeps the standard Chat Completions messages/tools format but omits
DeepSeek-only ``thinking`` / ``reasoning_effort`` fields.  A single active
profile is used for the whole app; switching providers is done through
``对话 / 任务配置…``.
"""
from __future__ import annotations

import os
import threading
from typing import Any
from urllib.parse import urlparse

PROVIDER_DEEPSEEK = "deepseek"
PROVIDER_OPENAI = "openai"
PROVIDER_GLM = "glm"
PROVIDER_GEMINI = "gemini"
PROVIDER_OPENAI_COMPATIBLE = "openai_compatible"
PROVIDER_VALUES = (
    PROVIDER_DEEPSEEK,
    PROVIDER_OPENAI,
    PROVIDER_GLM,
    PROVIDER_GEMINI,
    PROVIDER_OPENAI_COMPATIBLE,
)

DEFAULT_PROVIDER = PROVIDER_DEEPSEEK
DEFAULT_BASE_URL = "https://api.deepseek.com"
DEFAULT_MODEL = "deepseek-flash"

# Defaults are editable in the dialog.  Models and endpoint names evolve, so
# these are only convenient starting values, not hard restrictions.
PROVIDER_DEFAULTS: dict[str, tuple[str, str]] = {
    PROVIDER_DEEPSEEK: (DEFAULT_BASE_URL, DEFAULT_MODEL),
    PROVIDER_OPENAI: ("https://api.openai.com/v1", "gpt-4o-mini"),
    PROVIDER_GLM: ("https://open.bigmodel.cn/api/paas/v4", "glm-4-flash"),
    PROVIDER_GEMINI: (
        "https://generativelanguage.googleapis.com/v1beta/openai",
        "gemini-2.5-flash",
    ),
    PROVIDER_OPENAI_COMPATIBLE: ("", "gpt-4o-mini"),
}

_STATE: dict[str, str] = {
    "provider": DEFAULT_PROVIDER,
    "base_url": DEFAULT_BASE_URL,
    "model": DEFAULT_MODEL,
}
_LOCK = threading.RLock()


def _valid_base_url(value: str) -> bool:
    try:
        parsed = urlparse(value)
    except Exception:
        return False
    return parsed.scheme in {"http", "https"} and bool(parsed.netloc)


def is_valid_base_url(value: str) -> bool:
    return _valid_base_url(str(value or "").strip())


def normalize_provider(value: Any) -> str:
    provider = str(value or "").strip().lower()
    return provider if provider in PROVIDER_VALUES else DEFAULT_PROVIDER


def normalize_base_url(value: Any, *, provider: str = DEFAULT_PROVIDER) -> str:
    text = str(value or "").strip().rstrip("/")
    if not _valid_base_url(text):
        return PROVIDER_DEFAULTS.get(provider, PROVIDER_DEFAULTS[DEFAULT_PROVIDER])[0] or DEFAULT_BASE_URL
    return text


def configure(settings: dict[str, Any] | None) -> dict[str, str]:
    """Set the process-wide profile from a settings/config dict."""
    config = settings or {}
    provider = normalize_provider(config.get("llm_provider"))
    base_url = normalize_base_url(
        config.get("llm_base_url"), provider=provider
    )
    model = str(config.get("llm_model") or "").strip()
    if not model:
        model = PROVIDER_DEFAULTS.get(provider, ("", DEFAULT_MODEL))[1]
    with _LOCK:
        _STATE.update(provider=provider, base_url=base_url, model=model)
        return dict(_STATE)


def current_profile() -> dict[str, str]:
    with _LOCK:
        return dict(_STATE)


def current_provider() -> str:
    with _LOCK:
        return _STATE["provider"]


def current_model(default: str | None = None) -> str:
    with _LOCK:
        return _STATE["model"] or str(default or DEFAULT_MODEL)


def is_deepseek_protocol() -> bool:
    return current_provider() == PROVIDER_DEEPSEEK


def image_detail() -> str:
    return "original" if is_deepseek_protocol() else "high"


def chat_completions_url() -> str:
    base = (
        os.environ.get("AMADEUS_DEEPSEEK_BASE_URL")
        or current_profile()["base_url"]
        or DEFAULT_BASE_URL
    ).strip().rstrip("/")
    if base.endswith("/chat/completions"):
        return base
    return base + "/chat/completions"


def add_thinking_fields(
    payload: dict[str, Any],
    *,
    enabled: bool | None = None,
    effort: str | None = None,
) -> dict[str, Any]:
    """Add DeepSeek-only reasoning parameters only for the DeepSeek profile."""
    if not is_deepseek_protocol():
        return payload
    if enabled is not None:
        payload["thinking"] = {"type": "enabled" if enabled else "disabled"}
    if enabled and effort:
        payload["reasoning_effort"] = effort
    return payload


def reset_defaults() -> None:
    """Testing helper: return to the built-in DeepSeek profile."""
    configure({})
