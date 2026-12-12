"""One server's runner plus the dashboard's automation: crash and daily restarts, backups, scheduled tasks,
speed checks with lag warnings, Discord notifications and questions to the server (player data)."""

from __future__ import annotations

import re
import time
from collections import deque
from datetime import datetime
from pathlib import Path

from PyQt6.QtCore import QObject, QTimer, pyqtSignal

from ...i18n import _
from ...core import discord, mcdata, perf, servers as S
from ...core import bedrock as B
from ...core.runner import Runner, LaunchDataError, classify, joined, left
from ..state import run_async


VERSION_RE = re.compile(r"Starting minecraft server version (\S+)")


# Commands of the server software itself (the game's command tree does not list them).
EXTRA_COMMANDS = {
    "bukkit": ("tps", "mspt", "plugins", "version", "restart", "timings", "spark", "paper"),
    "forge": ("forge", "neoforge"),
}


BUKKIT = ("paper", "purpur", "spigot", "bukkit", "folia", "pufferfish", "leaf",
          "gale", "leaves", "kindling", "luminol", "canvas", "tessera", "etheriummc", "foliaforall", "universalfolia")


# ------------------------------------------------------------------ one server: process + log + automation
class Controller(QObject):
    line = pyqtSignal(str, str)          # kind, text
    state = pyqtSignal(str)
    note = pyqtSignal(str)               # short messages for the status line
    data_changed = pyqtSignal()          # the command/id data of this server's version arrived or changed
    sampled = pyqtSignal()               # a new performance sample (every 5 seconds while running)

    def __init__(self, server: S.Server):
        super().__init__()
        self.server = server
        self.log: deque = deque(maxlen=6000)
        self.runner = Runner(server, self._on_line, self._on_state)
        self._sig = _Bridge()
        self._sig.line.connect(self._emit_line)
        self._sig.state.connect(self._emit_state)
        self._sig.data.connect(self._data_ready)
        self._sig.speed.connect(self._speed)
        self._sig.answer.connect(self._answered)
        self._sig.note.connect(self.add_note)
        self.hist = perf.History()
        self._speed_state: dict = {}
        self._speed_quiet = 0.0
        self._speed_off = False                 # the server answered "unknown command" to it
        self._questions: list[_Question] = []
        self._ticks = 0
        self._prev_state = "stopped"
        self._sched_last: dict = {}
        self.runner.hooks.append(self._hook)
        self.data: mcdata.Data | None = None
        self.load_data()
        self.last_backup = 0.0
        self._restart_after_stop = False
        self._warned: set = set()
        self.timer = QTimer(self)
        self.timer.timeout.connect(self._tick)
        self.timer.start(1000)

    # threads -> Qt
    def _on_line(self, text: str):
        self._sig.line.emit(text)

    def _on_state(self, st: str):
        self._sig.state.emit(st)

    def load_data(self):
        """Commands and ids of this server's Minecraft version (the exact ones download once, in the back)."""
        if B.is_bedrock(self.server.kind):
            self.data = None                 # Bedrock: no command tree, the console offers a word list
            return
        self.data = mcdata.get(self.server.mc, on_ready=self._sig.data.emit)

    def _data_ready(self, d):
        if d.version == mcdata.tag(self.server.mc):
            self.data = d
            self.data_changed.emit()

    def _emit_line(self, text: str):
        m = VERSION_RE.search(text) if not B.is_bedrock(self.server.kind) else None
        if m and m.group(1).strip(".,") != self.server.mc:      # a server added by its script: learn its version
            self.server.mc = m.group(1).strip(".,")
            try:
                S.update(self.server)
            except OSError:
                pass
            self.load_data()
            self.data_changed.emit()
        kind = classify(text)
        self.log.append((kind, text))
        self.line.emit(kind, text)
        be = B.is_bedrock(self.server.kind)
        name = joined(text, be)
        if name:
            self.notify("join", _("{0} joined the game").format(name))
        name = left(text, be)
        if name:
            self.notify("leave", _("{0} left the game").format(name))

    def _emit_state(self, st: str):
        prev, self._prev_state = self._prev_state, st
        if st == "running" or (st == "attached" and prev == "stopped"):
            self.notify("start", _("Server started"))
            self._sched_last = {}
            self._speed_off = False
        if st == "stopped" and prev != "stopped":
            if self.runner.crashed:
                self.notify("crash", _("Server crashed"), _("Exit code {0}").format(self.runner.exit_code))
            else:
                self.notify("stop", _("Server stopped"))
            self.hist.low = 0
        if st == "stopped":
            if self._restart_after_stop:
                self._restart_after_stop = False
                QTimer.singleShot(1500, self.start)
            elif self.runner.crashed and self.server.setting("restart_on_crash"):
                self.add_note(_("The server stopped unexpectedly. Restarting in 10 seconds…"))
                QTimer.singleShot(10_000, self._crash_restart)
            elif self.runner.crashed:
                self.add_note(_("The server stopped unexpectedly (exit code {0}).").format(self.runner.exit_code))
        if st == "running":
            self.last_backup = time.time()
            QTimer.singleShot(1500, lambda: self.command("list", echo=False))
        self.state.emit(st)

    def _crash_restart(self):
        if self.runner.state == "stopped":
            self.start()

    def add_note(self, text: str):
        self._emit_line("[Dashboard] " + text)
        self.note.emit(text)

    # actions
    def start(self):
        if not self.server.exists:
            self.add_note(_("The start script is missing: {0}").format(self.server.script))
            return
        if S.port_in_use(self.server):
            who = S.port_holder(self.server)
            if who and who[0] == "other":
                # another program (often a different server on the same default port): starting would fail and
                # "connecting" to it would show the wrong server, so say which program it is
                folder = str(Path(who[3]).parent) if who[3] else ""
                self.add_note(_("Port {0} is used by {1} (PID {2}){3}. Stop that program, or give this server "
                                "another port in Server management → Settings.").format(
                    S.port(self.server), who[2] or _("another program"), who[1],
                    (" — " + folder) if folder else ""))
                return
            self.add_note(_("Port {0} is in use: the server already runs (or another program uses the port). "
                            "Connecting to it instead.").format(S.port(self.server)))
            self.attach()
            return
        try:
            self.runner.start()
        except LaunchDataError:
            self.add_note(_("Could not load the launch settings. Reinstall the app to restore the "
                            "files it needs."))
            return
        except OSError as e:
            self.add_note(_("Could not start: {0}").format(e))
            return
        self._emit_line("[Dashboard] " + _("Starting {0}…").format(Path(self.server.script).name))

    def stop(self):
        self._restart_after_stop = False
        self.runner.stop()

    def restart(self):
        if self.runner.state == "attached":
            self.add_note(_("This server was started outside the app: stop it, then start it here."))
            return
        if self.runner.alive:
            self._restart_after_stop = True
            self.runner.stop()
        else:
            self.start()

    def kill(self):
        self._restart_after_stop = False
        self.runner.kill()

    def attach(self):
        self.runner.attach()
        if not self.runner.can_command and B.is_bedrock(self.server.kind):
            self.add_note(_("This server was started outside the app. Bedrock servers take commands only from "
                            "their own window: stop it there, then start it here."))
        elif not self.runner.can_command:
            self.add_note(_("Showing the log only. Turn on RCON in Settings (then restart the server) to send "
                            "commands to a server started outside the app."))

    def command(self, cmd: str, echo: bool = True):
        if not self.runner.can_command:
            self.add_note(_("The server is not running."))
            return
        if echo:
            self.log.append(("cmd", "> " + cmd))
            self.line.emit("cmd", "> " + cmd)
        run_async(lambda s: self.runner.send(cmd), lambda r: None, lambda m: self.add_note(m))

    def say(self, text: str):
        self.command("say " + text.replace("\n", " "))

    # ---- speed, history and lag
    def _hook(self, line: str) -> bool:
        """Runs on the reader thread for every console line. True = the dashboard asked for it: keep it out."""
        for q in list(self._questions):
            if not q.finished and q.re.search(line):
                q.finished = True
                q.line = line
                self._sig.answer.emit(q)
                return True
        r = perf.parse(line, self._speed_state)
        if r is not None:
            self._sig.speed.emit(r)
        if time.time() >= self._speed_quiet:
            return False
        if perf.UNKNOWN.search(line):             # this server does not know the speed command: stop asking
            self._speed_off = True
            self._speed_quiet = 0.0
            return True
        return bool(perf.ANSWER.search(line))

    def _speed(self, r: dict):
        change = self.hist.speed(r.get("tps"), r.get("mspt"))
        if change == "lag":
            msg = _("Lag: the server runs at {0:.1f} TPS (20 is full speed).").format(r["tps"])
            self.add_note(msg)
            self.notify("lag", _("Lag detected"), msg)
        elif change == "ok":
            self.add_note(_("The server is back to full speed."))

    def speed_command(self) -> str:
        if self._speed_off:
            return ""
        return perf.speed_command(self.server.kind, self.data, self.server.mc)

    def _sample(self):
        st = self.runner.stats()
        mem = st.get("rss", 0) / 1048576 if st else 0.0
        heap = st["heap"] / 1048576 if st and "heap" in st else None
        self.hist.add(perf.Sample(t=time.time(), cpu=st.get("cpu", 0.0) if st else 0.0, mem=mem, heap=heap,
                                  players=len(self.runner.players), tps=self.hist.last_tps,
                                  mspt=self.hist.last_mspt))
        self.sampled.emit()

    def _ask_speed(self):
        cmd = self.speed_command()
        if not cmd or not self.runner.can_command:
            return
        self._speed_quiet = time.time() + 4
        run_async(lambda s: self.runner.send(cmd), lambda r: None, lambda m: None)

    # ---- questions (player data)
    def ask(self, cmd: str, pattern: str, done, timeout_ms: int = 4000):
        """Send a command and hand the first answer line matching `pattern` to done(line); done(None) on
        timeout. The answer is not shown in the console."""
        if not self.runner.can_command:
            done(None)
            return
        q = _Question(pattern, done)
        self._questions.append(q)
        run_async(lambda s: self.runner.send(cmd), lambda r: None, lambda m: None)

        def expire():
            if not q.finished:
                q.finished = True
                if q in self._questions:
                    self._questions.remove(q)
                done(None)

        QTimer.singleShot(timeout_ms, expire)

    def _answered(self, q: _Question):
        if q in self._questions:
            self._questions.remove(q)
        q.done(q.line)

    # ---- Discord
    def notify(self, event: str, title: str, text: str = ""):
        url = str(self.server.setting("discord_url") or "")
        if not url or event not in (self.server.setting("discord_events") or []) or not discord.valid(url):
            return

        def done(err: str):
            if err:
                self._sig.note.emit(_("Discord notification failed: {0}").format(err))

        discord.send(url, title, text, event, self.server.name, done)

    # ---- automation
    def _tick(self):
        st = self.runner.state
        if st not in ("running", "attached"):
            return
        self._ticks += 1
        if self._ticks % 5 == 0:
            self._sample()
        if self._ticks % 10 == 3:
            self._ask_speed()
        self._run_schedule()
        mins = int(self.server.setting("auto_backup_min") or 0)
        if mins and time.time() - self.last_backup >= mins * 60:
            self.last_backup = time.time()
            self.backup(auto=True)
        when = str(self.server.setting("daily_restart") or "")
        if when and st == "running":
            now = datetime.now()
            try:
                hh, mm = (int(x) for x in when.split(":"))
            except ValueError:
                return
            target = now.replace(hour=hh, minute=mm, second=0, microsecond=0)
            left = (target - now).total_seconds()
            key = target.strftime("%Y%m%d%H%M")
            for sec, msg in ((300, _("Server restarts in 5 minutes.")), (60, _("Server restarts in 1 minute.")),
                             (10, _("Server restarts in 10 seconds."))):
                if 0 < left <= sec and (key, sec) not in self._warned:
                    self._warned.add((key, sec))
                    self.say(msg)
            if -2 < left <= 0 and (key, 0) not in self._warned:
                self._warned.add((key, 0))
                self.add_note(_("Daily restart"))
                self.notify("restart", _("Scheduled restart"), _("Daily restart"))
                self.restart()

    def _run_schedule(self):
        """Scheduled tasks: at a time of day, or every N minutes while the server runs."""
        now = time.time()
        today = datetime.now()
        for i, task in enumerate(self.server.setting("schedule") or []):
            if not task.get("on", True) or not task.get("text"):
                continue
            key = (i, task.get("text"), task.get("when"), task.get("every"))
            every = int(task.get("every") or 0)
            if every > 0:
                last = self._sched_last.setdefault(key, now)
                if now - last < every * 60:
                    continue
                self._sched_last[key] = now
            else:
                try:
                    hh, mm = (int(x) for x in str(task.get("when", "")).split(":"))
                except ValueError:
                    continue
                if (today.hour, today.minute) != (hh, mm):
                    continue
                day = today.strftime("%Y%m%d")
                if self._sched_last.get(key) == day:
                    continue
                self._sched_last[key] = day
            self.run_task(task)

    def run_task(self, task: dict):
        text = str(task.get("text", "")).strip()
        if not text or not self.runner.can_command:
            return
        if task.get("action") == "cmd":
            self.command(text.lstrip("/"), echo=True)
        else:
            self.say(text)

    def backup(self, auto: bool = False, done=lambda b: None, fail=lambda m: None):
        live = self.runner.can_command
        cmds = B.commands(self.server.kind) if B.is_bedrock(self.server.kind) else \
            {"save_hold": "save-off", "save_flush": "save-all flush", "save_resume": "save-on"}
        if B.family_of(self.server.kind) == "dragonfly":
            live = False                      # Dragonfly has no save commands: the world is copied as it is
        if live:
            for c in (cmds["save_hold"], cmds["save_flush"]):
                if c:
                    self.runner.send(c)
        self.add_note(_("Backing up the world…"))

        def work(sig):
            if live:
                time.sleep(3)                 # let the save finish
            try:
                return S.create_backup(self.server, tag="auto" if auto else "")
            finally:
                if live:
                    self.runner.send(cmds["save_resume"])

        def ok(b):
            self.add_note(_("Backup saved: {0} ({1})").format(b.path.name, S.human_size(b.size)))
            self.notify("backup", _("Backup finished"), f"{b.path.name} ({S.human_size(b.size)})")
            done(b)

        def err(m):
            self.add_note(_("Backup failed: {0}").format(m))
            fail(m)

        run_async(work, ok, err)

    def shutdown(self):
        self.timer.stop()
        if self.runner.state == "attached":
            self.runner.detach()


class _Bridge(QObject):
    line = pyqtSignal(str)
    state = pyqtSignal(str)
    data = pyqtSignal(object)
    speed = pyqtSignal(object)
    answer = pyqtSignal(object)
    note = pyqtSignal(str)


class _Question:
    """A command whose answer the dashboard reads itself (instead of showing it in the console)."""

    def __init__(self, pattern: str, done):
        self.re = re.compile(pattern)
        self.done = done
        self.line = ""
        self.finished = False
