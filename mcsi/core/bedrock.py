"""Bedrock Edition servers: what each one needs, where its files come from, how it starts and how it is set up.

Nine server types, five ways of running:

* native   BDS (Mojang's official server), LeviLamina (BDS + mod loader, through the lip package manager),
           LiteLoaderBDS (LeviLamina's predecessor, on the old BDS it was built for), Endstone (BDS + Python/C++ plugins, installed with uv into its own Python environment)
* PHP      PocketMine-MP (with PocketMine's own PHP build)
* Java     PowerNukkitX, Nukkit-MOT
* Go       Dragonfly (a library: the app builds a small server program with its own console)
* node.js  BDSX (BDS + TypeScript plugins; its own installer downloads BDS into bedrock_server/)

Every runtime the app downloads (lip, uv, Go, Node.js) is kept in APP_DIR/tools and shared by all servers.
"""

from __future__ import annotations

import os
import platform
import re
import shutil
import tarfile
import zipfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional

from ..i18n import _
from .java import APP_DIR, WINDOWS
from .net import NetError, get_json
from .versions import version_key

TOOLS = APP_DIR / "tools"
GITHUB = "https://api.github.com/repos"
BDS_DATA = "https://raw.githubusercontent.com/EndstoneMC/bedrock-server-data/v2"
BDS_API = "https://net-secondary.web.minecraft-services.net/api/v1.0/download/links"
PYPI_ENDSTONE = "https://pypi.org/pypi/endstone/json"
MOT_JENKINS = "https://motci.cn/job/Nukkit-MOT/job/master"
GO_PROXY = "https://proxy.golang.org/golang.org/toolchain/@v"
GO_MIN = (1, 26)                    # Dragonfly's go.mod
NODE_DIST = "https://nodejs.org/dist"
NODE_MAJOR = 20                     # BDSX
BDS_OLD = "https://www.minecraft.net/bedrockdedicatedserver/bin-win"    # Mojang keeps old BDS zips here
# BDSX's installer still downloads BDS from minecraft.azureedge.net, which is gone: point it at the same files
# on minecraft.net (its installer replaces %BDS_VERSION%). Also: answer its EULA question, skip its git update.
BDSX_ENV = {"BDSX_BDS_LINK": BDS_OLD + "/bedrock-server-%BDS_VERSION%.zip", "BDSX_YES": "y",
            "BDSX_SKIP_GIT_CHECK": "y"}
DEFAULT_PORT = 19132
MACHINE = platform.machine().lower()
LINUX = platform.system() == "Linux"

# ---------------------------------------------------------------- what the dashboard needs to know
# Server process names (the dashboard measures CPU and memory of the biggest one below the start script).
PROCESS_NAMES = ("bedrock_server", "bedrock_server_mod", "php", "dragonfly", "java", "javaw")
# Lines that mean "ready", "a player joined/left" and the player list, on every Bedrock server type.
# The servers print some of these in the language they are set to (PocketMine and PowerNukkitX translate
# everything, Nukkit-MOT part of it): the templates below are theirs, for the app's five languages.
_READY_T = ['Done ({%0}s)!', '완료({%0}초)!', '완료 ({%0}초)!', '完了 ({%0} 秒)!', '起動完了({%0}秒)！', '加载完成 ({%0} 秒)！',
            '启动完成 ({%0}s)！', '¡Listo ({%0}s)!', 'Listo ({%0}s)!']
_JOIN_T = ['{%0} joined the game', '{%0}이(가) 게임에 참여했습니다', '{%0} 님이 게임에 참여했습니다', '{%0} がゲームに参加しました',
           '{%0} 加入了游戏', '{%0} se ha conectado']
_LEFT_T = ['{%0} left the game', '{%0}이(가) 게임을 떠났습니다', '{%0} 님이 게임을 떠났습니다', '{%0} がゲームを退出しました',
           '{%0} が退出しました', '{%0} がゲームから退出しました', '{%0} 退出了游戏', '{%0} 离开了游戏', '{%0} dejó el juego']
_LIST_T = ['There are {%0}/{%1} players online:', '{%0}/{%1}명 접속 중:', '{%0}/{%1}명 온라인:',
           '{%0} / {%1} 人のプレイヤーがオンラインです:', '{%0}/{%1} のプレイヤーがオンラインです:', '当前有 {%0}/{%1} 个玩家在线:',
           '目前有 {%0}/{%1} 个玩家在线：', 'Hay {%0}/{%1} jugadores en línea:', 'Hay {%0}/{%1} jugadores conectados:']
_STOP_T = ['Stopping the server', '서버 중지 중', 'サーバーを停止しています', 'サーバーを停止します', '正在关闭服务器',
           'Deteniendo el servidor']


def _flex(text: str) -> str:
    """A literal message as a pattern, with any spacing allowed and either colon (Chinese uses ：)."""
    out = re.escape(text).replace(r"\ ", r"\s*").replace(" ", r"\s*")
    return re.sub("[:：]", "[:：]", out)


def _name_re(templates: list[str]) -> str:
    alts = []
    for t in templates:
        before, after = t.split("{%0}")
        alts.append(_flex(before) + r"([^\[\]:]{1,32}?)" + _flex(after))
    return "|".join(rf"(?:^|[\]:>|]\s*){a}" for a in alts)


READY_RE = re.compile(r"Server started|For help, type|\[LiteLoader\] Repository: |" + "|".join(_flex(t.split("{%0}")[0]) + r"[\d.,]+" for t in _READY_T))
JOIN_RE = re.compile(r"Player connected: ([^,]{1,32}),|" + _name_re(_JOIN_T))
LEAVE_RE = re.compile(r"Player disconnected: ([^,]{1,32}),|" + _name_re(_LEFT_T))
LIST_HEAD_RE = re.compile("|".join(_flex(t).replace(r"\{%0\}", r"(\d+)").replace(r"\{%1\}", r"(\d+)") + r"\s*$"
                                   for t in _LIST_T))                    # the names come on the next line
STOPPING_RE = re.compile(r"Stopping server|Server stop requested|Quit correctly|Server closing|Disabling all plugins|"
                         + "|".join(_flex(t) for t in _STOP_T))


def list_head(line: str):
    """(online, max) from the first line of a player list, or None."""
    m = LIST_HEAD_RE.search(line)
    if not m:
        return None
    nums = [g for g in m.groups() if g is not None]
    return int(nums[0]), int(nums[1])


# PocketMine `status` / Nukkit `status`: "Current TPS: 19.98 (0.13%)" / "TPS: 20.0"
STATUS_TPS_RE = re.compile(r"(?:Current )?TPS:\s*([\d.]+)")
# Console commands of Bedrock servers (shown when typing; Bedrock has no command tree to complete from).
COMMANDS = ["list", "say ", "stop", "kick ", "op ", "deop ", "gamemode ", "give ", "effect ", "tp ", "time set ",
            "weather clear", "weather rain", "weather thunder", "difficulty ", "gamerule ", "allowlist add ",
            "allowlist remove ", "allowlist on", "allowlist off", "whitelist add ", "whitelist remove ",
            "whitelist on", "whitelist off", "ban ", "pardon ", "xp ", "clear ", "kill ", "summon ", "setblock ",
            "fill ", "title ", "tellraw ", "save hold", "save query", "save resume", "save-all", "reload",
            "plugins", "status", "version", "help"]
# Game rules of BDS (all lower case on Bedrock), with the app's labels.
BDS_RULES = [("keepinventory", _("Keep inventory after death")), ("pvp", _("PvP (players can hurt each other)")),
             ("showcoordinates", _("Show coordinates")), ("dodaylightcycle", _("Daylight cycle")),
             ("doweathercycle", _("Weather cycle")), ("domobspawning", _("Mobs spawn")),
             ("mobgriefing", _("Mob griefing")), ("naturalregeneration", _("Natural regeneration")),
             ("falldamage", _("Fall damage")), ("firedamage", _("Fire damage")), ("drowningdamage", _("Drowning damage")),
             ("freezedamage", _("Freeze damage")), ("dofiretick", _("Fire spreads")), ("tntexplodes", _("TNT explodes")),
             ("doimmediaterespawn", _("Respawn immediately")), ("domobloot", _("Mob loot")),
             ("dotiledrops", _("Block drops")), ("doentitydrops", _("Entity drops")),
             ("doinsomnia", _("Phantoms (insomnia)")), ("commandblocksenabled", _("Command blocks work")),
             ("sendcommandfeedback", _("Command feedback in chat")), ("showdeathmessages", _("Death messages")),
             ("projectilescanbreakblocks", _("Projectiles break blocks")), ("recipesunlock", _("Recipe unlocking")),
             ("showtags", _("Show item tags")), ("spawnradius", _("Spawn radius")),
             ("playerssleepingpercentage", _("Players needed to sleep (%)")), ("randomtickspeed", _("Random tick speed")),
             ("functioncommandlimit", _("Function command limit")), ("maxcommandchainlength", _("Max command chain"))]
# `gamerule` without arguments on BDS: "commandblockoutput = true, dodaylightcycle = true, ..."
BDS_RULE_LIST_RE = re.compile(r"(\w+) = (true|false|-?\d+)")


@dataclass
class BLaunch:
    """How a Bedrock server starts: a command line per OS, relative to the server folder.
    java=True: it is a Java server, the app puts java and the memory options in front."""
    win: list = field(default_factory=list)
    unix: list = field(default_factory=list)
    java: bool = False
    env: dict = field(default_factory=dict)          # extra environment variables (both OSes)


# ---------------------------------------------------------------- small helpers
def os_key() -> str:
    return "windows" if WINDOWS else "linux" if LINUX else "mac"


def gh_releases(repo: str, pre: bool = False) -> list[dict]:
    rel = get_json(f"{GITHUB}/{repo}/releases?per_page=60")
    return [r for r in rel if not r.get("draft") and (pre or not r.get("prerelease"))]


def gh_latest_tag(repo: str) -> str:
    """Newest release tag, from the API or (when the API is rate limited) the github.com redirect."""
    try:
        return get_json(f"{GITHUB}/{repo}/releases/latest")["tag_name"]
    except (NetError, KeyError):
        from .net import open_url
        with open_url(f"https://github.com/{repo}/releases/latest", timeout=30) as r:
            m = re.search(r"/releases/tag/([^/?#]+)", r.geturl())
        if not m:
            raise
        return m.group(1)


def gh_download(repo: str, tag: str, name: str) -> str:
    return f"https://github.com/{repo}/releases/download/{tag}/{name}"


# ---------------------------------------------------------------- checksums
# Every download is checked when its project publishes a checksum (a mismatch stops the install and the file is
# not kept). Where none exists, the log says so: the file then only has HTTPS to vouch for it.
def gh_digest(repo: str, tag: str, name: str) -> str:
    """SHA-256 GitHub keeps for a release file ("" if unknown, e.g. the API is rate limited)."""
    try:
        rel = get_json(f"{GITHUB}/{repo}/releases/tags/{tag}")
    except NetError:
        return ""
    for a in rel.get("assets", []):
        if a.get("name") == name and str(a.get("digest", "")).startswith("sha256:"):
            return a["digest"].split(":", 1)[1].lower()
    return ""


def sums_file(url: str, name: str) -> str:
    """The SHA-256 of `name` from a published SHA256SUMS / .sha256 file ("" if it cannot be read)."""
    from .net import get_bytes
    try:
        text = get_bytes(url).decode("utf-8", "replace")
    except (NetError, OSError):
        return ""
    for ln in text.splitlines():
        parts = ln.split()
        if len(parts) >= 2 and parts[-1].lstrip("*") == name and re.fullmatch(r"[0-9a-fA-F]{64}", parts[0]):
            return parts[0].lower()
        if len(parts) == 1 and re.fullmatch(r"[0-9a-fA-F]{64}", parts[0]):
            return parts[0].lower()
    return ""


def note_checksum(ctx, name: str, sha: str) -> None:
    if sha:
        ctx.log(_("{0}: checked against its published SHA-256").format(name))
    else:
        ctx.log(_("{0}: no checksum is published for it; downloaded over HTTPS only").format(name))


def go_h1(zip_path: Path) -> str:
    """The `h1:` hash Go records for a module zip (golang.org/x/mod dirhash.Hash1)."""
    import base64
    import hashlib
    with zipfile.ZipFile(zip_path) as z:
        names = sorted(i.filename for i in z.infolist() if not i.filename.endswith("/"))
        summary = "".join(f"{hashlib.sha256(z.read(n)).hexdigest()}  {n}\n" for n in names)
    return "h1:" + base64.b64encode(hashlib.sha256(summary.encode("utf-8")).digest()).decode()


def go_sum(module: str, version: str) -> str:
    """The h1 hash of a module version from Go's checksum database (sum.golang.org)."""
    from .net import get_bytes
    raw = get_bytes(f"https://sum.golang.org/lookup/{module}@{version}").decode("utf-8", "replace")
    m = re.search(rf"^{re.escape(module)} {re.escape(version)} (h1:\S+)$", raw, re.M)
    if not m:
        raise NetError(_("Go's checksum database has no entry for {0}.").format(f"{module}@{version}"))
    return m.group(1)


def gh_asset(release: dict, pattern: str) -> dict:
    rx = re.compile(pattern, re.I)
    for a in release.get("assets", []):
        if rx.search(a.get("name", "")):
            return a
    raise NetError(_("No matching file in release {0} ({1}).").format(release.get("tag_name", "?"), pattern))


def extract(archive: Path, dest: Path, keep: tuple = ()) -> None:
    """Unpack a .zip / .tar.gz / .tar.xz into dest. Files named in `keep` that already exist are left alone
    (settings and lists, when a server is updated in place)."""
    dest.mkdir(parents=True, exist_ok=True)
    keep_set = {k.lower() for k in keep}

    def wanted(name: str) -> bool:
        n = name.replace("\\", "/").lstrip("/")
        return not (n.lower() in keep_set and (dest / n).exists())

    name = archive.name.lower()
    if name.endswith(".zip"):
        with zipfile.ZipFile(archive) as z:
            for m in z.infolist():
                if wanted(m.filename) and ".." not in Path(m.filename).parts:
                    z.extract(m, dest)
    else:
        with tarfile.open(archive) as t:
            members = [m for m in t.getmembers() if wanted(m.name) and ".." not in Path(m.name).parts]
            if hasattr(tarfile, "data_filter"):
                t.extractall(dest, members=members, filter="data")
            else:
                t.extractall(dest, members=members)


def _exe(path: Path) -> None:
    if not WINDOWS and path.exists():
        path.chmod(path.stat().st_mode | 0o111)


def strip_one_level(dest: Path) -> None:
    """Archives that hold one top folder: move its contents up."""
    items = [p for p in dest.iterdir()]
    if len(items) == 1 and items[0].is_dir():
        top = items[0]
        for p in top.iterdir():
            shutil.move(str(p), str(dest / p.name))
        top.rmdir()


# ---------------------------------------------------------------- shared tools (lip, uv, Go)
def ensure_lip(ctx) -> Path:
    """lip, LeviLamina's package manager (one executable)."""
    target = TOOLS / "lip" / ("lip.exe" if WINDOWS else "lip")
    if target.exists():
        return target
    plat = "win-x64" if WINDOWS else "linux-x64" if LINUX else "osx-arm64" if "arm" in MACHINE else "osx-x64"
    tag = gh_latest_tag("LiteLDev/lip")
    name = f"lip-{tag.lstrip('v')}-{plat}" + (".zip" if WINDOWS or not LINUX else ".tar.xz")
    arc = TOOLS / name
    sha = sums_file(gh_download("LiteLDev/lip", tag, "SHA256SUMS"), name) or gh_digest("LiteLDev/lip", tag, name)
    ctx.download(gh_download("LiteLDev/lip", tag, name), arc, sha256=sha)
    note_checksum(ctx, name, sha)
    out = TOOLS / "lip"
    extract(arc, out)
    arc.unlink(missing_ok=True)
    found = next((p for p in out.rglob(target.name) if p.is_file()), None)
    if found is None:
        raise NetError(_("{0} was not found in the downloaded archive.").format(target.name))
    if found != target:
        shutil.move(str(found), str(target))
    _exe(target)
    return target


def ensure_uv(ctx) -> Path:
    """uv: installs a private Python and Endstone into the server folder (nothing system-wide)."""
    target = TOOLS / "uv" / ("uv.exe" if WINDOWS else "uv")
    if target.exists():
        return target
    arch = "aarch64" if "arm" in MACHINE or "aarch" in MACHINE else "x86_64"
    triple = (f"{arch}-pc-windows-msvc" if WINDOWS else f"{arch}-unknown-linux-gnu" if LINUX
              else f"{arch}-apple-darwin")
    name = f"uv-{triple}." + ("zip" if WINDOWS else "tar.gz")
    arc = TOOLS / name
    url = f"https://github.com/astral-sh/uv/releases/latest/download/{name}"
    sha = sums_file(url + ".sha256", name)
    ctx.download(url, arc, sha256=sha)
    note_checksum(ctx, name, sha)
    out = TOOLS / "uv"
    extract(arc, out)
    arc.unlink(missing_ok=True)
    found = next((p for p in out.rglob(target.name) if p.is_file()), None)
    if found is None:
        raise NetError(_("{0} was not found in the downloaded archive.").format(target.name))
    if found != target:
        shutil.move(str(found), str(target))
    _exe(target)
    return target


def go_toolchains() -> list[str]:
    """Stable Go versions for this PC from the Go module proxy (the same source `go` itself uses)."""
    goos = "windows" if WINDOWS else "linux" if LINUX else "darwin"
    goarch = "arm64" if "arm" in MACHINE or "aarch" in MACHINE else "amd64"
    from .net import get_bytes
    raw = get_bytes(f"{GO_PROXY}/list", cache_sec=3600).decode("utf-8", "replace")
    out = []
    for ln in raw.split():
        m = re.fullmatch(rf"v0\.0\.1-go(\d+)\.(\d+)\.(\d+)\.{goos}-{goarch}", ln.strip())
        if m and (int(m.group(1)), int(m.group(2))) >= GO_MIN:
            out.append(ln.strip())
    out.sort(key=lambda s: tuple(int(x) for x in re.findall(r"go(\d+)\.(\d+)\.(\d+)", s)[0]))
    return out


def ensure_go(ctx) -> Path:
    """A Go toolchain (to build Dragonfly). Kept in APP_DIR/tools/go/<version>."""
    tc = go_toolchains()
    if not tc:
        raise NetError(_("No Go toolchain for this PC was found."))
    name = tc[-1]
    base = TOOLS / "go" / name
    exe = base / "bin" / ("go.exe" if WINDOWS else "go")
    if exe.exists():
        return exe
    arc = TOOLS / f"{name}.zip"
    want = go_sum("golang.org/toolchain", name)
    ctx.download(f"{GO_PROXY}/{name}.zip", arc)
    if go_h1(arc) != want:                       # the same check `go` itself makes
        arc.unlink(missing_ok=True)
        raise NetError(_("{0} checksum ({1}) mismatch: the file is corrupted. Please try again.").format(
            f"{name}.zip", "h1"))
    ctx.log(_("{0}: checked against Go's checksum database").format(f"{name}.zip"))
    tmp = TOOLS / "go" / (name + ".part")
    shutil.rmtree(tmp, ignore_errors=True)
    extract(arc, tmp)
    arc.unlink(missing_ok=True)
    inner = next((p.parent.parent for p in tmp.rglob("go.exe" if WINDOWS else "go")
                  if p.parent.name == "bin" and p.is_file()), None)
    if inner is None:
        raise NetError(_("{0} was not found in the downloaded archive.").format("go"))
    shutil.rmtree(base, ignore_errors=True)
    shutil.move(str(inner), str(base))
    shutil.rmtree(tmp, ignore_errors=True)
    for p in (base / "bin").iterdir():
        _exe(p)
    pkg_tool = base / "pkg" / "tool"
    if pkg_tool.exists():
        for p in pkg_tool.rglob("*"):
            if p.is_file():
                _exe(p)
    return exe


def ensure_node(ctx) -> Path:
    """A portable Node.js (for BDSX's npm install and its TypeScript launcher). Kept in APP_DIR/tools/node/<ver>.
    Node 20 is the line BDSX was last updated for."""
    import json
    from .net import get_bytes
    idx = json.loads(get_bytes(f"{NODE_DIST}/index.json", cache_sec=3600))
    arch = "arm64" if "arm" in MACHINE or "aarch" in MACHINE else "x64"
    rel = next((r for r in idx if str(r.get("version", "")).startswith(f"v{NODE_MAJOR}.")
                and f"win-{arch}-zip" in r.get("files", [])), None)
    if rel is None:
        raise NetError(_("No Node.js {0} build for this PC was found.").format(NODE_MAJOR))
    ver = rel["version"]
    base = TOOLS / "node" / ver
    if (base / "node.exe").exists():
        return base
    name = f"node-{ver}-win-{arch}.zip"
    arc = TOOLS / name
    sha = sums_file(f"{NODE_DIST}/{ver}/SHASUMS256.txt", name)
    ctx.download(f"{NODE_DIST}/{ver}/{name}", arc, sha256=sha)
    note_checksum(ctx, name, sha)
    tmp = TOOLS / "node" / (ver + ".part")
    shutil.rmtree(tmp, ignore_errors=True)
    extract(arc, tmp)
    arc.unlink(missing_ok=True)
    strip_one_level(tmp)
    if not (tmp / "node.exe").exists():
        raise NetError(_("{0} was not found in the downloaded archive.").format("node.exe"))
    shutil.rmtree(base, ignore_errors=True)
    shutil.move(str(tmp), str(base))
    return base


def merge_into(src: Path, dest: Path) -> None:
    """Move everything in src into dest (folders are merged, files replaced), then remove src."""
    dest.mkdir(parents=True, exist_ok=True)
    for p in list(src.iterdir()):
        target = dest / p.name
        if p.is_dir() and target.is_dir():
            merge_into(p, target)
        else:
            if target.is_dir():
                shutil.rmtree(target)
            elif target.exists():
                target.unlink()
            shutil.move(str(p), str(target))
    shutil.rmtree(src, ignore_errors=True)


# ---------------------------------------------------------------- the server types
@dataclass
class BedrockProvider:
    key: str
    name: str
    desc: str
    accent: str
    badge: str = ""
    kind: str = "bedrock"
    family: str = "bds"                # bds | pmmp | nukkit | dragonfly: settings file and commands
    runtime: str = "native"            # native | php | java | python | go | node
    systems: tuple = ("windows", "linux")
    experimental: bool = False
    needs_git: bool = False
    tags: list = field(default_factory=list)
    java_major: int = 0

    edition = "bedrock"

    @property
    def supported(self) -> bool:
        return os_key() in self.systems

    @property
    def uses_java(self) -> bool:
        return self.runtime == "java"

    def list_versions(self, snapshots: bool) -> list[str]:
        raise NotImplementedError

    def list_builds(self, mc: str) -> list:
        return []

    def java_for(self, mc: str) -> int:
        return self.java_major

    def install(self, ctx, version: str, build: str) -> BLaunch:
        raise NotImplementedError


def bds_versions(snapshots: bool = False) -> list[str]:
    data = get_json(f"{BDS_DATA}/versions.json")
    out = list(data.get("release", {}).get("versions", []))
    if snapshots:
        out = list(data.get("preview", {}).get("versions", [])) + out
    return out


def bds_download(ctx, version: str) -> None:
    """Download Mojang's server zip for a version and unpack it into the server folder (settings kept)."""
    channel = "preview" if "preview" in version else "release"
    try:
        meta = get_json(f"{BDS_DATA}/{channel}/{version}/metadata.json")
        b = meta["binary"]["windows" if WINDOWS else "linux"]
        url, sha = b["url"], b.get("sha256", "")
    except (NetError, KeyError):
        # the official list (latest only) as a fallback
        links = get_json(BDS_API).get("result", {}).get("links", [])
        want = ("serverBedrockPreview" if channel == "preview" else "serverBedrock") + ("Windows" if WINDOWS else "Linux")
        url = next((x["downloadUrl"] for x in links if x.get("downloadType") == want), "")
        sha = ""
        if not url:
            raise NetError(_("No Bedrock server download for this system."))
    arc = ctx.folder / ".mcsi" / Path(url).name
    ctx.download(url, arc, sha256=sha)
    note_checksum(ctx, arc.name, sha)
    ctx.log(_("Unpacking {0}").format(arc.name))
    extract(arc, ctx.folder, keep=("server.properties", "allowlist.json", "permissions.json"))
    arc.unlink(missing_ok=True)
    _exe(ctx.folder / "bedrock_server")


class BDS(BedrockProvider):
    def list_versions(self, snapshots):
        try:
            return bds_versions(snapshots)
        except NetError:
            links = get_json(BDS_API).get("result", {}).get("links", [])
            vs = [re.search(r"bedrock-server-([\d.]+)\.zip", x.get("downloadUrl", "")) for x in links]
            return sorted({m.group(1).rstrip(".") for m in vs if m}, key=version_key, reverse=True)

    def install(self, ctx, version, build):
        bds_download(ctx, version)
        return BLaunch(win=["bedrock_server.exe"], unix=["./bedrock_server"], env={"LD_LIBRARY_PATH": "."})


class LeviLamina(BedrockProvider):
    """BDS with the LeviLamina mod loader, set up by lip (Windows only)."""

    def list_versions(self, snapshots):
        return [r["tag_name"].lstrip("v") for r in gh_releases("LiteLDev/LeviLamina", snapshots)]

    def install(self, ctx, version, build):
        lip = ensure_lip(ctx)
        ctx.log(_("lip sets up the Bedrock server and LeviLamina {0} (it downloads both).").format(version))
        ctx.run([str(lip), "install", f"github.com/LiteLDev/LeviLamina@{version}", "--accept-eula"], ctx.folder)
        # `lip run` would start the server inside lip's background service, out of the dashboard's reach;
        # the loader's own launcher (what `lip run` starts on Windows) runs it as our child instead.
        if not (ctx.folder / "bedrock_server_mod.exe").exists():
            raise NetError(_("{0} was not found in the downloaded archive.").format("bedrock_server_mod.exe"))
        return BLaunch(win=["bedrock_server_mod.exe"], unix=["./bedrock_server_mod.exe"])


class Endstone(BedrockProvider):
    """BDS with Endstone plugins (Python and C++), in its own Python environment made by uv."""

    def list_versions(self, snapshots):
        rel = get_json(PYPI_ENDSTONE).get("releases", {})
        vs = [v for v, files in rel.items() if files and (snapshots or re.fullmatch(r"[\d.]+", v))]
        return sorted(vs, key=version_key, reverse=True)

    def install(self, ctx, version, build):
        uv = ensure_uv(ctx)
        venv = ctx.folder / ".venv"
        ctx.run([str(uv), "venv", "--python", "3.13", "--allow-existing", str(venv)], ctx.folder)
        py = venv / ("Scripts/python.exe" if WINDOWS else "bin/python")
        ctx.run([str(uv), "pip", "install", "--python", str(py), f"endstone=={version}"], ctx.folder)
        args = ["-y", "--no-interactive", "-s", "."]
        return BLaunch(win=[r".venv\Scripts\endstone.exe"] + args, unix=[".venv/bin/endstone"] + args)


class PocketMine(BedrockProvider):
    """PocketMine-MP (PHP), with PocketMine's own PHP build in bin/."""
    repo = "pmmp/PocketMine-MP"

    def list_versions(self, snapshots):
        try:
            return [r["tag_name"] for r in gh_releases(self.repo, snapshots) if r["tag_name"].startswith("5.")]
        except NetError:            # GitHub API rate limit: the newest release still has its build_info.json
            from .net import get_bytes
            import json
            info = json.loads(get_bytes(f"https://github.com/{self.repo}/releases/latest/download/build_info.json"))
            return [str(info["base_version"])]

    def install(self, ctx, version, build):
        import json
        from .net import get_bytes
        sha = gh_digest(self.repo, version, "PocketMine-MP.phar")
        ctx.download(gh_download(self.repo, version, "PocketMine-MP.phar"), ctx.folder / "PocketMine-MP.phar",
                     sha256=sha)
        note_checksum(ctx, "PocketMine-MP.phar", sha)
        try:
            php = str(json.loads(get_bytes(gh_download(self.repo, version, "build_info.json")))["php_version"])
        except (NetError, ValueError, KeyError):
            php = "8.2"
        plat = ("Windows-x64" if WINDOWS else "Linux-x86_64" if LINUX else
                "MacOS-arm64" if "arm" in MACHINE else "MacOS-x86_64")
        name = f"PHP-{php}-{plat}-PM5." + ("zip" if WINDOWS else "tar.gz")
        arc = ctx.folder / ".mcsi" / name
        sha = gh_digest("pmmp/PHP-Binaries", f"pm5-php-{php}-latest", name)
        ctx.download(gh_download("pmmp/PHP-Binaries", f"pm5-php-{php}-latest", name), arc, sha256=sha)
        note_checksum(ctx, name, sha)
        shutil.rmtree(ctx.folder / "bin", ignore_errors=True)
        extract(arc, ctx.folder)
        arc.unlink(missing_ok=True)
        exe = next((p for p in (ctx.folder / "bin").rglob("php.exe" if WINDOWS else "php")
                    if p.is_file() and (WINDOWS or p.parent.name == "bin")), None)
        if exe is None:
            raise NetError(_("{0} was not found in the downloaded archive.").format("PHP"))
        _exe(exe)
        ext = next((d for d in (ctx.folder / "bin").rglob("*debug-zts*") if d.is_dir()), None)
        ini = exe.parent / "php.ini"
        if ext and ini.exists() and not WINDOWS:     # like PocketMine's own installer: point PHP at its extensions
            text = re.sub(r"(?m)^extension_dir=.*\n?", "", ini.read_text(encoding="utf-8", errors="replace"))
            ini.write_text(f'extension_dir="{ext}"\n' + text, encoding="utf-8")
        rel_php = str(exe.relative_to(ctx.folder))
        args = ["PocketMine-MP.phar", "--no-wizard", "--disable-ansi"]
        return BLaunch(win=[rel_php.replace("/", "\\")] + args, unix=["./" + rel_php.replace("\\", "/")] + args)


class PowerNukkitX(BedrockProvider):
    repo = "PowerNukkitX/PowerNukkitX"

    def list_versions(self, snapshots):
        try:
            tags = [r["tag_name"] for r in gh_releases(self.repo, True)]
        except NetError:
            return ["snapshot"]           # GitHub API rate limit: the rolling build is always there
        stable = [t for t in tags if t != "snapshot"]
        return ["snapshot"] + stable if (snapshots or not stable) else stable + ["snapshot"]

    def install(self, ctx, version, build):
        dest = ctx.folder / "powernukkitx.jar"
        sha = gh_digest(self.repo, version, "powernukkitx.jar")
        try:
            ctx.download(gh_download(self.repo, version, "powernukkitx.jar"), dest, sha256=sha)
            note_checksum(ctx, "powernukkitx.jar", sha)
        except NetError:
            if sha:
                raise                                  # the file is there but wrong: do not look for another
            rel = get_json(f"{GITHUB}/{self.repo}/releases/tags/{version}")
            a = gh_asset(rel, r"^(?!.*(sources|javadoc|cli)).*\.jar$")
            sha = str(a.get("digest", "")).split(":", 1)[-1] if str(a.get("digest", "")).startswith("sha256:") else ""
            ctx.download(a["browser_download_url"], dest, sha256=sha)
            note_checksum(ctx, a["name"], sha)
        args = ["--add-opens", "java.base/java.lang=ALL-UNNAMED", "--add-opens", "java.base/java.io=ALL-UNNAMED",
                "-jar", "powernukkitx.jar", f"--language={server_language(self.key)}", "--skip-setup",
                "--accept-license", "--disable-ansi"]
        return BLaunch(win=list(args), unix=list(args), java=True)


class NukkitMOT(BedrockProvider):
    """Nukkit-MOT: Nukkit with many client versions at once. Builds come from its Jenkins."""

    def list_versions(self, snapshots):
        data = get_json(f"{MOT_JENKINS}/api/json?tree=builds%5Bnumber,result%5D")
        return [str(b["number"]) for b in data.get("builds", []) if b.get("result") == "SUCCESS"][:30]

    def install(self, ctx, version, build):
        data = get_json(f"{MOT_JENKINS}/{version}/api/json?tree=artifacts%5BfileName,relativePath%5D")
        arts = [a for a in data.get("artifacts", []) if a["fileName"].endswith(".jar")]
        pick = next((a for a in arts if not re.search(r"lite|sources|javadoc|original", a["fileName"], re.I)), None)
        if pick is None:
            raise NetError(_("No matching file in release {0} ({1}).").format(version, ".jar"))
        ctx.download(f"{MOT_JENKINS}/{version}/artifact/{pick['relativePath']}", ctx.folder / "nukkit-mot.jar")
        note_checksum(ctx, pick["fileName"], "")
        return BLaunch(win=["-jar", "nukkit-mot.jar"], unix=["-jar", "nukkit-mot.jar"], java=True)


DRAGONFLY_MAIN = (Path(__file__).resolve().parent.parent / "assets" / "dragonfly_main.go")


class Dragonfly(BedrockProvider):
    """Dragonfly is a Go library. The app builds a small server with it (plus a console the dashboard can talk to)."""

    def list_versions(self, snapshots):
        from .net import get_bytes        # the Go module proxy (what `go get` uses; no rate limit)
        raw = get_bytes("https://proxy.golang.org/github.com/df-mc/dragonfly/@v/list").decode("utf-8", "replace")
        vs = [t for t in raw.split() if re.fullmatch(r"v\d+\.\d+\.\d+", t)]
        return sorted(vs, key=lambda v: version_key(v.lstrip("v")), reverse=True)

    def install(self, ctx, version, build):
        go = ensure_go(ctx)
        src = ctx.folder / ".mcsi" / "dragonfly-src"
        src.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(DRAGONFLY_MAIN, src / "main.go")
        for f in ("go.mod", "go.sum"):
            (src / f).unlink(missing_ok=True)
        cache = TOOLS / "go-cache"
        env = {"GOPATH": str(cache / "path"), "GOCACHE": str(cache / "build"), "GOTOOLCHAIN": "local",
               "GOFLAGS": "-mod=mod", "CGO_ENABLED": "0"}
        out = ctx.folder / ("dragonfly.exe" if WINDOWS else "dragonfly")
        ctx.log(_("Building Dragonfly {0} with Go (the first build downloads its libraries, about a minute).")
                .format(version))
        with _env(env):
            ctx.run([str(go), "mod", "init", "mcsi-dragonfly"], src)
            ctx.run([str(go), "get", f"github.com/df-mc/dragonfly@{version}"], src)
            ctx.run([str(go), "mod", "tidy"], src)
            ctx.run([str(go), "build", "-o", str(out), "."], src)
        _exe(out)
        return BLaunch(win=["dragonfly.exe"], unix=["./dragonfly"])


class LiteLoaderBDS(BedrockProvider):
    """BDS with LiteLoaderBDS, the plugin loader LeviLamina replaced (it ended in 2023). Each release only runs on
    the one old BDS version it was built for, so players need that game version too (Windows only)."""
    repo = "LiteLDev/LiteLoaderBDSv2"

    def list_versions(self, snapshots):
        try:
            return [r["tag_name"] for r in gh_releases(self.repo, snapshots)]
        except NetError:
            return [gh_latest_tag(self.repo)]

    def bds_for(self, tag: str) -> str:
        """The BDS version a release was built against (its build script's download link)."""
        from .net import get_bytes
        raw = get_bytes(f"https://raw.githubusercontent.com/{self.repo}/{tag}/scripts/LINK.txt").decode("utf-8", "replace")
        m = re.search(r"bedrock-server-([\d.]+)\.zip", raw)
        if not m:
            raise NetError(_("Cannot tell which Bedrock server version {0} {1} needs.").format(self.name, tag))
        return m.group(1)

    def install(self, ctx, version, build):
        bds = self.bds_for(version)
        ctx.log(_("{0} {1} runs on Bedrock server {2} only; players need that game version.").format(
            self.name, version, bds))
        name = f"bedrock-server-{bds}.zip"
        arc = ctx.folder / ".mcsi" / name
        ctx.download(f"{BDS_OLD}/{name}", arc)
        note_checksum(ctx, name, "")
        ctx.log(_("Unpacking {0}").format(name))
        extract(arc, ctx.folder, keep=("server.properties", "allowlist.json", "permissions.json"))
        arc.unlink(missing_ok=True)
        zname = "LiteLoaderBDS.zip"
        zarc = ctx.folder / ".mcsi" / zname
        sha = gh_digest(self.repo, version, zname)
        ctx.download(gh_download(self.repo, version, zname), zarc, sha256=sha)
        note_checksum(ctx, zname, sha)
        tmp = ctx.folder / ".mcsi" / "liteloader"
        shutil.rmtree(tmp, ignore_errors=True)
        extract(zarc, tmp)
        zarc.unlink(missing_ok=True)
        strip_one_level(tmp)
        merge_into(tmp, ctx.folder)
        if not (ctx.folder / "PeEditor.exe").exists():
            raise NetError(_("{0} was not found in the downloaded archive.").format("PeEditor.exe"))
        # PeEditor makes bedrock_server_mod.exe (BDS that loads LiteLoader); -m = only that, no "press a key"
        ctx.run([str(ctx.folder / "PeEditor.exe"), "-m"], ctx.folder)
        if not (ctx.folder / "bedrock_server_mod.exe").exists():
            raise NetError(_("{0} was not found in the downloaded archive.").format("bedrock_server_mod.exe"))
        return BLaunch(win=["bedrock_server_mod.exe"], unix=["bedrock_server_mod.exe"])


class BDSX(BedrockProvider):
    """BDS + node.js plugins (TypeScript). BDSX's own installer downloads the BDS version it supports into
    bedrock_server/; it starts through bdsx.bat (Windows only)."""
    repo = "bdsx/bdsx"
    # BDSX has no releases: each branch targets one BDS version (master = newest, stable = an older one)
    BRANCHES = (("master", "1.21.3.01"), ("1.20.61-mdisprgm", "1.20.61.01"), ("stable", "1.18.12.01"))
    _store: dict = {}

    def branches(self) -> list[tuple[str, str]]:
        """(branch, BDS version) for each BDSX branch worth installing, read from the branch itself."""
        import json
        from .net import get_bytes
        if "b" in BDSX._store:
            return BDSX._store["b"]
        out = []
        for br, known in self.BRANCHES:
            try:
                raw = get_bytes(f"https://raw.githubusercontent.com/{self.repo}/{br}/bdsx/version-bds.json")
                out.append((br, str(json.loads(raw))))
            except (NetError, ValueError):
                out.append((br, known))
        BDSX._store["b"] = out
        return out

    def list_versions(self, snapshots):
        return [v for _b, v in self.branches()]

    def branch_for(self, version: str) -> str:
        return next((b for b, v in self.branches() if v == version), "master")

    def install(self, ctx, version, build):
        node = ensure_node(ctx)
        branch = self.branch_for(version)
        ctx.log(_("{0}: branch {1} (Bedrock server {2})").format("BDSX", branch, version))
        src = ctx.folder / ".mcsi" / "bdsx-src"
        shutil.rmtree(src, ignore_errors=True)
        if shutil.which("git"):
            ctx.run(["git", "clone", "--depth", "1", "--branch", branch, f"https://github.com/{self.repo}.git",
                     str(src)], ctx.folder)
            shutil.rmtree(src / ".git", ignore_errors=True)
        else:
            arc = ctx.folder / ".mcsi" / "bdsx.zip"
            ctx.download(f"https://codeload.github.com/{self.repo}/zip/refs/heads/{branch}", arc)
            extract(arc, src)
            arc.unlink(missing_ok=True)
            strip_one_level(src)
        ctx.log(_("{0}: source code from GitHub (no checksum is published; downloaded over HTTPS only)").format(
            "BDSX"))
        merge_into(src, ctx.folder)
        env = {"PATH": f"{node}{os.pathsep}{os.environ.get('PATH', '')}", **BDSX_ENV}
        ctx.log(_("npm sets up BDSX and downloads Bedrock server {0} (a few minutes).").format(version))
        with _env(env):
            ctx.run([str(node / "npm.cmd"), "install"], ctx.folder)
        if not (ctx.folder / "bedrock_server" / "bedrock_server.exe").exists():
            raise NetError(_("{0} was not found in the downloaded archive.").format("bedrock_server.exe"))
        return BLaunch(win=["bdsx.bat"], unix=["bdsx.bat"],
                       env={"PATH": f"{node};%PATH%", **BDSX_ENV,
                            # start.bat: %% keeps the placeholder for BDSX instead of an empty variable
                            "BDSX_BDS_LINK": BDSX_ENV["BDSX_BDS_LINK"].replace("%", "%%")})


class _env:
    """Temporarily set environment variables (for the child processes the installer starts)."""

    def __init__(self, values: dict):
        self.values, self.old = values, {}

    def __enter__(self):
        for k, v in self.values.items():
            self.old[k] = os.environ.get(k)
            os.environ[k] = v

    def __exit__(self, *exc):
        for k, v in self.old.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v


BEDROCK = [
    BDS("bds", "Bedrock Dedicated Server", _("Mojang's official Bedrock server. Vanilla, add-ons supported"),
        "#4ade80", _("Official"), family="bds"),
    LeviLamina("levilamina", "LeviLamina", _("BDS + mod loader with the biggest Bedrock mod library (lip)"),
               "#a78bfa", _("Mods"), family="bds", systems=("windows",)),
    LiteLoaderBDS("liteloaderbds", "LiteLoaderBDS", _("BDS + classic LiteLoader plugins (ended, old BDS 1.20)"),
                  "#c4b5fd", _("Legacy"), family="bds", systems=("windows",)),
    BDSX("bdsx", "BDSX", _("BDS + plugins in JavaScript / TypeScript (node.js)"), "#86efac", _("Legacy"),
         family="bds", runtime="node", systems=("windows",)),
    Endstone("endstone", "Endstone", _("BDS + plugins in Python or C++. Like Paper for Bedrock"),
             "#60a5fa", _("Plugins"), family="bds", runtime="python"),
    PocketMine("pocketmine", "PocketMine-MP", _("Bedrock server in PHP with thousands of plugins (Poggit)"),
               "#f472b6", _("Popular"), family="pmmp", runtime="php"),
    PowerNukkitX("powernukkitx", "PowerNukkitX", _("Java Bedrock server with vanilla features, custom items and mobs"),
                 "#fbbf24", "Java 21", family="nukkit", runtime="java", java_major=21,
                 systems=("windows", "linux", "mac")),
    NukkitMOT("nukkitmot", "Nukkit-MOT", _("Java Bedrock server: many client versions at once, Nukkit plugins"),
              "#fb923c", "Java 17+", family="nukkit", runtime="java", java_major=17, systems=("windows", "linux", "mac")),
    Dragonfly("dragonfly", "Dragonfly", _("Fast Bedrock server written in Go (built on your PC)"),
              "#22d3ee", _("Experimental"), family="dragonfly", runtime="go", experimental=True,
              systems=("windows", "linux", "mac")),
]
KEYS = tuple(p.key for p in BEDROCK)


def is_bedrock(kind: str) -> bool:
    return (kind or "").lower() in KEYS


def family_of(kind: str) -> str:
    return next((p.family for p in BEDROCK if p.key == (kind or "").lower()), "")


# ---------------------------------------------------------------- the server's own language
# The app's languages -> the codes of each server's own translations (servers without one fall back to English).
SERVER_LANGS = {
    "pocketmine": {"en": "eng", "ko": "kor", "ja": "jpn", "zh_CN": "chs", "es": "spa"},
    "powernukkitx": {"en": "eng", "ko": "kor", "ja": "jpn", "zh_CN": "chs", "es": "spa"},
    "nukkitmot": {"en": "eng", "ja": "jpn", "zh_CN": "chs"},
}


def server_language(kind: str, app_lang: str = "") -> str:
    """The language code the server's console and messages use, following the app's language."""
    if not app_lang:
        from ..i18n import get_language
        app_lang = get_language()
    return SERVER_LANGS.get(kind, {}).get(app_lang, "eng")


# ---------------------------------------------------------------- settings files
def properties_for(family: str, v: dict, kind: str = "") -> dict:
    """server.properties keys for the app's Bedrock settings (`be:` keys), per server family."""
    def b(key):
        return bool(v.get(key))

    onoff = lambda x: "on" if x else "off"          # noqa: E731 - PocketMine / Nukkit booleans
    modes = ["survival", "creative", "adventure", "spectator"]
    diffs = ["peaceful", "easy", "normal", "hard"]
    mode, diff = str(v.get("be:gamemode", "survival")), str(v.get("be:difficulty", "easy"))
    name = str(v.get("be:name", "Bedrock Server"))
    if family == "bds":
        out = {"server-name": name, "gamemode": mode, "difficulty": diff,
               "max-players": int(v.get("be:max-players", 10)), "online-mode": str(b("be:online-mode")).lower(),
               "allow-list": str(b("be:allow-list")).lower(), "server-port": int(v.get("be:port", DEFAULT_PORT)),
               "server-portv6": int(v.get("be:portv6", 19133)), "level-name": str(v.get("be:level-name", "Bedrock level")),
               "level-seed": str(v.get("be:level-seed", "")), "view-distance": int(v.get("be:view-distance", 32)),
               "tick-distance": int(v.get("be:tick-distance", 4)), "allow-cheats": str(b("be:allow-cheats")).lower(),
               "default-player-permission-level": str(v.get("be:permission", "member")),
               "texturepack-required": str(b("be:texturepack-required")).lower()}
        return out
    if family in ("pmmp", "nukkit"):
        out = {"motd": name, "server-port": int(v.get("be:port", DEFAULT_PORT)),
               "max-players": int(v.get("be:max-players", 10)),
               "gamemode": mode if family == "pmmp" else modes.index(mode) if mode in modes else 0,
               "difficulty": diffs.index(diff) if diff in diffs else 1,
               "white-list": onoff(b("be:allow-list")), "xbox-auth": onoff(b("be:online-mode")),
               "level-name": str(v.get("be:level-name", "world")) or "world", "level-seed": str(v.get("be:level-seed", "")),
               "view-distance": max(4, min(int(v.get("be:view-distance", 32)) // 2, 32)),
               "language": server_language(kind or ("pocketmine" if family == "pmmp" else "nukkitmot")),
               "pvp": onoff(v.get("be:pvp", True))}
        if family == "pmmp":
            out["server-portv6"] = int(v.get("be:portv6", 19133))
        return out
    return {}


def data_dir(folder: Path, kind: str) -> Path:
    """Where the server keeps its settings, worlds and lists (BDSX: in bedrock_server/ under its project)."""
    return folder / "bedrock_server" if kind == "bdsx" else folder


def write_settings(folder: Path, kind: str, v: dict) -> list[str]:
    """Write the server's settings file from the app's Bedrock settings. Returns the files written."""
    folder = data_dir(folder, kind)
    fam = family_of(kind)
    if kind == "powernukkitx":
        path = folder / "pnx.yml"
        write_pnx(path, v)
        return [path.name]
    if fam in ("bds", "pmmp", "nukkit"):
        from .props import update
        path = folder / "server.properties"
        update(path, {k: str(x) for k, x in properties_for(fam, v, kind).items()})
        return [path.name]
    if fam == "dragonfly":
        port = int(v.get("be:port", DEFAULT_PORT))
        name = str(v.get("be:name", "Dragonfly Server")).replace('"', "'")
        text = (f'[Network]\n  Address = ":{port}"\n\n[Players]\n  MaxCount = {int(v.get("be:max-players", 10))}\n\n'
                f'[Server]\n  AuthEnabled = {"true" if v.get("be:online-mode", True) else "false"}\n'
                f'  Name = "{name}"\n\n[World]\n  Folder = "world"\n')
        (folder / "config.toml").write_text(text, encoding="utf-8")
        return ["config.toml"]
    return []                    # PowerNukkitX: pnx.yml is made on first start (name and port come as options)


def pnx_values(v: dict) -> dict:
    """pnx.yml keys (PowerNukkitX writes camelCase keys under these sections)."""
    p = properties_for("nukkit", v)
    modes = ["survival", "creative", "adventure", "spectator"]
    mode = str(v.get("be:gamemode", "survival"))
    return {"settings": {"language": server_language("powernukkitx"), "port": p["server-port"], "maxPlayers": p["max-players"], "motd": p["motd"],
                         "allowList": bool(v.get("be:allow-list")), "xboxAuth": bool(v.get("be:online-mode", True)),
                         "defaultLevelName": p["level-name"]},
            "gameplay-settings": {"gamemode": modes.index(mode) if mode in modes else 0,
                                  "difficulty": p["difficulty"], "pvp": bool(v.get("be:pvp", True)),
                                  "viewDistance": p["view-distance"]}}


def _yaml_scalar(x) -> str:
    if isinstance(x, bool):
        return "true" if x else "false"
    if isinstance(x, int):
        return str(x)
    return '"' + str(x).replace("\\", "\\\\").replace('"', '\\"') + '"'


def write_pnx(path: Path, v: dict) -> None:
    """Set our keys in pnx.yml. A new file holds only them; PowerNukkitX adds every other key with its default
    on the first start. An existing file is edited line by line (comments and other keys stay)."""
    want = pnx_values(v)
    if not path.exists():
        out = []
        for sec, keys in want.items():
            out.append(f"{sec}:")
            out += [f"  {k}: {_yaml_scalar(x)}" for k, x in keys.items()]
        path.write_text("\n".join(out) + "\n", encoding="utf-8")
        return
    lines = path.read_text(encoding="utf-8").splitlines()
    sec = ""
    for i, ln in enumerate(lines):
        m = re.match(r"^([A-Za-z][\w-]*):\s*$", ln)
        if m:
            sec = m.group(1)
            continue
        m = re.match(r"^(\s+)([A-Za-z]\w*):(\s*)(.*)$", ln)
        if m and sec in want and m.group(2) in want[sec] and len(m.group(1)) <= 2:
            lines[i] = f"{m.group(1)}{m.group(2)}: {_yaml_scalar(want[sec][m.group(2)])}"
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def settings_file(folder: Path, kind: str) -> Optional[Path]:
    folder = data_dir(folder, kind)
    fam = family_of(kind)
    if fam in ("bds", "pmmp", "nukkit") and kind != "powernukkitx":
        return folder / "server.properties"
    if kind == "powernukkitx":
        return folder / "pnx.yml"
    if fam == "dragonfly":
        return folder / "config.toml"
    return None


def port_of(folder: Path, kind: str) -> int:
    """The UDP port the server listens on."""
    folder = data_dir(folder, kind)
    fam = family_of(kind)
    try:
        if fam == "dragonfly":
            m = re.search(r'Address\s*=\s*"[^"]*:(\d+)"', (folder / "config.toml").read_text(encoding="utf-8"))
            return int(m.group(1)) if m else DEFAULT_PORT
        if kind == "powernukkitx":
            m = re.search(r"^\s*port:\s*(\d+)", (folder / "pnx.yml").read_text(encoding="utf-8"), re.M)
            return int(m.group(1)) if m else DEFAULT_PORT
        from .props import read
        return int(read(folder / "server.properties").get("server-port", DEFAULT_PORT))
    except (OSError, ValueError):
        return DEFAULT_PORT


def world_dirs(folder: Path, kind: str) -> list[Path]:
    folder = data_dir(folder, kind)
    fam = family_of(kind)
    if fam == "dragonfly":
        return [p for p in (folder / "world",) if p.is_dir()]
    return [p for p in (folder / "worlds",) if p.is_dir()]


def addon_dirs(folder: Path, kind: str) -> list[tuple[str, Path, Path, str]]:
    """(kind, folder for enabled, folder for disabled, file pattern) of the mods / plugins of a Bedrock server.
    Plain BDS has none (its behavior_packs folder holds Mojang's own packs, which must stay)."""
    if kind == "levilamina":
        return [("mod", folder / "mods", folder / "mods_disabled", "*")]
    if kind == "endstone":
        return [("plugin", folder / "plugins", folder / "plugins_disabled", "*.whl")]
    if kind == "liteloaderbds":                     # native plugins (plugins/ also holds LiteLoader's own folders)
        return [("plugin", folder / "plugins", folder / "plugins_disabled", "*.dll")]
    if kind == "pocketmine":
        return [("plugin", folder / "plugins", folder / "plugins_disabled", "*.phar")]
    if family_of(kind) == "nukkit":
        return [("plugin", folder / "plugins", folder / "plugins_disabled", "*.jar")]
    return []


def player_list_files(kind: str) -> dict:
    """Where each player list is kept when the server is stopped (Bedrock servers differ from Java)."""
    fam = family_of(kind)
    if fam == "bds":
        return {"whitelist": "allowlist.json", "ops": "permissions.json"}
    if fam in ("pmmp", "nukkit"):
        return {"whitelist": "white-list.txt", "ops": "ops.txt", "bans": "banned-players.txt",
                "ipbans": "banned-ips.txt"}
    return {}


def commands(kind: str) -> dict:
    """Console commands that differ between Bedrock server families."""
    fam = family_of(kind)
    bds = fam == "bds"
    return {
        "whitelist_add": "allowlist add {0}" if bds else "whitelist add {0}",
        "whitelist_remove": "allowlist remove {0}" if bds else "whitelist remove {0}",
        "whitelist_on": "allowlist on" if bds else "whitelist on",
        "whitelist_off": "allowlist off" if bds else "whitelist off",
        "save_hold": "save hold" if bds else "save-off",
        "save_flush": "" if bds else "save-all",
        "save_resume": "save resume" if bds else "save-on",
        "speed": "status" if fam in ("pmmp", "nukkit") else "",
        "ban": "" if bds else "ban {0} {1}",
    }


# ---------------------------------------------------------------- the dashboard's view of the settings
# The dashboard reads and changes a few settings by their Java Edition names; these map them for each family.
PNX_KEYS = {"max-players": ("settings", "maxPlayers"), "server-port": ("settings", "port"),
            "white-list": ("settings", "allowList"), "motd": ("settings", "motd"),
            "online-mode": ("settings", "xboxAuth"), "difficulty": ("gameplay-settings", "difficulty"),
            "gamemode": ("gameplay-settings", "gamemode"), "pvp": ("gameplay-settings", "pvp"),
            "level-name": ("settings", "defaultLevelName")}


def read_props(folder: Path, kind: str) -> dict[str, str]:
    """Settings by their Java Edition names (max-players, white-list, difficulty, online-mode, ...)."""
    folder = data_dir(folder, kind)
    from .props import read
    fam = family_of(kind)
    if kind == "powernukkitx":
        out = {}
        try:
            text = (folder / "pnx.yml").read_text(encoding="utf-8")
        except OSError:
            return {}
        for jkey, (sec, key) in PNX_KEYS.items():
            m = re.search(rf"(?ms)^{re.escape(sec)}:\s*$.*?^\s{{1,4}}{key}:\s*(.*?)\s*$", text)
            if m:
                out[jkey] = m.group(1).strip().strip('"')
        return out
    if fam == "dragonfly":
        try:
            text = (folder / "config.toml").read_text(encoding="utf-8")
        except OSError:
            return {}
        out = {"server-port": str(port_of(folder, kind)), "level-name": "world"}
        m = re.search(r"MaxCount\s*=\s*(\d+)", text)
        if m:
            out["max-players"] = m.group(1)
        m = re.search(r"AuthEnabled\s*=\s*(\w+)", text)
        if m:
            out["online-mode"] = m.group(1)
        return out
    p = read(folder / "server.properties")
    if fam == "bds":
        p.setdefault("white-list", p.get("allow-list", "false"))
        p.setdefault("motd", p.get("server-name", ""))
    else:
        for k in ("white-list", "xbox-auth", "pvp"):        # PocketMine / Nukkit write on / off
            if p.get(k, "").lower() in ("on", "off"):
                p[k] = "true" if p[k].lower() == "on" else "false"
        p.setdefault("online-mode", p.get("xbox-auth", "true"))
    return p


def write_props(folder: Path, kind: str, changes: dict) -> None:
    """Change settings given by their Java Edition names (the server reads them when it starts)."""
    folder = data_dir(folder, kind)
    from .props import update
    fam = family_of(kind)
    if kind == "powernukkitx":
        path = folder / "pnx.yml"
        try:
            lines = path.read_text(encoding="utf-8").splitlines()
        except OSError:
            return
        sec = ""
        for i, ln in enumerate(lines):
            m = re.match(r"^([A-Za-z][\w-]*):\s*$", ln)
            if m:
                sec = m.group(1)
                continue
            m = re.match(r"^(\s{1,4})([A-Za-z]\w*):", ln)
            if not m:
                continue
            for jkey, (s_, key) in PNX_KEYS.items():
                if jkey in changes and s_ == sec and key == m.group(2):
                    lines[i] = f"{m.group(1)}{key}: {_yaml_scalar(_typed(changes[jkey]))}"
        path.write_text("\n".join(lines) + "\n", encoding="utf-8")
        return
    if fam == "dragonfly":
        path = folder / "config.toml"
        try:
            text = path.read_text(encoding="utf-8")
        except OSError:
            return
        if "max-players" in changes:
            text = re.sub(r"MaxCount\s*=\s*\d+", f"MaxCount = {int(changes['max-players'])}", text)
        if "online-mode" in changes:
            text = re.sub(r"AuthEnabled\s*=\s*\w+", f"AuthEnabled = {str(_typed(changes['online-mode'])).lower()}", text)
        path.write_text(text, encoding="utf-8")
        return
    out = {}
    for k, x in changes.items():
        if fam == "bds" and k == "white-list":
            k = "allow-list"
        if fam == "bds" and k == "motd":
            k = "server-name"
        if fam != "bds" and k == "online-mode":
            k = "xbox-auth"
        out[k] = x
    update(folder / "server.properties", out)


def _typed(x):
    if isinstance(x, str) and x.lower() in ("true", "false", "on", "off"):
        return x.lower() in ("true", "on")
    if isinstance(x, str) and re.fullmatch(r"-?\d+", x):
        return int(x)
    return x


def log_file(folder: Path, kind: str) -> Path:
    """The console log a Bedrock server writes (BDS writes none, so the dashboard only sees it when it started it)."""
    folder = data_dir(folder, kind)
    if kind == "pocketmine":
        return folder / "server.log"
    if family_of(kind) == "nukkit":
        return folder / "logs" / "server.log"
    return folder / "logs" / "latest.log"


# ---------------------------------------------------------------- player lists while the server is stopped
def read_list(folder: Path, kind: str, which: str) -> list[dict]:
    """Entries as dicts with at least "name" (the dashboard's list view)."""
    folder = data_dir(folder, kind)
    import json
    fam = family_of(kind)
    try:
        if fam == "bds":
            if which == "whitelist":
                data = json.loads((folder / "allowlist.json").read_text(encoding="utf-8"))
                return [{"name": str(e.get("name", "")), "xuid": e.get("xuid", "")} for e in data if e.get("name")]
            if which == "ops":
                data = json.loads((folder / "permissions.json").read_text(encoding="utf-8"))
                return [{"name": str(e.get("name") or e.get("xuid", "")), "xuid": e.get("xuid", "")}
                        for e in data if e.get("permission") == "operator"]
            return []
        if fam in ("pmmp", "nukkit"):
            if which in ("ops", "whitelist"):
                f = folder / ("ops.txt" if which == "ops" else "white-list.txt")
                return [{"name": ln.strip()} for ln in f.read_text(encoding="utf-8").splitlines() if ln.strip()]
            name = "banned-players" if which == "bans" else "banned-ips"
            if (folder / f"{name}.json").exists():
                data = json.loads((folder / f"{name}.json").read_text(encoding="utf-8"))
                return [{"name": str(e.get("name", "")), "ip": str(e.get("name", "")), "reason": e.get("reason", "")}
                        for e in data]
            rows = (folder / f"{name}.txt").read_text(encoding="utf-8").splitlines()
            out = []
            for ln in rows:
                if ln.strip() and not ln.startswith("#"):
                    parts = ln.split("|")
                    out.append({"name": parts[0], "ip": parts[0], "reason": parts[4] if len(parts) > 4 else ""})
            return out
    except (OSError, ValueError):
        return []
    return []


def edit_list(folder: Path, kind: str, which: str, name: str, add: bool, reason: str = "") -> None:
    """Change a list while the server is stopped (it reads the files when it starts)."""
    folder = data_dir(folder, kind)
    import json
    import time as _t
    fam = family_of(kind)
    if fam == "bds":
        if which != "whitelist":
            raise ValueError(_("On Bedrock servers, start the server and use the buttons while the player is "
                               "online (operators are stored by Xbox account ID)."))
        path = folder / "allowlist.json"
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            data = []
        data = [e for e in data if str(e.get("name", "")).lower() != name.lower()]
        if add:
            data.append({"ignoresPlayerLimit": False, "name": name})
        path.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
        return
    if fam not in ("pmmp", "nukkit"):
        raise ValueError(_("This server type has no player lists."))
    if which in ("ops", "whitelist"):
        path = folder / ("ops.txt" if which == "ops" else "white-list.txt")
        try:
            names = [ln.strip() for ln in path.read_text(encoding="utf-8").splitlines() if ln.strip()]
        except OSError:
            names = []
        names = [n for n in names if n.lower() != name.lower()] + ([name.lower()] if add else [])
        path.write_text("\n".join(names) + ("\n" if names else ""), encoding="utf-8")
        return
    base = "banned-players" if which == "bans" else "banned-ips"
    jpath, tpath = folder / f"{base}.json", folder / f"{base}.txt"
    key = name if which == "ipbans" else name.lower()
    if jpath.exists() or fam == "nukkit":
        try:
            data = json.loads(jpath.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            data = []
        data = [e for e in data if str(e.get("name", "")).lower() != key.lower()]
        if add:
            data.append({"name": key, "creationDate": _t.strftime("%Y-%m-%d %H:%M:%S %z"), "source": "MC Server Installer",
                         "expireDate": "Forever", "reason": reason or "Banned by an operator."})
        jpath.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
        return
    try:
        rows = tpath.read_text(encoding="utf-8").splitlines()
    except OSError:
        rows = []
    rows = [r for r in rows if not r.strip() or r.startswith("#") or r.split("|")[0].lower() != key.lower()]
    if add:
        rows.append(f"{key}|{_t.strftime('%Y-%m-%d %H:%M:%S %z')}|MC Server Installer|Forever|"
                    f"{reason or 'Banned by an operator.'}")
    tpath.write_text("\n".join(rows) + "\n", encoding="utf-8")
