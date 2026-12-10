"""The servers shown on the dashboard: a start script (.bat/.cmd/.sh) plus the folder it lives in.

Everything here works on files only (no Qt): the list of servers, server.properties, the player lists,
backups, mods/plugins on and off, memory (RAM) settings and world size.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import time
import uuid
import zipfile
from dataclasses import asdict, dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Callable, Optional

from ..i18n import _
from . import props
from .java import APP_DIR, WINDOWS

REGISTRY = APP_DIR / "servers.json"
SCRIPT_EXT = (".bat", ".cmd", ".sh")
DEFAULT_SETTINGS = {
    "auto_backup_min": 0,          # back up every N minutes while running (0 = off)
    "backup_keep": 10,
    "daily_restart": "",           # "HH:MM" or ""
    "restart_on_crash": False,
    "discord_url": "",             # channel webhook for notifications ("" = off)
    "discord_events": ["start", "stop", "crash", "lag"],
    "schedule": [],                # [{"every": minutes | 0, "when": "HH:MM", "action": "say"|"cmd", "text", "on"}]
}


@dataclass
class Server:
    id: str
    name: str
    script: str                    # absolute path of the start script
    kind: str = ""                 # provider key from mcsi_install.json (paper, fabric, ...), "" = unknown
    mc: str = ""
    added: str = ""
    settings: dict = field(default_factory=dict)

    @property
    def folder(self) -> Path:
        return Path(self.script).parent

    def setting(self, key: str):
        return self.settings.get(key, DEFAULT_SETTINGS.get(key))

    @property
    def exists(self) -> bool:
        return Path(self.script).is_file()


# ------------------------------------------------------------------ registry
def load() -> list[Server]:
    try:
        data = json.loads(REGISTRY.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    out = []
    known = Server.__dataclass_fields__
    for d in data.get("servers", []):
        try:
            out.append(Server(**{k: v for k, v in d.items() if k in known}))
        except TypeError:
            continue
    return out


def save(servers: list[Server]) -> None:
    REGISTRY.parent.mkdir(parents=True, exist_ok=True)
    tmp = REGISTRY.with_suffix(".tmp")
    tmp.write_text(json.dumps({"servers": [asdict(s) for s in servers]}, ensure_ascii=False, indent=2),
                   encoding="utf-8")
    tmp.replace(REGISTRY)


def _same(a: str, b: str) -> bool:
    try:
        return os.path.normcase(os.path.abspath(a)) == os.path.normcase(os.path.abspath(b))
    except (OSError, ValueError):
        return a == b


def find(servers: list[Server], script: str) -> Optional[Server]:
    return next((s for s in servers if _same(s.script, script)), None)


def install_info(folder: Path) -> dict:
    try:
        return json.loads((Path(folder) / "mcsi_install.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def add_script(path: str, name: str = "") -> Server:
    """Add a server by its start script. Returns the existing entry if it is already listed."""
    p = Path(path).expanduser().resolve()
    if p.suffix.lower() not in SCRIPT_EXT:
        raise ValueError(_("Choose a start script (.bat, .cmd or .sh)."))
    if not p.is_file():
        raise ValueError(_("File not found: {0}").format(p))
    servers = load()
    old = find(servers, str(p))
    if old:
        return old
    info = install_info(p.parent)
    s = Server(id=uuid.uuid4().hex[:12], name=name or p.parent.name, script=str(p),
               kind=str(info.get("server", "")), mc=str(info.get("mc", "")),
               added=datetime.now().isoformat(timespec="seconds"), settings=dict(DEFAULT_SETTINGS))
    servers.append(s)
    save(servers)
    return s


def register_install(folder: Path, name: str = "") -> Optional[Server]:
    """Called by the installer: list the new server (its start.bat on Windows, start.sh elsewhere)."""
    script = Path(folder) / ("start.bat" if WINDOWS else "start.sh")
    if not script.is_file():
        return None
    try:
        return add_script(str(script), name)
    except (ValueError, OSError):
        return None


def update(server: Server) -> None:
    servers = load()
    for i, s in enumerate(servers):
        if s.id == server.id:
            servers[i] = server
            save(servers)
            return


def remove(server_id: str) -> None:
    save([s for s in load() if s.id != server_id])


def scripts_in(folder: Path) -> list[Path]:
    """Start scripts in a folder, best first (for 'add folder')."""
    folder = Path(folder)
    order = ["start.bat", "run-server.bat", "run.bat", "start.cmd", "start.sh", "run.sh"]
    found = [folder / n for n in order if (folder / n).is_file()]
    for p in sorted(folder.iterdir()) if folder.is_dir() else []:
        if p.suffix.lower() in SCRIPT_EXT and p not in found:
            found.append(p)
    if WINDOWS:
        found.sort(key=lambda p: p.suffix.lower() == ".sh")
    else:
        found.sort(key=lambda p: p.suffix.lower() != ".sh")
    return found


# ------------------------------------------------------------------ server.properties
def is_bedrock(server: Server) -> bool:
    from .bedrock import is_bedrock as be
    return be(server.kind)


def properties(server: Server) -> dict[str, str]:
    """server.properties (Bedrock servers: their own settings, by the Java Edition key names)."""
    if is_bedrock(server):
        from . import bedrock
        return bedrock.read_props(server.folder, server.kind)
    return props.read(server.folder / "server.properties")


def set_properties(server: Server, changes: dict) -> None:
    if is_bedrock(server):
        from . import bedrock
        bedrock.write_props(server.folder, server.kind, changes)
        return
    props.update(server.folder / "server.properties", changes)


def port(server: Server) -> int:
    if is_bedrock(server):
        from . import bedrock
        return bedrock.port_of(server.folder, server.kind)
    try:
        return int(properties(server).get("server-port", "25565") or 25565)
    except ValueError:
        return 25565


def port_in_use(server: Server) -> bool:
    """Is the server's port taken right now (= the server, or something else, is running)? Bedrock uses UDP."""
    from .ports import in_use, in_use_udp
    p = port(server)
    if is_bedrock(server):        # RakNet on UDP; newer Bedrock servers also take NetherNet connections on TCP
        return in_use_udp(p) or in_use(p)
    return in_use(p)


def port_holder(server: Server):
    """Who holds the server's port: ("self", ...) = a program inside this server's folder (it runs outside the
    app), ("other", pid, name, path) = another program, None = unknown."""
    from .ports import port_owner
    p = port(server)
    own = port_owner(p, udp=True) if is_bedrock(server) else None
    own = own or port_owner(p)
    if not own:
        return None
    pid, name, exe = own
    try:
        inside = bool(exe) and Path(exe).resolve().is_relative_to(Path(server.folder).resolve())
    except (OSError, ValueError):
        inside = False
    return ("self" if inside else "other", pid, name, exe)


def rcon_settings(server: Server) -> tuple[bool, int, str]:
    if is_bedrock(server):
        return False, 0, ""                 # Bedrock servers have no RCON
    p = properties(server)
    on = p.get("enable-rcon", "false").strip().lower() == "true"
    try:
        rport = int(p.get("rcon.port", "25575") or 25575)
    except ValueError:
        rport = 25575
    return on, rport, p.get("rcon.password", "")


def enable_rcon(server: Server, rport: int = 0) -> tuple[int, str]:
    """Turn RCON on with a random password (applies after a restart)."""
    import secrets
    import string
    on, cur_port, pw = rcon_settings(server)
    if not pw:
        pw = "".join(secrets.choice(string.ascii_letters + string.digits) for _x in range(24))
    rport = rport or cur_port or 25575
    set_properties(server, {"enable-rcon": True, "rcon.port": rport, "rcon.password": pw,
                            "broadcast-rcon-to-ops": False})
    return rport, pw


def level_name(server: Server) -> str:
    return properties(server).get("level-name", "world") or "world"


# ------------------------------------------------------------------ worlds
def world_dirs(server: Server) -> list[Path]:
    if is_bedrock(server):
        from . import bedrock
        return bedrock.world_dirs(server.folder, server.kind)
    lv = level_name(server)
    return [d for d in (server.folder / lv, server.folder / f"{lv}_nether", server.folder / f"{lv}_the_end")
            if d.is_dir()]


def dir_size(path: Path) -> int:
    total = 0
    for root, _dirs, files in os.walk(path):
        for f in files:
            try:
                total += os.path.getsize(os.path.join(root, f))
            except OSError:
                pass
    return total


def world_size(server: Server) -> int:
    return sum(dir_size(d) for d in world_dirs(server))


def human_size(n: float) -> str:
    for unit in ("B", "KB", "MB", "GB"):
        if n < 1024 or unit == "GB":
            return f"{n:.0f} {unit}" if unit in ("B", "KB") else f"{n:.1f} {unit}"
        n /= 1024
    return f"{n:.1f} TB"


# ------------------------------------------------------------------ backups
@dataclass
class Backup:
    path: Path
    size: int
    when: float

    @property
    def label(self) -> str:
        return datetime.fromtimestamp(self.when).strftime("%Y-%m-%d %H:%M:%S")


def backup_dir(server: Server) -> Path:
    return server.folder / "backups"


def list_backups(server: Server) -> list[Backup]:
    d = backup_dir(server)
    if not d.is_dir():
        return []
    out = []
    for p in d.iterdir():
        if p.is_file() and (p.suffix == ".zip" or p.name.endswith(".tar.gz")):
            try:
                st = p.stat()
                out.append(Backup(p, st.st_size, st.st_mtime))
            except OSError:
                pass
    return sorted(out, key=lambda b: -b.when)


def create_backup(server: Server, progress: Callable[[float], None] = lambda f: None,
                  tag: str = "") -> Backup:
    """Zip the world folders. Files the running server holds open are read with sharing; session.lock is
    skipped. (Ask the server to save-off / save-all flush first when it is running.)"""
    dirs = world_dirs(server)
    if not dirs:
        raise ValueError(_("There is no world yet. Start the server once first."))
    out_dir = backup_dir(server)
    out_dir.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    name = f"{level_name(server)}_{stamp}{('_' + tag) if tag else ''}.zip"
    files = []
    for d in dirs:
        for root, _ds, fs in os.walk(d):
            for f in fs:
                if f == "session.lock":
                    continue
                files.append(Path(root) / f)
    total = sum(_size(f) for f in files) or 1
    done = 0
    tmp = out_dir / (name + ".part")
    try:
        with zipfile.ZipFile(tmp, "w", zipfile.ZIP_DEFLATED, compresslevel=5) as z:
            for f in files:
                arc = f.relative_to(server.folder).as_posix()
                try:
                    z.write(f, arc)
                except (PermissionError, OSError):
                    continue                    # a file being written right now: skip, keep the rest
                done += _size(f)
                progress(done / total)
        tmp.replace(out_dir / name)
    except BaseException:
        tmp.unlink(missing_ok=True)
        raise
    prune_backups(server, int(server.setting("backup_keep") or 10))
    p = out_dir / name
    return Backup(p, p.stat().st_size, p.stat().st_mtime)


def _size(f: Path) -> int:
    try:
        return f.stat().st_size
    except OSError:
        return 0


def prune_backups(server: Server, keep: int) -> int:
    """Delete the oldest automatic backups beyond ``keep`` (restore points are never deleted)."""
    bs = [b for b in list_backups(server) if "before-restore" not in b.path.name]
    n = 0
    for b in bs[max(1, keep):]:
        try:
            b.path.unlink()
            n += 1
        except OSError:
            pass
    return n


def restore_backup(server: Server, backup: Backup) -> Path:
    """Replace the world with a backup.

    The backup is unpacked into a temporary folder first; only when that worked is the current world moved
    aside (after a "before-restore" backup of it) and the restored one put in its place. A damaged backup
    therefore leaves the current world where it was, and a failure while swapping puts the old world back."""
    from .archive import UnsafeArchive, extract, merge_into
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    tmp = server.folder / f".restore-{stamp}"
    shutil.rmtree(tmp, ignore_errors=True)
    try:
        extract(backup.path, tmp)
        if not any(tmp.iterdir()):
            raise ValueError(_("The backup is empty: {0}").format(backup.path.name))
    except (UnsafeArchive, zipfile.BadZipFile, OSError, EOFError, ValueError) as e:
        shutil.rmtree(tmp, ignore_errors=True)
        if isinstance(e, UnsafeArchive):
            raise ValueError(str(e)) from None
        raise ValueError(_("The backup could not be read, so nothing was changed: {0}").format(e)) from None
    except Exception:
        shutil.rmtree(tmp, ignore_errors=True)
        raise
    keep_dir = None
    trash = None
    moved: list[tuple[Path, Path]] = []
    try:
        if world_dirs(server):
            create_backup(server, tag="before-restore")
            keep_dir = backup_dir(server)
            trash = server.folder / f".old-world-{stamp}"
            trash.mkdir()
            for d in world_dirs(server):
                rel = d.relative_to(server.folder)
                dst = trash / rel
                dst.parent.mkdir(parents=True, exist_ok=True)
                shutil.move(str(d), str(dst))
                moved.append((d, dst))
        merge_into(tmp, server.folder)
    except BaseException:
        for d, dst in reversed(moved):          # put the old world back
            try:
                if d.exists():
                    shutil.rmtree(d, ignore_errors=True)
                shutil.move(str(dst), str(d))
            except OSError:
                pass
        shutil.rmtree(tmp, ignore_errors=True)
        raise
    if trash is not None:
        shutil.rmtree(trash, ignore_errors=True)
    return keep_dir or server.folder


def _check_member(root: Path, name: str) -> None:
    """Raise when an archive member would land outside root (checked by path components, not text)."""
    from .archive import UnsafeArchive, target_for
    try:
        target_for(root, name)
    except UnsafeArchive:
        raise ValueError(_("Unsafe path in backup: {0}").format(name)) from None


# ------------------------------------------------------------------ mods / plugins
@dataclass
class Addon:
    path: Path
    enabled: bool
    name: str
    kind: str                       # mod | plugin

    @property
    def file(self) -> str:
        return self.path.name


def addon_dirs(server: Server) -> list[tuple[str, Path, Path]]:
    if is_bedrock(server):
        from . import bedrock
        return [(k, on, off) for k, on, off, _pat in bedrock.addon_dirs(server.folder, server.kind)]
    f = server.folder
    out = []
    if (f / "mods").is_dir() or (f / "mods_disabled").is_dir():
        out.append(("mod", f / "mods", f / "mods_disabled"))
    if (f / "plugins").is_dir() or (f / "plugins_disabled").is_dir():
        out.append(("plugin", f / "plugins", f / "plugins_disabled"))
    return out


def _plugin_name(path: Path) -> str:
    try:
        with zipfile.ZipFile(path) as z:
            for n in ("plugin.yml", "paper-plugin.yml"):
                if n in z.namelist():
                    m = re.search(r"^name:\s*['\"]?([^'\"\n]+)", z.read(n).decode("utf-8", "replace"), re.M)
                    if m:
                        return m.group(1).strip()
    except (zipfile.BadZipFile, OSError):
        pass
    return ""


def list_addons(server: Server) -> list[Addon]:
    from . import modscan
    out = []
    pattern = "*.jar"
    if is_bedrock(server):
        from . import bedrock
        pats = {k: pat for k, _on, _off, pat in bedrock.addon_dirs(server.folder, server.kind)}
    for kind, on_dir, off_dir in addon_dirs(server):
        if is_bedrock(server):
            pattern = pats.get(kind, "*")
        for d, enabled in ((on_dir, True), (off_dir, False)):
            if not d.is_dir():
                continue
            for p in sorted(d.glob(pattern), key=lambda x: x.name.lower()):
                if is_bedrock(server):
                    if p.name.startswith("."):
                        continue
                    out.append(Addon(p, enabled, p.stem if p.is_file() else p.name, kind))
                    continue
                if kind == "mod":
                    info = modscan.read_mod(p)
                    name = (info.name or info.id) if info else ""
                else:
                    name = _plugin_name(p)
                out.append(Addon(p, enabled, name or p.stem, kind))
    return out


def set_addon(server: Server, addon: Addon, enabled: bool) -> Addon:
    for kind, on_dir, off_dir in addon_dirs(server):
        if kind != addon.kind:
            continue
        dst_dir = on_dir if enabled else off_dir
        dst_dir.mkdir(exist_ok=True)
        dst = dst_dir / addon.file
        if dst.exists() and dst != addon.path:
            if dst.is_dir():
                shutil.rmtree(dst)
            else:
                dst.unlink()
        shutil.move(str(addon.path), str(dst))
        return Addon(dst, enabled, addon.name, addon.kind)
    return addon


def add_addon_file(server: Server, src: Path) -> Path:
    dirs = addon_dirs(server)
    if not dirs and is_bedrock(server):
        raise ValueError(_("This server type has no mods or plugins."))
    if is_bedrock(server) and server.kind == "levilamina" and Path(src).suffix.lower() == ".zip":
        d = dirs[0][1] / Path(src).stem        # a LeviLamina mod is a folder: unpack the zip into its own one
        from .archive import UnsafeArchive, check, extract
        try:
            check(Path(src), d)
            extract(Path(src), d)
        except UnsafeArchive as e:
            raise ValueError(str(e)) from None
        return d
    if not dirs:
        kind = "plugin" if server.kind in ("paper", "purpur", "folia", "spigot", "bukkit", "leaf", "pufferfish",
                                                  "gale", "leaves", "kindling", "luminol", "canvas", "tessera", "etheriummc", "foliaforall", "universalfolia") \
            else "mod"
        d = server.folder / ("plugins" if kind == "plugin" else "mods")
    else:
        d = dirs[0][1]
    d.mkdir(exist_ok=True)
    dst = d / Path(src).name
    shutil.copyfile(src, dst)
    return dst


# ------------------------------------------------------------------ memory (RAM)
XMX = re.compile(r"-Xmx(\d+)([GgMm])")
XMS = re.compile(r"-Xms(\d+)([GgMm])")


def _gb(num: str, unit: str) -> int:
    n = int(num)
    return max(1, round(n / 1024)) if unit.lower() == "m" else n


def ram_files(server: Server) -> list[Path]:
    f = server.folder
    cands = [f / "user_jvm_args.txt", Path(server.script), f / "start.bat", f / "start.sh",
             f / "run-server.bat", f / "run-server.sh"]
    out = []
    for p in cands:
        if p.is_file() and p not in out:
            try:
                if XMX.search(p.read_text(encoding="utf-8", errors="replace")):
                    out.append(p)
            except OSError:
                pass
    return out


def get_ram(server: Server) -> int:
    for p in ram_files(server):
        m = XMX.search(p.read_text(encoding="utf-8", errors="replace"))
        if m:
            return _gb(m.group(1), m.group(2))
    return int(install_info(server.folder).get("ram_gb") or 0)


def set_ram(server: Server, gb: int) -> list[Path]:
    """Change -Xmx (and -Xms when it was the same) everywhere it is written. Applies after a restart."""
    changed = []
    for p in ram_files(server):
        raw = p.read_bytes()
        text = raw.decode("utf-8", "replace")
        mx = XMX.search(text)
        ms = XMS.search(text)
        same = bool(mx and ms and _gb(*mx.groups()) == _gb(*ms.groups()))
        new = XMX.sub(f"-Xmx{gb}G", text)
        if same:
            new = XMS.sub(f"-Xms{gb}G", new)
        elif ms and _gb(*ms.groups()) > gb:
            new = XMS.sub(f"-Xms{gb}G", new)
        if new != text:
            p.write_bytes(new.encode("utf-8"))
            changed.append(p)
    info_p = server.folder / "mcsi_install.json"
    info = install_info(server.folder)
    if info:
        info["ram_gb"] = gb
        info_p.write_text(json.dumps(info, ensure_ascii=False, indent=2), encoding="utf-8")
    return changed


# ------------------------------------------------------------------ player lists (files)
LISTS = {"ops": "ops.json", "whitelist": "whitelist.json", "bans": "banned-players.json", "ipbans": "banned-ips.json"}


def read_list(server: Server, which: str) -> list[dict]:
    if is_bedrock(server):
        from . import bedrock
        return bedrock.read_list(server.folder, server.kind, which)
    try:
        data = json.loads((server.folder / LISTS[which]).read_text(encoding="utf-8"))
        return data if isinstance(data, list) else []
    except (OSError, ValueError):
        return []


def offline_uuid(name: str) -> str:
    """UUID a server in offline mode gives a player (Java's UUID.nameUUIDFromBytes("OfflinePlayer:" + name))."""
    h = bytearray(hashlib.md5(("OfflinePlayer:" + name).encode("utf-8")).digest())
    h[6] = (h[6] & 0x0F) | 0x30
    h[8] = (h[8] & 0x3F) | 0x80
    return str(uuid.UUID(bytes=bytes(h)))


def lookup_uuid(name: str, online: bool) -> str:
    if not online:
        return offline_uuid(name)
    from .net import get_json
    d = get_json(f"https://api.mojang.com/users/profiles/minecraft/{name}")
    raw = str(d.get("id", ""))
    if len(raw) != 32:
        raise ValueError(_("No Minecraft account named {0}.").format(name))
    return str(uuid.UUID(raw))


def edit_list(server: Server, which: str, name: str, add: bool, reason: str = "") -> None:
    """Change ops / whitelist / bans while the server is stopped (it reads the files when it starts)."""
    if is_bedrock(server):
        from . import bedrock
        bedrock.edit_list(server.folder, server.kind, which, name, add, reason)
        return
    if which == "ipbans":
        entries = [e for e in read_list(server, which) if e.get("ip") != name]
        if add:
            entries.append({"ip": name, "created": _now(), "source": "MC Server Installer", "expires": "forever",
                            "reason": reason or "Banned by an operator."})
    else:
        entries = [e for e in read_list(server, which) if str(e.get("name", "")).lower() != name.lower()]
        if add:
            online = properties(server).get("online-mode", "true").strip().lower() == "true"
            e: dict = {"uuid": lookup_uuid(name, online), "name": name}
            if which == "ops":
                e.update({"level": 4, "bypassesPlayerLimit": False})
            elif which == "bans":
                e.update({"created": _now(), "source": "MC Server Installer", "expires": "forever",
                          "reason": reason or "Banned by an operator."})
            entries.append(e)
    (server.folder / LISTS[which]).write_text(json.dumps(entries, indent=2, ensure_ascii=False), encoding="utf-8")


def _now() -> str:
    return time.strftime("%Y-%m-%d %H:%M:%S +0000", time.gmtime())


# ------------------------------------------------------------------ logs
def latest_log(server: Server) -> Path:
    if is_bedrock(server):
        from . import bedrock
        return bedrock.log_file(server.folder, server.kind)
    return server.folder / "logs" / "latest.log"


def read_log_tail(server: Server, max_lines: int = 400) -> list[str]:
    p = latest_log(server)
    try:
        with open(p, "rb") as f:
            f.seek(0, 2)
            size = f.tell()
            f.seek(max(0, size - 256 * 1024))
            data = f.read()
    except OSError:
        return []
    return data.decode("utf-8", "replace").splitlines()[-max_lines:]
