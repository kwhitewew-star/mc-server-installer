"""The CPU / memory / player cubes and the 2D backdrop used when 3D is off."""

from __future__ import annotations

import math
import random
import time
from typing import TYPE_CHECKING

from PyQt6.QtCore import QPointF, QRectF, Qt, QTimer, pyqtSignal
from PyQt6.QtGui import QColor, QFont, QPainter, QPen
from PyQt6.QtWidgets import QHBoxLayout, QWidget

from ...i18n import _
from ...core import servers as S
from ..widgets import ACCENT, MUTED, TEXT, Glass

if TYPE_CHECKING:                       # type hints only: a real import would be circular
    from .controller import Controller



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
    """CPU, memory and players as three cubes. A click opens the performance charts."""

    clicked = pyqtSignal()

    def __init__(self):
        super().__init__()
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setToolTip(_("Show the performance charts"))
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

    def mousePressEvent(self, e):
        if e.button() == Qt.MouseButton.LeftButton:
            self.clicked.emit()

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
        if "heap" in st and ram:                      # what the game really uses of its -Xmx
            frac = st["heap"] / (ram * 1024 ** 3)
            self.mem.set(frac, f"{min(100, frac * 100):.0f}/100", True)
            self.mem.setToolTip(_("Memory in use: {0} of {1} GB (the whole Java process holds {2})").format(
                S.human_size(st["heap"]), ram, S.human_size(st.get("rss", 0))))
        elif "rss" in st and ram:
            frac = st["rss"] / (ram * 1024 ** 3)
            self.mem.set(frac, f"{min(100, frac * 100):.0f}/100", True)
            self.mem.setToolTip(_("Memory held by Java: {0} (limit for the game: {1} GB). Java reserves its "
                                  "whole limit early and also needs some memory outside it, so this sits near "
                                  "or a bit above 100%.").format(S.human_size(st["rss"]), ram))
        elif "rss" in st:                            # no memory limit (Bedrock servers that are not Java)
            import psutil
            total = psutil.virtual_memory().total or 1
            frac = st["rss"] / total
            self.mem.set(frac, f"{min(100, frac * 100):.0f}/100", True)
            self.mem.setToolTip(_("Memory used by the server: {0} (of {1} in this PC)").format(
                S.human_size(st["rss"]), S.human_size(total)))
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
