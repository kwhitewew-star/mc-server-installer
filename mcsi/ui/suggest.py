"""The suggestion list of the console input: the same idea as the in-game chat box.

It floats just above the input, lined up with the word being typed. Tab takes a suggestion, ↑ ↓ move through
them, Esc closes the list. Below the list is the syntax that is still expected, or what does not fit.
"""

from __future__ import annotations

from typing import Callable

from PyQt6.QtCore import QEvent, QObject, Qt, QTimer
from PyQt6.QtWidgets import QFrame, QLabel, QLineEdit, QListWidget, QVBoxLayout, QWidget

from ..core.complete import Result
from ..i18n import _
from .widgets import MUTED

ROWS = 9
ROW_H = 24


class SuggestPopup(QFrame):
    def __init__(self, host: QWidget):
        super().__init__(host)
        self.setObjectName("suggest")
        self.setStyleSheet(
            "#suggest { background: rgba(13,17,28,0.97); border:1px solid rgba(255,255,255,0.16);"
            " border-radius:10px; }"
            "#suggest QListWidget { background: transparent; border: none; outline: none;"
            " font-family: Consolas, 'Cascadia Mono', 'D2Coding', monospace; font-size: 10pt; }"
            f"#suggest QListWidget::item {{ padding: 0 10px; height: {ROW_H}px; color: #dfe6f5; border-radius: 6px; }}"
            "#suggest QListWidget::item:selected { background: rgba(45,212,191,0.24); color: #ffffff; }"
            "#suggest QListWidget::item:hover { background: rgba(255,255,255,0.08); }")
        v = QVBoxLayout(self)
        v.setContentsMargins(5, 5, 5, 5)
        v.setSpacing(3)
        self.list = QListWidget()
        self.list.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.list.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.list.setUniformItemSizes(True)
        v.addWidget(self.list)
        self.info = QLabel()
        self.info.setTextFormat(Qt.TextFormat.PlainText)
        self.info.setContentsMargins(7, 1, 7, 2)
        v.addWidget(self.info)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.hide()

    def set_info(self, text: str, bad: bool = False):
        self.info.setVisible(bool(text))
        self.info.setText(text)
        self.info.setStyleSheet(
            f"color:{'#fb7185' if bad else MUTED}; font-family: Consolas, 'Cascadia Mono', 'D2Coding', monospace;"
            " font-size: 9pt; background: transparent;")


class Suggester(QObject):
    """Connects one QLineEdit to a completion function `provider(text) -> Result`."""

    def __init__(self, line: QLineEdit, host: QWidget, provider: Callable[[str], Result]):
        super().__init__(line)
        self.line = line
        self.host = host
        self.provider = provider
        self.note = ""                   # shown after the syntax (e.g. which version's commands are used)
        self.popup = SuggestPopup(host)
        self.items: list = []
        self.explicit = False            # the user moved through the list with the arrow keys
        self.popup.list.itemClicked.connect(lambda it: self.accept(self.popup.list.row(it)))
        line.textEdited.connect(lambda _t: self.refresh())
        line.installEventFilter(self)
        self._later = QTimer(self)
        self._later.setSingleShot(True)
        self._later.timeout.connect(self._hide_if_unfocused)

    # ---- showing
    def refresh(self):
        text = self.line.text()[:self.line.cursorPosition()]
        if not text.strip() or not self.line.isEnabled():
            self.hide()
            return
        try:
            res = self.provider(text)
        except Exception:                # noqa: BLE001 - completion must never break typing a command
            self.hide()
            return
        self.items = res.items
        self.explicit = False
        lst = self.popup.list
        lst.clear()
        for it in res.items:
            lst.addItem(it.text)
        if res.items:
            lst.setCurrentRow(0)
        info, bad = res.usage, False
        if res.error:
            info, bad = _("“{0}” does not fit here").format(res.error), True
        elif info and self.note:
            info = f"{info}    · {self.note}"
        self.popup.set_info(info, bad)
        if not res.items and not info:
            self.hide()
            return
        self._place(res)

    def _place(self, res: Result):
        p, lst, line = self.popup, self.popup.list, self.line
        fm = lst.fontMetrics()
        rows = min(ROWS, len(res.items))
        lst.setVisible(rows > 0)
        lst.setFixedHeight(rows * ROW_H + 2)
        widest = max([fm.horizontalAdvance(it.text) for it in res.items[:400]] or [0]) + 62
        info_w = p.info.fontMetrics().horizontalAdvance(p.info.text()) + 30 if p.info.text() else 0
        room = max(200, self.host.width() - 8)
        w = min(room, max(190, widest, info_w))
        p.info.setMaximumWidth(w - 10)
        h = (rows * ROW_H + 2 if rows else 0) + (p.info.sizeHint().height() + 3 if p.info.text() else 0) + 12
        start = res.items[0].start if res.items else (res.error_at if res.error_at >= 0 else len(line.text()))
        cur = line.cursorPosition()
        typed = line.text()[min(start, cur):cur]
        x_in_line = line.cursorRect().center().x() - line.fontMetrics().horizontalAdvance(typed)
        origin = line.mapTo(self.host, line.rect().topLeft())
        x = max(4, min(origin.x() + x_in_line - 10, self.host.width() - w - 4))
        y = max(4, origin.y() - h - 4)
        p.setGeometry(int(x), int(y), int(w), int(h))
        p.show()
        p.raise_()

    def hide(self):
        self.popup.hide()
        self.items = []

    def _hide_if_unfocused(self):
        if not self.line.hasFocus():
            self.hide()

    @property
    def open(self) -> bool:
        return self.popup.isVisible() and bool(self.items)

    # ---- choosing
    def accept(self, row: int):
        if not (0 <= row < len(self.items)):
            return
        it = self.items[row]
        text, cur = self.line.text(), self.line.cursorPosition()
        tail = text[cur:]
        new = text[:it.start] + it.text
        if it.space and not tail.startswith(" "):
            new += " "
        self.line.setText(new + tail)
        self.line.setCursorPosition(len(new))
        self.line.setFocus()
        self.refresh()

    def move(self, step: int):
        lst = self.popup.list
        n = lst.count()
        if n:
            lst.setCurrentRow((lst.currentRow() + step) % n)
            self.explicit = True

    def eventFilter(self, obj, e):
        if obj is self.line:
            t = e.type()
            if t == QEvent.Type.KeyPress:
                k = e.key()
                if self.open:
                    if k in (Qt.Key.Key_Tab, Qt.Key.Key_Backtab):
                        self.accept(max(0, self.popup.list.currentRow()))
                        return True
                    if k == Qt.Key.Key_Down:
                        self.move(1)
                        return True
                    if k == Qt.Key.Key_Up:
                        self.move(-1)
                        return True
                    if k in (Qt.Key.Key_Return, Qt.Key.Key_Enter) and self.explicit:
                        self.accept(self.popup.list.currentRow())
                        return True
                if k == Qt.Key.Key_Escape and self.popup.isVisible():
                    self.hide()
                    return True
                if k == Qt.Key.Key_Tab:              # keep Tab inside the input: ask for suggestions again
                    self.refresh()
                    return True
                if k in (Qt.Key.Key_Left, Qt.Key.Key_Right, Qt.Key.Key_Home, Qt.Key.Key_End):
                    QTimer.singleShot(0, self.refresh)
            elif t == QEvent.Type.FocusOut:
                self._later.start(150)
            elif t == QEvent.Type.FocusIn:
                self._later.stop()
        return False
