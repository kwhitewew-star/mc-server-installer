"""Limited-time joke "event loaders" (Halloween, Christmas, ...).

An event loader shows up as an extra server type only during its date window. Picking it installs
instantly: a small jar that plays a console animation and exits, plus start.bat / start.sh. There is
no first run, no Java check and no port forwarding.

The list is built in, and can be extended without a new app release: ``events.json`` is published on
the repository's ``events`` GitHub release, and every loader has its own release (``event-<key>``)
holding its jar. Remote entries replace or add to the built-in ones. If the download fails, the jar
bundled with the app is used.

Every jar is checked before it is used: the bundled ones against the SHA-256 pinned below (built into the
app), downloaded ones against the SHA-256 in events.json. An entry without a valid SHA-256, or with a file
or release name that could point outside its folder, is ignored, and a jar that fails its check is never
installed.
"""

from __future__ import annotations

import json
import hashlib
import os
import re
import shutil
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path

from ..i18n import _, get_language
from .java import APP_DIR
from .net import NetError, download, get_json

REPO = "kwhitewew-star/mc-server-installer"
DOWNLOAD = f"https://github.com/{REPO}/releases/download/"
EVENTS_URL = DOWNLOAD + "events/events.json"
CACHE = APP_DIR / "events_cache.json"
BUNDLED = Path(__file__).resolve().parents[1] / "assets" / "events"
# SHA-256 of the jars shipped with the app (scripts/build_events.py rebuilds them byte for byte).
PINNED = {
    "pumpkin-loader.jar": "504a1fbf398ffee1b40443fe411bff1924a2b2c49be765966eff56711e45e5d2",
    "jingle-loader.jar": "07eef92d2650731c3f8ca11ff2d69a5a7bb15782b15c7d5cf5c8745477b12ab3",
    "firework-loader.jar": "592968f180e82822f7f94a6034a1ad1679dffefd0d6102c62b10072d9c19dd21",
    "cocoa-loader.jar": "308eda7d5bdc1b77eca505783cdbc3776437aaa02b2de3539c6b3f26cda9b60a",
    "prank-loader.jar": "b963502794d15f1b0974b2113087c5e4f80d83d82129b8ba8885125479db5172",
    "ufo-loader.jar": "f420a41d7a04767e8245d79a3f192a5b1a4acf0fc180b726a91179ab9318ef74",
}
SHA256_RE = re.compile(r"^[0-9a-f]{64}$")
JAR_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,80}\.jar$")       # a plain file name, nothing like ../
TAG_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,80}$")


@dataclass
class Event:
    key: str                         # "halloween"
    name: str                        # "Pumpkin Loader"
    desc: str                        # shown on the card
    accent: str
    icon: str
    windows: list                    # [[month, day, month, day], ...]  (may wrap the new year)
    jar: str = ""                    # file name, e.g. "pumpkin-loader.jar"
    sha256: str = ""
    console_color: str = "0F"        # Windows `color` for start.bat
    headline: str = ""               # announcement title
    fx: str = ""                     # animation: "gl:<anim key>" or "ufo"
    tag: str = ""                    # GitHub release holding the jar (default "event-<key>")
    extra: dict = field(default_factory=dict)

    @property
    def server_key(self) -> str:
        return "ev_" + self.key

    @property
    def release_tag(self) -> str:
        return self.tag or f"event-{self.key}"

    @property
    def jar_url(self) -> str:
        return f"{DOWNLOAD}{self.release_tag}/{self.jar}"

    def active(self, today: date | None = None) -> bool:
        d = today or event_today()
        md = (d.month, d.day)
        for m1, d1, m2, d2 in self.windows:
            a, b = (m1, d1), (m2, d2)
            if (a <= md <= b) if a <= b else (md >= a or md <= b):
                return True
        return False

    def window_text(self) -> str:
        m1, d1, m2, d2 = self.windows[0]
        return f"{m1}/{d1}" if (m1, d1) == (m2, d2) else f"{m1}/{d1} – {m2}/{d2}"


CURRENT: list = []          # the event list the app is using (set by the main window)


def find(key: str) -> "Event | None":
    return next((e for e in CURRENT or BUILTIN if e.key == key), None)


def default_folder_name(e: "Event") -> str:
    return e.name.replace(" ", "-") + f"-{event_today().year}"


def event_today() -> date:
    """Today, or MCSI_EVENT_DATE=YYYY-MM-DD to preview an event on another day."""
    v = os.environ.get("MCSI_EVENT_DATE", "")
    try:
        return date.fromisoformat(v) if v else date.today()
    except ValueError:
        return date.today()


BUILTIN = [
    Event("halloween", "Pumpkin Loader", _("A pumpkin grows and spins. Happy Halloween!"), "#f97316", "🎃",
          [[10, 24, 11, 1]], "pumpkin-loader.jar", console_color="06", fx="gl:ev_halloween",
          headline=_("Pumpkin Loader has arrived for Halloween!")),
    Event("christmas", "Jingle Loader", _("A Christmas tree builds itself and the ornaments drop in."), "#22c55e", "🎄",
          [[12, 18, 12, 26]], "jingle-loader.jar", console_color="0A", fx="gl:ev_christmas",
          headline=_("Jingle Loader has arrived for Christmas!")),
    Event("newyear", "Firework Loader", _("Rockets fly up into the night sky and burst."), "#eab308", "🎆",
          [[12, 31, 1, 3]], "firework-loader.jar", console_color="0E", fx="gl:ev_newyear",
          headline=_("Firework Loader has arrived for the new year!")),
    Event("valentine", "Cocoa Loader", _("A heart chocolate that someone takes a bite of."), "#ec4899", "🍫",
          [[2, 10, 2, 15]], "cocoa-loader.jar", console_color="0D", fx="gl:ev_valentine",
          headline=_("Cocoa Loader has arrived for Valentine's Day!")),
    Event("aprilfools", "Prank Loader", _("Totally a real server. Nothing will explode."), "#ef4444", "🧨",
          [[4, 1, 4, 1]], "prank-loader.jar", console_color="0C", fx="gl:ev_aprilfools",
          headline=_("Prank Loader has arrived for April Fools' Day!")),
    Event("ufo", "UFO Loader", _("A UFO steals the menu... and gives it back. Probably."), "#a3e635", "🛸",
          [[7, 2, 7, 2]], "ufo-loader.jar", console_color="0A", fx="ufo",
          headline=_("UFO Loader has landed for World UFO Day!")),
]


for _e in BUILTIN:
    _e.sha256 = PINNED[_e.jar]


class ChecksumError(NetError):
    """A jar did not match its SHA-256: it is not used."""


def _localized(v, fallback: str) -> str:
    if isinstance(v, dict):
        return str(v.get(get_language()) or v.get("en") or fallback)
    return str(v) if v else fallback


def _from_json(d: dict, base: Event | None) -> Event | None:
    try:
        key = str(d["key"])
        jar = str(d.get("jar") or (base.jar if base else f"{key}-loader.jar"))
        sha = str(d.get("sha256") or "").strip().lower()
        tag = str(d.get("tag") or (base.tag if base else ""))
        if not JAR_RE.match(jar) or (tag and not TAG_RE.match(tag)) or not TAG_RE.match(key):
            return None                                  # a name that could leave its folder or release
        if sha and not SHA256_RE.match(sha):
            return None
        if not sha:
            if base is None or jar != base.jar:
                return None                              # a new jar must come with its checksum
            sha = base.sha256                            # same jar as built in: keep the pinned checksum
        e = Event(
            key=key,
            name=str(d.get("name") or (base.name if base else key)),
            desc=_localized(d.get("desc"), base.desc if base else ""),
            accent=str(d.get("accent") or (base.accent if base else "#a78bfa")),
            icon=str(d.get("icon") or (base.icon if base else "★")),
            windows=[list(map(int, w)) for w in d.get("windows") or (base.windows if base else [])],
            jar=jar,
            sha256=sha,
            console_color=str(d.get("console_color") or (base.console_color if base else "0F")),
            headline=_localized(d.get("headline"), base.headline if base else ""),
            fx=str(d.get("fx") or (base.fx if base else "")),
            tag=tag,
        )
        if not e.windows or any(len(w) != 4 for w in e.windows):
            return None
        return e
    except (KeyError, TypeError, ValueError):
        return None


def merge(remote: list | None) -> list[Event]:
    """Built-in events, replaced/extended by the remote list (unknown or broken entries are skipped)."""
    out = {e.key: e for e in BUILTIN}
    for d in remote or []:
        if isinstance(d, dict) and not d.get("disabled"):
            e = _from_json(d, out.get(str(d.get("key"))))
            if e:
                out[e.key] = e
        elif isinstance(d, dict) and d.get("disabled") and d.get("key") in out:
            out.pop(d["key"])
    return list(out.values())


def cached() -> list[Event]:
    try:
        return merge(json.loads(CACHE.read_text(encoding="utf-8")).get("events"))
    except (OSError, ValueError, AttributeError):
        return merge(None)


def fetch() -> list[Event]:
    """Download the current events.json (falls back to the cache, then the built-in list)."""
    try:
        data = get_json(EVENTS_URL, timeout=8)
        if isinstance(data, dict) and isinstance(data.get("events"), list):
            try:
                APP_DIR.mkdir(parents=True, exist_ok=True)
                CACHE.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
            except OSError:
                pass
            return merge(data["events"])
    except (NetError, OSError, ValueError):
        pass
    return cached()


def visible(events: list[Event], show_all: bool = False) -> list[Event]:
    return [e for e in events if show_all or e.active()]


def _sha256(p: Path) -> str:
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def bundled_ok(jar: str) -> bool:
    """Is the copy shipped with the app present and unchanged?"""
    local = BUNDLED / jar
    return jar in PINNED and local.is_file() and _sha256(local) == PINNED[jar]


def get_jar(e: Event, dest: Path, log=lambda m: None) -> str:
    """Put the event jar at ``dest``, checked: the bundled copy when it is the expected jar, otherwise a download
    checked against the SHA-256 from events.json. Raises rather than installing an unchecked jar."""
    if not SHA256_RE.match(e.sha256 or "") or not JAR_RE.match(e.jar or ""):
        raise ChecksumError(_("{0} has no valid checksum, so it is not installed.").format(e.name))
    if bundled_ok(e.jar) and PINNED[e.jar] == e.sha256:
        _copy_checked(BUNDLED / e.jar, dest, e.sha256)
        return "bundled"
    try:
        download(e.jar_url, dest, sha256=e.sha256)            # the download is checked before it is kept
        if _sha256(dest) != e.sha256:
            dest.unlink(missing_ok=True)
            raise ChecksumError(_("{0} checksum (sha256) mismatch: the file is corrupted. Please try again.")
                                .format(e.jar))
        return "download"
    except Exception as ex:  # offline, GitHub down, checksum mismatch...
        if bundled_ok(e.jar):
            log(_("Download failed ({0}), using the copy included with the app").format(ex))
            _copy_checked(BUNDLED / e.jar, dest, PINNED[e.jar])
            return "bundled"
        raise NetError(_("Could not get {0}: {1}").format(e.name, ex)) from ex


def _copy_checked(src: Path, dest: Path, sha: str) -> None:
    shutil.copyfile(src, dest)
    if _sha256(dest) != sha:
        dest.unlink(missing_ok=True)
        raise ChecksumError(_("{0} checksum (sha256) mismatch: the file is corrupted. Please try again.")
                            .format(dest.name))


def install(e: Event, folder: Path, java: str = "java", log=lambda m: None) -> Path:
    """Install the event loader into ``folder``: the jar plus start.bat / start.sh. Returns the folder."""
    folder.mkdir(parents=True, exist_ok=True)
    src = get_jar(e, folder / e.jar, log)
    log(_("{0}: {1} ({2})").format(e.jar, _("downloaded") if src == "download" else _("included with the app"),
                                   e.jar_url if src == "download" else e.release_tag))
    log(_("SHA-256 checked: {0}").format(e.sha256))
    title = e.name.replace("&", "").replace("|", "")
    java_win = f'"{java}"' if java and java != "java" else "java"
    bat = ["@echo off", "chcp 65001 >nul", f"title {title}", f"color {e.console_color}", "cd /d \"%~dp0\"",
           f"{java_win} -jar \"{e.jar}\"",
           "if errorlevel 1 (", "  echo.", "  echo Java was not found or the loader failed. Install Java 8+ and try again.",
           "  pause", ")"]
    (folder / "start.bat").write_bytes(("\r\n".join(bat) + "\r\n").encode("utf-8"))
    java_sh = f'"{java}"' if java and java != "java" else "java"
    sh = folder / "start.sh"
    sh.write_text("#!/usr/bin/env sh\ncd \"$(dirname \"$0\")\"\n"
                  f"exec {java_sh} -jar \"{e.jar}\"\n", encoding="utf-8")
    try:
        sh.chmod(0o755)
    except OSError:
        pass
    (folder / "README.txt").write_text(
        f"{e.name}\n\n" + _("This is a limited-time joke loader, not a real server. "
                            "Run start.bat (Windows) or start.sh (Mac/Linux) to see it.") + "\n",
        encoding="utf-8")
    return folder
