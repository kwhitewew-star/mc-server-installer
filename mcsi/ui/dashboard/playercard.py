"""One player's details, read from the server with /data get entity: where they are, health, hunger,
experience, effects, inventory, armor and ender chest."""

from __future__ import annotations

import re

from PyQt6.QtCore import QRectF, Qt
from PyQt6.QtGui import QColor, QGuiApplication, QPainter, QPen
from PyQt6.QtWidgets import QDialog, QGridLayout, QHBoxLayout, QLabel, QVBoxLayout, QWidget

from ...core import snbt
from ...i18n import _
from ..widgets import ACCENT, MUTED, TEXT, WARN, Glass, label
from .common import Segmented, pretty, small_btn
from .players import EFFECTS

EFFECT_NAMES = dict(EFFECTS)

GAMEMODES = {0: _("Survival"), 1: _("Creative"), 2: _("Adventure"), 3: _("Spectator")}
DIMENSIONS = {"minecraft:overworld": _("Overworld"), "minecraft:the_nether": _("Nether"),
              "minecraft:the_end": _("The End")}
# armor before 1.21.5 lived in the inventory list under these slot numbers
OLD_ARMOR = {103: "head", 102: "chest", 101: "legs", 100: "feet", -106: "offhand"}
ARMOR_ORDER = [("head", _("Head")), ("chest", _("Chest")), ("legs", _("Legs")), ("feet", _("Feet")),
               ("offhand", _("Off hand"))]


def short(ident: str) -> str:
    return pretty(ident.split(":")[-1]) if ident else ""


def count_of(item: dict) -> int:
    return int(item.get("count", item.get("Count", 1)) or 1)


def split_inventory(d: dict) -> tuple[dict, dict, list]:
    """(main slot -> item, armor/offhand name -> item, ender chest items) for both NBT layouts."""
    main, armor = {}, {}
    for it in d.get("Inventory") or []:
        slot = int(it.get("Slot", -1))
        if slot in OLD_ARMOR:
            armor[OLD_ARMOR[slot]] = it
        elif 0 <= slot <= 35:
            main[slot] = it
    for name, it in (d.get("equipment") or {}).items():          # 1.21.5+
        if isinstance(it, dict) and it.get("id"):
            armor[name] = it
    return main, armor, list(d.get("EnderItems") or [])


class Slot(QWidget):
    """An inventory square: the item's short name and how many."""

    SIZE = 50

    def __init__(self, item: dict | None = None, hint: str = "", selected: bool = False):
        super().__init__()
        self.item, self.hint, self.selected = item, hint, selected
        self.setFixedSize(self.SIZE, self.SIZE)
        if item:
            extra = ""
            comps = item.get("components") or item.get("tag")
            if comps:
                extra = "\n" + str(comps)[:300]
            self.setToolTip(f"{item.get('id', '')} × {count_of(item)}{extra}")
        elif hint:
            self.setToolTip(hint)

    def paintEvent(self, e):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        r = QRectF(self.rect()).adjusted(1, 1, -1, -1)
        p.setPen(QPen(QColor(ACCENT) if self.selected else QColor(255, 255, 255, 34), 1.4 if self.selected else 1))
        p.setBrush(QColor(255, 255, 255, 18 if self.item else 8))
        p.drawRoundedRect(r, 8, 8)
        f = p.font()
        if self.item:
            f.setPointSizeF(7.4)
            p.setFont(f)
            p.setPen(QColor(TEXT))
            p.drawText(r.adjusted(3, 3, -3, -12), Qt.AlignmentFlag.AlignCenter | Qt.TextFlag.TextWordWrap,
                       short(self.item.get("id", "")))
            n = count_of(self.item)
            if n > 1:
                f.setBold(True)
                f.setPointSizeF(8.4)
                p.setFont(f)
                p.setPen(QColor(WARN))
                p.drawText(r.adjusted(0, 0, -4, -2), Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignBottom,
                           str(n))
        elif self.hint:
            f.setPointSizeF(7.2)
            p.setFont(f)
            p.setPen(QColor(MUTED))
            p.drawText(r, Qt.AlignmentFlag.AlignCenter | Qt.TextFlag.TextWordWrap, self.hint)
        p.end()


class Bar(QWidget):
    """A value out of a maximum, e.g. health 14.5 / 20."""

    def __init__(self, color: str):
        super().__init__()
        self.color, self.value, self.top = QColor(color), 0.0, 20.0
        self.setFixedHeight(10)

    def set(self, value: float, top: float):
        self.value, self.top = value, max(top, 1e-6)
        self.update()

    def paintEvent(self, e):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        r = QRectF(self.rect())
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(255, 255, 255, 22))
        p.drawRoundedRect(r, 5, 5)
        w = r.width() * max(0.0, min(1.0, self.value / self.top))
        if w > 0:
            p.setBrush(self.color)
            p.drawRoundedRect(QRectF(r.left(), r.top(), max(w, 10), r.height()), 5, 5)
        p.end()


class PlayerCard(QDialog):
    def __init__(self, parent, ctl, name: str):
        super().__init__(parent)
        self.ctl, self.name = ctl, name
        self.setWindowTitle(_("Player: {0}").format(name))
        self.setModal(False)
        self.resize(560, 600)
        self.setStyleSheet("QDialog { background: #0e1422; }")
        root = QVBoxLayout(self)
        root.setContentsMargins(18, 16, 18, 16)
        root.setSpacing(12)
        head = QHBoxLayout()
        self.title = label(name, "h2")
        head.addWidget(self.title, 1)
        self.refresh_btn = small_btn(_("Refresh"))
        self.refresh_btn.clicked.connect(self.load)
        head.addWidget(self.refresh_btn)
        root.addLayout(head)
        self.where = label("", "small", True)
        root.addWidget(self.where)
        coords = QHBoxLayout()
        self.copy_tp = small_btn(_("Copy /tp to this spot"))
        self.copy_tp.clicked.connect(self._copy_tp)
        coords.addWidget(self.copy_tp)
        coords.addStretch(1)
        root.addLayout(coords)
        stats = Glass(radius=14, strength=8)
        g = QGridLayout(stats)
        g.setContentsMargins(14, 12, 14, 12)
        g.setHorizontalSpacing(12)
        g.setVerticalSpacing(8)
        self.bars = {}
        for row, (key, text, color) in enumerate((("health", _("Health"), "#fb7185"),
                                                   ("food", _("Hunger"), WARN), ("xp", _("Experience"), "#a3e635"))):
            g.addWidget(label(text, "small"), row, 0)
            bar = Bar(color)
            g.addWidget(bar, row, 1)
            val = QLabel("—")
            val.setStyleSheet(f"color:{TEXT}; background:transparent;")
            val.setMinimumWidth(90)
            g.addWidget(val, row, 2)
            self.bars[key] = (bar, val)
        g.setColumnStretch(1, 1)
        root.addWidget(stats)
        self.effects = label("", "small", True)
        root.addWidget(self.effects)
        self.seg = Segmented([("inv", _("Inventory")), ("ender", _("Ender chest"))])
        self.seg.changed.connect(lambda _k: self._show_items())
        root.addWidget(self.seg)
        self.items_box = QVBoxLayout()
        self.items_box.setSpacing(6)
        root.addLayout(self.items_box, 1)
        self.msg = label(_("Reading the player's data…"), "small", True)
        root.addWidget(self.msg)
        self.data: dict = {}
        self.items = None
        self.load()

    # ---- reading
    def load(self):
        self.refresh_btn.setEnabled(False)
        self.msg.setText(_("Reading the player's data…"))
        self.msg.show()
        self.ctl.ask(f"data get entity {self.name}",
                     rf"{re.escape(self.name)} has the following entity data|No entity was found|"
                     r"[Nn]o (?:player|entity) was found", self._got)

    def _got(self, line):
        self.refresh_btn.setEnabled(True)
        d = snbt.from_data_get(line) if line else None
        if not isinstance(d, dict):
            self.msg.setText(_("No answer from the server. The player may have left, or the server is not "
                               "running.") if line is None else _("{0} is not online.").format(self.name))
            return
        self.msg.hide()
        self.data = d
        pos = d.get("Pos") or [0, 0, 0]
        dim = d.get("Dimension", "")
        mode = GAMEMODES.get(int(d.get("playerGameType", -1)), "")
        self.where.setText(" · ".join(x for x in (
            mode, DIMENSIONS.get(dim, short(str(dim))),
            _("X {0:.0f}  Y {1:.0f}  Z {2:.0f}").format(*[float(v) for v in pos[:3]])) if x))
        health = float(d.get("Health", 0))
        food = float(d.get("foodLevel", 0))
        level, frac = int(d.get("XpLevel", 0)), float(d.get("XpP", 0))
        bar, val = self.bars["health"]
        bar.set(health, 20)
        val.setText(_("{0:g} / 20 ({1:g} ♥)").format(round(health, 1), round(health / 2, 1)))
        bar, val = self.bars["food"]
        bar.set(food, 20)
        val.setText(f"{food:g} / 20")
        bar, val = self.bars["xp"]
        bar.set(frac, 1)
        val.setText(_("level {0}").format(level))
        effects = d.get("active_effects") or d.get("ActiveEffects") or []
        names = []
        for ef in effects:
            ident = str(ef.get("id", ef.get("Id", "")))
            amp = int(ef.get("amplifier", ef.get("Amplifier", 0)) or 0)
            dur = int(ef.get("duration", ef.get("Duration", 0)) or 0)
            left = _("forever") if dur < 0 else f"{dur // 20 // 60}:{dur // 20 % 60:02d}"
            base = ident.split(":")[-1]
            nice = EFFECT_NAMES.get(base) or (short(ident) if ident[:1].isalpha() else ident)
            names.append(f"{nice} {amp + 1} ({left})")
        self.effects.setText(_("Effects: {0}").format(", ".join(names)) if names else _("No effects"))
        self._show_items()

    def _copy_tp(self):
        pos = self.data.get("Pos")
        if not pos:
            return
        dim = self.data.get("Dimension", "minecraft:overworld")
        x, y, z = (float(v) for v in pos[:3])
        QGuiApplication.clipboard().setText(f"/execute in {dim} run tp @s {x:.1f} {y:.1f} {z:.1f}")
        self.copy_tp.setText(_("Copied ✓"))

    # ---- items
    def _grid(self, slots: dict, start: int, rows: int, selected: int = -1) -> QGridLayout:
        g = QGridLayout()
        g.setSpacing(4)
        for i in range(rows * 9):
            n = start + i
            g.addWidget(Slot(slots.get(n), selected=n == selected), i // 9, i % 9)
        return g

    def _show_items(self):
        if self.items is not None:                  # rebuild the item area from scratch
            self.items.setParent(None)
            self.items.deleteLater()
        self.items = QWidget()
        box = QVBoxLayout(self.items)
        box.setContentsMargins(0, 0, 0, 0)
        box.setSpacing(6)
        self.items_box.addWidget(self.items)
        if not self.data:
            return
        main, armor, ender = split_inventory(self.data)
        if self.seg.cur == "ender":
            box.addLayout(self._grid({int(it.get("Slot", i)): it for i, it in enumerate(ender)}, 0, 3))
            box.addStretch(1)
            return
        row = QHBoxLayout()
        row.setSpacing(4)
        for key, text in ARMOR_ORDER:
            row.addWidget(Slot(armor.get(key), hint=text))
        row.addStretch(1)
        box.addLayout(row)
        box.addLayout(self._grid(main, 9, 3))
        box.addSpacing(4)
        box.addLayout(self._grid(main, 0, 1, selected=int(self.data.get("SelectedItemSlot", -1))))
        box.addStretch(1)
