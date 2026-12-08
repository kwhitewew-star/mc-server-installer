"""Time, weather, difficulty, announcements and every game rule of the server's version."""

from __future__ import annotations

import re
import time

from PyQt6.QtCore import QTimer
from PyQt6.QtWidgets import QGridLayout, QHBoxLayout, QLineEdit, QVBoxLayout, QWidget

from ...i18n import _
from ...core import bedrock as B
from ...core import schema, servers as S
from ...core.versions import uses_snake_gamerules
from ..widgets import ElideLabel, Toggle, label

from .common import ActionRow, Tab, combo, needs_running, pretty, scroll, section, spin


# Game rules newer than the installer's own list.
RULE_LABELS = {
    "pvp": _("PvP (players can hurt each other)"), "spawn_monsters": _("Monsters spawn"),
    "allow_entering_nether_using_portals": _("Nether portals work"),
    "command_blocks_work": _("Command blocks work"), "max_minecart_speed": _("Max minecart speed"),
    "fire_spread_radius_around_player": _("Fire spread radius around players"),
    "elytra_movement_check": _("Elytra speed check"), "player_movement_check": _("Player speed check"),
    "spawnChunkRadius": _("Spawn chunk radius"),
}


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

        self.rules_box = g = section(_("Game rules"))[0]
        gv = g.layout()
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
    BDS_INT = ("spawnradius", "playerssleepingpercentage", "randomtickspeed", "functioncommandlimit",
               "maxcommandchainlength")

    def _rule_list(self, d) -> list[dict]:
        fam = B.family_of(self.ctl.server.kind) if self.ctl else ""
        if fam == "bds":                    # Bedrock's own rules (lower case names)
            return [{"name": n, "spec": None, "label": t, "bool": n not in self.BDS_INT, "min": 0,
                     "max": 1_000_000, "inv": False} for n, t in B.BDS_RULES]
        if fam in ("pmmp", "dragonfly"):    # no /gamerule
            return []
        fav = lambda sp: sp.level == "b" or sp.rule_old in self.RULES_EXTRA      # noqa: E731
        if fam == "nukkit":                 # Nukkit: Java's old camelCase names
            return [{"name": sp.rule_old, "spec": sp, "bool": sp.type == "bool", "min": sp.min, "max": sp.max,
                     "inv": False} for sp in schema.RULES if fav(sp) and sp.rule_old and not sp.invert_old]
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
            title = sp.label if sp else r.get("label") or RULE_LABELS.get(r["name"]) or pretty(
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
            box = QWidget(self)
            box.hide()
            box.setLayout(cell)
            r.update(w=w, box=box, hay=f"{title} {r['name']} {sp.desc if sp else ''}".lower())
            self.live.append(w)
        self._lay_rules()
        self.rules_box.setVisible(bool(self.rules))
        self.state_changed(self.ctl.runner.state if self.ctl else "stopped")

    def _lay_rules(self):
        q = self.rule_find.text().strip().lower()
        n = 0
        for r in self.rules:
            self.grid.removeWidget(r["box"])
            show = not q or q in r["hay"]
            if show:                            # place it first: a widget shown before it has a place
                self.grid.addWidget(r["box"], n // 2, n % 2)       # flashes up as a little window of its own
                n += 1
            r["box"].setVisible(show)

    def apply_data(self, d):
        self._build_rules(d)
        self._queried = None

    def _set_rule(self, r, val):
        if not self.ctl:
            return
        if isinstance(val, bool):
            val = "true" if (val != r["inv"]) else "false"
        self.ctl.command(f"gamerule {r['name']} {val}")

    def _tasks(self):
        """Server tasks this server type understands."""
        fam = B.family_of(self.ctl.server.kind) if self.ctl else ""
        tasks = {"": [("save-all", _("Save the world")), ("kill @e[type=item]", _("Remove dropped items")),
                      ("whitelist reload", _("Reload whitelist"))],
                 "bds": [("kill @e[type=item]", _("Remove dropped items")), ("allowlist reload", _("Reload whitelist"))],
                 "pmmp": [("save-all", _("Save the world"))],
                 "nukkit": [("save-all", _("Save the world")), ("kill @e[type=item]", _("Remove dropped items"))],
                 "dragonfly": []}[fam]
        if [self.task.itemData(i) for i in range(self.task.count())] != [k for k, _t in tasks]:
            self.task.clear()
            for k, t in tasks:
                self.task.addItem(t, k)

    def show_server(self):
        c = self.ctl
        self.sync_data()
        self._tasks()
        self.state_changed(c.runner.state if c else "stopped")
        if not c:
            return
        d = S.properties(c.server).get("difficulty", "")
        if self.diff.findData(d) >= 0:
            self.diff.setCurrentIndex(self.diff.findData(d))
        if c.runner.can_command and self._queried != (c.server.id, c.runner.started_at):
            self._queried = (c.server.id, c.runner.started_at)
            c.runner.quiet_rules_until = time.time() + 5
            if B.family_of(c.server.kind) == "bds":
                c.runner.send("gamerule")        # BDS lists every rule in one line
            elif B.is_bedrock(c.server.kind):
                pass                             # Nukkit does not print a rule's value in a form we can read
            else:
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
        if self.ctl and B.family_of(self.ctl.server.kind) == "dragonfly":
            ok = False                           # Dragonfly's console knows only list, say and stop
        for w in self.live:
            w.setEnabled(ok)
