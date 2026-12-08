"""Performance: TPS, CPU, memory and players over the last 5 minutes to 1 hour, with the lag state.

Four small charts (one measure each, one axis each) instead of one chart with mixed scales. A sample is taken
every 5 seconds while the server runs; TPS is asked every 10 seconds on servers that can report it.
"""

from __future__ import annotations

import time
from typing import Callable, Optional

from PyQt6.QtCore import QPointF, QRectF, Qt
from PyQt6.QtGui import QColor, QPainter, QPainterPath, QPen
from PyQt6.QtWidgets import QGridLayout, QHBoxLayout, QLabel, QVBoxLayout, QWidget

from ...core import perf, servers as S
from ...i18n import _
from ..widgets import ACCENT, MUTED, OK, TEXT, WARN, ElideLabel, Glass, label
from .common import Segmented, Tab, scroll

BAD = "#fb7185"
RANGES = [("300", _("5 min")), ("900", _("15 min")), ("3600", _("1 hour"))]
GAP = 12.0                    # seconds without a sample = the server was off: the line breaks


def tps_status(tps: Optional[float]) -> tuple[str, str]:
    """(label with its symbol, colour) for a TPS value. The symbol keeps the state readable without colour."""
    if tps is None:
        return _("— not measured"), MUTED
    if tps >= 19.0:
        return _("● Full speed"), OK
    if tps >= perf.LAG_TPS:
        return _("▲ A little slow"), WARN
    return _("■ Lagging"), BAD


class Tile(Glass):
    """One headline number: what it is, its value now, and its average over the shown range."""

    def __init__(self, title: str):
        super().__init__(radius=14, strength=8)
        v = QVBoxLayout(self)
        v.setContentsMargins(14, 10, 14, 10)
        v.setSpacing(2)
        self.title = ElideLabel(title, "small")     # long titles in some languages must not widen the row
        self.value = QLabel("—")
        self.value.setStyleSheet(f"color:{TEXT}; font-size:17pt; font-weight:700; background:transparent;")
        self.sub = ElideLabel("", "small")
        self.sub.setStyleSheet(f"color:{MUTED}; font-size:8.6pt;")
        for w in (self.title, self.value, self.sub):
            v.addWidget(w)

    def set(self, value: str, sub: str = "", sub_color: str = MUTED):
        self.value.setText(value)
        self.sub.setText(sub)
        self.sub.setStyleSheet(f"color:{sub_color}; font-size:8.6pt;")


class Chart(Glass):
    """One measure over time: a 2px line with a soft fill, a recessive grid, and a crosshair with the exact
    value under the mouse."""

    def __init__(self, title: str, color: str, unit: str, pick: Callable[[perf.Sample], Optional[float]]):
        super().__init__(radius=14, strength=8)
        self.title, self.color, self.unit, self.pick = title, QColor(color), unit, pick
        self.points: list[tuple[float, Optional[float]]] = []
        self.span = 900.0
        self.top = 100.0
        self.guide: Optional[tuple[float, str]] = None     # a reference line (e.g. the lag threshold)
        self.empty = ""
        self.fmt = lambda v: f"{v:.0f}"
        self.hover_x: Optional[float] = None
        self.setMouseTracking(True)
        self.setMinimumHeight(190)

    def set_data(self, samples: list, span: float, top: float):
        self.span, self.top = span, max(top, 1e-6)
        self.points = [(s.t, self.pick(s)) for s in samples]
        self.update()

    # geometry
    def _plot(self) -> QRectF:
        return QRectF(self.rect()).adjusted(46, 34, -14, -24)

    def _xy(self, r: QRectF, t: float, v: float, now: float) -> QPointF:
        x = r.left() + (1 - (now - t) / self.span) * r.width()
        y = r.bottom() - max(0.0, min(1.0, v / self.top)) * r.height()
        return QPointF(x, y)

    def mouseMoveEvent(self, e):
        self.hover_x = e.position().x()
        self.update()

    def leaveEvent(self, e):
        self.hover_x = None
        self.update()
        super().leaveEvent(e)

    def paintEvent(self, e):
        super().paintEvent(e)
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        r = self._plot()
        now = time.time()
        f = p.font()
        f.setPointSizeF(9.4)
        f.setBold(True)
        p.setFont(f)
        p.setPen(QColor(TEXT))
        p.drawText(QRectF(14, 8, self.width() * 0.6, 20), Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
                   self.title)
        last = next((v for _t, v in reversed(self.points) if v is not None), None)
        if last is not None:
            p.drawText(QRectF(self.width() * 0.4, 8, self.width() * 0.6 - 14, 20),
                       Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter, self.fmt(last) + self.unit)
        f.setBold(False)
        f.setPointSizeF(8.2)
        p.setFont(f)
        # grid: three recessive lines with their values on the left
        for k in (0.0, 0.5, 1.0):
            y = r.bottom() - k * r.height()
            p.setPen(QPen(QColor(255, 255, 255, 22 if k else 40), 1))
            p.drawLine(QPointF(r.left(), y), QPointF(r.right(), y))
            p.setPen(QColor(MUTED))
            p.drawText(QRectF(0, y - 8, r.left() - 8, 16), Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter,
                       self.fmt(self.top * k))
        # time: the start of the range and "now"
        p.drawText(QRectF(r.left(), r.bottom() + 4, 120, 16), Qt.AlignmentFlag.AlignLeft,
                   _("−{0} min").format(int(self.span // 60)))
        p.drawText(QRectF(r.right() - 120, r.bottom() + 4, 120, 16), Qt.AlignmentFlag.AlignRight, _("now"))
        if self.guide:
            gv, gtext = self.guide
            y = r.bottom() - min(1.0, gv / self.top) * r.height()
            pen = QPen(QColor(BAD), 1, Qt.PenStyle.DashLine)
            p.setPen(pen)
            p.drawLine(QPointF(r.left(), y), QPointF(r.right(), y))
            p.setPen(QColor(MUTED))
            p.drawText(QRectF(r.right() - 204, y + 2, 200, 14), Qt.AlignmentFlag.AlignRight, gtext)
        pts = [(t, v) for t, v in self.points if now - t <= self.span]
        if not any(v is not None for _t, v in pts):
            p.setPen(QColor(MUTED))
            p.drawText(r, Qt.AlignmentFlag.AlignCenter | Qt.TextFlag.TextWordWrap,
                       self.empty or _("No data yet: samples are taken every 5 seconds while the server runs."))
            p.end()
            return
        # the line, broken where the server was off (no sample for GAP seconds) or the value is unknown
        runs, cur, prev_t = [], [], None
        for t, v in pts:
            if v is None or (prev_t is not None and t - prev_t > GAP):
                if cur:
                    runs.append(cur)
                cur = []
            if v is not None:
                cur.append(self._xy(r, t, v, now))
            prev_t = t
        if cur:
            runs.append(cur)
        fill = QColor(self.color)
        fill.setAlpha(46)
        for run in runs:
            if len(run) == 1:
                p.setPen(Qt.PenStyle.NoPen)
                p.setBrush(self.color)
                p.drawEllipse(run[0], 3, 3)
                continue
            area = QPainterPath(QPointF(run[0].x(), r.bottom()))
            for q in run:
                area.lineTo(q)
            area.lineTo(QPointF(run[-1].x(), r.bottom()))
            area.closeSubpath()
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(fill)
            p.drawPath(area)
            line = QPainterPath(run[0])
            for q in run[1:]:
                line.lineTo(q)
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.setPen(QPen(self.color, 2, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
            p.drawPath(line)
        # crosshair + the exact value at the mouse
        if self.hover_x is not None and r.left() <= self.hover_x <= r.right():
            t_at = now - (1 - (self.hover_x - r.left()) / r.width()) * self.span
            near = min(((abs(t - t_at), t, v) for t, v in pts if v is not None), default=None)
            if near and near[0] < max(GAP, self.span / 120):
                _d, t, v = near
                q = self._xy(r, t, v, now)
                p.setPen(QPen(QColor(255, 255, 255, 70), 1))
                p.drawLine(QPointF(q.x(), r.top()), QPointF(q.x(), r.bottom()))
                p.setPen(QPen(QColor(20, 26, 38), 2))
                p.setBrush(self.color)
                p.drawEllipse(q, 4.5, 4.5)
                ago = int(now - t)
                text = f"{self.fmt(v)}{self.unit}  ·  " + (_("{0} s ago").format(ago) if ago < 120
                                                          else _("{0} min ago").format(ago // 60))
                fm = p.fontMetrics()
                w = fm.horizontalAdvance(text) + 16
                bx = min(max(r.left(), q.x() - w / 2), r.right() - w)
                box = QRectF(bx, r.top() - 2, w, 20)
                p.setPen(QPen(QColor(255, 255, 255, 40), 1))
                p.setBrush(QColor(13, 17, 28, 235))
                p.drawRoundedRect(box, 6, 6)
                p.setPen(QColor(TEXT))
                p.drawText(box, Qt.AlignmentFlag.AlignCenter, text)
        p.end()


class SpeedTab(Tab):
    """How fast the server runs: headline numbers, lag state and four charts."""

    def __init__(self, dash):
        super().__init__(dash)
        top = QHBoxLayout()
        top.setSpacing(10)
        self.status = label("", "small", True)
        top.addWidget(self.status, 1)
        self.range = Segmented(RANGES)
        self.range.set("900")
        self.range.setFixedWidth(250)
        self.range.changed.connect(lambda _k: self.refresh())
        top.addWidget(self.range)
        self.root.addLayout(top)
        page = QWidget()
        pv = QVBoxLayout(page)
        pv.setContentsMargins(0, 0, 8, 0)
        pv.setSpacing(10)
        tiles = QHBoxLayout()
        tiles.setSpacing(10)
        self.t_tps, self.t_cpu, self.t_mem, self.t_ppl = (Tile(_("TPS (20 = full speed)")), Tile(_("CPU")),
                                                           Tile(_("Memory")), Tile(_("Players online")))
        for t in (self.t_tps, self.t_cpu, self.t_mem, self.t_ppl):
            tiles.addWidget(t, 1)
        pv.addLayout(tiles)
        grid = QGridLayout()
        grid.setSpacing(10)
        self.c_tps = Chart(_("TPS"), ACCENT, "", lambda s: s.tps)
        self.c_tps.fmt = lambda v: f"{v:.1f}" if v % 1 else f"{v:.0f}"
        self.c_tps.guide = (perf.LAG_TPS, _("lag below {0:.0f}").format(perf.LAG_TPS))
        self.c_cpu = Chart(_("CPU"), "#60a5fa", "%", lambda s: s.cpu)
        self.c_cpu.fmt = lambda v: f"{v:.1f}" if 0 < v < 10 else f"{v:.0f}"
        # the heap the game really uses when jcmd can tell; otherwise what the whole Java process holds
        self.c_mem = Chart(_("Memory"), "#a78bfa", " GB",
                           lambda s: s.heap / 1024 if s.heap is not None else (s.mem / 1024 if s.mem else None))
        self.c_mem.fmt = lambda v: f"{v:.1f}"
        self.c_ppl = Chart(_("Players online"), WARN, "", lambda s: float(s.players))
        for i, c in enumerate((self.c_tps, self.c_cpu, self.c_mem, self.c_ppl)):
            grid.addWidget(c, i // 2, i % 2)
        pv.addLayout(grid, 1)
        self.root.addWidget(scroll(page), 1)
        self._hooked = None

    def show_server(self):
        c = self.ctl
        if c is not None and self._hooked is not c:
            if self._hooked is not None:
                try:
                    self._hooked.sampled.disconnect(self.refresh)
                except TypeError:
                    pass
            c.sampled.connect(self.refresh)
            self._hooked = c
        self.refresh()

    def state_changed(self, st: str):
        self.refresh()

    def refresh(self):
        c = self.ctl
        if c is None or not self.isVisible():
            return
        span = float(self.range.cur)
        samples = c.hist.window(span)
        ram_gb = float(S.get_ram(c.server) or 0)
        maxp = c.runner.max_players or 20
        self.c_tps.set_data(samples, span, 20.0)
        self.c_cpu.set_data(samples, span, 100.0)
        heap_known = any(s.heap is not None for s in samples)
        top = ram_gb if heap_known and ram_gb else max([ram_gb] + [s.mem / 1024 for s in samples] + [1.0]) * 1.1
        self.c_mem.set_data(samples, span, top)
        self.c_ppl.set_data(samples, span, float(max(maxp, max([s.players for s in samples] + [1]))))
        cmd = c.speed_command()
        if cmd:
            self.c_tps.empty = ""
        elif S.is_bedrock(c.server):
            self.c_tps.empty = _("Bedrock servers do not report TPS to the console: CPU and memory still show how "
                                 "busy it is.")
        else:
            self.c_tps.empty = _("This server type does not report TPS (vanilla before 1.20.3): "
                                 "CPU and memory still show how busy it is.")
        live = c.runner.state in ("running", "attached")
        tps = c.hist.last_tps if live else None
        text, col = tps_status(tps) if cmd else (_("— not reported"), MUTED)

        def avg(vals):
            vals = [v for v in vals if v is not None]
            return sum(vals) / len(vals) if vals else None

        a_tps = avg(s.tps for s in samples)
        self.t_tps.set(f"{tps:.1f}" if tps is not None else "—", text, col)
        st = c.runner.stats() if live else {}
        cpu = st.get("cpu") if st else None
        a_cpu = avg(s.cpu for s in samples)
        pct = lambda v: f"{v:.1f}%" if v < 10 else f"{v:.0f}%"      # noqa: E731 - an idle server is ~0.5%
        self.t_cpu.set(pct(cpu) if cpu is not None else "—",
                       _("average {0}").format(pct(a_cpu)) if a_cpu is not None else "")
        if st and "heap" in st:
            self.t_mem.set(f"{st['heap'] / 1073741824:.1f} GB",
                           _("of {0} GB · Java holds {1}").format(int(ram_gb), S.human_size(st.get("rss", 0)))
                           if ram_gb else "")
            self.t_mem.setToolTip(_("The first number is what the game really uses of its memory limit (-Xmx). "
                                    "Java itself holds a bit more than the limit."))
        else:
            rss = st.get("rss", 0) / 1073741824 if st else None
            why = c.runner.heap_error
        if not (st and "heap" in st) and S.is_bedrock(c.server) and not ram_gb:   # native / PHP / Go: no Java
            self.t_mem.set(f"{rss:.1f} GB" if rss else "—", _("used by the server"))
            self.t_mem.setToolTip(_("Memory the server program uses right now."))
        elif not (st and "heap" in st):
            sub = _("held by Java · limit {0} GB").format(int(ram_gb)) if ram_gb else ""
            if why.startswith("no jcmd"):
                sub = _("held by Java · this Java has no jcmd")
            elif why:
                sub = _("held by Java · real use unknown (hover)")
            self.t_mem.set(f"{rss:.1f} GB" if rss else "—", sub)
            self.t_mem.setToolTip(_("Java reserves its whole limit early and needs some memory outside it, so this "
                                    "is often a little above the limit. The real use needs jcmd, which comes with "
                                    "a JDK (Java installed by this app has it).")
                                  + (("\n\n" + _("Last try: {0}").format(why)) if why else ""))
            if live and not why and c.runner.uptime < 30:
                self.t_mem.set(self.t_mem.value.text(), _("reading the real use…"))
        self.t_ppl.set(f"{len(c.runner.players)}/{maxp}" if live else "—",
                       _("peak {0}").format(max(s.players for s in samples)) if samples else "")
        if not live:
            self.status.setText(_("The server is off. The charts keep the last hour it ran."))
        elif c.hist.lag_since:
            mins = int((time.time() - c.hist.lag_since) // 60)
            self.status.setText(_("Lagging for {0} min. Common causes: too many entities or redstone, chunks "
                                  "being generated, or too little memory.").format(mins))
        elif a_tps is not None:
            self.status.setText(_("Average {0:.1f} TPS over the shown time.").format(a_tps))
        else:
            self.status.setText(_("TPS is checked every 10 seconds."))
        self.status.setStyleSheet(f"color:{BAD if live and c.hist.lag_since else MUTED};")
