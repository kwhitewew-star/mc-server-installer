"""The dashboard itself: the server list, the header and the four tabs."""

from __future__ import annotations

import time
from pathlib import Path

from PyQt6.QtCore import Qt, QTimer, pyqtSignal
from PyQt6.QtGui import QColor, QGuiApplication, QPainter
from PyQt6.QtWidgets import (QPushButton, QFileDialog, QHBoxLayout, QInputDialog, QMessageBox, QStackedWidget,
                             QVBoxLayout, QWidget)

from ...i18n import _
from ...core import servers as S
from ...core.providers import PROVIDERS
from ..state import local_ip, open_path, run_async
from ..widgets import ACCENT, MENU_QSS, MUTED, WARN, ElideLabel, Hover, label, switch_page, wrap_label

from .common import Dot, Panel, STATE_TEXT, Segmented, Tab, scroll, small_btn
from .console import ConsoleTab
from .controller import Controller
from .gauges import CubeRow
from .manage import ManageTab
from .players import PlayersTab
from .speed import SpeedTab
from .world import QuickTab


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
        edition = "Bedrock" if getattr(prov, "edition", "") == "bedrock" else ""
        sub = " · ".join(x for x in ((prov.name if prov else ""), server.mc, edition) if x) or Path(server.script).name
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


class Dashboard(QWidget):
    install_new = pyqtSignal()
    port_guide = pyqtSignal()
    tint = pyqtSignal(str)               # colour of the selected server's state, for the backdrop

    TABS = [("console", _("Console"), ConsoleTab), ("players", _("Players"), PlayersTab),
            ("world", _("World"), QuickTab), ("speed", _("Performance"), SpeedTab),
            ("manage", _("Server management"), ManageTab)]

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
        head = QHBoxLayout()
        head.addWidget(label(_("My servers"), "h2"), 1)
        self.b_add = small_btn("＋")                  # one "add" button: install a new one, or bring in an existing one
        self.b_add.setFixedSize(42, 40)
        self.b_add.setToolTip(_("Add a server"))
        self.b_add.clicked.connect(self._add_menu)
        head.addWidget(self.b_add)
        sl.addLayout(head)
        inner = QWidget()
        self.list_lay = QVBoxLayout(inner)
        self.list_lay.setContentsMargins(0, 4, 4, 0)
        self.list_lay.setSpacing(6)
        self.list_lay.addStretch(1)
        sl.addWidget(scroll(inner), 1)
        self.empty = wrap_label(_("No servers yet. Press ＋ to install one, or to add an existing server by choosing "
                                  "its start script (start.bat, run.bat, start.sh…)."))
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
            b.setFixedHeight(42)                       # the header keeps one height whatever the tabs below need
            btns.addWidget(b)
        btns.addStretch(1)
        left.insertWidget(2, self.addr)
        left.addLayout(btns)
        hero.addLayout(left, 1)
        self.cubes = CubeRow()
        self.cubes.setFixedHeight(130)
        self.cubes.clicked.connect(lambda: self.show_tab("speed"))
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
        self._lan = local_ip() + ("" if port == (19132 if S.is_bedrock(s) else 25565) else f":{port}")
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
        def check(sig):
            # a port held by a program outside this server's folder is another server (or app): not this one
            return S.port_in_use(c.server) and (S.port_holder(c.server) or ("?",))[0] != "other"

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
        keys = [k for k, _t, _c in self.TABS]
        direction = 1 if keys.index(key) >= keys.index(self.cur_tab) else -1
        self.cur_tab = key
        self.seg.set(key)
        if self.ctl:
            self.tabs[key].show_server()            # fill it first, so the animation shows the real content
        switch_page(self.stack, self.tabs[key], direction, duration=300, dist=28)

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
        self.b_restart.setVisible(has and st in ("starting", "running"))
        self.b_restart.setEnabled(has and st == "running")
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
        if not self.ctl:
            return
        if S.is_bedrock(self.ctl.server):
            text = _("Force stop ends the server program without saving the world. Use it only when the server "
                     "does not respond to Stop. Continue?")
        else:
            text = _("Force stop ends Java without saving the world. Use it only when the "
                     "server does not respond to Stop. Continue?")
        if QMessageBox.question(self, _("Force stop"), text) == QMessageBox.StandardButton.Yes:
            self.ctl.kill()

    def _add_menu(self):
        from PyQt6.QtWidgets import QMenu
        m = QMenu(self)
        m.setStyleSheet(MENU_QSS)
        m.addAction(_("Install a new server…"), self.install_new.emit)
        m.addAction(_("Add an existing server (its start script)…"), self.add_script)
        m.exec(self.b_add.mapToGlobal(self.b_add.rect().bottomLeft()))

    def _more(self):
        from PyQt6.QtWidgets import QMenu
        c = self.ctl
        if not c:
            return
        m = QMenu(self)
        m.setStyleSheet(MENU_QSS)
        rs = m.addAction(_("Restart"), c.restart)
        rs.setEnabled(c.runner.state in ("running", "stopped"))
        fs = m.addAction(_("Force stop"), self._kill)
        fs.setEnabled(c.runner.state in ("starting", "running", "stopping"))
        m.addSeparator()
        m.addAction(_("Copy internet address"), self._copy_public)
        m.addAction(_("Port forwarding"), lambda: self.port_guide.emit())
        m.addSeparator()
        m.addAction(_("Open server folder"), lambda: open_path(str(c.server.folder)))
        log = S.latest_log(c.server)
        lg = m.addAction(_("Open the log ({0})").format(log.name), lambda: open_path(str(log)))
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
            from ...core.net import get_bytes
            return get_bytes("https://api.ipify.org", timeout=6, cache_sec=600).decode().strip()

        def ok(ip):
            addr = ip + ("" if port == (19132 if S.is_bedrock(c.server) else 25565) else f":{port}")
            QGuiApplication.clipboard().setText(addr)
            self._note(c, _("Copied {0}. Friends outside your network need port forwarding to use it.").format(addr))
        run_async(get, ok, lambda m: self._note(c, m))

    def _run_outside(self, c: Controller):
        import os
        import subprocess
        from ...core import resources
        if c.runner.alive:
            QMessageBox.information(self, _("Start"), _("The server is already running."))
            return
        if not resources.launch_env():
            QMessageBox.warning(self, _("Start"),
                                _("Could not load the launch settings. Reinstall the app to restore the "
                                  "files it needs."))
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
