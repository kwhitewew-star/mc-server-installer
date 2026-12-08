"""Command completion for Bedrock servers, from the command list Mojang publishes (assets/bedrock_commands.json.gz).

Bedrock commands are a set of overloads: lists of typed parameters. complete(text) reads the words typed so far,
keeps the overloads they still fit, and offers what can come next: command names, enum values (items, blocks,
entities, effects, game rules...), players and selectors, `~` coordinates, true/false. It gives the same Result
as the Java completer (mcsi.core.complete), so the console shows both the same way.
"""

from __future__ import annotations

import gzip
import json
import re
from functools import lru_cache
from pathlib import Path
from typing import Callable, Optional

from .complete import LIMIT, Item, Result, scan

DATA = Path(__file__).resolve().parent.parent / "assets" / "bedrock_commands.json.gz"
NUM = re.compile(r"^[+-]?(\d+\.?\d*|\.\d+)$")
INT = re.compile(r"^[+-]?\d+$")
COORD = re.compile(r"^([~^][+-]?(\d+\.?\d*|\.\d+)?|[+-]?(\d+\.?\d*|\.\d+))$")
RANGE = re.compile(r"^!?[+-]?\d*(\.\.)?[+-]?\d*$")
SELECTORS = ["@a", "@p", "@r", "@e", "@s", "@initiator"]
SELECTOR_KEYS = ["type=", "name=", "c=", "r=", "rm=", "x=", "y=", "z=", "dx=", "dy=", "dz=", "tag=", "family=",
                 "m=", "l=", "lm=", "rx=", "rxm=", "ry=", "rym=", "scores=", "hasitem=", "haspermission=",
                 "has_property="]
OPERATORS = ["=", "+=", "-=", "*=", "/=", "%=", "<", ">", "><"]
COMPARE = ["<", "<=", "=", ">=", ">"]
# Parameters made of several words
WORDS = {"POSITION": 3, "POSITION_FLOAT": 3}
# Values the server fills in from the world; these are the usual ones
HINTS = {"CLOCK_TIMEMARKER_NAME": ["day", "night", "noon", "midnight", "sunrise", "sunset"]}
# Parameters that take the rest of the line
REST = {"MESSAGE_ROOT", "RAWTEXT", "CODEBUILDERARGS"}
# Parameters written in brackets (may hold spaces)
STRUCTURED = {"JSON_OBJECT", "BLOCK_STATE_ARRAY"}

# Console commands of the server software itself (no syntax given: anything may follow)
EXTRA = {
    "bds": ["save hold", "save query", "save resume"],
    "endstone": ["plugins", "version", "status"],
    "levilamina": ["ll", "mods"],
    "liteloaderbds": ["ll", "ll list", "ll load", "ll unload", "ll reload", "ll version"],
    "pmmp": ["plugins", "version", "status", "gc", "timings", "dumpmemory", "ban", "ban-ip", "banlist", "pardon",
             "pardon-ip", "whitelist", "save-all", "save-on", "save-off", "defaultgamemode", "seed", "transferserver"],
    "nukkit": ["plugins", "version", "status", "gc", "timings", "ban", "ban-ip", "banlist", "pardon", "pardon-ip",
               "whitelist", "save-all", "save-on", "save-off", "defaultgamemode", "seed", "debugpaste"],
    "dragonfly": [],
}
# What each family understands of Mojang's list (None = all of it)
ONLY = {"dragonfly": {"list", "say", "stop", "help"}}


@lru_cache(maxsize=1)
def load() -> dict:
    try:
        return json.loads(gzip.decompress(DATA.read_bytes()))
    except (OSError, ValueError):
        return {"commands": {}, "enums": {}}


def items() -> list[str]:
    """Bedrock item ids (for the Players tab)."""
    return list(load()["enums"].get("ITEM", []))


def effects() -> list[str]:
    return list(load()["enums"].get("EFFECT", []))


class BedrockCompleter:
    def __init__(self, family: str = "bds", kind: str = "", players: Optional[Callable[[], list]] = None):
        d = load()
        self.enums: dict = d.get("enums", {})
        only = ONLY.get(family)
        self.commands: dict = {n: c for n, c in d.get("commands", {}).items() if only is None or n in only}
        self.names: dict = {}
        for n, c in self.commands.items():
            self.names[n] = n
            for a in c.get("aliases", []):
                self.names.setdefault(a, n)
        for w in EXTRA.get(kind, []) + EXTRA.get(family, []):
            head = w.split()[0]
            if head not in self.names:
                self.commands[head] = {"aliases": [], "overloads": [[["...", "REST_ANY", True]]], "extra": True}
                self.names[head] = head
        self.players = players or (lambda: [])

    # ---------------------------------------------------------------- reading
    def _token_end(self, text: str, pos: int, typ: str) -> tuple[int, bool]:
        """End of the parameter starting at pos (several words for coordinates). Also: is it still open?"""
        if typ in REST or typ == "REST_ANY":
            return len(text), True
        if typ in STRUCTURED or (pos < len(text) and text[pos] in "@\"{["):
            end, open_ = scan(text, pos)
            return end, open_
        n = WORDS.get(typ, 1)
        end = pos
        for i in range(n):
            nxt = text.find(" ", end)
            if nxt < 0:
                return len(text), True
            if i < n - 1:
                end = nxt + 1
            else:
                end = nxt
        return end, False

    def _enum(self, typ: str) -> Optional[list]:
        if typ == "OPERATOR":
            return OPERATORS
        if typ == "COMPAREOPERATOR":
            return COMPARE
        return self.enums.get(typ) or HINTS.get(typ)

    def _fits(self, typ: str, word: str) -> bool:
        """Does a whole word fit the parameter type?"""
        w = word.strip()
        if typ in ("INT", "WILDCARDINT"):
            return bool(INT.match(w)) or (typ == "WILDCARDINT" and w == "*")
        if typ in ("VAL", "RVAL"):
            return bool(NUM.match(w)) or (typ == "RVAL" and bool(COORD.match(w)))
        if typ.startswith("POSTFIX_"):
            return bool(re.match(rf"^[+-]?\d+{typ[-1]}?$", w, re.I))
        if typ in WORDS:
            parts = w.split()
            return len(parts) == WORDS[typ] and all(COORD.match(p) for p in parts)
        if typ == "FULLINTEGERRANGE":
            return bool(RANGE.match(w)) and w not in ("", "!")
        if typ in ("SELECTION", "WILDCARDSELECTION"):
            return w.startswith("@") or w.startswith('"') or (typ == "WILDCARDSELECTION" and w == "*") or \
                bool(re.match(r"^[^\s@]+$", w))
        if typ == "JSON_OBJECT":
            return w.startswith("{")
        if typ == "BLOCK_STATE_ARRAY":
            return w.startswith("[")
        vals = self._enum(typ)
        if vals:
            low = w.lower()
            low = low[len("minecraft:"):] if low.startswith("minecraft:") else low
            return any(v.lower() == low for v in vals)
        return bool(w)                              # ID, PATHCOMMAND, ... or an enum filled in by the world

    # ---------------------------------------------------------------- completion
    def complete(self, text: str) -> Result:
        lead = len(text) - len(text.lstrip())
        if text[lead:lead + 1] == "/":
            lead += 1
        return self._command(text, lead)

    def _command(self, text: str, pos: int) -> Result:
        end = text.find(" ", pos)
        if end < 0:                                 # still typing the command name
            part = text[pos:].lower()
            names = sorted(n for n in self.names if n.startswith(part))
            res = Result(items=[Item(n, pos, True) for n in names[:LIMIT]])
            if not names and part:
                res.error, res.error_at = part, pos
            if part in self.names:
                res.usage = self._usage(self.commands[self.names[part]]["overloads"], 0)
            return res
        name = text[pos:end].lower()
        if name not in self.names:
            return Result(error=name, error_at=pos)
        cmd = self.commands[self.names[name]]
        return self._params(text, end + 1, [(o, 0) for o in cmd["overloads"]])

    def _params(self, text: str, pos: int, cands: list) -> Result:
        """Follow the overloads `cands` ((params, index) pairs) from pos to the end of the text."""
        while True:
            while pos < len(text) and text[pos] == " ":
                pos += 1
            # chained commands: execute ... run <command> / execute <subcommand> ...
            for o, i in [(o, i) for o, i in cands if i < len(o)]:
                typ = o[i][1]
                if typ == "CODEBUILDERARGS":
                    return self._command(text, pos)
                if typ == "EXECUTECHAINEDOPTION_0" and "execute" in self.commands:
                    cands = [(ov, 0) for ov in self.commands["execute"]["overloads"]]
                    break
            live = [(o, i) for o, i in cands if i < len(o)]
            if pos >= len(text):                    # at the cursor: nothing typed for the next parameter yet
                return self._offer(text, pos, cands, "")
            ends = {}
            for o, i in live:
                ends.setdefault(o[i][1], self._token_end(text, pos, o[i][1]))
            if not ends:
                extra = text[pos:].split(" ", 1)[0]
                return Result(error=extra, error_at=pos)
            # the parameter the cursor is in (its word reaches the end of the text)
            if any(e >= len(text) for e, _o in ends.values()):
                return self._offer(text, pos, cands, text[pos:])
            nxt = []
            for o, i in live:
                e, _o = ends[o[i][1]]
                if self._fits(o[i][1], text[pos:e]):
                    nxt.append((o, i + 1, e))
            if not nxt:
                return Result(error=text[pos:min(ends.values())[0]], error_at=pos,
                              usage=self._usage([o for o, _i in live], live[0][1]))
            # all fitting overloads continue from the same place only if their words were equally long
            first_end = nxt[0][2]
            cands = [(o, i) for o, i, e in nxt if e == first_end]
            pos = first_end

    def _offer(self, text: str, pos: int, cands: list, part: str) -> Result:
        res = Result()
        live = [(o, i) for o, i in cands if i < len(o)]
        res.complete = any(all(p[2] for p in o[i:]) for o, i in cands) or \
            any(o[i][1] in REST and part.strip() and all(p[2] for p in o[i + 1:]) for o, i in live)
        if not live:
            if part.strip():
                res.error, res.error_at = part.strip(), pos
            return res
        seen = set()
        for o, i in live:
            typ = o[i][1]
            for it in self._suggest(typ, o[i][0], part, pos):
                if it.text not in seen:
                    seen.add(it.text)
                    res.items.append(it)
        res.items = res.items[:LIMIT]
        res.usage = self._usage([o for o, _i in live], live[0][1])
        return res

    def _usage(self, overloads: list, i: int) -> str:
        """The syntax from parameter i on, of the first overload (the others are in the suggestions)."""
        if not overloads:
            return ""
        o = overloads[0]
        out = []
        for name, typ, opt in o[i:]:
            if typ == "REST_ANY":
                continue
            vals = self._enum(typ)
            label = vals[0] if vals and len(vals) == 1 else f"{name}: {typ.lower()}"
            out.append(f"[{label}]" if opt else f"<{label}>" if not (vals and len(vals) == 1) else label)
        more = len(overloads) - 1
        return " ".join(out) + (f"   (+{more})" if more > 0 and out else "")

    def _suggest(self, typ: str, name: str, part: str, pos: int) -> list:
        def words(options, start=pos, p=part, space=True):
            low = p.lower()
            pre = "minecraft:" if low.startswith("minecraft:") else ""
            low = low[len(pre):]
            out = [Item(pre + o, start, space) for o in options if o.lower().startswith(low)]
            return sorted(out, key=lambda x: (len(x.text) > len(p) + 40, x.text))

        if typ in REST or typ == "REST_ANY":
            return []
        if typ in ("SELECTION", "WILDCARDSELECTION"):
            if "[" in part:
                return self._selector(part, pos)
            opts = SELECTORS + [n if " " not in n else f'"{n}"' for n in self.players()]
            if typ == "WILDCARDSELECTION":
                opts.append("*")
            return words(opts)
        if typ in WORDS:
            done = part.split(" ")
            cur = done[-1]
            start = pos + len(part) - len(cur)
            more = len(done) < WORDS[typ]
            return words(["~", "^"], start, cur, more) if not cur else []
        if typ == "RVAL":
            return words(["~"], space=True) if not part else []
        vals = self._enum(typ)
        if vals:
            return words(vals)
        if typ in ("INT", "VAL", "WILDCARDINT") or typ.startswith("POSTFIX_"):
            return []
        return []

    def _selector(self, part: str, pos: int) -> list:
        """Inside @e[...]: keys, then values for type= / m= / family=."""
        i = max(part.rfind("["), part.rfind(","))
        cur = part[i + 1:]
        start = pos + i + 1
        if "=" in cur:
            key, val = cur.split("=", 1)
            neg = "!" if val.startswith("!") else ""
            val = val[len(neg):]
            vals = {"type": self.enums.get("ENTITYTYPE", []), "m": ["survival", "creative", "adventure", "spectator"],
                    "family": ["monster", "undead", "player", "mob", "animal"]}.get(key.strip(), [])
            s2 = start + len(key) + 1 + len(neg)
            return sorted((Item(v, s2, False) for v in vals if v.lower().startswith(val.lower())),
                          key=lambda x: x.text)[:LIMIT]
        return [Item(k, start, False) for k in SELECTOR_KEYS if k.startswith(cur.strip())]
