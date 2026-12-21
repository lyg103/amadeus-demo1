"""Small network helpers shared by DeepSeek, the consolidator and embeddings."""

from __future__ import annotations

import os


def system_proxies() -> dict[str, str] | None:
    """Use environment proxies, falling back to Windows registry proxy settings.

    Returning None means requests' trust_env handles environment proxies.  The
    registry fallback is needed on Windows when no proxy environment variables
    are set but the system proxy is configured in Internet Settings.
    """
    if any(
        os.environ.get(key)
        for key in (
            "HTTPS_PROXY",
            "https_proxy",
            "HTTP_PROXY",
            "http_proxy",
            "ALL_PROXY",
            "all_proxy",
        )
    ):
        return None
    try:
        from urllib.request import getproxies

        proxies = getproxies()
        result = {key: proxies[key] for key in ("http", "https") if proxies.get(key)}
        return result or None
    except Exception:
        return None
