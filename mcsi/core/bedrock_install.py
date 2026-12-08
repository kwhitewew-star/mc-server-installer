"""Installing a Bedrock Edition server (the Java installer's steps, adapted).

The Installer object does the downloading, logging and progress; this module decides what happens in each step.
"""

from __future__ import annotations

import json
import os
import queue
import re
import subprocess
import threading
import time
from datetime import datetime
from pathlib import Path
from typing import Optional

from ..i18n import _
from . import bedrock as B
from . import servers, winfw
from .java import NO_WINDOW, WINDOWS, probe
from .net import Cancelled, NetError

# A player name on Bedrock (gamertag): letters, digits and spaces, up to 16 characters (some servers allow more)
GAMERTAG_RE = re.compile(r"^[A-Za-z0-9 _]{1,32}$")
# Lines that mean the first start went wrong (the process may not exit by itself)
FATAL_RE = re.compile(r"Fatal error|/EMERGENCY\]|server has crashed|\[CRITICAL\]|Exception in thread \"main\"|Address already in use|"
                      r"Failed to bind|Network port .* is already in use|ERROR\] Failed to start", re.I)


def port_rules(v: dict) -> list[tuple[int, str, str]]:
    p4, p6 = int(v.get("be:port", B.DEFAULT_PORT)), int(v.get("be:portv6", 19133))
    rules = [(p4, "UDP", _("Bedrock Edition players")),
             (p4, "TCP", _("Bedrock Edition players (NetherNet, newer versions)"))]
    if p6 != p4:
        rules.append((p6, "UDP", _("Bedrock Edition players (IPv6)")))
    return rules


def _q(a: str) -> str:
    return f'"{a}"' if (" " in a or "&" in a) and not a.startswith('"') else a


def command(inst, launch: B.BLaunch, jvm: list[str], windows: bool) -> list[str]:
    """The command line of the server (relative to its folder), as the start script runs it."""
    args = list(launch.win if windows else launch.unix)
    if launch.java:
        return [inst.java] + jvm + args
    return args


def write_scripts(inst, launch: B.BLaunch, jvm: list[str]) -> None:
    v = inst.plan.values
    title = re.sub(r"[&|<>^\"]", "", str(v.get("launch:title", "Minecraft Server"))) or "Bedrock Server"
    delay = int(v.get("launch:restart_delay", 10))
    restart = bool(v.get("launch:auto_restart"))
    win = " ".join(_q(a) for a in command(inst, launch, jvm, True))
    unix = " ".join(_q(a) for a in command(inst, launch, jvm, False))
    bat = ["@echo off", "chcp 65001 >nul", f"title {title}", 'cd /d "%~dp0"']
    bat += [f"set {k}={x}" for k, x in launch.env.items() if k != "LD_LIBRARY_PATH"]
    if restart:
        bat += [":loop", win, f"echo Server stopped. Restarting in {delay}s (press Ctrl+C to cancel)...",
                f"timeout /t {delay} >nul", "goto loop"]
    else:
        bat += [win, "pause"]
    (inst.folder / "start.bat").write_bytes(("\r\n".join(bat) + "\r\n").encode("utf-8"))
    sh = ["#!/usr/bin/env bash", 'cd "$(dirname "$0")" || exit 1']
    sh += [f"export {k}={x}" for k, x in launch.env.items()]
    if restart:
        sh += ["while true; do", "  " + unix, f'  echo "Server stopped. Restarting in {delay}s (Ctrl+C to cancel)..."',
               f"  sleep {delay}", "done"]
    else:
        sh += [unix]
    p = inst.folder / "start.sh"
    p.write_bytes(("\n".join(sh) + "\n").encode("utf-8"))
    if not WINDOWS:
        os.chmod(p, 0o755)
    inst.log(_("Wrote start.bat / start.sh"))


def write_backup(inst) -> None:
    v = inst.plan.values
    keep = int(v.get("manage:backup_keep", 10))
    world = "world" if B.family_of(inst.plan.server) == "dragonfly" else \
        "bedrock_server/worlds" if inst.plan.server == "bdsx" else "worlds"
    ps = ["$ErrorActionPreference = 'Stop'", "Set-Location $PSScriptRoot",
          f"if (-not (Test-Path '{world}')) {{ Write-Host 'No world folder yet.'; exit 1 }}",
          "New-Item -ItemType Directory -Force backups | Out-Null",
          f"$name = 'backups/{world.rsplit('/', 1)[-1]}_' + (Get-Date -Format 'yyyyMMdd_HHmmss') + '.zip'",
          "Write-Host 'Tip: stop the server before backing up (or use the dashboard, it pauses saving).'",
          f"Compress-Archive -Path '{world}' -DestinationPath $name -CompressionLevel Optimal",
          "Write-Host \"Saved $name\"",
          f"Get-ChildItem backups -Filter *.zip | Sort-Object LastWriteTime -Descending | Select-Object -Skip {keep} "
          "| Remove-Item"]
    (inst.folder / "backup.ps1").write_text("\r\n".join(ps) + "\r\n", encoding="utf-8-sig")
    (inst.folder / "backup.bat").write_bytes(
        b'@echo off\r\ncd /d "%~dp0"\r\npowershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0backup.ps1"\r\n'
        b'pause\r\n')
    sh = ("#!/usr/bin/env bash\ncd \"$(dirname \"$0\")\" || exit 1\nmkdir -p backups\n"
          f"[ -d '{world}' ] || {{ echo 'No world folder yet.'; exit 1; }}\n"
          f"tar -czf \"backups/{world.rsplit('/', 1)[-1]}_$(date +%Y%m%d_%H%M%S).tar.gz\" '{world}' && echo saved\n"
          f"ls -1t backups/*.tar.gz | tail -n +{keep + 1} | xargs -r rm --\n")
    bp = inst.folder / "backup.sh"
    bp.write_text(sh, encoding="utf-8")
    if not WINDOWS:
        os.chmod(bp, 0o755)
    inst.log(_("Wrote backup.bat / backup.sh"))


def write_extras(inst) -> None:
    v = inst.plan.values
    if v.get("manage:backup", True):
        write_backup(inst)
    # firewall script and desktop shortcut: the Java installer's code, without its Java-only parts
    saved = {k: v.get(k) for k in ("manage:backup", "manage:icon")}
    v["manage:backup"], v["manage:icon"] = False, ""
    try:
        inst.write_extras()
    finally:
        v.update(saved)
    fw = inst.folder / "open_firewall.bat"
    if fw.exists():
        # lets Minecraft on this PC join a server on this PC (Windows blocks it for store apps by default)
        text = fw.read_bytes().decode("utf-8").replace(
            "pause\r\n", 'CheckNetIsolation.exe LoopbackExempt -a -n="Microsoft.MinecraftUWP_8wekyb3d8bbwe" '
                         ">nul 2>&1\r\npause\r\n")
        fw.write_bytes(text.encode("utf-8"))


def first_run(inst, launch: B.BLaunch, jvm: list[str], timeout: float = 1200) -> None:
    """Start the server once (it makes its world and its files), then stop it."""
    from .installer import _forget_pid, _remember_pid
    cmd = command(inst, launch, jvm, WINDOWS)
    if not launch.java and not Path(cmd[0]).is_absolute():
        cmd[0] = str(inst.folder / cmd[0])
    env = dict(os.environ)
    for k, x in launch.env.items():
        env[k] = str(inst.folder) if x == "." else os.path.expandvars(x)      # "%PATH%" in BDSX's PATH
    inst.log("$ " + " ".join(cmd))
    proc = inst._proc = subprocess.Popen(
        cmd, cwd=str(inst.folder), stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
        text=True, encoding="utf-8", errors="replace", bufsize=1, creationflags=NO_WINDOW, env=env)
    _remember_pid(inst.folder, proc.pid)
    lines: "queue.Queue[Optional[str]]" = queue.Queue()

    def reader():
        assert proc.stdout
        for ln in proc.stdout:
            lines.put(ln.rstrip())
        lines.put(None)

    threading.Thread(target=reader, daemon=True).start()
    every: list[str] = []
    start = time.time()
    state = {"ready": False, "fatal": 0.0}

    def pump(until, limit: float) -> bool:
        end = time.time() + limit
        while time.time() < end:
            if state["fatal"] and not state["ready"] and time.time() - state["fatal"] > 10:
                return False
            if inst.is_cancelled():
                proc.kill()
                raise Cancelled()
            try:
                ln = lines.get(timeout=0.2)
            except queue.Empty:
                if not state["ready"]:
                    inst.sub(min(0.85, (time.time() - start) / 180))
                continue
            if ln is None:
                return until()
            ln = re.sub(r"\x1b\[[0-9;]*[A-Za-z]", "", ln)
            inst.log("  │ " + ln)
            every.append(ln)
            del every[:-400]
            if not state["ready"] and B.READY_RE.search(ln):
                state["ready"] = True
            if not state["ready"] and not state["fatal"] and FATAL_RE.search(ln):
                state["fatal"] = time.time()
            if until():
                return True
        return False

    def send(c: str) -> None:
        inst.log(f"  > {c}")
        try:
            assert proc.stdin
            proc.stdin.write(c + "\n")
            proc.stdin.flush()
        except OSError:
            pass

    pump(lambda: state["ready"], timeout)
    if not state["ready"]:
        proc.kill()
        try:
            proc.wait(timeout=10)
            _forget_pid(inst.folder)
        except subprocess.TimeoutExpired:
            pass
        inst._proc = None
        tail = "\n".join(every[-12:])
        raise NetError(_("The server did not start correctly. Last lines:\n") + tail)
    inst.log(_("✓ The server started correctly. Applying settings."))
    inst.sub(0.88)
    send("stop")
    inst.sub(0.95)
    pump(lambda: proc.poll() is not None, 120)
    try:
        proc.wait(timeout=30)
    except subprocess.TimeoutExpired:
        proc.kill()
    inst._proc = None
    _forget_pid(inst.folder)
    inst.log(_("✓ First run finished, server stopped cleanly."))


def split_names_be(s: str) -> list[str]:
    """Bedrock gamertags can hold spaces, so only commas (and new lines) separate them."""
    return [n for n in (x.strip() for x in re.split(r"[,\n;]+", s or "")) if n and GAMERTAG_RE.match(n)]


def execute(inst) -> B.BLaunch:
    from .installer import jvm_args, server_running_in, stop_leftover_servers
    p, v = inst.plan, inst.plan.values
    prov = B.BEDROCK[[b.key for b in B.BEDROCK].index(p.server)]
    if not prov.supported:
        raise NetError(_("{0} does not run on this operating system.").format(prov.name))
    inst.folder.mkdir(parents=True, exist_ok=True)
    (inst.folder / ".mcsi").mkdir(exist_ok=True)
    stop_leftover_servers(inst.folder, inst.log)
    if server_running_in(inst.folder):
        raise NetError(_("A server is running in this folder (its world is locked). Stop it first, or "
                         "choose another folder."))
    inst.rules = port_rules(v)

    inst.stage(0, _("Checking Java") if prov.uses_java else _("Checking the system"), 0, 4)
    major = 0
    if prov.uses_java:
        info = probe(inst.java) if inst.java else None
        if not info:
            raise NetError(_("Cannot run the selected Java. Go back and choose another Java."))
        inst.log(f"Java: {info.label}  ({info.path})")
        inst.java, major = info.path, info.major
    inst.log(_("{0} · {1} · Bedrock Edition").format(prov.name, B.os_key()))

    inst.stage(1, _("Downloading {0} {1}").format(prov.name, p.mc), 4, 60)
    launch = prov.install(inst, p.mc, p.build)
    inst.check()

    inst.stage(3, _("Writing config files"), 60, 66)
    for f in B.write_settings(inst.folder, p.server, v):
        inst.log(_("Wrote {0}").format(f))
    jvm = jvm_args(v, p.ram_gb, major) if prov.uses_java else []
    write_scripts(inst, launch, jvm)
    inst.check()

    inst.stage(4, _("Preparing extras"), 66, 72)
    write_extras(inst)
    inst.check()

    if v.get("manage:first_run", True):
        inst.stage(5, _("First run (world generation)"), 72, 95)
        try:
            first_run(inst, launch, jvm)
        except NetError as e:
            if B.family_of(p.server) != "pmmp" or "Address family not supported" not in str(e) + _last_crash(inst):
                raise
            # this PC has no IPv6: PocketMine stops when it cannot open its IPv6 port
            from .props import update
            update(inst.folder / "server.properties", {"enable-ipv6": "off"})
            inst.log(_("IPv6 is not available on this PC, so it was turned off. Starting again..."))
            first_run(inst, launch, jvm)
    write_player_lists(inst)
    fw_auto = WINDOWS and v.get("manage:firewall_auto", True)
    if v.get("manage:upnp", True) or fw_auto:
        inst.stage(6, _("Port forwarding · firewall"), 95, 99)
        fw_ok = winfw.ensure_rules([(p_, pr) for p_, pr, _why in inst.rules], inst.log) if fw_auto else None
        if v.get("manage:upnp", True):
            inst.forward_ports()
        if inst.forward is not None:
            inst.forward.firewall = fw_ok
    inst.stage(7, _("Finishing"), 99, 100)
    (inst.folder / "mcsi_install.json").write_text(json.dumps({
        "server": p.server, "edition": "bedrock", "mc": p.mc, "build": p.build, "java": inst.java if prov.uses_java
        else "", "ram_gb": p.ram_gb if prov.uses_java else 0, "launch": launch.__dict__,
        "installed": datetime.now().isoformat(timespec="seconds"),
    }, ensure_ascii=False, indent=2), encoding="utf-8")
    if servers.register_install(inst.folder):
        inst.log(_("Added to the server dashboard"))
    inst._progress(100)
    return launch


def _last_crash(inst) -> str:
    """The newest PocketMine crash dump (its first lines hold the error)."""
    try:
        dumps = sorted((inst.folder / "crashdumps").glob("*.log"), key=lambda q: q.stat().st_mtime)
        return dumps[-1].read_text(encoding="utf-8", errors="replace")[:3000] if dumps else ""
    except OSError:
        return ""


def write_player_lists(inst) -> None:
    """Operators and the allow list, written to the server's own files while it is stopped."""
    v = inst.plan.values
    ops = split_names_be(v.get("manage:ops", ""))
    wl = list(dict.fromkeys(split_names_be(v.get("manage:whitelist", "")) + ops))
    fam = B.family_of(inst.plan.server)
    if not (ops or wl) or fam == "dragonfly":
        return
    for n in wl:
        B.edit_list(inst.folder, inst.plan.server, "whitelist", n, True)
    if fam == "bds":
        if ops:
            inst.summary.append(_("Bedrock servers can only make a player operator after they joined once: "
                                  "use the Players tab of the dashboard for {0}.").format(", ".join(ops)))
    else:
        for n in ops:
            B.edit_list(inst.folder, inst.plan.server, "ops", n, True)
    inst.log(_("Allow list: {0} · operators: {1}").format(", ".join(wl) or "-", ", ".join(ops) or "-"))
