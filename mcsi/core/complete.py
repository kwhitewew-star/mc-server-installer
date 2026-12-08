"""Command completion that follows the game's own command tree, like the in-game chat box.

complete(text) walks the tree of the server's Minecraft version word by word and answers three things:
what can be typed next (literals, ids, players, selector options, block states, item components, NBT keys),
the syntax that is still expected (`<targets> <item> [<count>]`), and where the command stops making sense.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Callable, Optional

from . import nbtdata as N
from .mcdata import Data, resolve

LIMIT = 250
NUM = re.compile(r"^[+-]?(\d+\.?\d*|\.\d+)$")
INT = re.compile(r"^[+-]?\d+$")
COORD = re.compile(r"^(~|\^)?[+-]?(\d+\.?\d*|\.\d+)?$")
NAME = re.compile(r"^[A-Za-z0-9_.+\-#$%*]+$")
RANGE = re.compile(r"^[+-]?[\d.]*(\.\.)?[+-]?[\d.]*$")
OPEN, CLOSE = "{[(", "}])"
# Arguments made of several words, and how many.
WORDS = {"minecraft:block_pos": 3, "minecraft:vec3": 3, "minecraft:column_pos": 2, "minecraft:vec2": 2,
         "minecraft:rotation": 2}
# Arguments that may hold spaces inside brackets or quotes.
STRUCTURED = {"minecraft:entity", "minecraft:score_holder", "minecraft:game_profile", "minecraft:item_stack",
              "minecraft:item_predicate", "minecraft:block_state", "minecraft:block_predicate", "minecraft:particle",
              "minecraft:nbt_compound_tag", "minecraft:nbt_tag", "minecraft:nbt_path", "minecraft:component",
              "minecraft:style", "minecraft:slot_source", "minecraft:context_int_provider",
              "minecraft:context_float_provider"}
# Parser -> registry, for parsers that name a fixed registry.
PARSER_REG = {"minecraft:mob_effect": "mob_effect", "minecraft:item_enchantment": "enchantment",
              "minecraft:entity_summon": "entity_type", "minecraft:dimension": "dimension",
              "minecraft:particle": "particle_type", "minecraft:loot_table": "loot_table",
              "minecraft:loot_predicate": "predicate", "minecraft:loot_modifier": "item_modifier",
              "minecraft:dialog": "dialog", "minecraft:feature": "worldgen/configured_feature"}
# A plain id argument: the registry follows from the argument's name.
NAME_REG = {"advancement": "advancement", "recipe": "recipe", "sound": "sound_event", "attribute": "attribute",
            "biome": "worldgen/biome", "structure": "worldgen/structure", "pool": "worldgen/template_pool",
            "template": "structure", "feature": "worldgen/configured_feature", "loot_table": "loot_table",
            "effect": "mob_effect", "enchantment": "enchantment", "entity": "entity_type", "dimension": "dimension"}
LEGACY = ["list", "say ", "tell ", "op ", "deop ", "kick ", "ban ", "pardon ", "ban-ip ", "pardon-ip ", "banlist",
          "whitelist add ", "whitelist remove ", "whitelist on", "whitelist off", "whitelist list",
          "whitelist reload", "gamemode ", "time set ", "weather clear", "weather rain", "weather thunder",
          "difficulty ", "gamerule ", "effect ", "give ", "tp ", "kill ", "xp ", "save-all", "save-off", "save-on",
          "stop", "seed", "setworldspawn", "spawnpoint ", "worldborder set ", "summon ", "setblock ", "fill ",
          "clear ", "enchant ", "title ", "tellraw ", "scoreboard ", "help"]


@dataclass
class Item:
    text: str            # what replaces the input from `start` up to the cursor
    start: int
    space: bool = False  # more words follow: a space can be added after choosing it


@dataclass
class Result:
    items: list = field(default_factory=list)
    usage: str = ""      # the syntax expected from the cursor on
    error: str = ""      # the word that cannot be part of this command ("" = fine so far)
    error_at: int = -1
    complete: bool = False   # the command can be sent as it is


# ---------------------------------------------------------------- reading words
def word_end(text: str, pos: int) -> int:
    i = text.find(" ", pos)
    return len(text) if i < 0 else i


def scan(text: str, pos: int) -> tuple[int, bool]:
    """End of an argument that may contain brackets and quotes. Also says if it is still open at the end."""
    depth, i, n = 0, pos, len(text)
    while i < n:
        c = text[i]
        if c in "\"'":
            j = i + 1
            while j < n and text[j] != c:
                j += 2 if text[j] == "\\" else 1
            if j >= n:
                return n, True
            i = j
        elif c in OPEN:
            depth += 1
        elif c in CLOSE:
            depth = max(0, depth - 1)
        elif c == " " and depth == 0:
            return i, False
        i += 1
    return n, depth > 0


def split_top(s: str, sep: str = ",") -> list[tuple[int, str]]:
    """Split at separators that are not inside brackets or quotes: [(start, part), ...]."""
    out, depth, start, i, n = [], 0, 0, 0, len(s)
    while i < n:
        c = s[i]
        if c in "\"'":
            j = i + 1
            while j < n and s[j] != c:
                j += 2 if s[j] == "\\" else 1
            i = j
        elif c in OPEN:
            depth += 1
        elif c in CLOSE:
            depth -= 1
        elif c == sep and depth == 0:
            out.append((start, s[start:i]))
            start = i + 1
        i += 1
    out.append((start, s[start:]))
    return out


def find_top(s: str, ch: str) -> int:
    """Index of the first `ch` outside brackets and quotes, or -1."""
    depth, i, n = 0, 0, len(s)
    while i < n:
        c = s[i]
        if c in "\"'":
            j = i + 1
            while j < n and s[j] != c:
                j += 2 if s[j] == "\\" else 1
            i = j
        elif c == ch and depth == 0:
            return i
        elif c in OPEN:
            depth += 1
        elif c in CLOSE:
            depth -= 1
        i += 1
    return -1


def usage_text(name: str, node: dict) -> str:
    return name if node.get("type") == "literal" else f"<{name}>"


# ---------------------------------------------------------------- the completer
class Completer:
    def __init__(self, data: Optional[Data], players: Optional[Callable[[], list]] = None, extra: tuple = (),
                 legacy: tuple = ()):
        self.d = data
        self.legacy = tuple(legacy) or tuple(LEGACY)   # word list when there is no command tree (Bedrock)
        self.players = players or (lambda: [])
        self.extra = tuple(extra)            # commands of the server software that the game does not know
        self.root = data.commands if data else {}

    # ---- public
    def complete(self, text: str) -> Result:
        lead = len(text) - len(text.lstrip())
        if text[lead:lead + 1] == "/":
            lead += 1
        if not self.d or not self.root.get("children"):
            return self._legacy(text, lead)
        res = Result()
        state = {"items": [], "usage": [], "deep": -1, "bad": None, "done": False}
        self._walk(self.root, text, lead, [], state)
        seen, items = set(), []
        for it in state["items"]:
            if (it.text, it.start) not in seen and it.text != text[it.start:]:
                seen.add((it.text, it.start))
                items.append(it)
        res.items = items[:LIMIT]
        res.usage = " | ".join(dict.fromkeys(u for u in state["usage"] if u))[:400]
        res.complete = state["done"]
        if not res.items and not state["usage"] and not state["done"] and state["bad"] is not None:
            at = state["bad"]
            first = text[lead:word_end(text, lead)]
            if at > lead or self._root_child(first) is not None:      # an unknown first word may be a plugin's
                res.error, res.error_at = text[at:word_end(text, at)] or text[at:], at
        return res

    # ---- walking the tree
    def _root_child(self, word: str):
        w = word[10:] if word.startswith("minecraft:") else word
        return self.root.get("children", {}).get(w)

    def _walk(self, node: dict, text: str, pos: int, trail: list, st: dict, first: bool = False):
        target = resolve(self.root, node)
        kids = target.get("children", {})
        first = target is self.root
        n = len(text)
        rest = text[pos:]
        if not rest and node.get("executable"):
            st["done"] = True
        if not kids:
            if rest and (st["bad"] is None or pos > st["bad"]):
                st["bad"] = pos
            return
        w_end = word_end(text, pos)
        word = text[pos:w_end]
        wl = word[10:] if first and word.startswith("minecraft:") else word
        shift = len(word) - len(wl)
        progressed = cands = False
        # 1) literals: an exact word wins over any argument that could also read it
        if w_end < n:
            for name, child in kids.items():
                if child.get("type") == "literal" and name == wl:
                    progressed = True
                    self._walk(child, text, w_end + 1, trail + [(name, word)], st)
            if progressed:
                return
        else:
            for name, child in kids.items():
                if child.get("type") != "literal" or not name.startswith(wl.lower()):
                    continue
                cands = True
                st["items"].append(Item(name, pos + shift, bool(resolve(self.root, child).get("children"))))
                if name == wl and child.get("executable"):
                    st["done"] = True
            if first:
                for name in self.extra:
                    if name.startswith(wl.lower()) and name not in kids:
                        st["items"].append(Item(name, pos + shift, False))
        # 2) arguments
        for name, child in kids.items():
            if child.get("type") != "argument":
                continue
            end, open_ = self._read(child, text, pos)
            if end < 0:
                continue
            if end < n and not open_:                       # fully typed: go on with the next word
                progressed = True
                self._walk(child, text, end + 1, trail + [(name, text[pos:end])], st)
            else:                                           # the cursor is inside this argument
                cands = True
                more = bool(resolve(self.root, child).get("children"))
                found = self._suggest(name, child, text, pos, trail)
                for it in found:
                    it.space = it.space and more
                    st["items"].append(it)
                if not found and child.get("parser") in ("minecraft:entity", "minecraft:game_profile"):
                    st["items"] += self._skip_target(child, text, pos, trail + [(name, "")])
                if rest and not open_ and child.get("executable"):
                    st["done"] = True
        if cands:
            st["usage"].append(self._usage_here(target, node, rest))
        elif not progressed and (st["bad"] is None or pos > st["bad"]):
            st["bad"] = pos

    def _skip_target(self, node: dict, text: str, pos: int, trail: list) -> list:
        """`give iron_b`: the player was left out and the word is not a player's name.

        Offer what the next argument would complete to (items, effects, ...) with a target put in front:
        the only player online, or everyone."""
        word = text[pos:]
        if not word or " " in word or word.startswith("@"):
            return []
        names = self.players()
        who = names[0] if len(names) == 1 else "@a"
        out = []
        for name, child in resolve(self.root, node).get("children", {}).items():
            if child.get("type") != "argument" or child.get("parser") in STRUCTURED - {
                    "minecraft:item_stack", "minecraft:item_predicate", "minecraft:block_state",
                    "minecraft:particle"}:
                continue
            more = bool(resolve(self.root, child).get("children"))
            for it in self._suggest(name, child, text, pos, trail):
                if it.start == pos and not it.text.endswith(("[", "{")):
                    out.append(Item(f"{who} {it.text}", pos, it.space and more))
        return out[:LIMIT]

    def _usage_here(self, target: dict, node: dict, rest: str) -> str:
        kids = target.get("children", {})
        if not kids:
            return ""
        optional = bool(node.get("executable"))
        word = rest.split(" ")[0] if rest else ""
        names = [(k, c) for k, c in kids.items()
                 if c.get("type") != "literal" or not word or k.startswith(word)] or list(kids.items())
        if len(names) == 1:
            return self._smart(names[0][0], names[0][1], optional, False)
        lits = [k for k, c in names if c.get("type") == "literal"]
        args = [self._smart(k, c, optional, False) for k, c in names if c.get("type") != "literal"]
        parts = args[:]
        if lits:
            shown = lits[:8] + (["…"] if len(lits) > 8 else [])
            parts.append(("[" if optional else "(") + "|".join(shown) + ("]" if optional else ")"))
        return " | ".join(parts)

    def _smart(self, name: str, node: dict, optional: bool, deep: bool, depth: int = 0) -> str:
        """Brigadier's 'smart usage': the rest of the syntax, with [optional] and (a|b) parts."""
        me = usage_text(name, node)
        me = f"[{me}]" if optional else me
        if deep or depth > 12:
            return me
        child_opt = bool(node.get("executable"))
        if node.get("redirect") is not None or (node.get("type") == "literal" and not node.get("children")
                                                and not node.get("executable")):
            red = node.get("redirect")
            return me + " " + ("..." if not red else "-> " + red[-1])
        kids = list(node.get("children", {}).items())
        if len(kids) == 1:
            u = self._smart(kids[0][0], kids[0][1], child_opt, child_opt, depth + 1)
            return me + " " + u if u else me
        if len(kids) > 1:
            us = list(dict.fromkeys(self._smart(k, c, child_opt, True, depth + 1) for k, c in kids))
            if len(us) == 1:
                return me + " " + (f"[{us[0]}]" if child_opt else us[0])
            shown = [usage_text(k, c) for k, c in kids[:8]] + (["…"] if len(kids) > 8 else [])
            return me + " " + ("[" if child_opt else "(") + "|".join(shown) + ("]" if child_opt else ")")
        return me

    # ---- reading one argument: (end, still open) or (-1, False) when it cannot be this argument
    def _read(self, node: dict, text: str, pos: int) -> tuple[int, bool]:
        parser = node.get("parser", "")
        props = node.get("properties") or {}
        n = len(text)
        if parser in ("minecraft:message",) or (parser == "brigadier:string" and props.get("type") == "greedy"):
            return n, pos >= n
        if parser in WORDS:
            need, i = WORDS[parser], pos
            for k in range(need):
                e = word_end(text, i)
                if not COORD.match(text[i:e]) or (e < n and e == i):
                    return -1, False
                if e >= n:
                    return n, k < need - 1 or e == i
                if k == need - 1:
                    return e, False
                i = e + 1
        if parser == "brigadier:string" and props.get("type") == "phrase" and text[pos:pos + 1] in ("\"", "'"):
            return scan(text, pos)
        if parser in STRUCTURED:
            end, open_ = scan(text, pos)
            tok = text[pos:end]
            if parser in ("minecraft:entity", "minecraft:game_profile") and tok and end < n:
                if not (tok.startswith("@") or NAME.match(tok)):
                    return -1, False
            return end, open_
        end = word_end(text, pos)
        tok = text[pos:end]
        whole = end < n
        if parser in ("brigadier:integer", "brigadier:long"):
            ok = INT.match(tok) if whole else (tok in ("", "-", "+") or INT.match(tok))
        elif parser in ("brigadier:float", "brigadier:double", "minecraft:angle"):
            ok = (NUM.match(tok) or (parser == "minecraft:angle" and COORD.match(tok))) if whole else \
                (tok in ("", "-", "+", ".", "~") or NUM.match(tok) or COORD.match(tok))
        elif parser == "brigadier:bool":
            ok = tok in ("true", "false") if whole else ("true".startswith(tok) or "false".startswith(tok))
        elif parser == "minecraft:time":
            ok = bool(re.match(r"^\d*\.?\d*[dst]?$", tok)) and (not whole or tok != "")
        elif parser in ("minecraft:int_range", "minecraft:float_range"):
            ok = bool(RANGE.match(tok)) and (not whole or tok != "")
        elif parser == "minecraft:gamemode":
            ok = tok in N.GAMEMODES if whole else any(g.startswith(tok) for g in N.GAMEMODES)
        else:
            ok = bool(tok) or not whole
        return (end, False) if ok else (-1, False)

    # ---- suggestions for the argument under the cursor
    def _suggest(self, name: str, node: dict, text: str, pos: int, trail: list) -> list:
        parser = node.get("parser", "")
        props = node.get("properties") or {}
        p = text[pos:]
        d = self.d

        def words(options, start=pos, part=p, space=True):
            low = part.lower()
            return [Item(o, start, space) for o in options if o.lower().startswith(low)]

        if parser == "brigadier:bool":
            return words(("true", "false"))
        if parser in ("minecraft:entity", "minecraft:score_holder", "minecraft:game_profile"):
            return self._entity(p, pos, parser)
        if parser in WORDS:
            parts = p.split(" ")
            left = WORDS[parser] - len(parts) + 1
            start = pos + len(p) - len(parts[-1])
            if parts[-1] == "":
                out = [Item(" ".join(["~"] * left), start, True)]
                if parser in ("minecraft:block_pos", "minecraft:vec3"):
                    out.append(Item(" ".join(["^"] * left), start, True))
                if left > 1:
                    out.append(Item("~", start, False))
                return out
            return []
        if parser in ("minecraft:item_stack", "minecraft:item_predicate"):
            return self._item(p, pos, parser == "minecraft:item_predicate")
        if parser in ("minecraft:block_state", "minecraft:block_predicate"):
            return self._block(p, pos, parser == "minecraft:block_predicate")
        if parser in ("minecraft:nbt_compound_tag", "minecraft:nbt_tag"):
            schema = self._nbt_schema(trail)
            if not p:
                return [Item("{", pos)]
            return self._nbt(p, pos, schema)
        if parser == "minecraft:nbt_path":
            schema = self._nbt_schema(trail) or {}
            if "." in p or "[" in p or "{" in p:
                return []
            return [Item(k, pos, True) for k in schema if k.lower().startswith(p.lower()) and k != "id"]
        if parser in ("minecraft:component", "minecraft:style"):
            if not p:
                return [Item('"', pos), Item("{", pos)]
            if p[0] in "{[":
                return self._nbt(p, pos, N.text_schema(d), json=not d.at_least(1, 21, 5))
            return []
        if parser == "minecraft:gamemode":
            return words(N.GAMEMODES)
        if parser in ("minecraft:color", "minecraft:team_color"):
            return words(N.COLORS + ("reset",))
        if parser == "minecraft:time":
            if p and re.match(r"^\d+\.?\d*$", p):
                return [Item(p + s, pos, True) for s in ("t", "s", "d")]
            return []
        if parser == "minecraft:entity_anchor":
            return words(("eyes", "feet"))
        if parser == "minecraft:swizzle":
            return words(N.SWIZZLE)
        if parser == "minecraft:operation":
            return [Item(o, pos, True) for o in N.OPERATIONS if o.startswith(p)]
        if parser == "minecraft:scoreboard_slot":
            return words(N.scoreboard_slots(d))
        if parser == "minecraft:objective_criteria":
            return words(N.CRITERIA)
        if parser in ("minecraft:item_slot", "minecraft:item_slots", "minecraft:slot_source"):
            return words(N.item_slots())
        if parser == "minecraft:template_mirror":
            return words(("none", "front_back", "left_right"))
        if parser == "minecraft:template_rotation":
            return words(("none", "clockwise_90", "counterclockwise_90", "180"))
        if parser == "minecraft:heightmap":
            return words(N.HEIGHTMAPS)
        if parser == "minecraft:angle" and not p:
            return [Item("~", pos, True)]
        if name == "timemarker":
            return words(("day", "noon", "night", "midnight"))
        reg = self._registry(name, parser, props)
        if reg:
            tags = parser in ("minecraft:resource_or_tag", "minecraft:resource_or_tag_key")
            return self._ids(reg, p, pos, tags=tags)
        return []

    def _registry(self, name: str, parser: str, props: dict) -> str:
        if props.get("registry"):
            return props["registry"].replace("minecraft:", "")
        if parser in PARSER_REG:
            return PARSER_REG[parser]
        if parser == "minecraft:resource_location":
            return NAME_REG.get(name, "")
        return ""

    def _ids(self, registry: str, p: str, start: int, tags: bool = False, quote: str = "", space: bool = True,
             bare: bool = False) -> list:
        d = self.d
        ids = d.ids(registry)
        if not ids and registry == "dimension":
            ids = list(N.DIMENSIONS)
        if not ids and registry == "worldgen/configured_feature":
            ids = d.ids("worldgen/feature")
        prefix = ""
        part = p.lstrip("\"'") if quote else p
        if part.startswith("!"):
            prefix, part = "!", part[1:]
        if tags and part.startswith("#"):
            prefix, part, ids = prefix + "#", part[1:], d.ids("tag/" + registry)
        low = part.lower()
        ns = "minecraft:"
        if low.startswith(ns):
            low = low[len(ns):]
        elif ":" in low:
            return []
        elif low and ns.startswith(low) and low != "m":
            low = ""
        first, second, third = [], [], []
        for i in ids:
            if i.startswith(low):
                first.append(i)
            elif "_" + low in i or "/" + low in i or "." + low in i:
                second.append(i)
            elif low in i:
                third.append(i)
        out = []
        for i in (first + second + third)[:LIMIT]:
            full = prefix + (i if bare else ns + i)
            out.append(Item(f"{quote}{full}{quote}", start, space))
        if tags and not prefix and not part:
            out.append(Item("#", start, False))
        return out

    # ---- players and @selectors
    def _entity(self, p: str, pos: int, parser: str) -> list:
        d = self.d
        if p.startswith("@") and "[" in p:
            inner_at = p.index("[") + 1
            inner = p[inner_at:]
            if find_top(inner, "]") >= 0:
                return []
            seg_at, seg = split_top(inner)[-1]
            base = pos + inner_at + seg_at
            lead = len(seg) - len(seg.lstrip())
            seg, base = seg.lstrip(), base + lead
            eq = find_top(seg, "=")
            if eq < 0:
                used = {s.split("=")[0].strip() for _a, s in split_top(inner)[:-1]}
                multi = {"tag", "type", "name", "nbt", "predicate", "gamemode", "team"}
                return [Item(o + "=", base) for o in N.SELECTOR_OPTIONS
                        if o.startswith(seg) and (o not in used or o in multi)]
            key, val = seg[:eq].strip(), seg[eq + 1:]
            vbase = base + eq + 1
            neg = "!" if val.startswith("!") else ""
            body = val[len(neg):]
            if key == "type":
                return self._ids("entity_type", val, vbase, tags=True, space=False)
            if key == "gamemode":
                return [Item(neg + g, vbase) for g in N.GAMEMODES if g.startswith(body)]
            if key == "sort":
                return [Item(s, vbase) for s in N.SORTS if s.startswith(val)]
            if key == "name":
                return [Item(neg + n, vbase) for n in self.players() if n.lower().startswith(body.lower())]
            if key == "nbt":
                if not body:
                    return [Item(neg + "{", vbase)]
                return self._nbt(body, vbase + len(neg), N.entity_schema(d))
            if key in ("scores", "advancements") and not val:
                return [Item("{", vbase)]
            if key == "predicate":
                return self._ids("predicate", val, vbase, space=False)
            if key == "limit" and not val:
                return [Item("1", vbase)]
            if key in ("distance", "level", "x_rotation", "y_rotation") and not val:
                return [Item("..", vbase)]
            return []
        sel = ["@a", "@p", "@r", "@s", "@e"] + (["@n"] if d.at_least(1, 21) else [])
        out = []
        low = p.lower()
        for n in self.players():
            if n.lower().startswith(low):
                out.append(Item(n, pos, True))
        for s in sel:
            if s.startswith(p):
                out.append(Item(s, pos, True))
        if p in sel:
            out.append(Item(p + "[", pos))
        if parser == "minecraft:score_holder" and "*".startswith(p):
            out.append(Item("*", pos, True))
        return out

    # ---- items: id, then [components] (1.20.5+) or {nbt}
    def _item(self, p: str, pos: int, predicate: bool) -> list:
        d = self.d
        modern = bool(d.ids("data_component_type"))
        cut = min([i for i in (p.find("["), p.find("{")) if i >= 0], default=-1)
        if cut < 0:
            out = self._ids("item", p, pos, tags=predicate)
            ident = p[10:] if p.startswith("minecraft:") else p
            if ident and ident in d.ids("item"):
                out.insert(0, Item(p + ("[" if modern else "{"), pos))
            if predicate and modern and "*".startswith(p):
                out.append(Item("*", pos, True))
            return out
        if p[cut] == "{":
            return self._nbt(p[cut:], pos + cut, N.item_tag(d))
        inner = p[cut + 1:]
        if find_top(inner, "]") >= 0:
            return []
        seg_at, seg = split_top(inner)[-1]
        base = pos + cut + 1 + seg_at
        lead = len(seg) - len(seg.lstrip())
        seg, base = seg.lstrip(), base + lead
        eq = find_top(seg, "=")
        values = N.component_values(d)
        if eq < 0:
            used = {s.split("=")[0].strip().lstrip("!").replace("minecraft:", "") for _a, s in split_top(inner)[:-1]}
            neg = "!" if seg.startswith("!") else ""
            part = seg[len(neg):]
            part = part[10:] if part.startswith("minecraft:") else part
            names = d.ids("data_component_type")
            known = [n for n in values if n in names]
            ordered = known + [n for n in names if n not in values]
            first = [n for n in ordered if n.startswith(part) and n not in used]
            rest = [n for n in ordered if part and part in n and n not in used and n not in first]
            return [Item(neg + n + ("" if neg else "="), base) for n in first + rest]
        key = seg[:eq].strip().replace("minecraft:", "")
        val = seg[eq + 1:]
        vbase = base + eq + 1
        entry = values.get(key)
        if entry is None:
            return [] if val else [Item("{", vbase)]
        if val[:1] in ("{", "["):
            return self._nbt(val, vbase, {"": entry}, wrapped=True)
        return self._values(entry, val, vbase)

    def _values(self, entry: N.E, part: str, start: int, inside: bool = False) -> list:
        """Example values for one key (ids come from the version's registry). inside: one element of a list."""
        d = self.d
        child = N.child_of(d, entry)
        if entry.many and not inside:
            out = [Item(v, start) for v in entry.values if v.startswith("[") and v.startswith(part)]
            if not part:
                out.insert(0, Item("[{" if child else "[", start))
            return out
        if child and inside:
            return [] if part else [Item("{", start)]
        out = []
        for v in entry.values:
            if v.startswith("["):
                if not entry.many and v.startswith(part):
                    out.append(Item(v, start))
            elif v.startswith("@id:"):
                out += self._ids(v[4:], part, start, quote='"', space=False)
            elif v.lower().startswith(part.lower()):
                out.append(Item(v, start))
        if child and not part and not inside:
            out.append(Item("{", start))
        return out

    # ---- blocks: id, then [state] and {nbt}
    def _block(self, p: str, pos: int, predicate: bool) -> list:
        d = self.d
        cut = min([i for i in (p.find("["), p.find("{")) if i >= 0], default=-1)
        if cut < 0:
            out = self._ids("block", p, pos, tags=predicate)
            ident = p[10:] if p.startswith("minecraft:") else p
            if ident and d.blocks.get(ident):
                out.insert(0, Item(p + "[", pos))
            return out
        ident = p[:cut].replace("minecraft:", "").lstrip("#")
        if p[cut] == "{" or "]" in p[cut:] and "{" in p[p.index("]"):]:
            at = p.index("{", cut)
            return self._nbt(p[at:], pos + at, N.block_schema(d))
        inner = p[cut + 1:]
        if "]" in inner:
            return []
        seg_at, seg = split_top(inner)[-1]
        base = pos + cut + 1 + seg_at
        props = d.blocks.get(ident, {})
        if "=" not in seg:
            used = {s.split("=")[0].strip() for _a, s in split_top(inner)[:-1]}
            return [Item(k + "=", base) for k in props if k.startswith(seg.strip()) and k not in used]
        key, val = seg.split("=", 1)
        return [Item(v, base + len(key) + 1) for v in props.get(key.strip(), []) if v.startswith(val)]

    # ---- NBT
    def _nbt_schema(self, trail: list):
        d = self.d
        names = [n for n, _t in trail]
        vals = dict(trail)
        if not names:
            return None
        if names[0] == "summon":
            kind = vals.get("entity", "").replace("minecraft:", "")
            return N.entity_schema(d, kind)
        if names[0] in ("data", "execute"):
            last = None
            for n in names:
                if n in ("entity", "block", "storage"):
                    last = n
            if last == "entity":
                return N.entity_schema(d)
            if last == "block":
                return N.block_schema(d)
            return None
        if names[0] in ("setblock", "fill", "clone"):
            return N.block_schema(d)
        if names[0] in ("give", "item", "clear"):
            return N.item_tag(d)
        return None

    def _nbt(self, s: str, base: int, schema, json: bool = False, wrapped: bool = False) -> list:
        """Keys and values at the cursor inside SNBT/JSON text `s` (which starts at input index `base`)."""
        d = self.d
        stack = []                       # frames: [kind, key, used keys]
        tok, i, n = 0, 0, len(s)
        while i < n:
            c = s[i]
            if c in "\"'":
                j = i + 1
                while j < n and s[j] != c:
                    j += 2 if s[j] == "\\" else 1
                if j >= n:
                    break
                i = j + 1
                continue
            if c in "{[":
                stack.append([c, None, []])
                tok = i + 1
            elif c in "}]":
                if stack:
                    stack.pop()
                tok = i + 1
            elif c == ":" and stack and stack[-1][0] == "{" and stack[-1][1] is None:
                stack[-1][1] = s[tok:i].strip().strip("\"'")
                tok = i + 1
            elif c == ";" and stack and stack[-1][0] == "[":
                tok = i + 1
            elif c == ",":
                if stack and stack[-1][0] == "{":
                    stack[-1][2].append(stack[-1][1])
                    stack[-1][1] = None
                tok = i + 1
            elif c == " " and tok == i:
                tok = i + 1
            i += 1
        if not stack:
            return []
        part = s[tok:]
        start = base + tok
        cur, entry, frames = schema, None, stack
        if wrapped:                      # the text is the value of one known key (an item component)
            entry = schema[""]
            cur = N.child_of(d, entry)
            if stack[0][0] == "[":
                frames = stack[1:]
                if not frames:
                    return self._values(entry, part, start, inside=True)
        for idx, f in enumerate(frames):
            last = idx == len(frames) - 1
            if f[0] == "{":
                if last:
                    return self._nbt_keys(cur, f, part, start, json)
                entry = cur.get(f[1]) if isinstance(cur, dict) else None
                cur = N.child_of(d, entry)
            elif last:                   # a list: its elements belong to the key that holds it
                return self._values(entry, part, start, inside=True) if entry is not None else []
        return []

    def _nbt_keys(self, cur, frame, part: str, start: int, json: bool) -> list:
        d = self.d
        _kind, key, used = frame
        by_id = isinstance(cur, str) and cur.startswith("@keys:")
        if key is None:                  # typing a key
            bare = part.strip("\"'")
            low = bare.lower()
            if by_id:                    # ids used as keys: {sharpness:5}
                low = low.replace("minecraft:", "")
                ids = [i for i in d.ids(cur[6:]) if i not in used]
                hits = [i for i in ids if i.startswith(low)] + [i for i in ids if low and low in i
                                                                and not i.startswith(low)]
                return [Item(i + ":", start) for i in hits][:LIMIT]
            if not isinstance(cur, dict):
                return []
            q = '"' if json else ""
            keys = [k for k in cur if k and k not in used]
            hits = [k for k in keys if k.lower().startswith(low)]
            hits += [k for k in keys if low and low in k.lower() and k not in hits]
            return [Item(f"{q}{k}{q}:", start) for k in hits]
        if by_id:
            return [Item(v, start) for v in ("1", "3", "5", "10", "255") if v.startswith(part)]
        entry = cur.get(key) if isinstance(cur, dict) else None
        return self._values(entry, part, start) if entry is not None else []

    # ---- before 1.13: no command tree, just the usual commands
    def _legacy(self, text: str, lead: int) -> Result:
        t = text[lead:]
        res = Result()
        if " " in t.rstrip(" ") or not t:
            last = t.split(" ")[-1]
            if t and last != t:
                res.items = [Item(n, len(text) - len(last), True) for n in self.players()
                             if n.lower().startswith(last.lower()) and n != last]
            if not t:
                res.items = [Item(c.strip(), lead, c.endswith(" ")) for c in self.legacy]
            return res
        res.items = [Item(c.strip(), lead, c.endswith(" ")) for c in self.legacy
                     if c.startswith(t.lower()) and c.strip() != t]
        return res
