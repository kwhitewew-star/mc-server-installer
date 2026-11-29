"""Building blocks shared by the dashboard's tabs."""

from __future__ import annotations

from typing import TYPE_CHECKING

from PyQt6.QtCore import QRectF, Qt, pyqtSignal
from PyQt6.QtGui import QColor, QPainter
from PyQt6.QtWidgets import QDoubleSpinBox, QHBoxLayout, QListWidget, QScrollArea, QVBoxLayout, QWidget

from ...i18n import _
from ..widgets import ACCENT, MUTED, OK, TEXT, WARN, Button, Glass, NoWheelCombo, NoWheelSpin, label

if TYPE_CHECKING:                       # type hints only: a real import would be circular
    from .controller import Controller
    from .window import Dashboard



STATE_TEXT = {
    "stopped": (_("Stopped"), MUTED), "starting": (_("Starting…"), WARN), "running": (_("Running"), OK),
    "stopping": (_("Stopping…"), WARN), "attached": (_("Running (started outside the app)"), OK),
}


LINE_COLORS = {"error": "#fb7185", "warn": "#fbbf24", "chat": "#ffffff", "join": "#34d399", "leave": "#94a3b8",
               "info": "#b9f6e9", "cmd": "#60a5fa"}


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


def card_list() -> QListWidget:
    """A list inside a soft card, like the mod list (instead of rows floating on the panel)."""
    lst = QListWidget()
    lst.setObjectName("cardlist")
    lst.setStyleSheet("#cardlist { background: rgba(255,255,255,0.035); border: 1px solid rgba(255,255,255,0.08);"
                      " border-radius: 12px; padding: 6px; }")
    return lst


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


def pretty(ident: str) -> str:
    """max_health -> Max health (for ids that have no translated name here)."""
    return ident.split(".")[-1].replace("_", " ").capitalize()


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
