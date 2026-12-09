"""Server management: settings, backups, mods and plugins, automation."""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

from PyQt6.QtCore import Qt, QTime, QTimer
from PyQt6.QtWidgets import (QFileDialog, QGridLayout, QHBoxLayout, QLineEdit, QListWidget, QListWidgetItem,
                             QMessageBox, QStackedWidget, QTimeEdit, QVBoxLayout, QWidget)

from ...i18n import _
from ...core import bedrock as B
from ...core import discord, schema, servers as S
from ..state import open_path, run_async
from ..widgets import ACCENT, ElideLabel, Glass, NoWheelCombo, NoWheelSpin, Toggle, label

from .common import card_list, Tab, scroll, section, small_btn, spin
from .players import ListsTab


# "Defaults" leaves these alone: resetting them would cut the connection or switch to another world.
KEEP_ON_RESET = {"server-port", "server-ip", "level-name", "level-seed", "level-type", "generator-settings",
                 "enable-rcon", "rcon.port", "rcon.password", "query.port", "motd"}


# Bedrock settings files: the app's names for their common keys (the same as on the Bedrock settings page)
_BE = {sp.key: sp.label for sp in schema.BEDROCK}
BE_LABELS = {"server-name": _BE["be:name"], "motd": _BE["be:name"], "gamemode": _BE["be:gamemode"],
             "difficulty": _BE["be:difficulty"], "max-players": _BE["be:max-players"],
             "allow-list": _BE["be:allow-list"], "white-list": _BE["be:allow-list"],
             "online-mode": _BE["be:online-mode"], "xbox-auth": _BE["be:online-mode"],
             "allow-cheats": _BE["be:allow-cheats"], "default-player-permission-level": _BE["be:permission"],
             "pvp": _BE["be:pvp"], "server-port": _BE["be:port"], "server-portv6": _BE["be:portv6"],
             "level-name": _BE["be:level-name"], "level-seed": _BE["be:level-seed"],
             "view-distance": _BE["be:view-distance"], "tick-distance": _BE["be:tick-distance"],
             "texturepack-required": _BE["be:texturepack-required"]}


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
        self.ram_lbl = label(_("Memory (GB)"), "small")
        r.addWidget(self.ram_lbl)
        self.ram = spin(1, 256, 4, 80)
        r.addWidget(self.ram)
        self.more = small_btn("⋯")                 # rarely used: defaults, RCON
        self.more.setFixedWidth(44)
        self.more.setToolTip(_("More"))
        self.more.clicked.connect(self._more)
        r.addWidget(self.more)
        save = small_btn(_("Save settings"), "primary")
        save.clicked.connect(self._save)
        r.addWidget(save)
        self.root.addLayout(r)
        self.saved = label("", "small", True)
        self.saved.setStyleSheet(f"color:{ACCENT};")
        self.saved.hide()
        self.root.addWidget(self.saved)
        self.rcon_lbl = label("", "small")
        self.rcon_lbl.hide()
        self._rcon_can = False
        self.holder = QVBoxLayout()
        self.root.addLayout(self.holder, 1)
        self.loaded: dict = {}
        self._file = None                  # Bedrock: the settings file shown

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
        be = S.is_bedrock(s)
        self._rcon_can = not (on and pw) and not be                  # Bedrock servers have no RCON
        has_ram = not be or bool(S.ram_files(s))
        self.ram.setVisible(has_ram)
        self.ram_lbl.setVisible(has_ram)
        self._file = B.settings_file(s.folder, s.kind) if be else None
        from ...core import props as P
        raw = P.read(self._file) if self._file is not None and self._file.name == "server.properties" \
            else S.properties(s)
        from ...core.props import typed
        specs = [] if be else list(schema.PROPS)
        known = {sp.key for sp in specs}
        other = (self._file.name if self._file is not None else _("Settings")) if be else \
            _("Other (not known to this app)")
        for key, text in raw.items():                      # keys added by mods or newer versions: keep them editable
            if key in known:
                continue
            low = text.strip().lower()
            title = BE_LABELS.get(key, key) if be else key
            if low in ("true", "false"):
                specs.append(schema.S(key, title, "bool", low == "true", other, level="b"))
            else:
                specs.append(schema.S(key, title, "str", text, other, level="b"))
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
                tab._say(_("Default values filled in (port, world and RCON are kept). Press “Save "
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
        self._say("")

    def _save(self):
        c = self.ctl
        if not c or self.panel is None:
            return
        vals = self.panel.st.values
        changes = {k: v for k, v in vals.items() if self.loaded.get(k) != v}
        try:
            if changes and self._file is not None and self._file.name == "server.properties":
                from ...core import props as P
                P.update(self._file, changes)          # Bedrock: the file's own keys, as shown
            elif changes:
                S.set_properties(c.server, changes)
        except OSError as e:
            self._say(_("Could not save server.properties: {0}").format(e))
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
                self._say(str(e))
                return
            self._ram0 = self.ram.value()
            msgs.append(_("memory"))
        self.loaded = dict(vals)
        self.dash.cubes.configure(c)
        n = len(changes)
        live = c.runner.alive
        self._say(_("Saved {0} changes{1}.").format(n, (" + " + ", ".join(msgs)) if msgs else "") +
                           (" " + _("Restart the server to apply them.") if live and (n or msgs) else ""))

    def _say(self, text: str):
        self.saved.setText(text)
        self.saved.setVisible(bool(text))

    def _more(self):
        from PyQt6.QtWidgets import QMenu
        from ..widgets import MENU_QSS
        m = QMenu(self)
        m.setStyleSheet(MENU_QSS)
        d = m.addAction(_("Fill in default values"), lambda: self.panel and self.panel.reset())
        d.setToolTip(_("Fill in the standard values (port, world and RCON are kept). Nothing changes until "
                       "you save."))
        m.setToolTipsVisible(True)
        if self._rcon_can:
            r = m.addAction(_("Turn on RCON"), self._rcon_on)
            r.setToolTip(_("RCON is off: commands only work when the server is started from the dashboard."))
        m.exec(self.more.mapToGlobal(self.more.rect().bottomLeft()))

    def _rcon_on(self):
        c = self.ctl
        if not c:
            return
        try:
            rport, _pw = S.enable_rcon(c.server)
        except OSError as e:
            self._say(_("Could not save server.properties: {0}").format(e))
            return
        self.show_server()
        self._say(_("RCON turned on (port {0}). Restart the server to apply it.").format(rport))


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
        self.search = QLineEdit()
        self.search.setPlaceholderText(_("Search"))
        self.search.textChanged.connect(lambda _t: self.show_server())
        bar.addWidget(self.search, 1)
        add = small_btn(_("Add file…"))
        add.clicked.connect(self._add)
        bar.addWidget(add)
        op = small_btn(_("Open folder"))
        op.clicked.connect(self._open)
        bar.addWidget(op)
        self.root.addLayout(bar)
        up = QHBoxLayout()
        up.setSpacing(6)
        self.check_btn = small_btn(_("Check for updates"))
        self.check_btn.setToolTip(_("Looks up every jar on Modrinth for this server's Minecraft version and loader"))
        self.check_btn.clicked.connect(self._check)
        up.addWidget(self.check_btn)
        self.update_btn = small_btn(_("Update all"), "primary")
        self.update_btn.clicked.connect(self._update_all)
        self.update_btn.hide()
        up.addWidget(self.update_btn)
        up.addStretch(1)
        self.root.addLayout(up)
        up = QHBoxLayout()                      # its own row: long button texts in some languages
        up.setSpacing(6)
        up.addWidget(self.count, 1)
        self.compat_ver = QLineEdit()
        self.compat_ver.setPlaceholderText(_("e.g. 1.21.4"))
        self.compat_ver.setFixedWidth(96)
        self.compat_ver.returnPressed.connect(self._compat)
        up.addWidget(self.compat_ver)
        self.compat_btn = small_btn(_("Ready for it?"))
        self.compat_btn.setToolTip(_("Before moving the server to another Minecraft version: which mods and "
                                     "plugins already have a version for it"))
        self.compat_btn.clicked.connect(self._compat)
        up.addWidget(self.compat_btn)
        self.root.addLayout(up)
        self.up_msg = label("", "small", True)
        self.up_msg.hide()
        self.root.addWidget(self.up_msg)
        self.found: dict = {}            # jar file name -> (text, colour) from the last check
        self.updates: list = []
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
        if S.is_bedrock(c.server):
            pats = [pat for _k, _on, _off, pat in B.addon_dirs(c.server.folder, c.server.kind)]
            pat = "*.zip" if c.server.kind == "levilamina" else (pats[0] if pats else "*")
            filt = _("Mods and plugins ({0})").format(pat)
        else:
            filt = _("Java archives (*.jar)")
        f, _x = QFileDialog.getOpenFileNames(self, _("Add mods or plugins"), str(Path.home() / "Downloads"), filt)
        for p in f:
            try:
                S.add_addon_file(c.server, Path(p))
            except (OSError, ValueError) as e:
                self.count.setText(str(e))
        self.show_server()

    def server_changed(self):
        self.found, self.updates = {}, []
        self.update_btn.hide()
        self._say("")

    def show_server(self):
        c = self.ctl
        if c is not None and getattr(self, "_for", None) is not c:
            self._for = c
            self.server_changed()
        while self.lay.count() > 1:
            w = self.lay.takeAt(0).widget()
            if w:
                w.deleteLater()
        c = self.ctl
        if not c:
            return
        be = S.is_bedrock(c.server)
        for b in (self.check_btn, self.compat_btn, self.compat_ver):       # Modrinth has Java Edition files only
            b.setVisible(not be)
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
            if a.file in self.found:
                text, col = self.found[a.file]
                badge = label(text, "small")
                badge.setStyleSheet(f"color:{col}; background: rgba(255,255,255,0.06); border-radius: 8px;"
                                    " padding: 3px 8px;")
                h.addWidget(badge)
            t = Toggle(a.enabled)
            t.clicked.connect(lambda _c=False, ad=a, tt=t: self._toggle(ad, tt.isChecked()))
            h.addWidget(t)
            self.lay.insertWidget(self.lay.count() - 1, row)

    # ---- updates (Modrinth, by each jar's SHA-1)
    def _busy(self, on: bool, text: str = ""):
        for b in (self.check_btn, self.compat_btn, self.update_btn):
            b.setEnabled(not on)
        if text:
            self._say(text)

    def _say(self, text: str, color: str = ""):
        self.up_msg.setText(text)
        self.up_msg.setStyleSheet(f"color:{color};" if color else "")
        self.up_msg.setVisible(bool(text))

    def _lookup_failed(self, msg: str):
        self._busy(False)
        self._say(_("Could not check: {0}").format(msg), "#fb7185")

    def _check(self):
        c = self.ctl
        if not c:
            return
        from ...core import modupdate
        self._busy(True, _("Checking on Modrinth…"))

        run_async(lambda sig: self._lookup(modupdate.check, c.server), self._checked, self._lookup_failed)

    @staticmethod
    def _lookup(fn, *args):
        from ...core import modupdate
        try:
            return fn(*args)
        except modupdate.NoVersion:
            raise RuntimeError(_("The server's Minecraft version is not known yet: start it once, then check "
                                 "again.")) from None

    def _checked(self, items):
        self._busy(False)
        self.found = {}
        self.updates = [i for i in items if i.has_update]
        unknown = 0
        for i in items:
            if i.has_update:
                self.found[i.addon.file] = (_("New: {0}").format(i.new_version), ACCENT)
            elif not i.known:
                unknown += 1
                self.found[i.addon.file] = (_("Not on Modrinth"), "#94a3b8")
            elif i.target is None:
                self.found[i.addon.file] = (_("No build for this version"), "#fbbf24")
            else:
                self.found[i.addon.file] = (_("Up to date"), "#34d399")
        n = len(self.updates)
        self.update_btn.setText(_("Update all ({0})").format(n))
        self.update_btn.setVisible(bool(n))
        text = _("{0} update(s) available.").format(n) if n else _("Everything is up to date.")
        if unknown:
            text += " " + _("{0} jar(s) are not on Modrinth and can't be checked here.").format(unknown)
        self._say(text)
        self.show_server()

    def _update_all(self):
        c = self.ctl
        if not c or not self.updates:
            return
        if c.runner.alive or c.runner.state == "attached":
            self._say(_("Stop the server first: jars can't be replaced while it runs."), "#fbbf24")
            return
        from ...core import modupdate
        items = list(self.updates)
        self._busy(True, _("Updating {0} jar(s)…").format(len(items)))

        def work(sig):
            return modupdate.apply(c.server, items)

        def done(res):
            ok, bad = res
            self._busy(False)
            self.updates, self.found = [], {}
            self.update_btn.hide()
            text = _("Updated {0}. The old jars are in {1}.").format(len(ok), modupdate.OLD_DIR)
            if bad:
                text += "\n" + _("Failed: {0}").format("; ".join(bad))
            self._say(text, "#fbbf24" if bad else ACCENT)
            self.show_server()

        run_async(work, done, self._lookup_failed)

    def _compat(self):
        c = self.ctl
        ver = self.compat_ver.text().strip()
        if not c or not ver:
            self.compat_ver.setFocus()
            return
        from ...core import modupdate
        self._busy(True, _("Checking which jars have a version for {0}…").format(ver))

        def done(items):
            self._busy(False)
            self.found = {}
            ready = missing = unknown = 0
            for i in items:
                if not i.known:
                    unknown += 1
                    self.found[i.addon.file] = (_("Not on Modrinth"), "#94a3b8")
                elif i.target:
                    ready += 1
                    self.found[i.addon.file] = (_("✓ {0}: {1}").format(ver, i.new_version), "#34d399")
                else:
                    missing += 1
                    self.found[i.addon.file] = (_("✗ none for {0}").format(ver), "#fb7185")
            self.update_btn.hide()
            self._say(_("For {0}: {1} ready, {2} not yet, {3} unknown.").format(ver, ready, missing, unknown),
                      "#fb7185" if missing else "#34d399")
            self.show_server()

        run_async(lambda sig: self._lookup(modupdate.compat, c.server, ver), done, self._lookup_failed)

    def _toggle(self, addon, on):
        c = self.ctl
        if c:
            try:
                S.set_addon(c.server, addon, on)
            except OSError as e:
                self.count.setText(str(e))
            QTimer.singleShot(50, self.show_server)


class AutoTab(Tab):
    """Restarts, automatic backups, scheduled tasks and Discord notifications."""

    def __init__(self, dash):
        super().__init__(dash)
        self._loading = False
        page = QWidget()
        v = QVBoxLayout(page)
        v.setContentsMargins(0, 0, 8, 0)
        v.setSpacing(10)
        v.addWidget(self._build_basic())
        v.addWidget(self._build_schedule())
        v.addWidget(self._build_discord())
        v.addStretch(1)
        self.root.addWidget(scroll(page), 1)

    # ---- restarts and backups
    def _build_basic(self):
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
        return g

    # ---- scheduled tasks
    def _build_schedule(self):
        g, gv = section(_("Scheduled tasks"))
        gv.addWidget(label(_("Announcements or commands at a time of day, or every few minutes while the server "
                             "runs. Untick a task to pause it."), "small", True))
        self.tasks = card_list()
        self.tasks.setMinimumHeight(110)
        self.tasks.itemChanged.connect(self._task_toggled)
        gv.addWidget(self.tasks)
        add = QHBoxLayout()
        add.setSpacing(6)
        self.t_kind = NoWheelCombo()
        self.t_kind.addItem(_("Every day at"), "daily")
        self.t_kind.addItem(_("Every"), "every")
        self.t_kind.currentIndexChanged.connect(lambda _i: self._task_kind())
        add.addWidget(self.t_kind)
        self.t_time = QTimeEdit()
        self.t_time.setDisplayFormat("HH:mm")
        self.t_time.setTime(QTime(21, 0))
        add.addWidget(self.t_time)
        self.t_min = spin(1, 1440, 30, 80)
        self.t_min.setSuffix(_(" min"))
        add.addWidget(self.t_min)
        self.t_action = NoWheelCombo()
        self.t_action.addItem(_("Announce"), "say")
        self.t_action.addItem(_("Command"), "cmd")
        add.addWidget(self.t_action)
        self.t_text = QLineEdit()
        self.t_text.setPlaceholderText(_("Message or command (e.g. save-all)"))
        self.t_text.returnPressed.connect(self._add_task)
        add.addWidget(self.t_text, 1)
        b = small_btn(_("Add"), "primary")
        b.clicked.connect(self._add_task)
        add.addWidget(b)
        gv.addLayout(add)
        row = QHBoxLayout()
        row.addStretch(1)
        self.t_run = small_btn(_("Run selected now"))
        self.t_run.clicked.connect(self._run_task)
        row.addWidget(self.t_run)
        rm = small_btn(_("Remove selected"), "danger")
        rm.clicked.connect(self._remove_task)
        row.addWidget(rm)
        gv.addLayout(row)
        self._task_kind()
        return g

    @staticmethod
    def task_text(t: dict) -> str:
        when = (_("Every {0} min").format(t.get("every")) if int(t.get("every") or 0)
                else _("Every day at {0}").format(t.get("when", "")))
        what = _("Command") if t.get("action") == "cmd" else _("Announce")
        return f"{when}   ·   {what}   ·   {t.get('text', '')}"

    def _task_kind(self):
        daily = self.t_kind.currentData() == "daily"
        self.t_time.setVisible(daily)
        self.t_min.setVisible(not daily)

    def _tasks(self) -> list:
        c = self.ctl
        return [dict(t) for t in (c.server.setting("schedule") or [])] if c else []

    def _save_tasks(self, tasks: list):
        self._set("schedule", tasks)
        self._fill_tasks()

    def _fill_tasks(self):
        self.tasks.blockSignals(True)
        self.tasks.clear()
        for i, t in enumerate(self._tasks()):
            it = QListWidgetItem(self.task_text(t))
            it.setFlags(it.flags() | Qt.ItemFlag.ItemIsUserCheckable)
            it.setCheckState(Qt.CheckState.Checked if t.get("on", True) else Qt.CheckState.Unchecked)
            it.setData(Qt.ItemDataRole.UserRole, i)
            self.tasks.addItem(it)
        if not self.tasks.count():
            empty = QListWidgetItem(_("No scheduled tasks yet."))
            empty.setFlags(Qt.ItemFlag.NoItemFlags)
            self.tasks.addItem(empty)
        self.tasks.blockSignals(False)

    def _add_task(self):
        text = self.t_text.text().strip()
        if not text or not self.ctl:
            return
        t = {"action": self.t_action.currentData(), "text": text, "on": True}
        if self.t_kind.currentData() == "daily":
            t.update(when=self.t_time.time().toString("HH:mm"), every=0)
        else:
            t.update(every=int(self.t_min.value()), when="")
        self._save_tasks(self._tasks() + [t])
        self.t_text.clear()

    def _selected_task(self):
        it = self.tasks.currentItem()
        i = it.data(Qt.ItemDataRole.UserRole) if it else None
        return i if isinstance(i, int) else None

    def _remove_task(self):
        i = self._selected_task()
        if i is None:
            return
        tasks = self._tasks()
        if 0 <= i < len(tasks):
            del tasks[i]
            self._save_tasks(tasks)

    def _run_task(self):
        i = self._selected_task()
        tasks = self._tasks()
        if i is not None and 0 <= i < len(tasks) and self.ctl:
            self.ctl.run_task(tasks[i])

    def _task_toggled(self, it):
        i = it.data(Qt.ItemDataRole.UserRole)
        tasks = self._tasks()
        if isinstance(i, int) and 0 <= i < len(tasks):
            tasks[i]["on"] = it.checkState() == Qt.CheckState.Checked
            self._set("schedule", tasks)

    # ---- Discord
    def _build_discord(self):
        g, gv = section(_("Discord notifications"))
        gv.addWidget(label(_("Sends a message to a Discord channel when something happens. In Discord: channel "
                             "settings → Integrations → Webhooks → New webhook → Copy webhook URL."), "small", True))
        row = QHBoxLayout()
        self.d_url = QLineEdit()
        self.d_url.setPlaceholderText("https://discord.com/api/webhooks/…")
        self.d_url.editingFinished.connect(self._save_url)
        row.addWidget(self.d_url, 1)
        self.d_test = small_btn(_("Send a test"))
        self.d_test.clicked.connect(self._test)
        row.addWidget(self.d_test)
        gv.addLayout(row)
        self.d_msg = label("", "small", True)
        gv.addWidget(self.d_msg)
        grid = QGridLayout()
        grid.setHorizontalSpacing(18)
        grid.setVerticalSpacing(6)
        self.d_events = {}
        for n, (key, (text, _c)) in enumerate(discord.EVENTS.items()):
            cell = QHBoxLayout()
            t = Toggle(False)
            t.clicked.connect(self._save_events)
            cell.addWidget(t)
            cell.addWidget(label(text, "small"))
            cell.addStretch(1)
            w = QWidget()
            w.setLayout(cell)
            grid.addWidget(w, n // 2, n % 2)
            self.d_events[key] = t
        gv.addLayout(grid)
        return g

    def _save_url(self):
        url = self.d_url.text().strip()
        if url and not discord.valid(url):
            self.d_msg.setText(_("That is not a Discord webhook URL (it starts with "
                                 "https://discord.com/api/webhooks/)."))
            self.d_msg.setStyleSheet("color:#fb7185;")
            return
        self.d_msg.setText(_("Saved.") if url else "")
        self.d_msg.setStyleSheet(f"color:{ACCENT};")
        self._set("discord_url", url)

    def _save_events(self):
        self._set("discord_events", [k for k, t in self.d_events.items() if t.isChecked()])

    def _test(self):
        url = self.d_url.text().strip()
        if not discord.valid(url):
            self._save_url()
            return
        c = self.ctl
        self.d_test.setEnabled(False)
        self.d_msg.setText(_("Sending…"))
        self.d_msg.setStyleSheet("")

        def done(err):
            QTimer.singleShot(0, lambda: self._tested(err))

        discord.send(url, _("Test message"), _("Notifications from this server will appear here."), "start",
                     c.server.name if c else "", done)

    def _tested(self, err: str):
        self.d_test.setEnabled(True)
        self.d_msg.setText(_("Sent ✓ Check the channel.") if not err else _("Could not send: {0}").format(err))
        self.d_msg.setStyleSheet(f"color:{ACCENT};" if not err else "color:#fb7185;")

    # ---- shared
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
        self.d_url.setText(str(s.setting("discord_url") or ""))
        self.d_msg.setText("")
        events = s.setting("discord_events") or []
        for k, t in self.d_events.items():
            t.setChecked(k in events)
        self._loading = False
        self._fill_tasks()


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
        w = self.stack.widget(i)
        if self.ctl:
            w.show_server()
        from ..widgets import switch_page
        switch_page(self.stack, w, 1 if i >= self.stack.currentIndex() else -1, duration=280, dist=22)

    def open(self, key: str):
        keys = [k for k, _t, _c in self.SUBS]
        if key in keys:
            self.nav.setCurrentRow(keys.index(key))

    def show_server(self):
        self.current.show_server()

    def state_changed(self, st):
        for t in self.subs.values():
            t.state_changed(st)
