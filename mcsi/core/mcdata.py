"""What a Minecraft version knows: its command tree, its ids (items, effects, attributes, ...) and block states.

The data is the game's own report (the same tree the in-game chat completes from), published per version by
the misode/mcmeta project on GitHub. One version is ~100 KB once trimmed; it is downloaded the first time a
server of that version is opened and kept in the app folder. A recent version ships with the app so that
completion works at once and without internet.
"""

from __future__ import annotations

import gzip
import json
import threading
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Optional

from . import net
from .java import APP_DIR
from .versions import version_key

DATA_DIR = APP_DIR / "mcdata"
BUNDLED = Path(__file__).resolve().parent.parent / "assets" / "mcdata.json.gz"
URL = "https://raw.githubusercontent.com/misode/mcmeta/{0}-summary/{1}/data.min.json"
FIRST = "1.14"                  # oldest version with a report; 1.13.x uses the same command syntax
FORMAT = 1
DOWNLOAD = True                 # tests turn this off
# Registries that only matter to resource packs or world generation internals: never typed in a command.
SKIP = ("model", "texture", "lang", "font", "atlas", "block_definition", "item_definition", "post_effect",
        "equipment", "sound", "resourcepack", "datapack", "shader", "particle", "waypoint_style")
SKIP_PREFIX = ("worldgen/", "tag/worldgen/", "experiment/", "tag/experiment/")
KEEP = ("worldgen/biome", "worldgen/structure", "worldgen/template_pool", "worldgen/configured_feature",
        "worldgen/feature", "tag/worldgen/biome", "tag/worldgen/structure")


@dataclass
class Data:
    version: str = ""
    commands: dict = field(default_factory=dict)
    registries: dict = field(default_factory=dict)
    blocks: dict = field(default_factory=dict)       # id -> {property: [values]}
    exact: bool = True                               # False: a stand-in from another version

    def ids(self, registry: str) -> list:
        return self.registries.get(registry.replace("minecraft:", ""), [])

    def node(self, *path: str) -> Optional[dict]:
        """The command node at a path of child names, following aliases (tp -> teleport)."""
        n = self.commands
        for name in path:
            n = resolve(self.commands, n).get("children", {}).get(name)
            if n is None:
                return None
        return n

    def has(self, *path: str) -> bool:
        return self.node(*path) is not None

    def at_least(self, *target: int) -> bool:
        return version_key(self.version)[:3] >= tuple(target) + (0,) * (3 - len(target))


def resolve(root: dict, node: dict) -> dict:
    """Where typing continues after a node: itself, the node it is an alias of, or the start (execute run)."""
    red = node.get("redirect")
    if red is not None:
        n = root
        for name in red:
            n = n.get("children", {}).get(name, {})
        return n
    if node is not root and node.get("type") == "literal" and not node.get("children") and not node.get("executable"):
        return root
    return node


def trim(commands: dict, registries: dict, blocks: dict, version: str) -> dict:
    def strip(n: dict) -> dict:
        out = {k: v for k, v in n.items() if k in ("type", "parser", "properties", "executable", "redirect")}
        if n.get("children"):
            out["children"] = {k: strip(c) for k, c in n["children"].items()}
        return out

    reg = {}
    for k, v in registries.items():
        if k in SKIP or (k.startswith(SKIP_PREFIX) and k not in KEEP) or not isinstance(v, list):
            continue
        reg[k] = v
    return {"format": FORMAT, "version": version, "commands": strip(commands), "registries": reg,
            "blocks": {k: (v[0] if isinstance(v, list) else v) for k, v in blocks.items()
                       if (v[0] if isinstance(v, list) else v)}}


def _load(path: Path) -> Optional[Data]:
    try:
        d = json.loads(gzip.decompress(path.read_bytes()).decode("utf-8"))
    except (OSError, ValueError, EOFError):
        return None
    if d.get("format") != FORMAT or not d.get("commands"):
        return None
    return Data(d.get("version", ""), d["commands"], d.get("registries", {}), d.get("blocks", {}))


_bundled: Optional[Data] = None
_memory: dict[str, Data] = {}
_lock = threading.Lock()
_busy: set[str] = set()


def bundled() -> Data:
    global _bundled
    if _bundled is None:
        _bundled = _load(BUNDLED) or Data()
    return _bundled


def tag(version: str) -> str:
    """The published version to use for a server version ('' = too old to have one)."""
    v = (version or "").strip()
    if not v:
        return ""
    k = version_key(v)
    if k[:2] < (1, 13):
        return ""
    if k[:2] == (1, 13):
        return FIRST
    return v


def cached(version: str) -> Optional[Data]:
    t = tag(version)
    if not t:
        return None
    with _lock:
        if t in _memory:
            return _memory[t]
    d = _load(DATA_DIR / f"{t}.json.gz")
    if d is None and bundled().version == t:
        d = bundled()
    if d is not None:
        with _lock:
            _memory[t] = d
    return d


def fetch(version: str) -> Optional[Data]:
    """Download one version's data and keep it. None when that version has no report (or no internet)."""
    t = tag(version)
    if not t:
        return None
    try:
        parts = []
        for p in ("commands", "registries", "blocks"):
            with net.open_url(URL.format(t, p), 20, retries=2) as resp:
                parts.append(json.loads(resp.read()))
    except Exception:                                   # noqa: BLE001 - offline, 404, bad JSON: use the stand-in
        return None
    raw = trim(parts[0], parts[1], parts[2], t)
    try:
        DATA_DIR.mkdir(parents=True, exist_ok=True)
        tmp = DATA_DIR / f"{t}.json.tmp"
        tmp.write_bytes(gzip.compress(json.dumps(raw, separators=(",", ":")).encode("utf-8"), 6))
        tmp.replace(DATA_DIR / f"{t}.json.gz")
    except OSError:
        pass
    d = Data(t, raw["commands"], raw["registries"], raw["blocks"])
    with _lock:
        _memory[t] = d
    return d


def get(version: str, on_ready: Optional[Callable[[Data], None]] = None, download: bool = True) -> Optional[Data]:
    """Data to use right now for a version.

    Exact data when it is already on disk. Otherwise the bundled version as a stand-in (marked not exact),
    while the exact one downloads in the background; on_ready is then called from that thread.
    None for versions before 1.13, whose commands are written differently.
    """
    t = tag(version)
    if version and not t:
        return None
    d = cached(version) if t else None
    if d is not None:
        return d
    b = bundled()
    stand_in = Data(b.version, b.commands, b.registries, b.blocks, exact=False) if b.commands else None
    if t and download and DOWNLOAD and on_ready is not None:
        with _lock:
            start = t not in _busy
            _busy.add(t)
        if start:
            def work():
                try:
                    got = fetch(version)
                finally:
                    with _lock:
                        _busy.discard(t)
                if got is not None:
                    on_ready(got)

            threading.Thread(target=work, name="mcdata", daemon=True).start()
    return stand_in
