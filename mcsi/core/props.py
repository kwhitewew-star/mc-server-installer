"""Reading and updating server.properties without losing other keys, comments or order."""

from __future__ import annotations

import re
from pathlib import Path


def unescape(v: str) -> str:
    """Java .properties escapes: \\uXXXX, \\: \\= \\n \\t \\\\"""
    out, i = [], 0
    while i < len(v):
        c = v[i]
        if c == "\\" and i + 1 < len(v):
            n = v[i + 1]
            if n == "u" and re.fullmatch(r"[0-9a-fA-F]{4}", v[i + 2:i + 6] or ""):
                out.append(chr(int(v[i + 2:i + 6], 16)))
                i += 6
                continue
            out.append({"n": "\n", "t": "\t", "r": "\r"}.get(n, n))
            i += 2
            continue
        out.append(c)
        i += 1
    return "".join(out)


def escape(v: str) -> str:
    out = v.replace("\\", "\\\\").replace("\n", "\\n")
    return "".join(c if ord(c) < 128 else f"\\u{ord(c):04x}" for c in out)


def read(path: Path) -> dict[str, str]:
    d: dict[str, str] = {}
    try:
        text = Path(path).read_text(encoding="utf-8", errors="replace")
    except OSError:
        return d
    for line in text.splitlines():
        s = line.strip()
        if not s or s[0] in "#!":
            continue
        m = re.match(r"^((?:\\.|[^=:\s\\])+)\s*[=:]?\s*(.*)$", s)
        if m:
            d[unescape(m.group(1))] = unescape(m.group(2))
    return d


def as_value(v) -> str:
    if isinstance(v, bool):
        return "true" if v else "false"
    return str(v)


def update(path: Path, changes: dict) -> None:
    """Change some keys; everything else in the file (comments, order, unknown keys) stays as it was."""
    path = Path(path)
    try:
        lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        lines = ["#Minecraft server properties"]
    left = {k: as_value(v) for k, v in changes.items()}
    out = []
    for line in lines:
        s = line.strip()
        m = re.match(r"^((?:\\.|[^=:\s\\])+)\s*[=:]", s) if s and s[0] not in "#!" else None
        k = unescape(m.group(1)) if m else None
        if k is not None and k in left:
            out.append(f"{k}={escape(left.pop(k))}")
        else:
            out.append(line)
    out += [f"{k}={escape(v)}" for k, v in left.items()]
    write_safely(path, "\n".join(out) + "\n")


def write_safely(path: Path, text: str, tries: int = 8) -> None:
    """Write a small text file on Windows, where another program (a running server, antivirus, OneDrive,
    an editor) may hold it for a moment, or the file is marked read-only."""
    import os
    import stat
    import time
    path = Path(path)
    try:
        if path.exists() and not os.access(path, os.W_OK):
            os.chmod(path, stat.S_IWRITE | stat.S_IREAD)
    except OSError:
        pass
    tmp = path.with_name(path.name + ".tmp")
    last: Exception | None = None
    for i in range(tries):
        try:
            tmp.write_text(text, encoding="utf-8")
            os.replace(tmp, path)
            return
        except PermissionError as e:           # replacing is refused while someone has the file open:
            last = e                            # writing into it usually still works
            try:
                with open(path, "w", encoding="utf-8") as f:
                    f.write(text)
                tmp.unlink(missing_ok=True)
                return
            except PermissionError as e2:
                last = e2
            time.sleep(0.15 * (i + 1))
    try:
        tmp.unlink(missing_ok=True)
    except OSError:
        pass
    raise PermissionError(f"{path.name} is locked by another program (or read-only): {last}")


def typed(raw: str, default):
    """Turn a text value back into the default's type (bool/int/str)."""
    if isinstance(default, bool):
        return raw.strip().lower() == "true"
    if isinstance(default, int):
        try:
            return int(raw.strip())
        except ValueError:
            return default
    return raw
