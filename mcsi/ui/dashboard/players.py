"""Player actions (game mode, heal, effects, items, attributes, ...) and the OP / whitelist / ban lists."""

from __future__ import annotations

from PyQt6.QtCore import Qt, QTimer
from PyQt6.QtWidgets import QCompleter, QHBoxLayout, QLineEdit, QListWidgetItem, QVBoxLayout, QWidget

from ...i18n import _
from ...core import bedrock as B
from ...core import servers as S
from ...core.versions import at_least
from ..state import run_async
from ..widgets import ACCENT, NoWheelCombo, Toggle, label

from .common import card_list, ActionRow, NoWheelDouble, Tab, combo, needs_running, pretty, scroll, small_btn, spin


EFFECTS = [
    ("speed", _("Speed")), ("haste", _("Haste")), ("strength", _("Strength")), ("jump_boost", _("Jump boost")),
    ("regeneration", _("Regeneration")), ("resistance", _("Resistance")), ("fire_resistance", _("Fire resistance")),
    ("water_breathing", _("Water breathing")), ("night_vision", _("Night vision")),
    ("invisibility", _("Invisibility")), ("saturation", _("Saturation")), ("slow_falling", _("Slow falling")),
    ("health_boost", _("Health boost")), ("absorption", _("Absorption")), ("luck", _("Luck")),
    ("glowing", _("Glowing")), ("conduit_power", _("Conduit power")), ("dolphins_grace", _("Dolphin's grace")),
    ("slowness", _("Slowness")), ("weakness", _("Weakness")), ("levitation", _("Levitation")),
    ("blindness", _("Blindness")), ("darkness", _("Darkness")), ("nausea", _("Nausea")), ("poison", _("Poison")),
    ("wither", _("Wither")), ("hunger", _("Hunger")), ("mining_fatigue", _("Mining fatigue")),
    ("unluck", _("Bad luck")), ("bad_omen", _("Bad omen")), ("hero_of_the_village", _("Hero of the village")),
    ("trial_omen", _("Trial omen")), ("raid_omen", _("Raid omen")), ("wind_charged", _("Wind charged")),
    ("weaving", _("Weaving")), ("oozing", _("Oozing")), ("infested", _("Infested")),
    ("breath_of_the_nautilus", _("Breath of the nautilus")),
]


ITEMS = ["diamond", "netherite_ingot", "iron_ingot", "gold_ingot", "emerald", "golden_apple",
         "enchanted_golden_apple", "cooked_beef", "bread", "torch", "oak_log", "cobblestone", "elytra",
         "firework_rocket", "ender_pearl", "totem_of_undying", "experience_bottle", "diamond_sword",
         "diamond_pickaxe", "netherite_sword", "netherite_pickaxe", "shulker_box", "bed", "white_bed", "tnt"]


ATTRIBUTES = [  # key, label, default, min, max, step, decimals
    ("max_health", _("Max health (20 = 10 hearts)"), 20.0, 1.0, 1024.0, 2.0, 0),
    ("movement_speed", _("Walking speed (0.1 = normal)"), 0.1, 0.0, 1024.0, 0.05, 2),
    ("attack_damage", _("Attack damage (1 = normal)"), 1.0, 0.0, 2048.0, 1.0, 1),
    ("scale", _("Body size (1 = normal)"), 1.0, 0.06, 16.0, 0.25, 2),
    ("jump_strength", _("Jump strength (0.42 = normal)"), 0.42, 0.0, 32.0, 0.1, 2),
    ("gravity", _("Gravity (0.08 = normal)"), 0.08, -1.0, 1.0, 0.01, 3),
    ("step_height", _("Step height (0.6 = normal)"), 0.6, 0.0, 10.0, 0.5, 1),
    ("block_interaction_range", _("Block reach (4.5 = normal)"), 4.5, 0.0, 64.0, 0.5, 1),
    ("entity_interaction_range", _("Attack reach (3 = normal)"), 3.0, 0.0, 64.0, 0.5, 1),
    ("armor", _("Armor (0 = none)"), 0.0, 0.0, 30.0, 1.0, 0),
    ("attack_speed", _("Attack speed (4 = normal)"), 4.0, 0.0, 1024.0, 0.5, 1),
    ("knockback_resistance", _("Knockback resistance (0 – 1)"), 0.0, 0.0, 1.0, 0.1, 1),
    ("safe_fall_distance", _("Safe fall height (3 = normal)"), 3.0, -1024.0, 1024.0, 1.0, 0),
    ("luck", _("Luck (0 = normal)"), 0.0, -1024.0, 1024.0, 1.0, 0),
]


# The value the game starts with, for attributes shown without a label of their own.
ATTR_DEFAULTS = {"armor_toughness": 0.0, "fall_damage_multiplier": 1.0, "mining_efficiency": 0.0,
                 "block_break_speed": 1.0, "flying_speed": 0.02, "follow_range": 32.0, "max_absorption": 0.0,
                 "oxygen_bonus": 0.0, "sneaking_speed": 0.3, "water_movement_efficiency": 0.0,
                 "movement_efficiency": 0.0, "burning_time": 1.0, "explosion_knockback_resistance": 0.0,
                 "sweeping_damage_ratio": 0.0, "submerged_mining_speed": 0.2, "attack_knockback": 0.0,
                 "camera_distance": 4.0, "tempt_range": 10.0}


def attribute_list(d) -> list:
    """Every attribute of that version: (id as the game spells it, label, default, min, max, step, decimals)."""
    known = {a[0]: a for a in ATTRIBUTES}
    ids = d.ids("attribute") if d is not None else []
    if not ids:
        return list(ATTRIBUTES[:4])
    by_base = {i.split(".")[-1]: i for i in ids}
    out = [(by_base[k],) + a[1:] for k, a in known.items() if k in by_base]
    for base, full in sorted(by_base.items()):
        if base not in known:
            out.append((full, pretty(base), ATTR_DEFAULTS.get(base, 1.0), -1024.0, 1_000_000.0, 0.1, 3))
    return out


def effect_list(d) -> list:
    """Every effect of that version; the common ones first, with their translated names."""
    ids = d.ids("mob_effect") if d is not None else []
    if not ids:
        return list(EFFECTS)
    out = [(k, t) for k, t in EFFECTS if k in ids]
    known = {k for k, _t in out}
    return out + [(i, pretty(i)) for i in sorted(ids) if i not in known and not i.startswith("instant_")]


class PlayersTab(Tab):
    """Pick who (one player or everyone), then set a value and press the one button on that line."""

    def __init__(self, dash):
        super().__init__(dash)
        top = QHBoxLayout()
        top.setSpacing(10)
        t = label(_("Target"), "h3")
        t.setStyleSheet(f"color:{ACCENT}; font-size:10.5pt;")
        top.addWidget(t)
        self.who = NoWheelCombo()
        self.who.setEditable(True)
        self.who.setInsertPolicy(NoWheelCombo.InsertPolicy.NoInsert)
        self.who.setMinimumWidth(220)
        self.who.lineEdit().setPlaceholderText(_("Player name"))
        self.who.setToolTip(_("Choose who is online, everyone, or type the name of someone who is offline."))
        self.who.currentTextChanged.connect(lambda _t: self._show_target())
        top.addWidget(self.who)
        self.info_btn = small_btn(_("ⓘ Details"))
        self.info_btn.setToolTip(_("Position, health, hunger, experience, effects, inventory and ender chest"))
        self.info_btn.clicked.connect(self._details)
        top.addWidget(self.info_btn)
        self.to = label("", "small")
        top.addWidget(self.to, 1)
        self.root.addLayout(top)
        self.banner = needs_running()
        self.root.addWidget(self.banner)
        page = QWidget()
        v = QVBoxLayout(page)
        v.setContentsMargins(0, 0, 8, 0)
        v.setSpacing(6)
        self.rows: list[ActionRow] = []
        self.single: list[ActionRow] = []        # rows that need one named player

        def add(row, single=False):
            v.addWidget(row)
            self.rows.append(row)
            if single:
                self.single.append(row)

        self.mode = combo([("survival", _("Survival")), ("creative", _("Creative")), ("adventure", _("Adventure")),
                           ("spectator", _("Spectator"))])
        add(ActionRow(_("Game mode"), [self.mode], _("Apply"),
                      lambda: self._cmd(f"gamemode {self.mode.currentData()} {{t}}")))
        self.hearts = spin(2, 10, 10, step=2, suffix=" ♥")
        add(ActionRow(_("Heal"), [self.hearts, _("hearts")], _("Apply"), self._heal))
        self.food = spin(1, 10, 10, suffix=" 🍗")
        add(ActionRow(_("Feed"), [self.food, _("hunger bars")], _("Apply"), self._feed))
        self.xp = spin(-10000, 100000, 10, 96)
        self.xp_unit = combo([("levels", _("levels")), ("points", _("points"))], 110)
        add(ActionRow(_("Experience"), [self.xp, self.xp_unit], _("Give"), self._give_xp))
        self.effect = combo(EFFECTS, 150)
        self.secs = spin(0, 1_000_000, 300, 88, 30)
        self.secs.setSpecialValueText(_("Forever"))
        self.amp = spin(1, 10, 1, 66)
        add(ActionRow(_("Give effect"), [self.effect, self.secs, _("s"), _("Lv"), self.amp], _("Give"),
                      self._give_effect))
        self.clear = combo([("", _("All effects"))] + EFFECTS, 150)
        add(ActionRow(_("Remove effect"), [self.clear], _("Apply"), self._clear_effect))
        self.item = QLineEdit()
        self.item.setPlaceholderText(_("Item id, e.g. diamond"))
        self._item_completer(ITEMS)
        self.count = spin(1, 6400, 1, 84)
        add(ActionRow(_("Give item"), [(self.item, 1), "×", self.count], _("Give"), self._give_item))
        self.attrs = list(ATTRIBUTES[:4])
        self.attr = combo([(a[0], a[1]) for a in self.attrs], 230)
        self.attr.setMaxVisibleItems(14)
        self.attr_val = NoWheelDouble()
        self.attr_val.setFixedWidth(96)
        self.attr.currentIndexChanged.connect(lambda _i: self._attr_default())
        self._attr_default()
        self.attr_reset = small_btn("↺")
        self.attr_reset.setFixedWidth(44)
        self.attr_reset.setToolTip(_("Back to the normal value"))
        self.attr_reset.clicked.connect(self._reset_attr)
        self.attr_row = ActionRow(_("Attribute"), [self.attr, self.attr_val, self.attr_reset], _("Set"),
                                  self._set_attr)
        add(self.attr_row)
        self.op = combo([("op", _("Make operator (OP)")), ("deop", _("Remove operator"))], 230)
        add(ActionRow(_("Permission"), [self.op], _("Apply"),
                      lambda: self._cmd(f"{self.op.currentData()} {{t}}")), single=True)
        self.punish = combo([("kick", _("Kick")), ("ban", _("Ban")), ("pardon", _("Unban"))], 110)
        self.reason = QLineEdit()
        self.reason.setPlaceholderText(_("Reason (optional)"))
        add(ActionRow(_("Kick · ban"), [self.punish, (self.reason, 1)], _("Apply"), self._punish, "danger"),
            single=True)
        v.addStretch(1)
        self.be_note = label(_("Dragonfly only understands a few console commands (list, say, stop), so these "
                               "buttons are off for it."), "small", True)
        self.be_note.hide()
        self.root.addWidget(self.be_note)
        self.root.addWidget(scroll(page), 1)

    # ---- Bedrock ----
    def family(self) -> str:
        """"" for Java Edition servers, else the Bedrock family (bds, pmmp, nukkit, dragonfly)."""
        return B.family_of(self.ctl.server.kind) if self.ctl else ""

    def _feed(self):
        lv = self.food.value() * 2 - 1
        if self.family():
            self._cmd(f"effect {{t}} saturation 1 {lv} true")
        else:
            self._cmd(f"effect give {{t}} minecraft:saturation 1 {lv} true")

    def _give_xp(self):
        n, unit = self.xp.value(), self.xp_unit.currentData()
        if self.family():
            self._cmd(f"xp {n}{'L' if unit == 'levels' else ''} {{t}}")
        else:
            self._cmd(f"xp add {{t}} {n} {unit}")

    # ---- who ----
    def target(self) -> str:
        text = self.who.currentText().strip()
        i = self.who.findText(text)
        if i >= 0:
            t = self.who.itemData(i)
        else:
            t = text or "@a"
        if self.family() and " " in t and not t.startswith('"'):
            t = f'"{t}"'                           # Bedrock gamertags may hold spaces
        return t

    def _show_target(self):
        t = self.target()
        self.to.setText(_("Everything below goes to everyone who is online.") if t == "@a" else "")
        live = bool(self.ctl and self.ctl.runner.can_command) and self.family() != "dragonfly"
        for r in self.rows:
            r.btn.setEnabled(live and not (t == "@a" and r in self.single))
        if hasattr(self, "attr_reset"):
            self.attr_reset.setEnabled(live)
        if hasattr(self, "info_btn"):
            self.info_btn.setEnabled(live and t != "@a")

    def _details(self):
        t = self.target()
        if not self.ctl or t == "@a":
            return
        from .playercard import PlayerCard
        card = PlayerCard(self.window(), self.ctl, t)
        card.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        card.show()

    def refresh_online(self):
        cur = self.who.currentText()
        self.who.blockSignals(True)
        self.who.clear()
        self.who.addItem("👥  " + _("Everyone"), "@a")
        for n in (self.ctl.runner.players if self.ctl else []):
            self.who.addItem(n, n)
        i = self.who.findText(cur)
        if i >= 0:
            self.who.setCurrentIndex(i)
        elif cur and not cur.startswith("👥"):
            self.who.setEditText(cur)
        else:
            self.who.setCurrentIndex(0)
        self.who.blockSignals(False)
        self._show_target()

    # ---- actions ----
    def _cmd(self, template: str):
        if self.ctl:
            self.ctl.command(template.format(t=self.target()))

    def _heal(self):
        # instant_health heals 2 hearts per tick at level 1 (its duration counts ticks, not seconds)
        n = max(1, round(self.hearts.value() / 2))
        if self.family():
            self._cmd(f"effect {{t}} instant_health 1 {n - 1} true")
        else:
            self._cmd(f"effect give {{t}} minecraft:instant_health {n} 0 true")

    def _give_effect(self):
        sec = self.secs.value()
        if self.family():
            self._cmd(f"effect {{t}} {self.effect.currentData()} {sec or 1000000} {self.amp.value() - 1}")
            return
        mc, d = (self.ctl.server.mc if self.ctl else ""), self.data
        if d is not None and d.exact:
            ok = d.has("effect", "give", "targets", "effect", "infinite")
        else:
            ok = not mc or at_least(mc, 1, 19, 4)
        forever = "infinite" if ok else "1000000"
        self._cmd(f"effect give {{t}} minecraft:{self.effect.currentData()} {forever if sec == 0 else sec} "
                  f"{self.amp.value() - 1}")

    def _clear_effect(self):
        e = self.clear.currentData()
        if self.family():
            self._cmd("effect {t} clear")
            return
        self._cmd("effect clear {t}" + (f" minecraft:{e}" if e else ""))

    def _give_item(self):
        it = self.item.text().strip().lower().replace(" ", "_")
        if it and self.family():
            self._cmd(f"give {{t}} {it.replace('minecraft:', '')} {self.count.value()}")
        elif it:
            self._cmd(f"give {{t}} {it if ':' in it else 'minecraft:' + it} {self.count.value()}")

    def _item_completer(self, items):
        ic = QCompleter(list(items), self)
        ic.setCaseSensitivity(Qt.CaseSensitivity.CaseInsensitive)
        ic.setFilterMode(Qt.MatchFlag.MatchContains)
        ic.setMaxVisibleItems(12)
        self.item.setCompleter(ic)

    def apply_data(self, d):
        """Fill the lists with what this server's version really has (all effects, attributes, items)."""
        def refill(box, items):
            cur = box.currentData()
            box.blockSignals(True)
            box.clear()
            for key, text in items:
                box.addItem(text, key)
            box.setCurrentIndex(max(0, box.findData(cur)))
            box.blockSignals(False)

        be = bool(self.ctl and B.is_bedrock(self.ctl.server.kind))
        if be:                               # Bedrock: Mojang's own lists
            from ...core import bedrock_complete as BC
            names = dict(EFFECTS)
            effects = [(e, names.get(e, pretty(e))) for e in BC.effects()] or list(EFFECTS)
        else:
            effects = effect_list(d)
        refill(self.effect, effects)
        refill(self.clear, [("", _("All effects"))] + effects)
        self.attrs = attribute_list(d)
        cur = (self.attr.currentData() or "").split(".")[-1]
        self.attr.blockSignals(True)
        self.attr.clear()
        for a in self.attrs:
            self.attr.addItem(a[1], a[0])
        i = next((n for n, a in enumerate(self.attrs) if a[0].split(".")[-1] == cur), 0)
        self.attr.setCurrentIndex(i)
        self.attr.blockSignals(False)
        self._attr_default()
        self.attr_row.setVisible(d is None or d.has("attribute"))        # the command exists since 1.16
        if be:
            from ...core import bedrock_complete as BC
            self._item_completer(BC.items() or ITEMS)
        else:
            self._item_completer(d.ids("item") if d is not None and d.ids("item") else ITEMS)

    def _attr(self):
        return self.attrs[max(0, min(self.attr.currentIndex(), len(self.attrs) - 1))]

    def _attr_default(self):
        a = self._attr()
        self.attr_val.setDecimals(a[6])
        self.attr_val.setRange(a[3], a[4])
        self.attr_val.setSingleStep(a[5])
        self.attr_val.setValue(a[2])
        self.attr.setToolTip(a[0])

    def _attr_name(self) -> str:
        """The id as this version spells it (generic.max_health before 1.21.2, max_health after)."""
        a, d = self._attr(), self.data
        if d is not None and d.ids("attribute"):
            return a[0]
        mc = self.ctl.server.mc if self.ctl else ""
        return a[0] if (not mc or at_least(mc, 1, 21, 2)) else "generic." + a[0]

    def _attr_run(self, action: str):
        t = self.target()
        one = f"attribute {'@s' if t == '@a' else t} minecraft:{self._attr_name()} base {action}"
        if self.ctl:                                    # /attribute takes one player: run it as each of them
            self.ctl.command(f"execute as @a run {one}" if t == "@a" else one)

    def _set_attr(self):
        self._attr_run(f"set {self.attr_val.value():.{self._attr()[6]}f}")

    def _reset_attr(self):
        a, d = self._attr(), self.data
        self.attr_val.setValue(a[2])
        if d is not None and d.has("attribute", "target", "attribute", "base", "reset"):
            self._attr_run("reset")                     # the game's own default (1.21.5+)
        else:
            self._attr_run(f"set {a[2]:.{a[6]}f}")

    def _punish(self):
        what, why = self.punish.currentData(), self.reason.text().strip()
        self._cmd(f"{what} {{t}}" + (f" {why}" if why and what != "pardon" else ""))

    def show_server(self):
        self.sync_data()
        fam = self.family()
        self.info_btn.setVisible(not fam)                # player details read Java's entity data
        self.attr_row.setVisible(not fam and (self.data is None or self.data.has("attribute")))
        self.be_note.setVisible(fam == "dragonfly")
        punish = [("kick", _("Kick"))] + ([] if fam == "bds" else [("ban", _("Ban")), ("pardon", _("Unban"))])
        if [self.punish.itemData(i) for i in range(self.punish.count())] != [k for k, _t in punish]:
            self.punish.clear()
            for k, t in punish:
                self.punish.addItem(t, k)
        self.refresh_online()

    def state_changed(self, st):
        self.banner.setVisible(not (self.ctl and self.ctl.runner.can_command))
        self._show_target()


class ListsTab(Tab):
    """OP, whitelist and ban lists (edited with commands while running, in the files while stopped)."""

    def __init__(self, dash):
        super().__init__(dash)
        top = QHBoxLayout()
        self.kind = combo([("ops", _("Operators (OP)")), ("whitelist", _("Whitelist")),
                           ("bans", _("Banned players")), ("ipbans", _("Banned IPs"))], 220)
        self.kind.currentIndexChanged.connect(lambda _i: self.refresh_lists())
        top.addWidget(self.kind)
        top.addStretch(1)
        top.addWidget(label(_("Whitelist on"), "small"))
        self.wl_toggle = Toggle(False)
        self.wl_toggle.clicked.connect(self._whitelist_onoff)
        top.addWidget(self.wl_toggle)
        self.root.addLayout(top)
        self.entries = card_list()
        self.root.addWidget(self.entries, 1)
        row = QHBoxLayout()
        self.entry = QLineEdit()
        self.entry.setPlaceholderText(_("Player name (IP address for IP bans)"))
        self.entry.returnPressed.connect(lambda: self._edit(True))
        row.addWidget(self.entry, 1)
        add = small_btn(_("Add"), "primary")
        add.clicked.connect(lambda: self._edit(True))
        rem = small_btn(_("Remove selected"))
        rem.clicked.connect(lambda: self._edit(False))
        row.addWidget(add)
        row.addWidget(rem)
        self.root.addLayout(row)
        self.list_hint = label("", "small", True)
        self.root.addWidget(self.list_hint)

    @property
    def which(self) -> str:
        return self.kind.currentData()

    def refresh_lists(self):
        self.entries.clear()
        if not self.ctl:
            return
        for e in S.read_list(self.ctl.server, self.which):
            text = e.get("ip") if self.which == "ipbans" else e.get("name", "?")
            extra = e.get("reason", "") if self.which in ("bans", "ipbans") else ""
            it = QListWidgetItem(f"{text}" + (f"   —  {extra}" if extra else ""))
            it.setData(Qt.ItemDataRole.UserRole, text)
            self.entries.addItem(it)
        if not self.entries.count():
            empty = QListWidgetItem(_("Nobody on this list yet."))
            empty.setFlags(Qt.ItemFlag.NoItemFlags)
            self.entries.addItem(empty)
        p = S.properties(self.ctl.server)
        self.wl_toggle.setChecked(p.get("white-list", "false").lower() == "true")

    def _edit(self, add: bool):
        c = self.ctl
        if not c:
            return
        if add:
            name = self.entry.text().strip()
        else:
            it = self.entries.currentItem()
            name = it.data(Qt.ItemDataRole.UserRole) if it else ""
        if not name:
            return
        cmds = {("ops", True): "op {n}", ("ops", False): "deop {n}",
                ("whitelist", True): "whitelist add {n}", ("whitelist", False): "whitelist remove {n}",
                ("bans", True): "ban {n}", ("bans", False): "pardon {n}",
                ("ipbans", True): "ban-ip {n}", ("ipbans", False): "pardon-ip {n}"}
        fam = B.family_of(c.server.kind)
        if fam == "bds":
            cmds[("whitelist", True)], cmds[("whitelist", False)] = "allowlist add {n}", "allowlist remove {n}"
            if " " in name:
                name = f'"{name}"'
        if c.runner.can_command:
            c.command(cmds[(self.which, add)].format(n=name))
            QTimer.singleShot(1200, self.refresh_lists)
        else:
            which = self.which
            self.list_hint.setText(_("Saving…"))

            def ok(_r):
                self.list_hint.setText(_("Saved. The server reads these lists when it starts."))
                self.refresh_lists()
            run_async(lambda s: S.edit_list(c.server, which, name, add), ok,
                      lambda m: self.list_hint.setText(_("Could not change the list: {0}").format(m)))
        self.entry.clear()

    def _whitelist_onoff(self):
        c = self.ctl
        if not c:
            return
        on = self.wl_toggle.isChecked()
        try:
            S.set_properties(c.server, {"white-list": on})
        except OSError as e:
            self.list_hint.setText(_("Could not save server.properties: {0}").format(e))
            self.wl_toggle.setChecked(not on)
            return
        if c.runner.can_command:
            word = "allowlist" if B.family_of(c.server.kind) == "bds" else "whitelist"
            c.command(f"{word} on" if on else f"{word} off")

    def show_server(self):
        fam = B.family_of(self.ctl.server.kind) if self.ctl else ""
        kinds = [("ops", _("Operators (OP)")), ("whitelist", _("Whitelist"))]
        if fam != "bds":                          # BDS has no ban list
            kinds += [("bans", _("Banned players")), ("ipbans", _("Banned IPs"))]
        if [self.kind.itemData(i) for i in range(self.kind.count())] != [k for k, _t in kinds]:
            cur = self.kind.currentData()
            self.kind.blockSignals(True)
            self.kind.clear()
            for k, t in kinds:
                self.kind.addItem(t, k)
            self.kind.setCurrentIndex(max(0, self.kind.findData(cur)))
            self.kind.blockSignals(False)
        self.setEnabled(fam != "dragonfly")
        self.refresh_lists()
        self.state_changed(self.ctl.runner.state if self.ctl else "stopped")

    def state_changed(self, st):
        ok = bool(self.ctl and self.ctl.runner.can_command)
        self.list_hint.setText("" if ok else _("The server is stopped: changes are written to the list files "
                                               "and used at the next start."))
