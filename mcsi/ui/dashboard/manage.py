"""Server management: settings, backups, mods and plugins, automation."""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

from PyQt6.QtCore import Qt, QTime, QTimer
from PyQt6.QtWidgets import (QFileDialog, QGridLayout, QHBoxLayout, QLineEdit, QListWidget, QListWidgetItem,
                             QMessageBox, QStackedWidget, QTimeEdit, QVBoxLayout, QWidget)

from ...i18n import _
from ...core import schema, servers as S
from ..state import open_path, run_async
from ..widgets import ACCENT, ElideLabel, Glass, NoWheelCombo, NoWheelSpin, Toggle, label

from .common import card_list, Tab, scroll, section, small_btn, spin
from .players import ListsTab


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
        defaults = small_btn(_("Defaults"))
        defaults.setToolTip(_("Fill in the standard values (port, world and RCON are kept). Nothing changes until "
                              "you save."))
        defaults.clicked.connect(lambda: self.panel and self.panel.reset())
        r.addWidget(defaults)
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
        from ...core.props import typed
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
        from ..pages_config import SettingsPanel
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
        self.panel.reset_btn.hide()                        # it sits next to "Save settings" here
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
        self.list = card_list()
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
