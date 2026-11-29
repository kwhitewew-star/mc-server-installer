"""A small reader for SNBT, the text form of NBT that `/data get` prints.

    {Health: 20.0f, Pos: [1.5d, 64.0d, -3.2d], Inventory: [{Slot: 0b, id: "minecraft:stone", count: 64}]}

Numbers lose their type letter (20.0f -> 20.0, 0b -> 0); typed arrays ([I; 1, 2]) become lists.
"""

from __future__ import annotations

import re

NUM = re.compile(r"[+-]?(?:\d+\.?\d*|\.\d+)(?:e[+-]?\d+)?[bBsSlLfFdD]?$")
BARE = re.compile(r"[A-Za-z0-9_\-.+:]+")
KEY = re.compile(r"[A-Za-z0-9_\-.+]+")


class SnbtError(ValueError):
    pass


def loads(text: str):
    p = _Parser(text)
    value = p.value()
    p.ws()
    return value


def from_data_get(line: str):
    """The value in a `/data get` answer ("Steve has the following entity data: {...}"), or None."""
    i = line.find(": ")
    while i >= 0:
        rest = line[i + 2:].lstrip()
        if rest[:1] in "{[\"'" or NUM.match(rest.split(" ")[0] or "x"):
            try:
                return loads(rest)
            except SnbtError:
                pass
        i = line.find(": ", i + 2)
    return None


class _Parser:
    def __init__(self, s: str):
        self.s, self.i = s, 0

    def ws(self):
        while self.i < len(self.s) and self.s[self.i] in " \t\r\n":
            self.i += 1

    def peek(self) -> str:
        self.ws()
        return self.s[self.i] if self.i < len(self.s) else ""

    def expect(self, ch: str):
        if self.peek() != ch:
            raise SnbtError(f"expected {ch!r} at {self.i}")
        self.i += 1

    def value(self):
        c = self.peek()
        if c == "{":
            return self.compound()
        if c == "[":
            return self.list()
        if c in "\"'":
            return self.string()
        return self.scalar()

    def compound(self) -> dict:
        self.expect("{")
        out = {}
        if self.peek() == "}":
            self.i += 1
            return out
        while True:
            key = self.string() if self.peek() in "\"'" else self.word(KEY)
            self.expect(":")
            out[key] = self.value()
            c = self.peek()
            self.i += 1
            if c == "}":
                return out
            if c != ",":
                raise SnbtError(f"expected , or }} at {self.i}")

    def list(self) -> list:
        self.expect("[")
        if self.s[self.i:self.i + 2] in ("B;", "I;", "L;"):     # typed array
            self.i += 2
        out = []
        if self.peek() == "]":
            self.i += 1
            return out
        while True:
            out.append(self.value())
            c = self.peek()
            self.i += 1
            if c == "]":
                return out
            if c != ",":
                raise SnbtError(f"expected , or ] at {self.i}")

    def string(self) -> str:
        q = self.s[self.i]
        self.i += 1
        buf = []
        while self.i < len(self.s):
            c = self.s[self.i]
            if c == "\\" and self.i + 1 < len(self.s):
                buf.append(self.s[self.i + 1])
                self.i += 2
                continue
            if c == q:
                self.i += 1
                return "".join(buf)
            buf.append(c)
            self.i += 1
        raise SnbtError("unterminated string")

    def word(self, pattern=BARE) -> str:
        self.ws()
        m = pattern.match(self.s, self.i)
        if not m:
            raise SnbtError(f"expected a name at {self.i}")
        self.i = m.end()
        return m.group(0)

    def scalar(self):
        w = self.word()
        if w in ("true", "false"):
            return w == "true"
        if NUM.match(w):
            body = w[:-1] if w[-1] in "bBsSlLfFdD" and not w[-1].isdigit() else w
            try:
                return float(body) if any(ch in body for ch in ".eE") or w[-1] in "fFdD" else int(body)
            except ValueError:
                return w
        return w
