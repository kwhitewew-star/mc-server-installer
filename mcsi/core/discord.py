"""Discord notifications through a channel webhook (Channel settings → Integrations → Webhooks → Copy URL).

Sending never blocks the app and never raises: a notification that cannot go out is only reported back.
"""

from __future__ import annotations

import re
import threading
import time
from typing import Callable, Optional

from ..i18n import _
from .net import NetError, post_json

URL_RE = re.compile(r"^https://(?:(?:ptb|canary)\.)?discord(?:app)?\.com/api/webhooks/\d+/[\w-]+$")
# event -> (label for the settings, embed colour)
EVENTS = {
    "start": (_("Server started"), 0x34D399),
    "stop": (_("Server stopped"), 0x94A3B8),
    "crash": (_("Server crashed"), 0xFB7185),
    "join": (_("A player joined"), 0x2DD4BF),
    "leave": (_("A player left"), 0x64748B),
    "lag": (_("Lag detected"), 0xFBBF24),
    "backup": (_("Backup finished"), 0x60A5FA),
    "restart": (_("Scheduled restart"), 0xA78BFA),
}
DEFAULT_EVENTS = ["start", "stop", "crash", "lag"]
MIN_GAP = 1.2            # Discord allows about 5 messages per 2 seconds per webhook


def valid(url: str) -> bool:
    return bool(URL_RE.match((url or "").strip()))


_lock = threading.Lock()
_last = 0.0


def send(url: str, title: str, text: str = "", event: str = "", server: str = "",
         done: Optional[Callable[[str], None]] = None) -> None:
    """Post one message in the background. done(error) is called with "" on success."""
    colour = EVENTS.get(event, ("", 0x2DD4BF))[1]
    embed = {"title": title[:250], "color": colour, "timestamp": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())}
    if text:
        embed["description"] = text[:3900]
    if server:
        embed["footer"] = {"text": server[:200]}
    body = {"username": "MC Server Installer", "embeds": [embed], "allowed_mentions": {"parse": []}}

    def work():
        global _last
        err = ""
        with _lock:
            wait = _last + MIN_GAP - time.time()
            if wait > 0:
                time.sleep(wait)
            try:
                post_json(url.strip(), body, timeout=15)
            except NetError as e:
                err = str(e)
            except Exception as e:  # noqa: BLE001 - a notification must never take the app down
                err = str(e)
            _last = time.time()
        if done:
            done(err)

    threading.Thread(target=work, name="discord", daemon=True).start()
