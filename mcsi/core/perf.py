"""Server speed: which command reports it on each server type, reading its answer, and lag detection.

TPS = game ticks per second (20 is full speed). MSPT = milliseconds one tick takes (under 50 keeps 20 TPS).
"""

from __future__ import annotations

import re
import time
from collections import deque
from dataclasses import dataclass, field
from typing import Optional

BUKKIT = ("paper", "purpur", "spigot", "bukkit", "folia", "pufferfish", "leaf", "gale", "leaves", "kindling", "luminol", "canvas", "tessera", "etheriummc", "foliaforall", "universalfolia", "mohist", "youer", "arclight",
          "banner")
# Paper / Spigot `tps`:        TPS from last 1m, 5m, 15m: *20.0, 19.98, 20.0
PAPER_TPS = re.compile(r"TPS from last 1m, 5m, 15m:\s*\*?([\d.]+)")
# vanilla `tick query` (1.20.3+): Average time per tick: 1.2ms (Target: 50.0ms)
VANILLA_MSPT = re.compile(r"Average time per tick:\s*([\d.]+)\s*ms", re.I)
VANILLA_RATE = re.compile(r"Target tick rate:\s*([\d.]+)", re.I)
# Forge `forge tps`:           Overall: Mean tick time: 1.234 ms. Mean TPS: 20.000
FORGE = re.compile(r"Overall\s*:\s*Mean tick time:\s*([\d.]+)\s*ms\.?\s*Mean TPS:\s*([\d.]+)", re.I)
# NeoForge `neoforge tps`:     Overall: 20.000 TPS (1.234 ms/tick)
NEOFORGE = re.compile(r"Overall\s*:\s*([\d.]+)\s*TPS\s*\(([\d.]+)\s*ms/tick\)", re.I)
# Lines that only answer the dashboard's own speed question (kept out of the console).
ANSWER = re.compile(r"TPS from last|Average time per tick|Target tick rate|The game is (?:running normally|"
                    r"frozen|sprinting|stepping)|Percentiles:|Mean tick time|Overall\s*:.*TPS|ms/tick", re.I)

LAG_TPS = 15.0           # below this the game visibly slows down
LAG_SAMPLES = 3          # ... for this many checks in a row (checks are 10 s apart)


UNKNOWN = re.compile(r"Unknown or incomplete command|Unknown command|Incorrect argument for command|"
                     r"알 수 없는 명령어|不明なコマンド|未知的命令", re.I)


def speed_command(kind: str, data=None, mc: str = "") -> str:
    """The console command that reports TPS on this server ("" = none: only CPU and memory are shown)."""
    from .bedrock import is_bedrock
    from .versions import at_least
    k = (kind or "").lower()
    if is_bedrock(k):
        return ""          # Bedrock servers have no short speed command (CPU, memory and players are still shown)
    if k in BUKKIT:
        return "tps"
    if k == "neoforge":
        return "neoforge tps" if not mc or at_least(mc, 1, 20, 2) else "forge tps"
    if k == "forge":
        return "forge tps"
    if data is not None and getattr(data, "exact", True):
        return "tick query" if data.has("tick", "query") else ""
    return "tick query" if mc and at_least(mc, 1, 20, 3) else ""


def parse(line: str, state: Optional[dict] = None) -> Optional[dict]:
    """TPS / MSPT from one console line ({"tps": .., "mspt": ..}), or None.

    `state` carries the target tick rate between the lines of the multi-line vanilla answer."""
    m = PAPER_TPS.search(line)
    if m:
        tps = min(20.0, float(m.group(1)))     # Paper / Spigot may report a hair over 20; the game caps at 20
        return {"tps": tps, "mspt": None}
    m = NEOFORGE.search(line)
    if m:
        return {"tps": min(20.0, float(m.group(1))), "mspt": float(m.group(2))}
    m = FORGE.search(line)
    if m:
        return {"tps": min(20.0, float(m.group(2))), "mspt": float(m.group(1))}
    m = VANILLA_RATE.search(line)
    if m and state is not None:
        state["rate"] = float(m.group(1))
        return None
    m = VANILLA_MSPT.search(line)
    if m:
        mspt = float(m.group(1))
        rate = (state or {}).get("rate", 20.0)
        tps = min(rate, 1000.0 / mspt) if mspt > 0 else rate
        return {"tps": round(tps, 2), "mspt": mspt}
    return None


@dataclass
class Sample:
    t: float
    cpu: float = 0.0             # % of one CPU core like Task Manager (0 – 100 · cores)
    mem: float = 0.0             # MB held by the whole Java process
    players: int = 0
    tps: Optional[float] = None
    mspt: Optional[float] = None
    heap: Optional[float] = None  # MB of the Java heap really in use (None: jcmd not available)


@dataclass
class History:
    """The last hour of samples (one every 5 seconds) and the lag watch."""
    samples: deque = field(default_factory=lambda: deque(maxlen=720))
    low: int = 0
    lag_since: float = 0.0
    last_tps: Optional[float] = None
    last_mspt: Optional[float] = None

    def add(self, s: Sample) -> None:
        self.samples.append(s)

    def speed(self, tps: Optional[float], mspt: Optional[float]) -> Optional[str]:
        """Record a TPS answer. Returns "lag" when the server just became slow, "ok" when it recovered."""
        self.last_tps, self.last_mspt = tps, mspt if mspt is not None else self.last_mspt
        if tps is None:
            return None
        if tps < LAG_TPS:
            self.low += 1
            if self.low == LAG_SAMPLES:
                self.lag_since = time.time()
                return "lag"
        else:
            was = self.low >= LAG_SAMPLES
            self.low = 0
            if was:
                self.lag_since = 0.0
                return "ok"
        return None

    def window(self, seconds: float) -> list:
        cut = time.time() - seconds
        return [s for s in self.samples if s.t >= cut]

    def clear(self) -> None:
        self.samples.clear()
        self.low = 0
        self.lag_since = 0.0
        self.last_tps = self.last_mspt = None
