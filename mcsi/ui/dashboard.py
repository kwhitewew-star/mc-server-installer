"""Server dashboard: the servers you run, with console, players, quick actions, settings, backups and mods.

A server is a start script (.bat/.cmd/.sh). Started here, the script runs inside the app (its console shows
up here and commands go straight to it). Started elsewhere, the dashboard follows logs/latest.log and sends
commands over RCON.
"""

from __future__ import annotations

import html
import math
import random
import re
import time
from collections import deque
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace

from PyQt6.QtCore import QObject, QPointF, QRectF, Qt, QTime, QTimer, pyqtSignal
from PyQt6.QtGui import QColor, QFont, QGuiApplication, QPainter, QPen
from PyQt6.QtWidgets import (QCompleter, QPushButton, QDoubleSpinBox, QFileDialog, QGridLayout, QHBoxLayout,
                             QInputDialog, QLineEdit, QListWidget, QListWidgetItem, QMessageBox, QPlainTextEdit,
                             QScrollArea, QStackedWidget, QTimeEdit, QVBoxLayout, QWidget)

from ..i18n import _
from ..core import mcdata, schema, servers as S
from ..core.complete import Completer
from ..core.providers import PROVIDERS
from ..core.runner import Runner, classify
from ..core.versions import at_least, uses_snake_gamerules
from .state import local_ip, open_path, run_async
from .suggest import Suggester
from .widgets import (ACCENT, MUTED, OK, TEXT, WARN, Button, ElideLabel, Glass, Hover,
                      NoWheelCombo, NoWheelSpin, Toggle, label, wrap_label)

STATE_TEXT = {
    "stopped": (_("Stopped"), MUTED), "starting": (_("Starting…"), WARN), "running": (_("Running"), OK),
    "stopping": (_("Stopping…"), WARN), "attached": (_("Running (started outside the app)"), OK),
}
LINE_COLORS = {"error": "#fb7185", "warn": "#fbbf24", "chat": "#ffffff", "join": "#34d399", "leave": "#94a3b8",
               "info": "#b9f6e9", "cmd": "#60a5fa"}
VERSION_RE = re.compile(r"Starting minecraft server version (\S+)")
# Commands of the server software itself (the game's command tree does not list them).
EXTRA_COMMANDS = {
    "bukkit": ("tps", "mspt", "plugins", "version", "restart", "timings", "spark", "paper"),
    "forge": ("forge", "neoforge"),
}
BUKKIT = ("paper", "purpur", "spigot", "bukkit", "folia", "pufferfish", "leaf")
EFFECTS = [
    ("speed", _("Speed")), ("haste", _("Haste")), ("strength", _("Strength")), ("jump_boost", _("Jump boost")),
    ("regeneration", _("Regeneration")), ("resistance", _("Resistance")), ("fire_resistance", _("Fire resistance")),
    ("water_breathing", _("Water breathing")), ("night_vision", _("Night vision")),
    ("invisibility", _("Invisibility")), ("saturation", _("Saturation")), ("slow_falling", _("Slow falling")),
    ("health_boost", _("Health boost")), ("absorption", _("Absorption")), ("luck", _("Luck")),
    ("glowing", _("Glowing")), ("conduit_power", _("Conduit power")), ("dolphins_grace", _("Dolphin's grace")),
    ("slowness", _("Slowness")), ("weakness", _("Weakness")), ("levitation", _("Levitation")),
    ("blindness", _("Blindness")), ("darkness", _("Darkness")), ("nausea", _("Nausea")), ("poison", _("Poison")),
    ("wither", _("Wither")), ("hunger", _("Hunger")), ("mining_fatigue", _("Mining fatigue")),
    ("unluck", _("Bad luck")), ("bad_omen", _("Bad omen")), ("hero_of_the_village", _("Hero of the village")),
    ("trial_omen", _("Trial omen")), ("raid_omen", _("Raid omen")), ("wind_charged", _("Wind charged")),
    ("weaving", _("Weaving")), ("oozing", _("Oozing")), ("infested", _("Infested")),
    ("breath_of_the_nautilus", _("Breath of the nautilus")),
]
# Game rules newer than the installer's own list.
RULE_LABELS = {
    "pvp": _("PvP (players can hurt each other)"), "spawn_monsters": _("Monsters spawn"),
    "allow_entering_nether_using_portals": _("Nether portals work"),
    "command_blocks_work": _("Command blocks work"), "max_minecart_speed": _("Max minecart speed"),
    "fire_spread_radius_around_player": _("Fire spread radius around players"),
    "elytra_movement_check": _("Elytra speed check"), "player_movement_check": _("Player speed check"),
    "spawnChunkRadius": _("Spawn chunk radius"),
}
ITEMS = ["diamond", "netherite_ingot", "iron_ingot", "gold_ingot", "emerald", "golden_apple",
         "enchanted_golden_apple", "cooked_beef", "bread", "torch", "oak_log", "cobblestone", "elytra",
         "firework_rocket", "ender_pearl", "totem_of_undying", "experience_bottle", "diamond_sword",
         "diamond_pickaxe", "netherite_sword", "netherite_pickaxe", "shulker_box", "bed", "white_bed", "tnt"]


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
        from ..core.ports import in_use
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


# ------------------------------------------------------------------ small widgets
class Dot(QWidget):
    def __init__(self, color=MUTED, size=10):
        super().__init__()
        self.c = QColor(color)
        self.setFixedSize(size, size)

    def set(self, color):
        self.c = QColor(color)
        self.update()

    def paintEvent(self, e):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(self.c)
        p.drawEllipse(self.rect().adjusted(1, 1, -1, -1))


class ServerItem(QWidget):
    clicked = pyqtSignal(object)

    def __init__(self, server: S.Server):
        super().__init__()
        self.server = server
        self.selected = False
        self.hv = Hover(self)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFixedHeight(66)
        h = QHBoxLayout(self)
        h.setContentsMargins(12, 8, 12, 8)
        h.setSpacing(10)
        self.dot = Dot()
        h.addWidget(self.dot)
        v = QVBoxLayout()
        v.setSpacing(1)
        self.name = ElideLabel(server.name, "h3")
        self.name.setStyleSheet("font-size:10.5pt;")
        v.addWidget(self.name)
        prov = PROVIDERS.get(server.kind)
        sub = " · ".join(x for x in ((prov.name if prov else ""), server.mc) if x) or Path(server.script).name
        self.sub = ElideLabel(sub, "small")
        v.addWidget(self.sub)
        h.addLayout(v, 1)
        self.players = label("", "small")
        h.addWidget(self.players)

    def set_state(self, st: str, players: int = 0):
        self.dot.set(STATE_TEXT.get(st, ("", MUTED))[1])
        self.players.setText(f"👤 {players}" if st in ("running", "attached") else "")

    def mousePressEvent(self, e):
        if e.button() == Qt.MouseButton.LeftButton:
            self.clicked.emit(self)

    def enterEvent(self, e):
        self.hv.to(1)

    def leaveEvent(self, e):
        self.hv.to(0)

    def paintEvent(self, e):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        r = self.rect().adjusted(1, 1, -1, -1)
        if self.selected:
            c = QColor(ACCENT)
            c.setAlpha(40)
            p.setBrush(c)
            p.setPen(QColor(ACCENT))
        else:
            p.setBrush(QColor(255, 255, 255, int(8 + 14 * self.hv.value)))
            p.setPen(QColor(255, 255, 255, int(20 + 30 * self.hv.value)))
        p.drawRoundedRect(r, 12, 12)


class Panel(Glass):
    """The dashboard's big panels: real frosted glass over the 3D scene, or (3D off) glass with a darker
    base over the 2D backdrop so text stays easy to read."""

    def __init__(self, radius: float = 20):
        super().__init__(radius=radius, strength=12, frost=True)

    def paintEvent(self, e):
        if Glass.gl_mode:
            super().paintEvent(e)
            return
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(9, 13, 30, 165))
        p.drawRoundedRect(QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5), self.radius, self.radius)
        p.end()
        super().paintEvent(e)


def section(title: str) -> tuple[Glass, QVBoxLayout]:
    g = Glass(radius=14, strength=9, frost=False)
    v = QVBoxLayout(g)
    v.setContentsMargins(16, 12, 16, 14)
    v.setSpacing(8)
    h = label(title, "h3")
    h.setStyleSheet(f"color:{ACCENT}; font-size:10.5pt;")
    v.addWidget(h)
    return g, v


def small_btn(text: str, kind: str = "ghost") -> Button:
    b = Button(text, kind)
    b.setMinimumHeight(38)
    f = b.font()
    f.setPointSizeF(9.2)
    b.setFont(f)
    return b


def scroll(widget: QWidget) -> QScrollArea:
    sa = QScrollArea()
    sa.setWidgetResizable(True)
    sa.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
    sa.setWidget(widget)
    return sa


def needs_running(text: str = "") -> QWidget:
    b = label(text or _("Start the server (or connect with RCON) to use these."), "small", True)
    b.setStyleSheet(f"color:{MUTED}; background: rgba(251,191,36,0.10); border:1px solid rgba(251,191,36,0.30);"
                    "border-radius:10px; padding:8px 12px;")
    return b


# ------------------------------------------------------------------ tabs
class Tab(QWidget):
    def __init__(self, dash: "Dashboard"):
        super().__init__()
        self.dash = dash
        self.root = QVBoxLayout(self)
        self.root.setContentsMargins(0, 0, 0, 0)
        self.root.setSpacing(10)
        self._data_seen = None

    @property
    def data(self):
        """What this server's Minecraft version knows (commands, ids), or None before 1.13."""
        c = self.ctl
        return c.data if c else None

    def sync_data(self):
        """Rebuild the version-dependent parts when another server or newer data is shown."""
        c = self.ctl
        key = (c.server.id if c else "", id(self.data))
        if key != self._data_seen:
            self._data_seen = key
            self.apply_data(self.data)

    def apply_data(self, d):
        pass

    @property
    def ctl(self) -> Controller | None:
        return self.dash.ctl

    def show_server(self):
        """Called when the selected server changes or the tab is opened."""

    def state_changed(self, st: str):
        """Called when the selected server's state changes."""


class ConsoleTab(Tab):
    def __init__(self, dash):
        super().__init__(dash)
        bar = QHBoxLayout()
        self.filter = NoWheelCombo()
        for key, text in (("all", _("Everything")), ("problems", _("Warnings & errors")),
                          ("chat", _("Chat & joins"))):
            self.filter.addItem(text, key)
        self.filter.currentIndexChanged.connect(lambda _i: self.reload())
        bar.addWidget(self.filter)
        self.search = QLineEdit()
        self.search.setPlaceholderText(_("Search the log"))
        self.search.setMinimumWidth(150)
        self.search.textChanged.connect(lambda _t: self._search_later.start(250))
        bar.addWidget(self.search, 1)
        clear = small_btn("🗑")
        clear.setFixedWidth(44)
        clear.setToolTip(_("Clear"))
        clear.clicked.connect(self._clear)
        bar.addWidget(clear)
        self.root.addLayout(bar)
        self.view = QPlainTextEdit()
        self.view.setReadOnly(True)
        self.view.setMaximumBlockCount(6000)
        self.view.setLineWrapMode(QPlainTextEdit.LineWrapMode.WidgetWidth)
        self.root.addWidget(self.view, 1)
        row = QHBoxLayout()
        self.input = QLineEdit()
        self.input.setPlaceholderText(_("Type a command and press Enter. Tab completes it, ↑ ↓ bring back "
                                        "earlier ones"))
        self.input.returnPressed.connect(self._send)
        self.input.installEventFilter(self)
        self.completer = Completer(None)
        self.suggest = Suggester(self.input, self, lambda text: self.completer.complete(text))
        row.addWidget(self.input, 1)
        self.send_btn = small_btn(_("Send"), "primary")
        self.send_btn.clicked.connect(self._send)
        row.addWidget(self.send_btn)
        self.root.addLayout(row)
        self.hint = label("", "small", True)
        self.root.addWidget(self.hint)
        self.history: list[str] = []
        self.hpos = 0
        self._search_later = QTimer(self)
        self._search_later.setSingleShot(True)
        self._search_later.timeout.connect(self.reload)

    def eventFilter(self, obj, e):
        from PyQt6.QtCore import QEvent
        if obj is self.input and e.type() == QEvent.Type.KeyPress and self.history:
            if e.key() == Qt.Key.Key_Up:
                self.hpos = max(0, self.hpos - 1)
                self.input.setText(self.history[self.hpos])
                self.suggest.hide()
                return True
            if e.key() == Qt.Key.Key_Down:
                self.hpos = min(len(self.history), self.hpos + 1)
                self.input.setText(self.history[self.hpos] if self.hpos < len(self.history) else "")
                self.suggest.hide()
                return True
        return super().eventFilter(obj, e)

    def _send(self):
        t = self.input.text().strip()
        if not t or not self.ctl:
            return
        if not self.history or self.history[-1] != t:
            self.history.append(t)
        self.hpos = len(self.history)
        self.input.clear()
        self.suggest.hide()
        self.ctl.command(t[1:] if t.startswith("/") else t)

    def apply_data(self, d):
        c = self.ctl
        kind = (c.server.kind if c else "").lower()
        extra = EXTRA_COMMANDS["bukkit"] if kind in BUKKIT else EXTRA_COMMANDS["forge"] if "forge" in kind else ()
        self.completer = Completer(d, lambda: list(self.ctl.runner.players) if self.ctl else [], extra)
        self.suggest.note = _("commands of {0}").format(d.version) if d is not None and not d.exact else ""
        self.suggest.hide()

    def _clear(self):
        if self.ctl:
            self.ctl.log.clear()
        self.view.clear()

    def _keep(self, kind: str, text: str) -> bool:
        f = self.filter.currentData()
        if f == "problems" and kind not in ("warn", "error"):
            return False
        if f == "chat" and kind not in ("chat", "join", "leave", "cmd"):
            return False
        q = self.search.text().strip().lower()
        return not q or q in text.lower()

    @staticmethod
    def _html(kind: str, text: str) -> str:
        return f"<span style='color:{LINE_COLORS.get(kind, TEXT)}'>{html.escape(text)}</span>"

    def reload(self):
        self.view.clear()
        if not self.ctl:
            return
        lines = [self._html(k, t) for k, t in self.ctl.log if self._keep(k, t)]
        self.view.appendHtml("<br>".join(lines[-3000:]))
        self.view.verticalScrollBar().setValue(self.view.verticalScrollBar().maximum())

    def add_line(self, kind, text):
        if not self._keep(kind, text):
            return
        sb = self.view.verticalScrollBar()
        at_end = sb.value() >= sb.maximum() - 4
        self.view.appendHtml(self._html(kind, text))
        if at_end:                              # follow the log unless you scrolled up to read
            sb.setValue(sb.maximum())

    def show_server(self):
        self.sync_data()
        self.reload()
        self.state_changed(self.ctl.runner.state if self.ctl else "stopped")

    def state_changed(self, st):
        ok = bool(self.ctl and self.ctl.runner.can_command)
        self.input.setEnabled(ok)
        self.send_btn.setEnabled(ok)
        if ok:
            self.hint.setText("")
        elif st == "attached":
            self.hint.setText(_("This server was started outside the app and RCON is off, so only the log is "
                                "shown. Turn on RCON in Settings and restart the server to send commands."))
        else:
            self.hint.setText(_("Start the server to type commands."))


class NoWheelDouble(QDoubleSpinBox):
    def __init__(self):
        super().__init__()
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.lineEdit().setTextMargins(10, 0, 4, 0)

    def wheelEvent(self, e):
        if self.hasFocus():
            super().wheelEvent(e)
        else:
            e.ignore()


class ActionRow(Glass):
    """One action: what it is, the value(s) to choose, and a single button that does it."""

    def __init__(self, title: str, controls: list, button: str, run, kind: str = "primary"):
        super().__init__(radius=12, strength=9, frost=False)
        h = QHBoxLayout(self)
        h.setContentsMargins(14, 7, 10, 7)
        h.setSpacing(8)
        t = label(title, "h3")
        t.setStyleSheet("font-size:10pt;")
        t.setFixedWidth(104)
        t.setToolTip(title)
        h.addWidget(t)
        for c in controls:
            if isinstance(c, str):
                lb = label(c, "small")
                h.addWidget(lb)
            elif isinstance(c, tuple):                # (widget, stretch)
                h.addWidget(c[0], c[1])
            else:
                h.addWidget(c)
        if not any(isinstance(c, tuple) for c in controls):
            h.addStretch(1)
        self.btn = small_btn(button, kind)
        self.btn.setMinimumWidth(92)
        self.btn.clicked.connect(lambda: run())
        h.addWidget(self.btn)


def combo(items: list[tuple[str, str]], width: int = 150) -> NoWheelCombo:
    c = NoWheelCombo()
    for key, text in items:
        c.addItem(text, key)
    c.setFixedWidth(width)
    return c


def spin(lo: int, hi: int, val: int, width: int = 86, step: int = 1, suffix: str = "") -> NoWheelSpin:
    s = NoWheelSpin()
    s.setRange(lo, hi)
    s.setSingleStep(step)
    s.setValue(val)
    s.setFixedWidth(width)
    if suffix:
        s.setSuffix(suffix)
    return s


ATTRIBUTES = [  # key, label, default, min, max, step, decimals
    ("max_health", _("Max health (20 = 10 hearts)"), 20.0, 1.0, 1024.0, 2.0, 0),
    ("movement_speed", _("Walking speed (0.1 = normal)"), 0.1, 0.0, 1024.0, 0.05, 2),
    ("attack_damage", _("Attack damage (1 = normal)"), 1.0, 0.0, 2048.0, 1.0, 1),
    ("scale", _("Body size (1 = normal)"), 1.0, 0.06, 16.0, 0.25, 2),
    ("jump_strength", _("Jump strength (0.42 = normal)"), 0.42, 0.0, 32.0, 0.1, 2),
    ("gravity", _("Gravity (0.08 = normal)"), 0.08, -1.0, 1.0, 0.01, 3),
    ("step_height", _("Step height (0.6 = normal)"), 0.6, 0.0, 10.0, 0.5, 1),
    ("block_interaction_range", _("Block reach (4.5 = normal)"), 4.5, 0.0, 64.0, 0.5, 1),
    ("entity_interaction_range", _("Attack reach (3 = normal)"), 3.0, 0.0, 64.0, 0.5, 1),
    ("armor", _("Armor (0 = none)"), 0.0, 0.0, 30.0, 1.0, 0),
    ("attack_speed", _("Attack speed (4 = normal)"), 4.0, 0.0, 1024.0, 0.5, 1),
    ("knockback_resistance", _("Knockback resistance (0 – 1)"), 0.0, 0.0, 1.0, 0.1, 1),
    ("safe_fall_distance", _("Safe fall height (3 = normal)"), 3.0, -1024.0, 1024.0, 1.0, 0),
    ("luck", _("Luck (0 = normal)"), 0.0, -1024.0, 1024.0, 1.0, 0),
]
# The value the game starts with, for attributes shown without a label of their own.
ATTR_DEFAULTS = {"armor_toughness": 0.0, "fall_damage_multiplier": 1.0, "mining_efficiency": 0.0,
                 "block_break_speed": 1.0, "flying_speed": 0.02, "follow_range": 32.0, "max_absorption": 0.0,
                 "oxygen_bonus": 0.0, "sneaking_speed": 0.3, "water_movement_efficiency": 0.0,
                 "movement_efficiency": 0.0, "burning_time": 1.0, "explosion_knockback_resistance": 0.0,
                 "sweeping_damage_ratio": 0.0, "submerged_mining_speed": 0.2, "attack_knockback": 0.0,
                 "camera_distance": 4.0, "tempt_range": 10.0}


def pretty(ident: str) -> str:
    """max_health -> Max health (for ids that have no translated name here)."""
    return ident.split(".")[-1].replace("_", " ").capitalize()


def attribute_list(d) -> list:
    """Every attribute of that version: (id as the game spells it, label, default, min, max, step, decimals)."""
    known = {a[0]: a for a in ATTRIBUTES}
    ids = d.ids("attribute") if d is not None else []
    if not ids:
        return list(ATTRIBUTES[:4])
    by_base = {i.split(".")[-1]: i for i in ids}
    out = [(by_base[k],) + a[1:] for k, a in known.items() if k in by_base]
    for base, full in sorted(by_base.items()):
        if base not in known:
            out.append((full, pretty(base), ATTR_DEFAULTS.get(base, 1.0), -1024.0, 1_000_000.0, 0.1, 3))
    return out


def effect_list(d) -> list:
    """Every effect of that version; the common ones first, with their translated names."""
    ids = d.ids("mob_effect") if d is not None else []
    if not ids:
        return list(EFFECTS)
    out = [(k, t) for k, t in EFFECTS if k in ids]
    known = {k for k, _t in out}
    return out + [(i, pretty(i)) for i in sorted(ids) if i not in known and not i.startswith("instant_")]


class PlayersTab(Tab):
    """Pick who (one player or everyone), then set a value and press the one button on that line."""

    def __init__(self, dash):
        super().__init__(dash)
        top = QHBoxLayout()
        top.setSpacing(10)
        t = label(_("Target"), "h3")
        t.setStyleSheet(f"color:{ACCENT}; font-size:10.5pt;")
        top.addWidget(t)
        self.who = NoWheelCombo()
        self.who.setEditable(True)
        self.who.setInsertPolicy(NoWheelCombo.InsertPolicy.NoInsert)
        self.who.setMinimumWidth(220)
        self.who.lineEdit().setPlaceholderText(_("Player name"))
        self.who.setToolTip(_("Choose who is online, everyone, or type the name of someone who is offline."))
        self.who.currentTextChanged.connect(lambda _t: self._show_target())
        top.addWidget(self.who)
        self.to = label("", "small")
        top.addWidget(self.to, 1)
        self.root.addLayout(top)
        self.banner = needs_running()
        self.root.addWidget(self.banner)
        page = QWidget()
        v = QVBoxLayout(page)
        v.setContentsMargins(0, 0, 8, 0)
        v.setSpacing(6)
        self.rows: list[ActionRow] = []
        self.single: list[ActionRow] = []        # rows that need one named player

        def add(row, single=False):
            v.addWidget(row)
            self.rows.append(row)
            if single:
                self.single.append(row)

        self.mode = combo([("survival", _("Survival")), ("creative", _("Creative")), ("adventure", _("Adventure")),
                           ("spectator", _("Spectator"))])
        add(ActionRow(_("Game mode"), [self.mode], _("Apply"),
                      lambda: self._cmd(f"gamemode {self.mode.currentData()} {{t}}")))
        self.hearts = spin(2, 10, 10, step=2, suffix=" ♥")
        add(ActionRow(_("Heal"), [self.hearts, _("hearts")], _("Apply"), self._heal))
        self.food = spin(1, 10, 10, suffix=" 🍗")
        add(ActionRow(_("Feed"), [self.food, _("hunger bars")], _("Apply"),
                      lambda: self._cmd(f"effect give {{t}} minecraft:saturation 1 {self.food.value() * 2 - 1} true")))
        self.xp = spin(-10000, 100000, 10, 96)
        self.xp_unit = combo([("levels", _("levels")), ("points", _("points"))], 110)
        add(ActionRow(_("Experience"), [self.xp, self.xp_unit], _("Give"),
                      lambda: self._cmd(f"xp add {{t}} {self.xp.value()} {self.xp_unit.currentData()}")))
        self.effect = combo(EFFECTS, 150)
        self.secs = spin(0, 1_000_000, 300, 88, 30)
        self.secs.setSpecialValueText(_("Forever"))
        self.amp = spin(1, 10, 1, 66)
        add(ActionRow(_("Give effect"), [self.effect, self.secs, _("s"), _("Lv"), self.amp], _("Give"),
                      self._give_effect))
        self.clear = combo([("", _("All effects"))] + EFFECTS, 150)
        add(ActionRow(_("Remove effect"), [self.clear], _("Apply"), self._clear_effect))
        self.item = QLineEdit()
        self.item.setPlaceholderText(_("Item id, e.g. diamond"))
        self._item_completer(ITEMS)
        self.count = spin(1, 6400, 1, 84)
        add(ActionRow(_("Give item"), [(self.item, 1), "×", self.count], _("Give"), self._give_item))
        self.attrs = list(ATTRIBUTES[:4])
        self.attr = combo([(a[0], a[1]) for a in self.attrs], 230)
        self.attr.setMaxVisibleItems(14)
        self.attr_val = NoWheelDouble()
        self.attr_val.setFixedWidth(96)
        self.attr.currentIndexChanged.connect(lambda _i: self._attr_default())
        self._attr_default()
        self.attr_reset = small_btn("↺")
        self.attr_reset.setFixedWidth(44)
        self.attr_reset.setToolTip(_("Back to the normal value"))
        self.attr_reset.clicked.connect(self._reset_attr)
        self.attr_row = ActionRow(_("Attribute"), [self.attr, self.attr_val, self.attr_reset], _("Set"),
                                  self._set_attr)
        add(self.attr_row)
        self.op = combo([("op", _("Make operator (OP)")), ("deop", _("Remove operator"))], 230)
        add(ActionRow(_("Permission"), [self.op], _("Apply"),
                      lambda: self._cmd(f"{self.op.currentData()} {{t}}")), single=True)
        self.punish = combo([("kick", _("Kick")), ("ban", _("Ban")), ("pardon", _("Unban"))], 110)
        self.reason = QLineEdit()
        self.reason.setPlaceholderText(_("Reason (optional)"))
        add(ActionRow(_("Kick · ban"), [self.punish, (self.reason, 1)], _("Apply"), self._punish, "danger"),
            single=True)
        v.addStretch(1)
        self.root.addWidget(scroll(page), 1)

    # ---- who ----
    def target(self) -> str:
        text = self.who.currentText().strip()
        i = self.who.findText(text)
        if i >= 0:
            return self.who.itemData(i)
        return text or "@a"

    def _show_target(self):
        t = self.target()
        self.to.setText(_("Everything below goes to everyone who is online.") if t == "@a" else "")
        live = bool(self.ctl and self.ctl.runner.can_command)
        for r in self.rows:
            r.btn.setEnabled(live and not (t == "@a" and r in self.single))
        if hasattr(self, "attr_reset"):
            self.attr_reset.setEnabled(live)

    def refresh_online(self):
        cur = self.who.currentText()
        self.who.blockSignals(True)
        self.who.clear()
        self.who.addItem("👥  " + _("Everyone"), "@a")
        for n in (self.ctl.runner.players if self.ctl else []):
            self.who.addItem(n, n)
        i = self.who.findText(cur)
        if i >= 0:
            self.who.setCurrentIndex(i)
        elif cur and not cur.startswith("👥"):
            self.who.setEditText(cur)
        else:
            self.who.setCurrentIndex(0)
        self.who.blockSignals(False)
        self._show_target()

    # ---- actions ----
    def _cmd(self, template: str):
        if self.ctl:
            self.ctl.command(template.format(t=self.target()))

    def _heal(self):
        # instant_health heals 2 hearts per tick at level 1 (its duration counts ticks, not seconds)
        self._cmd(f"effect give {{t}} minecraft:instant_health {max(1, round(self.hearts.value() / 2))} 0 true")

    def _give_effect(self):
        sec = self.secs.value()
        mc, d = (self.ctl.server.mc if self.ctl else ""), self.data
        if d is not None and d.exact:
            ok = d.has("effect", "give", "targets", "effect", "infinite")
        else:
            ok = not mc or at_least(mc, 1, 19, 4)
        forever = "infinite" if ok else "1000000"
        self._cmd(f"effect give {{t}} minecraft:{self.effect.currentData()} {forever if sec == 0 else sec} "
                  f"{self.amp.value() - 1}")

    def _clear_effect(self):
        e = self.clear.currentData()
        self._cmd("effect clear {t}" + (f" minecraft:{e}" if e else ""))

    def _give_item(self):
        it = self.item.text().strip().lower().replace(" ", "_")
        if it:
            self._cmd(f"give {{t}} {it if ':' in it else 'minecraft:' + it} {self.count.value()}")

    def _item_completer(self, items):
        ic = QCompleter(list(items), self)
        ic.setCaseSensitivity(Qt.CaseSensitivity.CaseInsensitive)
        ic.setFilterMode(Qt.MatchFlag.MatchContains)
        ic.setMaxVisibleItems(12)
        self.item.setCompleter(ic)

    def apply_data(self, d):
        """Fill the lists with what this server's version really has (all effects, attributes, items)."""
        def refill(box, items):
            cur = box.currentData()
            box.blockSignals(True)
            box.clear()
            for key, text in items:
                box.addItem(text, key)
            box.setCurrentIndex(max(0, box.findData(cur)))
            box.blockSignals(False)

        effects = effect_list(d)
        refill(self.effect, effects)
        refill(self.clear, [("", _("All effects"))] + effects)
        self.attrs = attribute_list(d)
        cur = (self.attr.currentData() or "").split(".")[-1]
        self.attr.blockSignals(True)
        self.attr.clear()
        for a in self.attrs:
            self.attr.addItem(a[1], a[0])
        i = next((n for n, a in enumerate(self.attrs) if a[0].split(".")[-1] == cur), 0)
        self.attr.setCurrentIndex(i)
        self.attr.blockSignals(False)
        self._attr_default()
        self.attr_row.setVisible(d is None or d.has("attribute"))        # the command exists since 1.16
        self._item_completer(d.ids("item") if d is not None and d.ids("item") else ITEMS)

    def _attr(self):
        return self.attrs[max(0, min(self.attr.currentIndex(), len(self.attrs) - 1))]

    def _attr_default(self):
        a = self._attr()
        self.attr_val.setDecimals(a[6])
        self.attr_val.setRange(a[3], a[4])
        self.attr_val.setSingleStep(a[5])
        self.attr_val.setValue(a[2])
        self.attr.setToolTip(a[0])

    def _attr_name(self) -> str:
        """The id as this version spells it (generic.max_health before 1.21.2, max_health after)."""
        a, d = self._attr(), self.data
        if d is not None and d.ids("attribute"):
            return a[0]
        mc = self.ctl.server.mc if self.ctl else ""
        return a[0] if (not mc or at_least(mc, 1, 21, 2)) else "generic." + a[0]

    def _attr_run(self, action: str):
        t = self.target()
        one = f"attribute {'@s' if t == '@a' else t} minecraft:{self._attr_name()} base {action}"
        if self.ctl:                                    # /attribute takes one player: run it as each of them
            self.ctl.command(f"execute as @a run {one}" if t == "@a" else one)

    def _set_attr(self):
        self._attr_run(f"set {self.attr_val.value():.{self._attr()[6]}f}")

    def _reset_attr(self):
        a, d = self._attr(), self.data
        self.attr_val.setValue(a[2])
        if d is not None and d.has("attribute", "target", "attribute", "base", "reset"):
            self._attr_run("reset")                     # the game's own default (1.21.5+)
        else:
            self._attr_run(f"set {a[2]:.{a[6]}f}")

    def _punish(self):
        what, why = self.punish.currentData(), self.reason.text().strip()
        self._cmd(f"{what} {{t}}" + (f" {why}" if why and what != "pardon" else ""))

    def show_server(self):
        self.sync_data()
        self.refresh_online()

    def state_changed(self, st):
        self.banner.setVisible(not (self.ctl and self.ctl.runner.can_command))
        self._show_target()


class ListsTab(Tab):
    """OP, whitelist and ban lists (edited with commands while running, in the files while stopped)."""

    def __init__(self, dash):
        super().__init__(dash)
        top = QHBoxLayout()
        self.kind = combo([("ops", _("Operators (OP)")), ("whitelist", _("Whitelist")),
                           ("bans", _("Banned players")), ("ipbans", _("Banned IPs"))], 220)
        self.kind.currentIndexChanged.connect(lambda _i: self.refresh_lists())
        top.addWidget(self.kind)
        top.addStretch(1)
        top.addWidget(label(_("Whitelist on"), "small"))
        self.wl_toggle = Toggle(False)
        self.wl_toggle.clicked.connect(self._whitelist_onoff)
        top.addWidget(self.wl_toggle)
        self.root.addLayout(top)
        self.entries = QListWidget()
        self.root.addWidget(self.entries, 1)
        row = QHBoxLayout()
        self.entry = QLineEdit()
        self.entry.setPlaceholderText(_("Player name (IP address for IP bans)"))
        self.entry.returnPressed.connect(lambda: self._edit(True))
        row.addWidget(self.entry, 1)
        add = small_btn(_("Add"), "primary")
        add.clicked.connect(lambda: self._edit(True))
        rem = small_btn(_("Remove selected"))
        rem.clicked.connect(lambda: self._edit(False))
        row.addWidget(add)
        row.addWidget(rem)
        self.root.addLayout(row)
        self.list_hint = label("", "small", True)
        self.root.addWidget(self.list_hint)

    @property
    def which(self) -> str:
        return self.kind.currentData()

    def refresh_lists(self):
        self.entries.clear()
        if not self.ctl:
            return
        for e in S.read_list(self.ctl.server, self.which):
            text = e.get("ip") if self.which == "ipbans" else e.get("name", "?")
            extra = e.get("reason", "") if self.which in ("bans", "ipbans") else ""
            it = QListWidgetItem(f"{text}" + (f"   —  {extra}" if extra else ""))
            it.setData(Qt.ItemDataRole.UserRole, text)
            self.entries.addItem(it)
        p = S.properties(self.ctl.server)
        self.wl_toggle.setChecked(p.get("white-list", "false").lower() == "true")

    def _edit(self, add: bool):
        c = self.ctl
        if not c:
            return
        if add:
            name = self.entry.text().strip()
        else:
            it = self.entries.currentItem()
            name = it.data(Qt.ItemDataRole.UserRole) if it else ""
        if not name:
            return
        cmds = {("ops", True): "op {n}", ("ops", False): "deop {n}",
                ("whitelist", True): "whitelist add {n}", ("whitelist", False): "whitelist remove {n}",
                ("bans", True): "ban {n}", ("bans", False): "pardon {n}",
                ("ipbans", True): "ban-ip {n}", ("ipbans", False): "pardon-ip {n}"}
        if c.runner.can_command:
            c.command(cmds[(self.which, add)].format(n=name))
            QTimer.singleShot(1200, self.refresh_lists)
        else:
            which = self.which
            self.list_hint.setText(_("Saving…"))

            def ok(_r):
                self.list_hint.setText(_("Saved. The server reads these lists when it starts."))
                self.refresh_lists()
            run_async(lambda s: S.edit_list(c.server, which, name, add), ok,
                      lambda m: self.list_hint.setText(_("Could not change the list: {0}").format(m)))
        self.entry.clear()

    def _whitelist_onoff(self):
        c = self.ctl
        if not c:
            return
        on = self.wl_toggle.isChecked()
        try:
            S.set_properties(c.server, {"white-list": on})
        except OSError as e:
            self.list_hint.setText(_("Could not save server.properties: {0}").format(e))
            self.wl_toggle.setChecked(not on)
            return
        if c.runner.can_command:
            c.command("whitelist on" if on else "whitelist off")

    def show_server(self):
        self.refresh_lists()
        self.state_changed(self.ctl.runner.state if self.ctl else "stopped")

    def state_changed(self, st):
        ok = bool(self.ctl and self.ctl.runner.can_command)
        self.list_hint.setText("" if ok else _("The server is stopped: changes are written to the list files "
                                               "and used at the next start."))


class QuickTab(Tab):
    """The world: time, weather, difficulty, announcements and game rules."""

    RULES_EXTRA = ("doFireTick", "fallDamage", "doTileDrops", "doMobLoot", "doPatrolSpawning", "doTraderSpawning",
                   "disableRaids", "doLimitedCrafting", "reducedDebugInfo", "spawnRadius")

    def __init__(self, dash):
        super().__init__(dash)
        inner = QWidget()
        v = QVBoxLayout(inner)
        v.setContentsMargins(0, 0, 8, 0)
        v.setSpacing(6)
        self.banner = needs_running()
        v.addWidget(self.banner)
        self.live: list[QWidget] = []

        def add(row):
            v.addWidget(row)
            self.live.append(row.btn)

        self.time = combo([("day", _("☀ Morning")), ("noon", _("🌞 Noon")), ("12000", _("🌇 Sunset")),
                           ("night", _("🌙 Night")), ("midnight", _("🌑 Midnight"))], 190)
        add(ActionRow(_("Time"), [self.time], _("Apply"), lambda: self._cmd(f"time set {self.time.currentData()}")))
        self.weather = combo([("clear", _("☀ Clear sky")), ("rain", _("🌧 Rain")), ("thunder", _("⛈ Thunder"))], 190)
        add(ActionRow(_("Weather"), [self.weather], _("Apply"),
                      lambda: self._cmd(f"weather {self.weather.currentData()}")))
        self.diff = combo([("peaceful", _("Peaceful")), ("easy", _("Easy")), ("normal", _("Normal")),
                           ("hard", _("Hard"))], 190)
        add(ActionRow(_("Difficulty"), [self.diff], _("Apply"),
                      lambda: self._cmd(f"difficulty {self.diff.currentData()}")))
        self.msg = QLineEdit()
        self.msg.setPlaceholderText(_("Announcement to everyone"))
        self.msg.returnPressed.connect(self._announce)
        add(ActionRow(_("Announce"), [(self.msg, 1)], _("Send"), self._announce))
        self.task = combo([("save-all", _("Save the world")), ("kill @e[type=item]", _("Remove dropped items")),
                           ("whitelist reload", _("Reload whitelist"))], 230)
        add(ActionRow(_("Server task"), [self.task], _("Run"), lambda: self._cmd(self.task.currentData())))

        g, gv = section(_("Game rules"))
        head = QHBoxLayout()
        head.addWidget(label(_("Changes apply right away. Current values are read from the server when you open "
                               "this tab."), "small", True), 1)
        self.rule_find = QLineEdit()
        self.rule_find.setPlaceholderText(_("Search game rules"))
        self.rule_find.setFixedWidth(200)
        self.rule_find.textChanged.connect(lambda _t: self._lay_rules())
        head.addWidget(self.rule_find)
        gv.addLayout(head)
        self.grid = QGridLayout()
        self.grid.setHorizontalSpacing(18)
        self.grid.setVerticalSpacing(6)
        self.rules: list[dict] = []
        gv.addLayout(self.grid)
        v.addSpacing(6)
        v.addWidget(g)
        v.addStretch(1)
        self.root.addWidget(scroll(inner), 1)
        self._queried = None
        self._build_rules(None)

    def _cmd(self, cmd: str):
        if self.ctl:
            self.ctl.command(cmd)

    def _announce(self):
        t = self.msg.text().strip()
        if t and self.ctl:
            self.ctl.say(t)
            self.msg.clear()

    # ---- game rules: every rule the server's version has, under the name that version uses
    def _rule_list(self, d) -> list[dict]:
        fav = lambda sp: sp.level == "b" or sp.rule_old in self.RULES_EXTRA      # noqa: E731
        node = d.node("gamerule") if d is not None else None
        if not node or not node.get("children"):
            c = self.ctl
            snake = uses_snake_gamerules(c.server.mc) if c and c.server.mc else False
            out = []
            for sp in schema.RULES:
                if fav(sp):
                    name = (sp.rule_new if snake else sp.rule_old) or sp.rule_old or sp.rule_new
                    out.append({"name": name, "spec": sp, "bool": sp.type == "bool", "min": sp.min, "max": sp.max,
                                "inv": sp.invert_old and name == sp.rule_old and name != sp.rule_new})
            return out
        by_name = {}
        for sp in schema.RULES:
            for nm in (sp.rule_old, sp.rule_new):
                if nm:
                    by_name[nm] = sp
        first, known, other = [], [], []
        for name, child in node["children"].items():
            if ":" in name:                                 # 26.x also lists each rule as minecraft:<name>
                continue
            val = next(iter(child.get("children", {}).values()), {})
            pr = val.get("properties") or {}
            sp = by_name.get(name)
            r = {"name": name, "spec": sp, "bool": val.get("parser") == "brigadier:bool",
                 "min": int(pr.get("min", -2_147_483_648)), "max": int(pr.get("max", 2_147_483_647)),
                 "inv": bool(sp and sp.invert_old and name == sp.rule_old and name != sp.rule_new)}
            (first if sp and fav(sp) else known if sp else other).append(r)
        order = {id(sp): i for i, sp in enumerate(schema.RULES)}
        first.sort(key=lambda r: order[id(r["spec"])])
        known.sort(key=lambda r: order[id(r["spec"])])
        other.sort(key=lambda r: r["name"])
        return first + known + other

    def _build_rules(self, d):
        for r in self.rules:
            self.live.remove(r["w"])
            r["box"].setParent(None)
            r["box"].deleteLater()
        self.rules = self._rule_list(d)
        for r in self.rules:
            sp = r["spec"]
            title = sp.label if sp else RULE_LABELS.get(r["name"]) or pretty(
                re.sub(r"(?<=[a-z])(?=[A-Z])", "_", r["name"]).lower())
            cell = QHBoxLayout()
            cell.setContentsMargins(0, 0, 0, 0)
            lab = ElideLabel(title, "")
            lab.setToolTip("\n".join(x for x in (r["name"], sp.desc if sp else "") if x))
            cell.addWidget(lab, 1)
            if r["bool"]:
                w = Toggle(bool(sp.default) if sp and isinstance(sp.default, bool) else False)
                w.clicked.connect(lambda _c=False, rr=r, ww=w: self._set_rule(rr, ww.isChecked()))
            else:
                w = spin(max(r["min"], -1_000_000_000), min(r["max"], 1_000_000_000),
                         int(sp.default) if sp and not isinstance(sp.default, bool) else 0, 100)
                w.editingFinished.connect(lambda rr=r, ww=w: self._set_rule(rr, ww.value()))
            cell.addWidget(w)
            box = QWidget()
            box.setLayout(cell)
            r.update(w=w, box=box, hay=f"{title} {r['name']} {sp.desc if sp else ''}".lower())
            self.live.append(w)
        self._lay_rules()
        self.state_changed(self.ctl.runner.state if self.ctl else "stopped")

    def _lay_rules(self):
        q = self.rule_find.text().strip().lower()
        n = 0
        for r in self.rules:
            self.grid.removeWidget(r["box"])
            show = not q or q in r["hay"]
            r["box"].setVisible(show)
            if show:
                self.grid.addWidget(r["box"], n // 2, n % 2)
                n += 1

    def apply_data(self, d):
        self._build_rules(d)
        self._queried = None

    def _set_rule(self, r, val):
        if not self.ctl:
            return
        if isinstance(val, bool):
            val = "true" if (val != r["inv"]) else "false"
        self.ctl.command(f"gamerule {r['name']} {val}")

    def show_server(self):
        c = self.ctl
        self.sync_data()
        self.state_changed(c.runner.state if c else "stopped")
        if not c:
            return
        d = S.properties(c.server).get("difficulty", "")
        if self.diff.findData(d) >= 0:
            self.diff.setCurrentIndex(self.diff.findData(d))
        if c.runner.can_command and self._queried != (c.server.id, c.runner.started_at):
            self._queried = (c.server.id, c.runner.started_at)
            c.runner.quiet_rules_until = time.time() + 5
            for r in self.rules:
                c.runner.send(f"gamerule {r['name']}")
            QTimer.singleShot(1500, self._read_rules)
            QTimer.singleShot(4000, self._read_rules)

    def _read_rules(self):
        c = self.ctl
        if not c:
            return
        for r in self.rules:
            val = c.runner.rule(r["name"])
            if val is None:
                continue
            w = r["w"]
            w.blockSignals(True)
            if isinstance(w, Toggle):
                w.setChecked((val.lower() == "true") != r["inv"])
            else:
                try:
                    w.setValue(int(val))
                except ValueError:
                    pass
            w.blockSignals(False)

    def state_changed(self, st):
        ok = bool(self.ctl and self.ctl.runner.can_command)
        self.banner.setVisible(not ok)
        for w in self.live:
            w.setEnabled(ok)


# "Defaults" leaves these alone: resetting them would cut the connection or switch to another world.
KEEP_ON_RESET = {"server-port", "server-ip", "level-name", "level-seed", "level-type", "generator-settings",
                 "enable-rcon", "rcon.port", "rcon.password", "query.port", "motd"}


class SettingsTab(Tab):
    def __init__(self, dash):
        super().__init__(dash)
        self.panel = None
        r = QHBoxLayout()
        r.setSpacing(8)
        r.addWidget(label(_("Name"), "small"))
        self.name = QLineEdit()
        self.name.setMinimumWidth(120)
        r.addWidget(self.name, 1)
        r.addWidget(label(_("Memory (GB)"), "small"))
        self.ram = spin(1, 256, 4, 80)
        r.addWidget(self.ram)
        self.root.addLayout(r)
        r = QHBoxLayout()
        r.setSpacing(8)
        self.saved = label("", "small", True)
        self.saved.setStyleSheet(f"color:{ACCENT};")
        r.addWidget(self.saved, 1)
        self.rcon_lbl = label("", "small")
        self.rcon_lbl.hide()
        self.rcon_btn = small_btn(_("Turn on RCON"))
        self.rcon_btn.setToolTip(_("RCON is off: commands only work when the server is started from the dashboard."))
        self.rcon_btn.clicked.connect(self._rcon_on)
        r.addWidget(self.rcon_btn)
        save = small_btn(_("Save settings"), "primary")
        save.clicked.connect(self._save)
        r.addWidget(save)
        self.root.addLayout(r)
        self.holder = QVBoxLayout()
        self.root.addLayout(self.holder, 1)
        self.loaded: dict = {}

    def show_server(self):
        c = self.ctl
        if not c:
            return
        s = c.server
        self.name.setText(s.name)
        self.ram.setValue(S.get_ram(s) or 4)
        self._ram0 = self.ram.value()
        on, rport, pw = S.rcon_settings(s)
        self.rcon_lbl.setText(_("RCON is on (port {0}): the dashboard can send commands even when the server "
                                "was started outside the app.").format(rport) if on and pw else
                              _("RCON is off: commands only work when the server is started from the dashboard."))
        self.rcon_btn.setVisible(not (on and pw))
        raw = S.properties(s)
        from ..core.props import typed
        specs = list(schema.PROPS)
        known = {sp.key for sp in specs}
        other = _("Other (not known to this app)")
        for key, text in raw.items():                      # keys added by mods or newer versions: keep them editable
            if key in known:
                continue
            low = text.strip().lower()
            if low in ("true", "false"):
                specs.append(schema.S(key, key, "bool", low == "true", other, level="b"))
            else:
                specs.append(schema.S(key, key, "str", text, other, level="b"))
        vals = {}
        for sp in specs:
            vals[sp.key] = typed(raw[sp.key], sp.default) if sp.key in raw and sp.key in known else sp.default
        self.loaded = dict(vals)
        if self.panel is not None:
            self.panel.setParent(None)
            self.panel.deleteLater()
        from .pages_config import SettingsPanel
        tab = self

        class Panel(SettingsPanel):
            exclude: set = set()
            by_key = {sp.key: sp for sp in specs}

            def set(self, key, val):                       # the base class only knows the app's own settings
                self.st.values[key] = val
                self.rows[key].dot.setVisible(val != self.by_key[key].default)
                self._count()

            def reset(self):
                for sp in self.specs:
                    if sp.key not in KEEP_ON_RESET and sp.group != other:
                        self.st.values[sp.key] = sp.default
                self.load_values()
                self._count()
                tab.saved.setText(_("Default values filled in (port, world and RCON are kept). Press “Save "
                                    "settings” to apply them."))

        st = SimpleNamespace(values=vals, mode="detailed")
        self.panel = Panel(st, specs)
        self.panel.root.setContentsMargins(0, 0, 0, 0)
        self.panel.root.setSpacing(8)
        for ed in self.panel.editors.values():             # a narrower column than in the installer
            if ed.maximumWidth() >= 200 and ed.maximumWidth() < 1000:
                ed.setFixedWidth(ed.maximumWidth() - 60)
        for chip in self.panel.group_btns.buttons():       # search + "show all" are enough here
            chip.hide()
        self.panel.enter()
        self.holder.addWidget(self.panel, 1)
        self.saved.setText("")

    def _save(self):
        c = self.ctl
        if not c or self.panel is None:
            return
        vals = self.panel.st.values
        changes = {k: v for k, v in vals.items() if self.loaded.get(k) != v}
        try:
            if changes:
                S.set_properties(c.server, changes)
        except OSError as e:
            self.saved.setText(_("Could not save server.properties: {0}").format(e))
            return
        msgs = []
        name = self.name.text().strip()
        if name and name != c.server.name:
            c.server.name = name
            S.update(c.server)
            self.dash.refresh_list()
        if self.ram.value() != self._ram0:
            try:
                S.set_ram(c.server, self.ram.value())
            except OSError as e:
                self.saved.setText(str(e))
                return
            self._ram0 = self.ram.value()
            msgs.append(_("memory"))
        self.loaded = dict(vals)
        self.dash.cubes.configure(c)
        n = len(changes)
        live = c.runner.alive
        self.saved.setText(_("Saved {0} changes{1}.").format(n, (" + " + ", ".join(msgs)) if msgs else "") +
                           (" " + _("Restart the server to apply them.") if live and (n or msgs) else ""))

    def _rcon_on(self):
        c = self.ctl
        if not c:
            return
        try:
            rport, _pw = S.enable_rcon(c.server)
        except OSError as e:
            self.saved.setText(_("Could not save server.properties: {0}").format(e))
            return
        self.show_server()
        self.saved.setText(_("RCON turned on (port {0}). Restart the server to apply it.").format(rport))


class BackupTab(Tab):
    def __init__(self, dash):
        super().__init__(dash)
        bar = QHBoxLayout()
        self.now = small_btn(_("Back up now"), "primary")
        self.now.clicked.connect(self._backup)
        bar.addWidget(self.now)
        openb = small_btn(_("Open backups folder"))
        openb.clicked.connect(self._open)
        bar.addWidget(openb)
        bar.addStretch(1)
        self.status = label("", "small")
        bar.addWidget(self.status)
        self.root.addLayout(bar)
        self.list = QListWidget()
        self.root.addWidget(self.list, 1)
        row = QHBoxLayout()
        self.restore = small_btn(_("Restore selected"))
        self.restore.clicked.connect(self._restore)
        self.delete = small_btn(_("Delete selected"), "danger")
        self.delete.clicked.connect(self._delete)
        row.addWidget(self.restore)
        row.addWidget(self.delete)
        row.addStretch(1)
        self.root.addLayout(row)
        self.root.addWidget(label(_("Backups are zip files of the world folders. While the server runs, saving is "
                                    "paused during the backup so the files are consistent. Restoring needs the "
                                    "server stopped; the current world is backed up first."), "small", True))

    def _open(self):
        c = self.ctl
        if c:
            d = S.backup_dir(c.server)
            d.mkdir(exist_ok=True)
            open_path(str(d))

    def show_server(self):
        self.list.clear()
        c = self.ctl
        if not c:
            return
        for b in S.list_backups(c.server):
            it = QListWidgetItem(f"{b.label}     {S.human_size(b.size)}     {b.path.name}")
            it.setData(Qt.ItemDataRole.UserRole, b)
            self.list.addItem(it)
        if not self.list.count():
            self.list.addItem(_("No backups yet."))
        self.state_changed(c.runner.state)

    def _backup(self):
        c = self.ctl
        if not c:
            return
        self.now.setEnabled(False)
        self.status.setText(_("Backing up…"))

        def done(b):
            self.now.setEnabled(True)
            self.status.setText(_("Saved {0}").format(b.path.name))
            self.show_server()

        def fail(m):
            self.now.setEnabled(True)
            self.status.setText(m)
        c.backup(done=done, fail=fail)

    def _selected(self):
        it = self.list.currentItem()
        return it.data(Qt.ItemDataRole.UserRole) if it else None

    def _restore(self):
        c, b = self.ctl, self._selected()
        if not c or not b:
            return
        if c.runner.alive:
            QMessageBox.information(self, _("Restore"), _("Stop the server first."))
            return
        if QMessageBox.question(self, _("Restore"), _("Replace the world with the backup from {0}?\nThe current "
                                                      "world is backed up first.").format(b.label)) != \
                QMessageBox.StandardButton.Yes:
            return
        self.status.setText(_("Restoring…"))
        run_async(lambda s: S.restore_backup(c.server, b),
                  lambda r: (self.status.setText(_("Restored {0}").format(b.label)), self.show_server()),
                  lambda m: self.status.setText(_("Restore failed: {0}").format(m)))

    def _delete(self):
        b = self._selected()
        if not b:
            return
        if QMessageBox.question(self, _("Delete"), _("Delete the backup {0}?").format(b.path.name)) != \
                QMessageBox.StandardButton.Yes:
            return
        try:
            b.path.unlink()
        except OSError as e:
            self.status.setText(str(e))
        self.show_server()

    def state_changed(self, st):
        c = self.ctl
        self.restore.setEnabled(bool(c and not c.runner.alive))


class AddonsTab(Tab):
    def __init__(self, dash):
        super().__init__(dash)
        bar = QHBoxLayout()
        self.count = label("", "small")
        bar.addWidget(self.count, 1)
        self.search = QLineEdit()
        self.search.setPlaceholderText(_("Search"))
        self.search.textChanged.connect(lambda _t: self.show_server())
        bar.addWidget(self.search)
        add = small_btn(_("Add file…"))
        add.clicked.connect(self._add)
        bar.addWidget(add)
        op = small_btn(_("Open folder"))
        op.clicked.connect(self._open)
        bar.addWidget(op)
        self.root.addLayout(bar)
        inner = QWidget()
        self.lay = QVBoxLayout(inner)
        self.lay.setContentsMargins(0, 0, 8, 0)
        self.lay.setSpacing(6)
        self.lay.addStretch(1)
        self.root.addWidget(scroll(inner), 1)
        self.note = label(_("Turning a mod or plugin off moves it to mods_disabled / plugins_disabled (nothing is "
                            "deleted). Changes apply after a restart."), "small", True)
        self.root.addWidget(self.note)

    def _open(self):
        c = self.ctl
        if not c:
            return
        dirs = S.addon_dirs(c.server)
        open_path(str(dirs[0][1] if dirs else c.server.folder))

    def _add(self):
        c = self.ctl
        if not c:
            return
        f, _x = QFileDialog.getOpenFileNames(self, _("Add mods or plugins"), str(Path.home() / "Downloads"),
                                             _("Java archives (*.jar)"))
        for p in f:
            try:
                S.add_addon_file(c.server, Path(p))
            except OSError as e:
                self.count.setText(str(e))
        self.show_server()

    def show_server(self):
        while self.lay.count() > 1:
            w = self.lay.takeAt(0).widget()
            if w:
                w.deleteLater()
        c = self.ctl
        if not c:
            return
        items = S.list_addons(c.server)
        q = self.search.text().strip().lower()
        on = sum(1 for a in items if a.enabled)
        self.count.setText(_("{0} on · {1} off").format(on, len(items) - on) if items else
                           _("No mods or plugins folder."))
        for a in items:
            if q and q not in (a.name + a.file).lower():
                continue
            row = Glass(radius=10, strength=8, frost=False)
            h = QHBoxLayout(row)
            h.setContentsMargins(12, 6, 12, 6)
            v = QVBoxLayout()
            v.setSpacing(0)
            nm = ElideLabel(a.name, "")
            v.addWidget(nm)
            fl = ElideLabel(f"{a.file}  ·  {_('mod') if a.kind == 'mod' else _('plugin')}", "small")
            v.addWidget(fl)
            h.addLayout(v, 1)
            t = Toggle(a.enabled)
            t.clicked.connect(lambda _c=False, ad=a, tt=t: self._toggle(ad, tt.isChecked()))
            h.addWidget(t)
            self.lay.insertWidget(self.lay.count() - 1, row)

    def _toggle(self, addon, on):
        c = self.ctl
        if c:
            try:
                S.set_addon(c.server, addon, on)
            except OSError as e:
                self.count.setText(str(e))
            QTimer.singleShot(50, self.show_server)


class AutoTab(Tab):
    def __init__(self, dash):
        super().__init__(dash)
        g, gv = section(_("Automation"))
        gv.addWidget(label(_("These run while the app is open."), "small", True))
        grid = QGridLayout()
        grid.setVerticalSpacing(10)
        grid.addWidget(label(_("Restart after a crash")), 0, 0)
        self.crash = Toggle(False)
        self.crash.clicked.connect(lambda: self._set("restart_on_crash", self.crash.isChecked()))
        grid.addWidget(self.crash, 0, 1, Qt.AlignmentFlag.AlignLeft)
        grid.addWidget(label(_("Restart every day at")), 1, 0)
        h = QHBoxLayout()
        self.daily_on = Toggle(False)
        self.daily_on.clicked.connect(self._daily)
        self.daily = QTimeEdit()
        self.daily.setDisplayFormat("HH:mm")
        self.daily.setTime(QTime(5, 0))
        self.daily.timeChanged.connect(lambda _t: self._daily())
        h.addWidget(self.daily_on)
        h.addWidget(self.daily)
        h.addWidget(label(_("(players get a warning 5 min, 1 min and 10 s before)"), "small"))
        h.addStretch(1)
        box = QWidget()
        box.setLayout(h)
        grid.addWidget(box, 1, 1)
        grid.addWidget(label(_("Back up automatically")), 2, 0)
        self.every = NoWheelCombo()
        for m, t in ((0, _("Off")), (15, _("Every 15 minutes")), (30, _("Every 30 minutes")), (60, _("Every hour")),
                     (120, _("Every 2 hours")), (360, _("Every 6 hours")), (720, _("Every 12 hours"))):
            self.every.addItem(t, m)
        self.every.currentIndexChanged.connect(lambda _i: self._set("auto_backup_min", self.every.currentData()))
        grid.addWidget(self.every, 2, 1, Qt.AlignmentFlag.AlignLeft)
        grid.addWidget(label(_("Backups to keep")), 3, 0)
        self.keep = NoWheelSpin()
        self.keep.setRange(1, 500)
        self.keep.setFixedWidth(90)
        self.keep.valueChanged.connect(lambda x: self._set("backup_keep", int(x)))
        grid.addWidget(self.keep, 3, 1, Qt.AlignmentFlag.AlignLeft)
        grid.setColumnStretch(1, 1)
        gv.addLayout(grid)
        self.root.addWidget(g)
        self.root.addStretch(1)
        self._loading = False

    def _set(self, key, val):
        c = self.ctl
        if not c or self._loading:
            return
        c.server.settings[key] = val
        S.update(c.server)

    def _daily(self):
        self._set("daily_restart", self.daily.time().toString("HH:mm") if self.daily_on.isChecked() else "")

    def show_server(self):
        c = self.ctl
        if not c:
            return
        self._loading = True
        s = c.server
        self.crash.setChecked(bool(s.setting("restart_on_crash")))
        d = str(s.setting("daily_restart") or "")
        self.daily_on.setChecked(bool(d))
        if d:
            self.daily.setTime(QTime.fromString(d, "HH:mm"))
        self.every.setCurrentIndex(max(0, self.every.findData(int(s.setting("auto_backup_min") or 0))))
        self.keep.setValue(int(s.setting("backup_keep") or 10))
        self._loading = False


# ------------------------------------------------------------------ the dashboard
class Segmented(QWidget):
    """One rounded bar with a few sections (instead of a row of buttons)."""

    changed = pyqtSignal(str)

    def __init__(self, items: list[tuple[str, str]]):
        super().__init__()
        self.items = items
        self.cur = items[0][0]
        self.hover = -1
        self.setMouseTracking(True)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFixedHeight(40)
        f = self.font()
        f.setPointSizeF(9.6)
        f.setBold(True)
        self.setFont(f)

    def sizeHint(self):
        from PyQt6.QtCore import QSize
        fm = self.fontMetrics()
        return QSize(sum(fm.horizontalAdvance(t) + 44 for _k, t in self.items) + 8, 40)

    def minimumSizeHint(self):
        return self.sizeHint()

    def _rects(self):
        from PyQt6.QtCore import QRectF
        fm = self.fontMetrics()
        ws = [fm.horizontalAdvance(t) + 44 for _k, t in self.items]
        extra = max(0, (self.width() - 8 - sum(ws)) / len(ws))
        x, out = 4.0, []
        for w in ws:
            out.append(QRectF(x, 4, w + extra, self.height() - 8))
            x += w + extra
        return out

    def set(self, key: str):
        self.cur = key
        self.update()

    def mouseMoveEvent(self, e):
        h = next((i for i, r in enumerate(self._rects()) if r.contains(e.position())), -1)
        if h != self.hover:
            self.hover = h
            self.update()

    def leaveEvent(self, e):
        self.hover = -1
        self.update()

    def mousePressEvent(self, e):
        for (k, _t), r in zip(self.items, self._rects()):
            if r.contains(e.position()) and k != self.cur:
                self.cur = k
                self.update()
                self.changed.emit(k)

    def paintEvent(self, e):
        from PyQt6.QtCore import QRectF
        from PyQt6.QtGui import QLinearGradient
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        r = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        p.setPen(QColor(255, 255, 255, 34))
        p.setBrush(QColor(255, 255, 255, 14))
        p.drawRoundedRect(r, r.height() / 2, r.height() / 2)
        for i, ((k, t), rr) in enumerate(zip(self.items, self._rects())):
            if k == self.cur:
                g = QLinearGradient(rr.topLeft(), rr.topRight())
                g.setColorAt(0, QColor(ACCENT))
                g.setColorAt(1, QColor("#60a5fa"))
                p.setPen(Qt.PenStyle.NoPen)
                p.setBrush(g)
                p.drawRoundedRect(rr, rr.height() / 2, rr.height() / 2)
                p.setPen(QColor("#04121a"))
            else:
                if i == self.hover:
                    p.setPen(Qt.PenStyle.NoPen)
                    p.setBrush(QColor(255, 255, 255, 22))
                    p.drawRoundedRect(rr, rr.height() / 2, rr.height() / 2)
                p.setPen(QColor(TEXT))
            p.drawText(rr, Qt.AlignmentFlag.AlignCenter, t)


class CubeGauge(QWidget):
    """A slowly turning glass cube that fills up like a tank: 0 = empty, 100 = full."""

    FACES = [((0, 1, 2, 3), (0, 0, -1)), ((5, 4, 7, 6), (0, 0, 1)), ((4, 0, 3, 7), (-1, 0, 0)),
             ((1, 5, 6, 2), (1, 0, 0)), ((3, 2, 6, 7), (0, 1, 0)), ((4, 5, 1, 0), (0, -1, 0))]

    def __init__(self, caption: str, color: str = ACCENT, phase: float = 0.0):
        super().__init__()
        self.caption = caption
        self.color = QColor(color)
        self.level = 0.0            # shown (animated)
        self.goal = 0.0
        self.text = "—"
        self.angle = phase
        self.t = phase
        self.active = False
        self.speed = 0.12
        self._drawn = None
        self.warn = True            # turn amber / red when nearly full
        self.setFixedSize(104, 112)

    def set(self, frac: float | None, text: str, active: bool = True):
        self.goal = 0.0 if frac is None else max(0.0, min(1.0, frac))
        self.text = text
        self.active = active

    def advance(self, dt: float):
        self.t += dt
        self.speed += ((0.55 if self.active else 0.12) - self.speed) * min(1.0, dt * 1.5)
        self.angle += dt * self.speed
        self.level += (self.goal - self.level) * min(1.0, dt * 2.5)
        if not Glass.gl_mode:                 # with 3D on, the cube itself is drawn by OpenGL
            self.update()
        elif self._drawn != (self.text, True):
            self.update()

    def shade(self) -> QColor:
        if self.warn and self.level > 0.92:
            return QColor("#fb7185")
        if self.warn and self.level > 0.78:
            return QColor("#fbbf24")
        return QColor(self.color)

    def gl_cube(self, win) -> tuple:
        """Where OpenGL should draw this cube (window coordinates) and what it shows."""
        tl = self.mapTo(win, self.rect().topLeft())
        c = self.shade()
        return (tl.x() + self.width() / 2 - 46, tl.y() - 6, 92, 92, self.level, self.angle,
                (c.redF(), c.greenF(), c.blueF()))

    def _project(self, pts, cx, cy, scale):
        ca, sa = math.cos(self.angle), math.sin(self.angle)
        ct, st = math.cos(0.52), math.sin(0.52)
        out = []
        for x, y, z in pts:
            x1, z1 = x * ca + z * sa, -x * sa + z * ca
            y2, z2 = y * ct - z1 * st, y * st + z1 * ct
            k = scale / (1 - z2 * 0.13)
            out.append(QPointF(cx + x1 * k, cy - y2 * k))
        return out

    def _normal_z(self, n):
        x, y, z = n
        z1 = -x * math.sin(self.angle) + z * math.cos(self.angle)
        return y * math.sin(0.52) + z1 * math.cos(0.52), y * math.cos(0.52) - z1 * math.sin(0.52)

    @staticmethod
    def _box(x, y0, y1):
        return [(-x, y0, -x), (x, y0, -x), (x, y1, -x), (-x, y1, -x), (-x, y0, x), (x, y0, x), (x, y1, x), (-x, y1, x)]

    def paintEvent(self, e):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        cx, cy, sc = self.width() / 2, 42.0, 24.0
        col = self.shade()
        self._drawn = (self.text, Glass.gl_mode)
        if Glass.gl_mode:
            self._labels(p)
            return
        p.setPen(Qt.PenStyle.NoPen)                               # glow on the floor
        glow = QColor(col)
        glow.setAlpha(int(26 + 50 * self.level))
        p.setBrush(glow)
        p.drawEllipse(QPointF(cx, cy + 37), 30, 7)
        outer = self._project(self._box(1.0, -1.0, 1.0), cx, cy, sc)
        def facing(idx):                 # which way the drawn face winds: no popping at the edges
            a, b, c = outer[idx[0]], outer[idx[1]], outer[idx[2]]
            return (b.x() - a.x()) * (c.y() - a.y()) - (b.y() - a.y()) * (c.x() - a.x())

        sign = 1.0 if facing(self.FACES[4][0]) > 0 else -1.0       # the top always faces the viewer
        vis = [(idx, (facing(idx) * sign, self._normal_z(n)[1])) for idx, n in self.FACES]

        def poly(pts, idx):
            from PyQt6.QtGui import QPolygonF
            return QPolygonF([pts[i] for i in idx])

        for idx, (nz, _ny) in vis:                                # back of the glass
            if nz <= 0:
                p.setPen(QPen(QColor(255, 255, 255, 34), 1))
                p.setBrush(QColor(255, 255, 255, 8))
                p.drawPolygon(poly(outer, idx))
        if self.level > 0.004:                                    # what is inside
            wave = 0.02 * math.sin(self.t * 2.3) * min(1.0, self.level * 20, (1 - self.level) * 20)
            top = -0.9 + 1.8 * self.level + wave
            inner = self._project(self._box(0.9, -0.9, top), cx, cy, sc)
            for idx, (nz, ny) in vis:
                if nz > 0:
                    light = 0.62 + 0.38 * max(0.0, ny)
                    c = QColor(int(col.red() * min(1, light)), int(col.green() * min(1, light)),
                               int(col.blue() * min(1, light)), 225)
                    p.setPen(QPen(c.lighter(125), 0.8))
                    p.setBrush(c)
                    p.drawPolygon(poly(inner, idx))
        for idx, (nz, _ny) in vis:                                # front of the glass
            if nz > 0:
                p.setPen(QPen(QColor(255, 255, 255, 120), 1.2))
                p.setBrush(QColor(255, 255, 255, 14))
                p.drawPolygon(poly(outer, idx))
        self._labels(p)

    def _labels(self, p):
        f = QFont(self.font())
        f.setBold(True)
        f.setPointSizeF(10.2)
        p.setFont(f)
        p.setPen(QColor(TEXT))
        p.drawText(QRectF(0, 80, self.width(), 17), Qt.AlignmentFlag.AlignCenter, self.text)
        f.setBold(False)
        f.setPointSizeF(8.2)
        p.setFont(f)
        p.setPen(QColor(MUTED))
        p.drawText(QRectF(0, 96, self.width(), 15), Qt.AlignmentFlag.AlignCenter, self.caption)


class CubeRow(QWidget):
    """CPU, memory and players as three cubes."""

    def __init__(self):
        super().__init__()
        h = QHBoxLayout(self)
        h.setContentsMargins(0, 0, 0, 0)
        h.setSpacing(2)
        self.cpu = CubeGauge("CPU", ACCENT, 0.3)
        self.mem = CubeGauge("RAM", "#60a5fa", 1.4)
        self.ppl = CubeGauge(_("Online"), "#a78bfa", 2.6)
        self.ppl.warn = False
        for g in (self.cpu, self.mem, self.ppl):
            h.addWidget(g)
        self.timer = QTimer(self)
        self.timer.timeout.connect(self._frame)
        self._last = time.monotonic()
        self.ram, self.maxp = 0, 20

    def showEvent(self, e):
        self._last = time.monotonic()
        self.timer.start(33)

    def hideEvent(self, e):
        self.timer.stop()

    def _frame(self):
        now = time.monotonic()
        dt, self._last = min(0.1, now - self._last), now
        for g in (self.cpu, self.mem, self.ppl):
            g.advance(dt)

    def configure(self, c: "Controller"):
        """Read the settings that don't change every second (files are not read while animating)."""
        self.ram = S.get_ram(c.server)
        try:
            self.maxp = int(S.properties(c.server).get("max-players", "20") or 20)
        except ValueError:
            self.maxp = 20

    def tick(self, c: "Controller"):
        r = c.runner
        alive = r.alive
        st = r.stats() if alive else {}
        if "cpu" in st:
            self.cpu.set(st["cpu"] / 100, f"{st['cpu']:.0f}/100", True)
            self.cpu.setToolTip(_("CPU used by this server: {0}%").format(f"{st['cpu']:.0f}"))
        else:
            self.cpu.set(0, "0/100" if not alive else "—", alive)
        ram = self.ram
        if "rss" in st and ram:
            frac = st["rss"] / (ram * 1024 ** 3)
            self.mem.set(frac, f"{min(100, frac * 100):.0f}/100", True)
            self.mem.setToolTip(_("Memory: {0} of {1} GB").format(S.human_size(st["rss"]), ram))
        else:
            self.mem.set(0, "0/100" if not alive else "—", alive)
            self.mem.setToolTip(_("Memory: {0} of {1} GB").format("0", ram or "?"))
        mx = r.max_players or self.maxp
        n = len(r.players) if alive else 0
        self.ppl.set(n / max(1, mx), f"{n}/{mx}", alive)


class DashBackdrop(QWidget):
    """The dashboard's own 2D backdrop: a blueprint grid with block outlines drifting upwards,
    tinted by the selected server's state."""

    def __init__(self, parent, animate: bool = True):
        super().__init__(parent)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.t = 0.0
        self.tint = QColor(MUTED)
        self._tint_to = QColor(MUTED)
        self.animate = animate
        rnd = random.Random(7)
        self.blocks = [(rnd.random(), rnd.random(), rnd.uniform(14, 46), rnd.uniform(0.4, 1.0), rnd.random() * 6.28)
                       for _i in range(16)]
        self.timer = QTimer(self)
        self.timer.timeout.connect(self._frame)
        self._last = time.monotonic()

    def set_tint(self, color: str):
        self._tint_to = QColor(color)
        if not self.animate:
            self.tint = QColor(color)
            self.update()

    def showEvent(self, e):
        self._last = time.monotonic()
        if self.animate:
            self.timer.start(33)

    def hideEvent(self, e):
        self.timer.stop()

    def _frame(self):
        now = time.monotonic()
        self.t += min(0.2, now - self._last)
        self._last = now
        a, b = self.tint, self._tint_to
        self.tint = QColor(int(a.red() + (b.red() - a.red()) * 0.06), int(a.green() + (b.green() - a.green()) * 0.06),
                           int(a.blue() + (b.blue() - a.blue()) * 0.06))
        self.update()

    def paintEvent(self, e):
        from PyQt6.QtGui import QLinearGradient, QPolygonF, QRadialGradient
        p = QPainter(self)
        w, h = self.width(), self.height()
        g = QLinearGradient(0, 0, 0, h)
        g.setColorAt(0, QColor("#070b18"))
        g.setColorAt(1, QColor("#0e1430"))
        p.fillRect(self.rect(), g)
        for (fx, fy, col, alpha, rad) in ((0.82, 0.08, self.tint, 70, 0.55), (0.1, 0.95, QColor("#60a5fa"), 46, 0.5)):
            rg = QRadialGradient(w * fx, h * fy, max(w, h) * rad)
            c = QColor(col)
            c.setAlpha(alpha)
            rg.setColorAt(0, c)
            c2 = QColor(col)
            c2.setAlpha(0)
            rg.setColorAt(1, c2)
            p.fillRect(self.rect(), rg)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        step, dx = 56.0, 56.0 * 1.732                             # isometric floor grid, drifting slowly
        off = (self.t * 5.0) % step
        p.setPen(QPen(QColor(255, 255, 255, 11), 1))
        n = int((h + w / 1.732) / step) + 3
        for i in range(-2, n):
            y = i * step - off
            p.drawLine(QPointF(0, y), QPointF(w, y - w / 1.732))
            p.drawLine(QPointF(0, y - w / 1.732 + off * 2), QPointF(w, y + off * 2))
        del dx
        for (bx, by, size, speed, ph) in self.blocks:             # block outlines floating up
            y = (by * (h + 160) - self.t * 9 * speed) % (h + 160) - 80
            x = bx * w + math.sin(self.t * 0.25 + ph) * 14
            s, hh = size, size * 0.5
            top = QPolygonF([QPointF(x, y - s), QPointF(x + s * 0.866, y - hh), QPointF(x, y), QPointF(x - s * 0.866, y - hh)])
            left = QPolygonF([QPointF(x - s * 0.866, y - hh), QPointF(x, y), QPointF(x, y + s), QPointF(x - s * 0.866, y + hh)])
            right = QPolygonF([QPointF(x + s * 0.866, y - hh), QPointF(x, y), QPointF(x, y + s), QPointF(x + s * 0.866, y + hh)])
            a = int(16 + 30 * speed)
            c = QColor(self.tint)
            p.setPen(QPen(QColor(255, 255, 255, a), 1))
            for poly, k in ((top, 0.5), (left, 0.22), (right, 0.34)):
                c.setAlpha(int(a * k))
                p.setBrush(c)
                p.drawPolygon(poly)


class ManageTab(Tab):
    """Settings, backups, mods and automation behind one small menu on the left."""

    SUBS = [("settings", _("Settings"), SettingsTab), ("lists", _("Player lists"), ListsTab),
            ("backups", _("Backups"), BackupTab),
            ("addons", _("Mods · plugins"), AddonsTab), ("auto", _("Automation"), AutoTab)]

    def __init__(self, dash):
        super().__init__(dash)
        h = QHBoxLayout()
        h.setSpacing(14)
        self.nav = QListWidget()
        self.nav.setFixedWidth(152)
        self.nav.setStyleSheet("QListWidget::item { padding: 10px 12px; }")
        self.stack = QStackedWidget()
        self.subs: dict[str, Tab] = {}
        for key, text, cls in self.SUBS:
            self.nav.addItem(text)
            t = cls(dash)
            self.subs[key] = t
            self.stack.addWidget(t)
        self.nav.setCurrentRow(0)
        self.nav.currentRowChanged.connect(self._go)
        h.addWidget(self.nav)
        h.addWidget(self.stack, 1)
        self.root.addLayout(h, 1)

    @property
    def current(self) -> Tab:
        return self.stack.currentWidget()

    def _go(self, i: int):
        if i < 0:
            return
        self.stack.setCurrentIndex(i)
        if self.ctl:
            self.current.show_server()

    def open(self, key: str):
        keys = [k for k, _t, _c in self.SUBS]
        if key in keys:
            self.nav.setCurrentRow(keys.index(key))

    def show_server(self):
        self.current.show_server()

    def state_changed(self, st):
        for t in self.subs.values():
            t.state_changed(st)



class Dashboard(QWidget):
    install_new = pyqtSignal()
    port_guide = pyqtSignal()
    tint = pyqtSignal(str)               # colour of the selected server's state, for the backdrop

    TABS = [("console", _("Console"), ConsoleTab), ("players", _("Players"), PlayersTab),
            ("world", _("World"), QuickTab), ("manage", _("Server management"), ManageTab)]

    def __init__(self, st):
        super().__init__()
        self.st = st
        self.ctls: dict[str, Controller] = {}
        self.ctl: Controller | None = None
        self.items: dict[str, ServerItem] = {}
        body = QHBoxLayout(self)
        body.setContentsMargins(16, 6, 16, 16)
        body.setSpacing(14)

        side = Panel()
        side.setFixedWidth(262)
        sl = QVBoxLayout(side)
        sl.setContentsMargins(14, 16, 14, 14)
        sl.setSpacing(8)
        sl.addWidget(label(_("My servers"), "h2"))
        add = Button(_("＋ Add server (start script)"))
        add.clicked.connect(self.add_script)
        sl.addWidget(add)
        new = Button(_("Install a new server"), "primary")
        new.clicked.connect(self.install_new.emit)
        sl.addWidget(new)
        inner = QWidget()
        self.list_lay = QVBoxLayout(inner)
        self.list_lay.setContentsMargins(0, 4, 4, 0)
        self.list_lay.setSpacing(6)
        self.list_lay.addStretch(1)
        sl.addWidget(scroll(inner), 1)
        self.empty = wrap_label(_("No servers yet. Install one, or add an existing server by choosing its start "
                                  "script (start.bat, run.bat, start.sh…)."))
        sl.addWidget(self.empty)
        body.addWidget(side)

        main = Panel()
        ml = QVBoxLayout(main)
        ml.setContentsMargins(26, 18, 26, 18)
        ml.setSpacing(10)
        hero = QHBoxLayout()
        hero.setSpacing(16)
        left = QVBoxLayout()
        left.setSpacing(6)
        tr = QHBoxLayout()
        tr.setSpacing(10)
        self.state_dot = Dot(MUTED, 12)
        tr.addWidget(self.state_dot)
        self.title = ElideLabel("", "h2")
        tr.addWidget(self.title, 1)
        left.addLayout(tr)
        self.state_lbl = ElideLabel("", "small")
        left.addWidget(self.state_lbl)
        self._addr_slot = left
        left.addStretch(1)
        btns = QHBoxLayout()
        btns.setSpacing(8)
        self.b_power = small_btn(_("▶ Start"), "primary")       # one button: start when stopped, stop when running
        self.b_power.setMinimumWidth(128)
        self.b_power.clicked.connect(self._power)
        self.b_restart = small_btn("⟳")
        self.b_restart.setFixedWidth(46)
        self.b_restart.setToolTip(_("Restart"))
        self.b_restart.clicked.connect(lambda: self.ctl and self.ctl.restart())
        self.b_more = small_btn("⋯")
        self.b_more.setFixedWidth(46)
        self.b_more.setToolTip(_("More"))
        self.b_more.clicked.connect(self._more)
        self.addr = QPushButton("")
        self.addr.setCursor(Qt.CursorShape.PointingHandCursor)
        self.addr.setStyleSheet(f"QPushButton {{ color:{MUTED}; background:transparent; border:none; font-size:9.2pt;"
                                f" text-align:left; padding:0; }} QPushButton:hover {{ color:{ACCENT}; }}")
        self.addr.setToolTip(_("Click to copy the address for friends on the same router (Wi-Fi)"))
        self.addr.clicked.connect(self._copy_lan)
        for b in (self.b_power, self.b_restart, self.b_more):
            btns.addWidget(b)
        btns.addStretch(1)
        left.insertWidget(2, self.addr)
        left.addLayout(btns)
        hero.addLayout(left, 1)
        self.cubes = CubeRow()
        hero.addWidget(self.cubes)
        ml.addLayout(hero)
        self._lan = ""
        self._world = ""
        self.note = label("", "small", True)
        self.note.setStyleSheet(f"color:{WARN};")
        self.note.hide()
        ml.addWidget(self.note)
        self.seg = Segmented([(k, t) for k, t, _c in self.TABS])
        self.seg.changed.connect(self.show_tab)
        ml.addWidget(self.seg)
        self.stack = QStackedWidget()
        self.tabs: dict[str, Tab] = {}
        for key, text, cls in self.TABS:
            t = cls(self)
            self.tabs[key] = t
            self.stack.addWidget(t)
        ml.addWidget(self.stack, 1)
        self.placeholder = wrap_label(_("Choose a server on the left."), "muted")
        ml.addWidget(self.placeholder)
        body.addWidget(main, 1)
        self.main = main
        self.cur_tab = "console"
        self.tick = QTimer(self)
        self.tick.timeout.connect(self._tick)
        self.tick.start(1000)
        self.refresh_list()
        self.show_tab("console")

    # ---- list ----
    def refresh_list(self, select_id: str = ""):
        for it in list(self.items.values()):
            it.setParent(None)
            it.deleteLater()
        self.items = {}
        servers = S.load()
        for s in servers:
            it = ServerItem(s)
            it.clicked.connect(lambda w: self.select(w.server.id))
            self.list_lay.insertWidget(self.list_lay.count() - 1, it)
            self.items[s.id] = it
            c = self.ctls.get(s.id)
            if c:
                c.server.name = s.name
                c.server.settings = s.settings
            it.set_state(c.runner.state if c else "stopped", len(c.runner.players) if c else 0)
        self.empty.setVisible(not servers)
        want = select_id or (self.ctl.server.id if self.ctl else "") or (servers[0].id if servers else "")
        if want in self.items:
            self.select(want)
        else:
            self.select("")

    def controller(self, server: S.Server) -> Controller:
        c = self.ctls.get(server.id)
        if c is None:
            c = Controller(server)
            c.line.connect(lambda k, t, cc=c: self._line(cc, k, t))
            c.state.connect(lambda st, cc=c: self._state(cc, st))
            c.note.connect(lambda m, cc=c: self._note(cc, m))
            c.data_changed.connect(lambda cc=c: self._data(cc))
            self.ctls[server.id] = c
        return c

    def select(self, server_id: str):
        for sid, it in self.items.items():
            it.selected = sid == server_id
            it.update()
        s = next((x for x in S.load() if x.id == server_id), None)
        if s is None:
            self.ctl = None
            self.title.setText(_("Server dashboard"))
            self.state_lbl.setText("")
            self.stack.setVisible(False)
            self.seg.setVisible(False)
            self.cubes.setVisible(False)
            self.addr.setVisible(False)
            self.tint.emit(MUTED)
            self.placeholder.setVisible(True)
            self._buttons("stopped")
            return
        self.placeholder.setVisible(False)
        self.stack.setVisible(True)
        self.seg.setVisible(True)
        self.cubes.setVisible(True)
        self.addr.setVisible(True)
        self.ctl = self.controller(s)
        self.title.setText(s.name)
        self.title.setToolTip(s.script)
        port = S.port(s)
        self._lan = local_ip() + ("" if port == 25565 else f":{port}")
        self.addr.setText("📋 " + self._lan)
        self._world = ""
        ctl = self.ctl

        def sized(n):
            if self.ctl is ctl:
                self._world = S.human_size(n) if n else ""
                self._state_ui(ctl.runner.state)
        run_async(lambda sig: S.world_size(s), sized, lambda m: None)
        self.cubes.configure(self.ctl)
        self.cubes.tick(self.ctl)
        self.note.hide()
        if self.ctl.runner.state == "stopped" and s.exists:
            self._maybe_attach(self.ctl)
        self._state_ui(self.ctl.runner.state)
        self.tabs[self.cur_tab].show_server()

    def _maybe_attach(self, c: Controller):
        """A server started outside the app (its port is taken): follow its log and talk over RCON."""
        from ..core.ports import in_use
        port = S.port(c.server)

        def check(sig):
            return in_use(port)

        def ok(busy):
            if busy and c.runner.state == "stopped":
                c.attach()
        run_async(check, ok, lambda m: None)

    def add_script(self):
        f, _x = QFileDialog.getOpenFileName(
            self, _("Choose the server's start script"), str(Path.home() / "Desktop"),
            _("Start scripts (*.bat *.cmd *.sh);;All files (*)"))
        if not f:
            return
        try:
            s = S.add_script(f)
        except (ValueError, OSError) as e:
            QMessageBox.warning(self, _("Add server"), str(e))
            return
        self.refresh_list(s.id)

    def open_folder_of(self, folder: str):
        """Select the server installed in ``folder`` (after an install)."""
        for s in S.load():
            if S._same(str(s.folder), folder):
                self.refresh_list(s.id)
                return
        s = S.register_install(Path(folder))
        self.refresh_list(s.id if s else "")

    # ---- tabs ----
    def show_tab(self, key: str):
        self.cur_tab = key
        self.seg.set(key)
        self.stack.setCurrentWidget(self.tabs[key])
        if self.ctl:
            self.tabs[key].show_server()

    # ---- events from controllers ----
    def _line(self, c: Controller, kind: str, text: str):
        if c is self.ctl:
            t = self.tabs[self.cur_tab]
            if hasattr(t, "add_line"):
                t.add_line(kind, text)
            if kind in ("join", "leave") or "players online" in text:
                if self.cur_tab == "players":
                    self.tabs["players"].refresh_online()

    def _state(self, c: Controller, st: str):
        it = self.items.get(c.server.id)
        if it:
            it.set_state(st, len(c.runner.players))
        if c is self.ctl:
            self._state_ui(st)
            for t in self.tabs.values():
                t.state_changed(st)

    def _data(self, c: Controller):
        self.refresh_list()                              # the version under the server's name
        if c is self.ctl:
            self.tabs[self.cur_tab].sync_data()

    def _note(self, c: Controller, msg: str):
        if c is self.ctl:
            self.note.setText(msg)
            self.note.show()
            QTimer.singleShot(12_000, self.note.hide)

    def _state_ui(self, st: str):
        txt, col = STATE_TEXT.get(st, ("", MUTED))
        self.state_dot.set(col)
        self._status = (txt, col)
        self._status_line()
        self.tint.emit(col)
        self._buttons(st)

    def _status_line(self):
        txt, col = getattr(self, "_status", ("", MUTED))
        bits = [txt]
        c = self.ctl
        if c and c.runner.alive and c.runner.uptime:
            up = int(c.runner.uptime)
            bits.append(f"⏱ {up // 3600}:{up // 60 % 60:02d}:{up % 60:02d}")
        if self._world:
            bits.append(f"🌍 {self._world}")
        self.state_lbl.setText("   ·   ".join(bits))
        self.state_lbl.setStyleSheet(f"color:{col}; font-size:9.4pt;")

    def _buttons(self, st: str):
        has = self.ctl is not None
        stopped = st == "stopped"
        self.b_power.setText(_("▶ Start") if stopped else _("■ Stop"))
        self.b_power.kind = "primary" if stopped else "danger"
        self.b_power.setEnabled(has and st != "stopping")
        self.b_power.update()
        self.b_restart.setEnabled(has and st in ("running", "stopped"))
        self.b_more.setEnabled(has)

    def _power(self):
        c = self.ctl
        if not c:
            return
        if c.runner.state == "stopped":
            c.start()
        else:
            c.stop()

    def gauges(self) -> list:
        """Cubes for the OpenGL scene to draw (only while the dashboard shows a server)."""
        if not self.isVisible() or not self.cubes.isVisible():
            return []
        win = self.window()
        return [g.gl_cube(win) for g in (self.cubes.cpu, self.cubes.mem, self.cubes.ppl)]

    def _copy_lan(self):
        if self._lan:
            QGuiApplication.clipboard().setText(self._lan)
            self.addr.setText(_("Copied ✓"))
            QTimer.singleShot(1500, lambda: self.addr.setText("📋 " + self._lan))

    def _tick(self):
        for sid, c in self.ctls.items():
            it = self.items.get(sid)
            if it:
                it.set_state(c.runner.state, len(c.runner.players))
        if self.ctl:
            self.cubes.tick(self.ctl)
            self._status_line()

    def _kill(self):
        if self.ctl and QMessageBox.question(
                self, _("Force stop"), _("Force stop ends Java without saving the world. Use it only when the "
                                         "server does not respond to Stop. Continue?")) == QMessageBox.StandardButton.Yes:
            self.ctl.kill()

    def _more(self):
        from PyQt6.QtWidgets import QMenu
        c = self.ctl
        if not c:
            return
        m = QMenu(self)
        m.setStyleSheet("QMenu { background:#151b30; border:1px solid rgba(255,255,255,0.15); padding:6px; }"
                        "QMenu::item { padding:7px 18px; border-radius:6px; }"
                        "QMenu::item:selected { background: rgba(45,212,191,0.25); }")
        fs = m.addAction(_("Force stop"), self._kill)
        fs.setEnabled(c.runner.state in ("starting", "running", "stopping"))
        m.addSeparator()
        m.addAction(_("Copy internet address"), self._copy_public)
        m.addAction(_("Port forwarding"), lambda: self.port_guide.emit())
        m.addSeparator()
        m.addAction(_("Open server folder"), lambda: open_path(str(c.server.folder)))
        log = S.latest_log(c.server)
        lg = m.addAction(_("Open latest.log"), lambda: open_path(str(log)))
        lg.setEnabled(log.exists())
        m.addAction(_("Open the start script in a window"), lambda: self._run_outside(c))
        m.addAction(_("Rename…"), self._rename)
        m.addSeparator()
        m.addAction(_("Remove from the dashboard"), self._remove)
        m.exec(self.b_more.mapToGlobal(self.b_more.rect().bottomLeft()))

    def _copy_public(self):
        c = self.ctl
        if not c:
            return
        port = S.port(c.server)

        def get(sig):
            from ..core.net import get_bytes
            return get_bytes("https://api.ipify.org", timeout=6, cache_sec=600).decode().strip()

        def ok(ip):
            addr = ip + ("" if port == 25565 else f":{port}")
            QGuiApplication.clipboard().setText(addr)
            self._note(c, _("Copied {0}. Friends outside your network need port forwarding to use it.").format(addr))
        run_async(get, ok, lambda m: self._note(c, m))

    def _run_outside(self, c: Controller):
        import os
        import subprocess
        if c.runner.alive:
            QMessageBox.information(self, _("Start"), _("The server is already running."))
            return
        if os.name == "nt":
            subprocess.Popen(["cmd", "/c", "start", "", c.server.script], cwd=str(c.server.folder))
        else:
            subprocess.Popen(["bash", c.server.script], cwd=str(c.server.folder), start_new_session=True)
        QTimer.singleShot(8000, lambda: self._maybe_attach(c))

    def _rename(self):
        c = self.ctl
        if not c:
            return
        name, ok = QInputDialog.getText(self, _("Rename"), _("Name in the dashboard"), text=c.server.name)
        if ok and name.strip():
            c.server.name = name.strip()
            S.update(c.server)
            self.refresh_list(c.server.id)

    def _remove(self):
        c = self.ctl
        if not c:
            return
        if c.runner.alive:
            QMessageBox.information(self, _("Remove"), _("Stop the server first."))
            return
        if QMessageBox.question(self, _("Remove"), _("Remove {0} from the dashboard? The server folder is not "
                                                     "deleted.").format(c.server.name)) != QMessageBox.StandardButton.Yes:
            return
        c.shutdown()
        self.ctls.pop(c.server.id, None)
        S.remove(c.server.id)
        self.ctl = None
        self.refresh_list()

    # ---- app exit ----
    def running(self) -> list[Controller]:
        return [c for c in self.ctls.values() if c.runner.proc is not None]

    def stop_all(self, timeout: float = 60) -> None:
        from PyQt6.QtWidgets import QApplication
        cs = self.running()
        for c in cs:
            c.stop()
        end = time.time() + timeout
        while time.time() < end and any(c.runner.proc is not None for c in cs):
            QApplication.processEvents()
            time.sleep(0.1)
        for c in cs:
            if c.runner.proc is not None:
                c.kill()
        for c in self.ctls.values():
            c.shutdown()
