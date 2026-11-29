"""One server's runner plus the dashboard's automation (crash restart, daily restart, backups)."""

from __future__ import annotations

import re
import time
from collections import deque
from datetime import datetime
from pathlib import Path

from PyQt6.QtCore import QObject, QTimer, pyqtSignal

from ...i18n import _
from ...core import mcdata, servers as S
from ...core.runner import Runner, classify
from ..state import run_async


VERSION_RE = re.compile(r"Starting minecraft server version (\S+)")


# Commands of the server software itself (the game's command tree does not list them).
EXTRA_COMMANDS = {
    "bukkit": ("tps", "mspt", "plugins", "version", "restart", "timings", "spark", "paper"),
    "forge": ("forge", "neoforge"),
}


BUKKIT = ("paper", "purpur", "spigot", "bukkit", "folia", "pufferfish", "leaf")


# ------------------------------------------------------------------ one server: process + log + automation
class Controller(QObject):
    line = pyqtSignal(str, str)          # kind, text
    state = pyqtSignal(str)
    note = pyqtSignal(str)               # short messages for the status line
    data_changed = pyqtSignal()          # the command/id data of this server's version arrived or changed

    def __init__(self, server: S.Server):
        super().__init__()
        self.server = server
        self.log: deque = deque(maxlen=6000)
        self.runner = Runner(server, self._on_line, self._on_state)
        self._sig = _Bridge()
        self._sig.line.connect(self._emit_line)
        self._sig.state.connect(self._emit_state)
        self._sig.data.connect(self._data_ready)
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
        self.data = mcdata.get(self.server.mc, on_ready=self._sig.data.emit)

    def _data_ready(self, d):
        if d.version == mcdata.tag(self.server.mc):
            self.data = d
            self.data_changed.emit()

    def _emit_line(self, text: str):
        m = VERSION_RE.search(text)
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

    def _emit_state(self, st: str):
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
        from ...core.ports import in_use
        if in_use(S.port(self.server)):
            self.add_note(_("Port {0} is in use: the server already runs (or another program uses the port). "
                            "Connecting to it instead.").format(S.port(self.server)))
            self.attach()
            return
        try:
            self.runner.start()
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
        if not self.runner.can_command:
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

    # automation
    def _tick(self):
        st = self.runner.state
        if st not in ("running", "attached"):
            return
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
                self.restart()

    def backup(self, auto: bool = False, done=lambda b: None, fail=lambda m: None):
        live = self.runner.can_command
        if live:
            self.runner.send("save-off")
            self.runner.send("save-all flush")
        self.add_note(_("Backing up the world…"))

        def work(sig):
            if live:
                time.sleep(3)                 # let the save finish
            try:
                return S.create_backup(self.server, tag="auto" if auto else "")
            finally:
                if live:
                    self.runner.send("save-on")

        def ok(b):
            self.add_note(_("Backup saved: {0} ({1})").format(b.path.name, S.human_size(b.size)))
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
