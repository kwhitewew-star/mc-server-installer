"""App state, settings persistence and async helpers."""

from __future__ import annotations
from ..i18n import _

import ctypes
import json
import os
import platform
import subprocess
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Callable, Optional

from PyQt6.QtCore import QObject, QRunnable, QThreadPool, pyqtSignal

from ..core import schema
from ..core.java import APP_DIR, JavaInfo

CONFIG = APP_DIR / "config.json"

MODE_STEPS = {
    "quick": ["welcome", "server", "version", "addons", "resource", "summary", "install", "done"],
    "standard": ["welcome", "server", "version", "addons", "resource", "props", "rules", "manage", "summary",
                 "install", "done"],
    "detailed": ["welcome", "server", "version", "addons", "resource", "props", "rules", "manage", "summary",
                 "install", "done"],
}
STEP_NAMES = {"welcome": _("Start"), "server": _("Server type"), "version": _("Version"), "addons": _("Mods · plugins"), "resource": _("Location · performance"),
              "props": _("Server settings"), "rules": _("Game rules"), "manage": _("Manage & launch"), "summary": _("Review"),
              "install": _("Install"), "done": _("Done"), "bedrock": _("Bedrock settings")}
# Bedrock Edition servers: no mods step and their own settings page
BEDROCK_STEPS = {
    "quick": ["welcome", "server", "version", "resource", "summary", "install", "done"],
    "standard": ["welcome", "server", "version", "resource", "bedrock", "manage", "summary", "install", "done"],
    "detailed": ["welcome", "server", "version", "resource", "bedrock", "manage", "summary", "install", "done"],
}


# Server types every released version of the app knows (1.0 had the Java ones, 2.0 added these Bedrock ones).
# state.json keeps "server" within them, so an older app opened later still starts.
LEGACY_SERVERS = frozenset({
    "vanilla", "paper", "purpur", "folia", "spigot", "bukkit", "fabric", "quilt", "legacyfabric", "babric",
    "forge", "neoforge", "mohist", "youer", "arclight", "banner",
    "bds", "levilamina", "endstone", "pocketmine", "powernukkitx", "nukkitmot", "dragonfly"})


def _same_type(v, default) -> bool:
    """A saved value can replace a default only when it has the default's type (True is not an int here)."""
    if isinstance(default, bool) or isinstance(v, bool):
        return isinstance(v, bool) and isinstance(default, bool)
    return isinstance(v, type(default))


def bedrock(server: str):
    """The Bedrock provider for a server key, or None for Java Edition servers."""
    from ..core.providers import PROVIDERS
    p = PROVIDERS.get(server)
    return p if getattr(p, "edition", "java") == "bedrock" else None


@dataclass
class State:
    mode: str = "standard"
    edition: str = "java"                             # java | bedrock (chosen first, on the start page)
    server: str = "paper"
    event: str = ""                                   # limited-time event loader picked instead (not saved)
    modpack: Optional[dict] = None                    # modpack.Pack.to_dict() when installing a modpack (not saved)
    modpack_source: str = ""                          # which card it came from: "modrinth" | "file" (not saved)
    mc: str = ""
    build: str = ""
    snapshots: bool = False
    folder: str = ""
    folder_custom: bool = False
    ram: int = 4
    java: str = ""
    eula: bool = False
    fx: str = "high"
    addons: list = field(default_factory=list)
    addons_ctx: list = field(default_factory=list)
    app: dict = field(default_factory=dict)
    values: dict = field(default_factory=schema.defaults)
    javas: list = field(default_factory=list)       # not saved
    java_need: int = 0                                # not saved

    def save(self) -> None:
        d = asdict(self)
        d.pop("javas", None)
        d.pop("java_need", None)
        d.pop("event", None)
        d.pop("modpack", None)
        d.pop("modpack_source", None)
        d["values"] = {k: v for k, v in self.values.items() if k in schema.BY_KEY}
        # Older versions of the app read the same file and stop with KeyError on a server type they do not know
        # (e.g. 2.0.x and "kindling"). They get a type they know; the real choice is kept apart for this version.
        d["current"] = {"server": self.server, "mc": self.mc, "build": self.build}
        if self.server not in LEGACY_SERVERS:
            d["server"], d["mc"], d["build"] = ("bds" if self.edition == "bedrock" else "paper"), "", ""
        if not self.app.get("remember", True):
            d = {"app": self.app, "fx": self.fx, "mode": self.mode}
        # written to a temporary file and then swapped in, so a crash or a full disk mid-write never leaves a
        # half-written config.json (which would reset every setting on the next start)
        tmp = CONFIG.with_name(CONFIG.name + ".tmp")
        try:
            APP_DIR.mkdir(parents=True, exist_ok=True)
            with open(tmp, "w", encoding="utf-8") as f:
                f.write(json.dumps(d, ensure_ascii=False, indent=2))
                f.flush()
                os.fsync(f.fileno())
            os.replace(tmp, CONFIG)
        except OSError:
            try:
                tmp.unlink(missing_ok=True)
            except OSError:
                pass

    @classmethod
    def load(cls) -> "State":
        s = cls()
        try:
            d = json.loads(CONFIG.read_text(encoding="utf-8"))
        except Exception:
            return s
        if not isinstance(d, dict):          # valid JSON of the wrong shape (a list, a string …): defaults
            return s
        s.app = dict(d.get("app", {})) if isinstance(d.get("app"), dict) else {}
        from .app_settings import APP_DEFAULTS
        s.app = {k: v for k, v in s.app.items()                       # unknown keys are kept for other versions
                 if k not in APP_DEFAULTS or _same_type(v, APP_DEFAULTS[k])}
        if d.get("fx") in ("high", "normal", "low", "off"):
            s.fx = d["fx"]
        if not s.app.get("remember", True):  # remember off: keep only app settings and effects
            s.mode = d.get("mode", s.mode)
            s.values["manage:first_run"] = bool(s.app.get("first_run_default", True))
            return s
        for k in ("mode", "edition", "server", "mc", "build", "snapshots", "folder", "folder_custom", "ram", "java",
                  "addons", "addons_ctx"):
            if k in d and _same_type(d[k], getattr(s, k)):           # a value of the wrong type keeps the default
                setattr(s, k, d[k])
        s.ram = max(1, min(1024, s.ram))
        s.addons = [a for a in s.addons if isinstance(a, dict)]
        from ..core.providers import PROVIDERS
        cur = d.get("current")
        if isinstance(cur, dict) and cur.get("server") in PROVIDERS:           # written by 2.1.3 or newer
            s.server, s.mc, s.build = cur["server"], str(cur.get("mc", "")), str(cur.get("build", ""))
        if s.server not in PROVIDERS:          # a type from a newer version of the app: start from the default
            s.server, s.mc, s.build = ("bds" if s.edition == "bedrock" else "paper"), "", ""
        vals = d.get("values")
        for k, v in (vals.items() if isinstance(vals, dict) else ()):
            spec = schema.BY_KEY.get(k)
            if spec and isinstance(v, type(spec.default)):
                if spec.type == "int" and not isinstance(v, bool):
                    v = max(spec.min, min(spec.max, v))     # e.g. a port saved before limits existed
                s.values[k] = v
        if s.mode not in MODE_STEPS:
            s.mode = "standard"
        if s.edition not in ("java", "bedrock"):
            s.edition = "java"
        if (s.edition == "bedrock") != bool(bedrock(s.server)):        # the saved type must match the edition
            s.server, s.mc, s.build = ("bds" if s.edition == "bedrock" else "paper"), "", ""
        return s

    def changed_count(self) -> int:
        return sum(1 for s in schema.ALL if self.values.get(s.key, s.default) != s.default)


BASE_FOLDER = {"path": ""}


def modpack_folder(pack: dict) -> str:
    """Default folder for a modpack: its name, next to the normal server folders."""
    import re
    name = re.sub(r'[\\/:*?"<>|]+', "", str(pack.get("name", "modpack"))).strip().replace(" ", "-") or "modpack"
    return str(Path(default_folder("x", "")).parent / f"{name}-{pack.get('mc', '')}".rstrip("-"))


def event_folder(e) -> str:
    """Default folder for an event loader: next to the normal server folders."""
    from ..core.events import default_folder_name
    return str(Path(default_folder("x", "")).parent / default_folder_name(e))


def default_folder(server: str, mc: str) -> str:
    name = f"{server}-{mc}" if mc else server
    if BASE_FOLDER["path"]:
        return str(Path(BASE_FOLDER["path"]).expanduser() / name)
    base = Path.home() / "Desktop"
    if not base.is_dir():
        base = Path.home()
    return str(base / "MinecraftServers" / name)


def total_ram_gb() -> int:
    try:
        if platform.system() == "Windows":
            class MS(ctypes.Structure):
                _fields_ = [("dwLength", ctypes.c_ulong), ("dwMemoryLoad", ctypes.c_ulong),
                            ("ullTotalPhys", ctypes.c_ulonglong), ("ullAvailPhys", ctypes.c_ulonglong),
                            ("ullTotalPageFile", ctypes.c_ulonglong), ("ullAvailPageFile", ctypes.c_ulonglong),
                            ("ullTotalVirtual", ctypes.c_ulonglong), ("ullAvailVirtual", ctypes.c_ulonglong),
                            ("ullAvailExtendedVirtual", ctypes.c_ulonglong)]
            m = MS()
            m.dwLength = ctypes.sizeof(MS)
            ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(m))
            b = m.ullTotalPhys
        elif platform.system() == "Darwin":
            b = int(subprocess.run(["sysctl", "-n", "hw.memsize"], capture_output=True, text=True).stdout)
        else:
            with open("/proc/meminfo") as f:
                b = int(f.readline().split()[1]) * 1024
        return max(1, round(b / 1024 ** 3))
    except Exception:
        return 8


def recommended_ram(total: int) -> int:
    return max(1, min(round(total / 2), 32))


def local_ip() -> str:
    import socket
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(("10.255.255.255", 1))
        ip = s.getsockname()[0]
        s.close()
        return ip
    except Exception:
        return "127.0.0.1"


def open_path(path: str) -> None:
    if os.name == "nt":
        os.startfile(path)  # type: ignore[attr-defined]
    elif platform.system() == "Darwin":
        subprocess.Popen(["open", path])
    else:
        subprocess.Popen(["xdg-open", path])


# ------------------------------------------------------------ Async
class _Sig(QObject):
    ok = pyqtSignal(object)
    err = pyqtSignal(str)
    prog = pyqtSignal(int, int)


class _Task(QRunnable):
    def __init__(self, fn: Callable, sig: _Sig):
        super().__init__()
        self.fn, self.sig = fn, sig

    def run(self):
        try:
            self.sig.ok.emit(self.fn(self.sig))
        except Exception as e:  # noqa: BLE001
            self.sig.err.emit(str(e) or type(e).__name__)


_alive: set = set()


_icon_pool: "QThreadPool | None" = None


def icon_pool() -> QThreadPool:
    """Separate thread pool for low-priority work like icons (so search/add jobs never queue behind it)."""
    global _icon_pool
    if _icon_pool is None:
        _icon_pool = QThreadPool()
        _icon_pool.setMaxThreadCount(3)
    return _icon_pool


def run_async(fn: Callable, ok: Callable, err: Callable, prog: Callable | None = None,
              pool: "QThreadPool | None" = None) -> None:
    """Run fn(sig) on the thread pool and deliver the result to a main-thread callback."""
    sig = _Sig()
    _alive.add(sig)

    def done_ok(v):
        _alive.discard(sig)
        ok(v)

    def done_err(m):
        _alive.discard(sig)
        err(m)

    sig.ok.connect(done_ok)
    sig.err.connect(done_err)
    if prog:
        sig.prog.connect(prog)
    (pool or QThreadPool.globalInstance()).start(_Task(fn, sig))


def java_label(j: JavaInfo) -> str:
    return j.label
