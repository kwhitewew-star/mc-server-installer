"""The live log and the command box."""

from __future__ import annotations

import html

from PyQt6.QtCore import Qt, QTimer
from PyQt6.QtWidgets import QHBoxLayout, QLineEdit, QPlainTextEdit

from ...i18n import _
from ...core.complete import Completer
from ..suggest import Suggester
from ..widgets import TEXT, NoWheelCombo, label

from .common import LINE_COLORS, Tab, small_btn
from .controller import BUKKIT, EXTRA_COMMANDS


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
        from ...core import bedrock as B
        players = (lambda: list(self.ctl.runner.players) if self.ctl else [])
        if B.is_bedrock(kind):            # Mojang's Bedrock command list (the server software adds its own words)
            from ...core.bedrock_complete import BedrockCompleter, load
            self.completer = BedrockCompleter(B.family_of(kind), kind, players)
            date = load().get("date", "")
            self.suggest.note = _("Bedrock commands ({0})").format(date) if date else ""
            self.suggest.hide()
            return
        self.completer = Completer(d, players, extra)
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
