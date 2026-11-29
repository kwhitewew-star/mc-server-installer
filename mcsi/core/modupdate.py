"""Updates for the mods and plugins a server already has, found on Modrinth by each jar's SHA-1.

check()  - which jars have a newer version for this server's Minecraft version and loader
compat() - before moving the server to another Minecraft version: which jars have a version for it
apply()  - download the new jars; the old ones go to <server>/.mcsi_old_addons/<date>/ (nothing is deleted)
"""

from __future__ import annotations

import hashlib
import shutil
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Optional

from . import modrinth, servers as S
from .net import NetError, download, post_json

API = modrinth.API
OLD_DIR = ".mcsi_old_addons"


@dataclass
class Item:
    addon: S.Addon
    sha1: str
    current: Optional[dict] = None       # the Modrinth version this jar is (None: not on Modrinth)
    target: Optional[dict] = None        # the newest fitting version (None: no version fits)

    @property
    def name(self) -> str:
        return self.addon.name

    @property
    def known(self) -> bool:
        return self.current is not None

    @property
    def file(self) -> Optional[dict]:
        if not self.target:
            return None
        files = self.target.get("files") or []
        return next((f for f in files if f.get("primary")), files[0] if files else None)

    @property
    def has_update(self) -> bool:
        f = self.file
        return bool(f) and f.get("hashes", {}).get("sha1") != self.sha1

    @property
    def old_version(self) -> str:
        return (self.current or {}).get("version_number", "")

    @property
    def new_version(self) -> str:
        return (self.target or {}).get("version_number", "")


def sha1_of(path: Path) -> str:
    h = hashlib.sha1()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _items(server: S.Server) -> list[Item]:
    out = []
    for a in S.list_addons(server):
        try:
            out.append(Item(a, sha1_of(a.path)))
        except OSError:
            pass
    return out


class NoVersion(Exception):
    """The server's Minecraft version is not known yet (a server added by its script, never started)."""


def _lookup(items: list[Item], server: S.Server, mc: str) -> list[Item]:
    if not mc:
        raise NoVersion()
    if not items:
        return items
    hashes = [i.sha1 for i in items]
    current = post_json(f"{API}/version_files", {"hashes": hashes, "algorithm": "sha1"}) or {}
    for i in items:
        i.current = current.get(i.sha1)
    for kind in ("mod", "plugin"):
        group = [i for i in items if i.addon.kind == kind and i.known]
        if not group:
            continue
        body = {"hashes": [i.sha1 for i in group], "algorithm": "sha1", "game_versions": [mc]}
        loaders = modrinth.loaders_for(server.kind.lower(), kind) if server.kind else []
        if loaders:                                 # a server added by its script: any loader of that version
            body["loaders"] = loaders
        latest = post_json(f"{API}/version_files/update", body) or {}
        for i in group:
            i.target = latest.get(i.sha1)
    return items


def check(server: S.Server) -> list[Item]:
    """Every jar, with its newest version for the server's own Minecraft version."""
    return _lookup(_items(server), server, server.mc)


def compat(server: S.Server, mc: str) -> list[Item]:
    """Every jar, with the version it would need on Minecraft `mc` (target None = there is none)."""
    return _lookup(_items(server), server, mc)


def apply(server: S.Server, items: list[Item], progress: Callable[[int, int, str], None] = lambda a, b, n: None,
          cancelled: Callable[[], bool] = lambda: False) -> tuple[list[str], list[str]]:
    """Install the new versions. Returns (updated names, "name: error" for the ones that failed)."""
    stamp = time.strftime("%Y%m%d-%H%M%S")
    old_root = Path(server.folder) / OLD_DIR / stamp
    done, failed = [], []
    todo = [i for i in items if i.has_update]
    for n, i in enumerate(todo):
        if cancelled():
            break
        progress(n, len(todo), i.name)
        f = i.file
        dest = i.addon.path.with_name(f["filename"])
        tmp = dest.with_name(dest.name + ".new")
        try:
            download(f["url"], tmp, sha1=f.get("hashes", {}).get("sha1", ""))
            old_root.mkdir(parents=True, exist_ok=True)
            shutil.move(str(i.addon.path), str(old_root / i.addon.path.name))
            tmp.replace(dest)
            done.append(i.name)
        except (NetError, OSError) as e:
            tmp.unlink(missing_ok=True)
            failed.append(f"{i.name}: {e}")
    progress(len(todo), len(todo), "")
    return done, failed
