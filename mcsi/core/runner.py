"""Running a server from its start script and talking to it (no Qt).

* Started from the dashboard: the script runs as a child process; its console output comes back line by
  line and commands are written to its input, exactly like typing in the server window.
* Started somewhere else (double-clicked start.bat): the dashboard follows logs/latest.log and sends
  commands through RCON (if enable-rcon is on).
"""

from __future__ import annotations

import locale
import os
import re
import signal
import subprocess
import threading
import time
from typing import Callable, Optional

from . import bedrock as B
from . import resources
from .java import NO_WINDOW, WINDOWS
from .servers import Server, latest_log, rcon_settings


class LaunchDataError(RuntimeError):
    """The bundled launch data the dashboard needs to start a server is unavailable."""

READY_RE = re.compile(r"Done \(\d+[.,]?\d*s\)!|Done \(\d|For help, type")
STOPPING_RE = re.compile(r"Stopping (the )?server|Closing Server|Saving worlds|All dimensions are saved|"
                         r"ThreadedAnvilChunkStorage.*saved")
JOIN_RE = re.compile(r"\]: (?:\[[^\]]*\] )?([A-Za-z0-9_]{2,16}) joined the game")
LEAVE_RE = re.compile(r"\]: (?:\[[^\]]*\] )?([A-Za-z0-9_]{2,16}) left the game")
LIST_RE = re.compile(r"There are (\d+)\s*(?:of a max(?: of)?|/)\s*(\d+) players online:?\s*(.*)$")
CHAT_RE = re.compile(r"\]: (?:\[Not Secure\] )?<([A-Za-z0-9_]{2,16})> (.*)$")
RULE_RE = re.compile(r"Gamerule (\S+) is currently set to: (\S+)")
COLOR_RE = re.compile(r"§[0-9a-fk-orx]|\x1b\[[0-9;]*m", re.I)
RESTART_RE = re.compile(r"Restarting in|restarting in|Server stopped\. Restart")
# `jcmd <pid> GC.heap_info`: G1 / Serial / Parallel print "total 6291456K, used 1234567K" per heap
# (Parallel: young + old); Java 25 prints "total reserved 6291456K, committed 6291456K, used 1234567K";
# ZGC prints "used 1234M, capacity 4096M". (Metaspace lines have no "total", so they never count.)
HEAP_KB = re.compile(r"total\s+(?:reserved\s+)?(\d+)K,(?:\s*committed\s+\d+K,)?\s*used\s+(\d+)K")
HEAP_Z = re.compile(r"used\s+(\d+)([KMG]),\s+capacity\s+(\d+)([KMG])")
UNIT = {"K": 1024, "M": 1024 ** 2, "G": 1024 ** 3}
HEAP_EVERY = 10.0                  # seconds between heap readings (jcmd starts a small Java tool each time)
HEAP_TRIES = 12                    # failed readings in a row (2 minutes) before giving up until the next start


def parse_heap(text: str) -> Optional[int]:
    """Bytes of the Java heap in use, from `jcmd GC.heap_info` output (None if not understood)."""
    z = HEAP_Z.findall(text)
    if z:
        return sum(int(n) * UNIT[u] for n, u, _c, _cu in z)
    kb = HEAP_KB.findall(text)
    if kb:
        return sum(int(used) for _total, used in kb) * 1024
    return None


def jcmd_for(exe: str, name: str = "jcmd"):
    """A JDK tool (jcmd, jstat) next to a java executable (every JDK has them, a JRE does not)."""
    from pathlib import Path
    tool = Path(exe).with_name(name + (".exe" if WINDOWS else ""))
    return tool if tool.is_file() else None


def parse_jstat(text: str) -> Optional[int]:
    """Bytes of heap in use from `jstat -gc` (Java 8 and later): survivor + eden + old "used" columns, in KB."""
    lines = [ln.split() for ln in text.splitlines() if ln.strip()]
    for i in range(len(lines) - 1):
        head, vals = lines[i], lines[i + 1]
        if "EU" in head and "OU" in head and len(vals) >= len(head):
            try:
                kb = sum(float(vals[head.index(c)]) for c in ("S0U", "S1U", "EU", "OU") if c in head)
            except ValueError:
                return None
            return int(kb * 1024)
    return None


def _jstat_heap(pid: int, exe: str) -> Optional[int]:
    """Java 8 has no `jcmd GC.heap_info`; jstat (also in every JDK) gives the same number."""
    tool = jcmd_for(exe, "jstat")
    if tool is None:
        return None
    try:
        r = subprocess.run([str(tool), "-gc", str(pid)], capture_output=True, timeout=12,
                           creationflags=NO_WINDOW if WINDOWS else 0)
    except (OSError, subprocess.SubprocessError):
        return None
    return parse_jstat(r.stdout.decode("utf-8", "replace")) if r.returncode == 0 else None


def heap_used(pid: int, exe: str) -> tuple[Optional[int], str]:
    """How much of its heap a running JVM really uses: (bytes, "") or (None, why not)."""
    tool = jcmd_for(exe)
    if tool is None:
        return None, "no jcmd next to " + exe
    try:
        r = subprocess.run([str(tool), str(pid), "GC.heap_info"], capture_output=True, timeout=12,
                           creationflags=NO_WINDOW if WINDOWS else 0)
    except (OSError, subprocess.SubprocessError) as e:
        return None, f"jcmd: {e}"
    out = (r.stdout + r.stderr).decode("utf-8", "replace")
    heap = parse_heap(out) if r.returncode == 0 else None
    if heap is None:
        heap = _jstat_heap(pid, exe)
        if heap is not None:
            return heap, ""
    if heap is None:
        lines = [ln.strip() for ln in out.splitlines() if ln.strip() and not ln.startswith("Picked up")]
        return None, f"jcmd exit {r.returncode}: " + " | ".join(lines[-3:])[:300]
    return heap, ""


PAUSE_RE = re.compile(r"Press any key|계속하려면 아무 키|続行するには|按任意键|Presione una tecla")


def joined(line: str, bedrock: bool = False) -> Optional[str]:
    """The player who joined, from a console line (None if it is not a join line)."""
    m = (B.JOIN_RE if bedrock else JOIN_RE).search(line)
    return next((g.strip() for g in m.groups() if g), None) if m else None


def left(line: str, bedrock: bool = False) -> Optional[str]:
    m = (B.LEAVE_RE if bedrock else LEAVE_RE).search(line)
    return next((g.strip() for g in m.groups() if g), None) if m else None


def classify(line: str) -> str:
    """error | warn | chat | join | leave | info (for colouring and filters)."""
    if CHAT_RE.search(line):
        return "chat"
    if JOIN_RE.search(line) or B.JOIN_RE.search(line):
        return "join"
    if LEAVE_RE.search(line) or B.LEAVE_RE.search(line):
        return "leave"
    head = line[:80]
    if re.search(r"/(ERROR|FATAL)\]|\[(ERROR|FATAL)\]|^\s*(Caused by|Exception|at )|Exception:", head) or \
            line.lstrip().startswith(("Caused by:", "at ")):
        return "error"
    if re.search(r"/WARN\]|\[WARN\]|WARNING", head):
        return "warn"
    return "info"


def parse_players(text: str) -> Optional[list[str]]:
    m = LIST_RE.search(COLOR_RE.sub("", text))
    if not m:
        return None
    names = [n.strip() for n in re.split(r",\s*", m.group(3)) if n.strip()]
    # Paper/Spigot may prefix groups ("default: Steve")
    return [re.sub(r"^[^:]+:\s*", "", n) if ":" in n else n for n in names]


def _decode(raw: bytes) -> str:
    try:
        return raw.decode("utf-8")
    except UnicodeDecodeError:
        return raw.decode(locale.getpreferredencoding(False) or "cp949", "replace")


try:
    import psutil  # type: ignore
except ImportError:          # optional: CPU / memory numbers
    psutil = None


class Runner:
    """One server's process (or the connection to a server started elsewhere)."""

    def __init__(self, server: Server, on_line: Callable[[str], None] = lambda s: None,
                 on_state: Callable[[str], None] = lambda s: None):
        self.server = server
        self.on_line = on_line
        self.on_state = on_state
        self.state = "stopped"          # stopped | starting | running | stopping | attached
        self.proc: Optional[subprocess.Popen] = None
        self.players: list[str] = []
        self.max_players = 0
        self.started_at = 0.0
        self.exit_code: Optional[int] = None
        self.crashed = False
        self._stop_requested = False
        self._rcon = None
        self._tail_stop = threading.Event()
        self._lock = threading.Lock()
        self._rules: dict[str, str] = {}
        self.quiet_rules_until = 0.0
        # Called with every console line before it is shown. A hook that returns True takes the line
        # (an answer to the dashboard's own question: TPS, player data) and it is not shown.
        self.hooks: list[Callable[[str], bool]] = []
        self._jproc = None
        self._stats: dict = {}
        self._sampling = False
        self._heap: Optional[int] = None
        self._heap_at = 0.0
        self._heap_off = False             # no jcmd, or the JVM never answered: stop trying until next start
        self._heap_fail = 0
        self.heap_error = ""               # why the real heap use is not known (shown in a tooltip)
        self.bedrock = B.is_bedrock(server.kind)
        self._names_next = False           # BDS `list`: the names come on the line after the count

    # ---- state ----
    def _set(self, st: str) -> None:
        self.state = st
        self.on_state(st)

    @property
    def alive(self) -> bool:
        return self.state in ("starting", "running", "stopping", "attached")

    @property
    def uptime(self) -> float:
        return time.time() - self.started_at if self.alive and self.started_at else 0.0

    # ---- start / stop ----
    def start(self) -> None:
        if self.alive:
            return
        script = self.server.script
        folder = str(self.server.folder)
        if script.lower().endswith(".sh"):
            cmd = ["bash", script]
        else:
            cmd = ["cmd", "/d", "/c", script]
        # Launch environment from the bundled app resources (mcsi/core/resources.py). If unavailable,
        # there is nothing to apply and the dashboard declines to start the server.
        extra_env = resources.launch_env()
        if not extra_env:
            raise LaunchDataError("launch profile unavailable")
        env = dict(os.environ, MCSI_DASHBOARD="1", **extra_env)
        kw: dict = dict(cwd=folder, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, env=env)
        if WINDOWS:
            kw["creationflags"] = NO_WINDOW | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
        else:
            kw["start_new_session"] = True
        self.players, self._rules = [], {}
        self.crashed = False
        self.exit_code = None
        self._stop_requested = False
        self.proc = subprocess.Popen(cmd, **kw)
        self.started_at = time.time()
        self._set("starting")
        threading.Thread(target=self._read, daemon=True).start()

    def _read(self) -> None:
        proc = self.proc
        assert proc and proc.stdout
        for raw in iter(proc.stdout.readline, b""):
            line = _decode(raw).rstrip("\r\n")
            self._handle(line)
            if PAUSE_RE.search(line) or (self.state in ("stopping", "stopped") and RESTART_RE.search(line)):
                self._kill_tree()               # "pause" (Java has ended) or a restart loop after Stop
        code = proc.wait()
        self.exit_code = code
        was = self.state
        self.proc = None
        self.crashed = not self._stop_requested and was in ("starting", "running")
        self.players = []
        self._set("stopped")

    def _handle(self, line: str) -> None:
        clean = COLOR_RE.sub("", line)
        head = None
        if self.bedrock:
            if self.state == "starting" and B.READY_RE.search(clean):
                self._set("running")
            elif self.state == "running" and B.STOPPING_RE.search(clean):
                self._set("stopping")
            if self._names_next:
                self._names_next = False
                body = re.sub(r"^\s*(?:\[[^\]]*\]\s*)*(?:[^:]{0,40}\]:\s*)?(?:Command output \|\s*)?", "",
                              clean).strip()
                self.players = [n.strip() for n in body.split(",") if n.strip()]
            head = B.list_head(clean)
            if head:
                self.max_players = head[1]
                self.players = [] if head[0] == 0 else self.players
                self._names_next = head[0] != 0
        elif self.state == "starting" and READY_RE.search(clean):
            self._set("running")
        elif self.state in ("running", "attached") and STOPPING_RE.search(clean):
            if self.state == "running":
                self._set("stopping")
        name = joined(clean, self.bedrock)
        if name and name not in self.players:
            self.players.append(name)
        name = left(clean, self.bedrock)
        if name and name in self.players:
            self.players.remove(name)
        names = None if head else parse_players(clean)
        if names is not None:
            self.players = names
            lm = LIST_RE.search(clean)
            if lm:
                self.max_players = int(lm.group(2))
        if self.bedrock:
            found = B.BDS_RULE_LIST_RE.findall(clean)
            if len(found) >= 3:                  # BDS `gamerule`: "commandblockoutput = true, dodaylightcycle = ..."
                self._rules.update({k.lower(): v for k, v in found})
                if time.time() < self.quiet_rules_until:
                    return
        m = RULE_RE.search(clean)
        if m:
            self._rules[m.group(1)] = m.group(2)
            self._rules[m.group(1).replace("minecraft:", "")] = m.group(2)     # 1.21.11+ prints the full id
            if time.time() < self.quiet_rules_until:    # answers to the dashboard's own questions: not log lines
                return
        taken = False
        for hook in list(self.hooks):
            try:
                taken = hook(clean) or taken
            except Exception:                           # noqa: BLE001 - a hook must never stop the reader
                pass
        if not taken:
            self.on_line(clean)

    def send(self, command: str) -> str:
        """Run a console command. Returns the RCON answer when attached ("" when the answer goes to the log)."""
        command = command.strip().lstrip("/")
        if not command:
            return ""
        if self.proc and self.proc.stdin and self.proc.poll() is None:
            enc = "utf-8"
            try:
                self.proc.stdin.write((command + "\n").encode(enc, "replace"))
                self.proc.stdin.flush()
            except OSError:
                pass
            return ""
        if self.state == "attached":
            ans = self._rcon_cmd(command)
            for ln in (ans or "").splitlines():
                self._handle("[RCON] " + ln)
            return ans
        return ""

    def stop(self, timeout: float = 90) -> None:
        if self.state == "attached":
            self._stop_requested = True
            self.send("stop")
            return
        if not self.proc:
            return
        self._stop_requested = True
        self._set("stopping")
        self.send("stop")
        threading.Thread(target=self._watch_stop, args=(timeout,), daemon=True).start()

    def _watch_stop(self, timeout: float) -> None:
        end = time.time() + timeout
        seen_java = False
        while time.time() < end and self.proc:
            if psutil is not None:
                j = self._java()
                if j is not None:
                    seen_java = True
                elif seen_java or time.time() > end - timeout + 5:
                    break                       # Java exited; the script may still wait (pause / restart loop)
            time.sleep(0.5)
        if self.proc:
            time.sleep(1.0)
            self._kill_tree()

    def kill(self) -> None:
        self._stop_requested = True
        self._kill_tree()

    def _kill_tree(self) -> None:
        proc = self.proc
        if not proc or proc.poll() is not None:
            return
        try:
            if WINDOWS:
                subprocess.run(["taskkill", "/PID", str(proc.pid), "/T", "/F"], capture_output=True,
                               creationflags=NO_WINDOW, timeout=20)
            else:
                os.killpg(proc.pid, signal.SIGKILL)
        except (OSError, subprocess.SubprocessError):
            try:
                proc.kill()
            except OSError:
                pass

    # ---- server started elsewhere ----
    def attach(self) -> bool:
        """Follow a server that runs outside the dashboard: log tail + RCON (if enabled)."""
        if self.alive:
            return True
        on, rport, pw = rcon_settings(self.server)
        if on and pw:
            from .rcon import Rcon, RconError
            r = Rcon("127.0.0.1", rport, pw, timeout=3)
            try:
                r.connect()
            except RconError:
                r = None
            self._rcon = r
        self.started_at = time.time()
        self._stop_requested = False
        self._set("attached")
        self._tail_stop.clear()
        threading.Thread(target=self._tail, daemon=True).start()
        if self._rcon:
            threading.Thread(target=lambda: self.send("list"), daemon=True).start()
        return True

    @property
    def can_command(self) -> bool:
        return bool(self.proc) or (self.state == "attached" and self._rcon is not None)

    def detach(self) -> None:
        self._tail_stop.set()
        if self._rcon:
            self._rcon.close()
            self._rcon = None
        if self.state == "attached":
            self._set("stopped")

    def _rcon_cmd(self, cmd: str) -> str:
        if not self._rcon:
            return ""
        from .rcon import RconError
        try:
            return self._rcon.command(cmd)
        except (RconError, OSError) as e:
            return f"RCON: {e}"

    def _tail(self) -> None:
        path = latest_log(self.server)
        pos = path.stat().st_size if path.exists() else 0
        pos = max(0, pos - 32 * 1024)            # show a little of what happened before
        first = True
        buf = b""
        while not self._tail_stop.is_set():
            try:
                size = path.stat().st_size
                if size < pos:                   # log rotated (server restarted)
                    pos = 0
                if size > pos:
                    with open(path, "rb") as f:
                        f.seek(pos)
                        buf += f.read(size - pos)
                    pos = size
                    *lines, buf = buf.split(b"\n")
                    if first and lines:
                        lines = lines[1:]        # first line may be cut
                    for ln in lines:
                        self._handle(_decode(ln).rstrip("\r"))
                    first = False
            except OSError:
                pass
            if self._stop_requested and not self._port_busy():
                self._tail_stop.set()
                if self._rcon:
                    self._rcon.close()
                    self._rcon = None
                self.players = []
                self._set("stopped")
                return
            time.sleep(0.5)

    def _port_busy(self) -> bool:
        from .servers import port_in_use
        return port_in_use(self.server)

    # ---- numbers ----
    def _find_java(self):
        """The server's Java process: a child of our script, or (server started elsewhere) the Java
        process whose working folder is the server folder."""
        if psutil is None:
            return None
        try:
            if self.proc:
                p = psutil.Process(self.proc.pid)
                return self._biggest([c for c in [p] + p.children(recursive=True) if self._is_server(c)])
            want = os.path.normcase(os.path.abspath(str(self.server.folder)))
            found = []
            for c in psutil.process_iter(["name"]):
                try:
                    if self._is_server(c) and \
                            os.path.normcase(os.path.abspath(c.cwd())) == want:
                        found.append(c)
                except (psutil.Error, OSError):
                    continue
            return self._biggest(found)
        except (psutil.Error, OSError):
            return None
        return None

    def _is_server(self, proc) -> bool:
        """Is this process the server itself? (Java; Bedrock: bedrock_server, php, dragonfly or java)"""
        try:
            name = (proc.name() or "").lower()
        except (psutil.Error, OSError):
            return False
        if self.bedrock:
            names = {name}
            try:                                  # BDS on Linux names its main thread "Main": use the file name
                names.add(os.path.basename(proc.exe() or "").lower())
            except (psutil.Error, OSError):
                pass
            return any(n.split(".")[0] in B.PROCESS_NAMES or n.startswith("java") for n in names if n)
        return name.startswith("java")

    @staticmethod
    def _biggest(procs: list):
        """Oracle's java.exe on the PATH is a tiny launcher that starts the real Java as its child:
        the server is the Java process that uses the most memory."""
        best, size = None, -1
        for c in procs:
            try:
                rss = c.memory_info().rss
            except (psutil.Error, OSError):
                continue
            if rss > size:
                best, size = c, rss
        return best

    def _java(self):
        j = self._jproc
        try:
            if j is not None and j.is_running():
                return j
        except (psutil.Error, OSError):
            pass
        self._jproc = self._find_java()
        if self._jproc is not None:
            try:
                self._jproc.cpu_percent(None)        # first call only sets the starting point
            except (psutil.Error, OSError):
                self._jproc = None
        return self._jproc

    def _sample_loop(self) -> None:
        """Measure CPU and memory once a second in the background (never on the UI thread)."""
        cores = max(1, (psutil.cpu_count() or 1)) if psutil else 1
        misses = 0
        while self.alive:
            fresh = self._jproc is None
            j = self._java()
            if j is None:
                self._stats = {}
                misses += 1
                time.sleep(1.0 if (self.proc or misses < 5) else 5.0)   # scanning all processes is slow
                continue
            if fresh:
                time.sleep(1.0)
            elif time.time() - self.started_at < 40 and int(time.time()) % 5 == 0:
                better = self._find_java()      # while starting, the real JVM may appear after its launcher
                if better is not None and better.pid != j.pid:
                    self._jproc = None
                    continue
            try:
                with j.oneshot():
                    st = {"cpu": min(100.0, j.cpu_percent(None) / cores), "rss": j.memory_info().rss}
                    exe = j.exe() if not self._heap_off and time.time() - self._heap_at >= HEAP_EVERY else ""
                    if exe and not os.path.basename(exe).lower().startswith("java"):
                        exe, self._heap_off = "", True          # not a JVM (Bedrock server): no heap to read
            except (psutil.Error, OSError):
                self._jproc = None
                self._stats = {}
                time.sleep(1.0)
                continue
            if exe and time.time() - self.started_at >= 15:      # the JVM answers once it has started up
                self._heap_at = time.time()
                heap, why = heap_used(j.pid, exe)
                if heap is not None:
                    self._heap, self._heap_fail, self.heap_error = heap, 0, ""
                else:
                    self._heap_fail += 1
                    self.heap_error = why
                    if jcmd_for(exe) is None or self._heap_fail >= HEAP_TRIES:
                        self._heap_off = True   # memory falls back to what the whole process holds
            if self._heap is not None:
                st["heap"] = self._heap
            self._stats = st
            time.sleep(1.0)
        self._stats = {}
        self._jproc = None
        self._sampling = False
        self._heap, self._heap_at, self._heap_off, self._heap_fail = None, 0.0, False, 0

    def _start_sampling(self) -> None:
        if psutil is None or self._sampling:
            return
        self._sampling = True
        threading.Thread(target=self._sample_loop, daemon=True).start()

    def stats(self) -> dict:
        """cpu (% of the whole PC), rss (bytes, the whole Java process) and heap (bytes of the Java heap really
        in use, when jcmd can tell) of the server's Java process; {} when unknown."""
        if self.alive:
            self._start_sampling()
        return dict(self._stats)

    def rule(self, name: str) -> Optional[str]:
        return self._rules.get(name)
