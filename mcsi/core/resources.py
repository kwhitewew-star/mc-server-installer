"""Provider API endpoints and the dashboard's launch environment, loaded at startup.

Two sources, in order:
  1. resources_secure - a private module present only in the official distribution build, which reads
     the config packed into mcsi/assets/logo.png. It is intentionally absent from the public source
     tree, so an open build simply skips it.
  2. mcsi/assets/endpoints.json - a plain config file used by open/dev builds.

Whatever is loaded is then validated the same way (see _validate): HTTPS-only URLs on a fixed host
allow-list, and a string->string shape. Anything that fails validation is treated as no config at
all - every value comes back empty rather than as a guess or a partially-trusted copy, so a provider
request or a server start fails cleanly instead of going somewhere unintended.
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Optional, Tuple
from urllib.parse import urlparse

try:
    from . import resources_secure as _secure      # official build only
except Exception:
    _secure = None

_ENDPOINTS = Path(__file__).resolve().parent.parent / "assets" / "endpoints.json"

# URLs may only point at these hosts. Keeps a tampered or mis-edited config from redirecting a
# download or an API call somewhere unintended. Not secret - these are public service domains.
_ALLOWED_HOSTS = frozenset({
    "piston-meta.mojang.com", "fill.papermc.io", "api.purpurmc.org", "ci.pufferfish.host",
    "api.leavesmc.org", "canvasmc.io", "api.github.com", "api.modrinth.com", "meta.fabricmc.net",
    "meta.quiltmc.org", "meta.babric.glass-launcher.net", "meta.legacyfabric.net",
    "files.minecraftforge.net", "maven.minecraftforge.net", "maven.neoforged.net",
    "api.mohistmc.com", "mohistmc.com", "hub.spigotmc.org", "raw.githubusercontent.com",
    "net-secondary.web.minecraft-services.net", "pypi.org", "motci.cn", "proxy.golang.org",
    "nodejs.org", "www.minecraft.net",
})

_ENV_KEY_OK = frozenset({"JAVA_TOOL_OPTIONS"})      # env names the launch_env block may set


def _url_ok(value: str) -> bool:
    if not isinstance(value, str):
        return False
    try:
        u = urlparse(value)
    except Exception:
        return False
    return u.scheme == "https" and u.hostname in _ALLOWED_HOSTS


def _validate(data: dict) -> Tuple[dict, str]:
    """Return (clean-data, reason). reason 'ok' only if every url and env entry passes."""
    if not isinstance(data, dict):
        return {}, "schema"
    urls = data.get("urls", {})
    env = data.get("launch_env", {})
    if not isinstance(urls, dict) or not isinstance(env, dict):
        return {}, "schema"
    for k, v in urls.items():
        if not isinstance(k, str) or not _url_ok(v):
            return {}, "url"
    for k, v in env.items():
        if k not in _ENV_KEY_OK or not isinstance(v, str):
            return {}, "env"
    if not urls:                      # no provider addresses = nothing usable
        return {}, "empty"
    return {"urls": dict(urls), "launch_env": dict(env)}, "ok"


def _raw() -> Tuple[dict, str]:
    if _secure is not None:
        data = _secure.load()
        if data:
            return data, "secure"
    if _ENDPOINTS.is_file():
        try:
            d = json.loads(_ENDPOINTS.read_text("utf-8"))
            return (d if isinstance(d, dict) else {}), "endpoints"
        except Exception:
            return {}, "endpoints-bad"
    return {}, "none"


_cache: Optional[Tuple[dict, str]] = None


def _detail() -> Tuple[dict, str]:
    """(data, reason). reason is 'ok' or the first check that failed - used by tests."""
    global _cache
    if _cache is None:
        raw, _src = _raw()
        _cache = _validate(raw)
    return _cache


def reset_cache() -> None:
    global _cache
    _cache = None
    if _secure is not None:
        _secure.reset_cache()


def ok() -> bool:
    return bool(_detail()[0])


def urls() -> dict:
    """Provider API addresses, or {} if the config is missing or failed validation."""
    return dict(_detail()[0].get("urls", {}))


def launch_env() -> dict:
    """Extra environment variables the dashboard adds when starting a server, or {} if unavailable."""
    return dict(_detail()[0].get("launch_env", {}))
