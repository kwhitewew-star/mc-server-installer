"""Unpacking archives safely (.zip, .tar.gz, .tar.xz …), the same way on every Python version.

An archive can name files outside the folder it is unpacked into ("../x", "/etc/x", "C:\\x"), or hold a link
that points outside and then a file "under" that link. Python 3.12's tar "data" filter blocks this, but older
Pythons (and zipfile) do not on their own, so every archive the app unpacks goes through here:

* every name must stay inside the destination, checked by path components (a sibling folder such as
  "server-evil" next to "server" is outside, even though its name starts the same);
* files are written by this code, never through a link: a path whose folders include a link is refused;
* tar symbolic and hard links are kept only when they point inside the destination (runtimes such as PHP ship
  library links); they are made after all files, so nothing is ever written through them;
* devices, FIFOs and other special entries are skipped; zip entries marked as links are refused.
"""

from __future__ import annotations

import os
import re
import shutil
import stat
import tarfile
import zipfile
from pathlib import Path, PurePosixPath
from typing import Callable, Optional

from ..i18n import _


class UnsafeArchive(ValueError):
    pass


# Big modpacks and big worlds can hold several hundred thousand files, so the file count only stops absurd
# archives; the real guard is the free-space check below.
MAX_FILES = 10_000_000
SPARE_BYTES = 512 * 1024 * 1024       # always leave this much free on the disk


def _free_bytes(dest: Path) -> int:
    p = Path(dest)
    while not p.exists() and p.parent != p:
        p = p.parent
    try:
        return shutil.disk_usage(p).free
    except OSError:
        return 1 << 62


def _check_size(archive: Path, dest: Path, total: int, count: int, max_bytes: Optional[int]) -> None:
    """Refuse archives that unpack to more files or bytes than allowed, or than the disk has room for (an archive
    of a few MB can claim many GB: it would fill the disk)."""
    if count > MAX_FILES:
        raise UnsafeArchive(_("{0} holds too many files ({1}).").format(archive.name, count))
    if max_bytes is not None and total > max_bytes:
        raise UnsafeArchive(_("{0} would unpack to {1:.1f} GB, more than allowed ({2:.1f} GB).").format(
            archive.name, total / 1e9, max_bytes / 1e9))
    free = _free_bytes(dest)
    if total + SPARE_BYTES > free:
        raise UnsafeArchive(_("Not enough disk space to unpack {0}: it needs {1:.1f} GB, {2:.1f} GB is free.").format(
            archive.name, (total + SPARE_BYTES) / 1e9, free / 1e9))


def _rel_parts(name: str) -> tuple[str, ...]:
    """The member name as safe relative path parts ("" = nothing to write, e.g. "./")."""
    n = name.replace("\\", "/")
    if n.startswith("/") or re.match(r"^[A-Za-z]:", n) or n.startswith("//"):
        raise UnsafeArchive(_("Unsafe path in the archive: {0}").format(name))
    parts = tuple(p for p in PurePosixPath(n).parts if p not in ("", "."))
    if ".." in parts:
        raise UnsafeArchive(_("Unsafe path in the archive: {0}").format(name))
    return parts


def _resolved(p: Path) -> tuple[str, ...]:
    """The real path of p as comparable parts: links in the part that exists are resolved, the rest is
    appended as written. (os.path.realpath on a path that does not exist yet can come back in a different form
    on Windows than for the same folder once it exists, e.g. while parallel downloads create it, which made
    a safe "mods/x.jar" look outside.)"""
    p = Path(os.path.abspath(p))
    tail = []
    while not p.exists() and p.parent != p:
        tail.append(p.name)
        p = p.parent
    base = Path(os.path.realpath(p)).joinpath(*reversed(tail))
    return tuple(os.path.normcase(x) for x in base.parts)


def inside(root: Path, target: Path) -> bool:
    """Is target root itself or below it (compared by path components, links resolved, case as the OS does)?"""
    r, t = _resolved(root), _resolved(target)
    return len(t) >= len(r) and t[:len(r)] == r


def target_for(root: Path, name: str) -> Optional[Path]:
    """Where a member goes: inside root, and not through a link already on disk. None = nothing to write."""
    parts = _rel_parts(name)
    if not parts:
        return None
    t = root.joinpath(*parts)
    cur = root
    for p in parts[:-1]:          # no folder on the way may be a link (it could lead anywhere)
        cur = cur / p
        if cur.is_symlink():
            raise UnsafeArchive(_("Unsafe path in the archive: {0}").format(name))
    if t.is_symlink() or not inside(root, t.parent):
        raise UnsafeArchive(_("Unsafe path in the archive: {0}").format(name))
    return t


def _zip_is_link(info: zipfile.ZipInfo) -> bool:
    return stat.S_ISLNK(info.external_attr >> 16)


def names(archive: Path) -> list[str]:
    """The member names of a .zip or tar archive (nothing is unpacked)."""
    if archive.name.lower().endswith(".zip") or zipfile.is_zipfile(archive):
        with zipfile.ZipFile(archive) as z:
            return z.namelist()
    with tarfile.open(archive) as t:
        return t.getnames()


def check(archive: Path, root: Path) -> None:
    """Raise UnsafeArchive if any member would land outside root (nothing is written)."""
    extract(archive, root, dry_run=True)


def extract(archive: Path, dest: Path, wanted: Callable[[str], bool] = lambda n: True,
            dry_run: bool = False, max_bytes: Optional[int] = None) -> int:
    """Unpack archive into dest; ``wanted(name)`` can skip members. Returns the number of files written.
    The unpacked size is checked first (``max_bytes``, the free disk space, at most MAX_FILES entries); the
    sizes a zip declares are enforced while reading, so an entry cannot write more than it declared."""
    dest = Path(dest)
    if not dry_run:
        dest.mkdir(parents=True, exist_ok=True)
    n = 0
    if archive.name.lower().endswith(".zip") or zipfile.is_zipfile(archive):
        with zipfile.ZipFile(archive) as z:
            infos = z.infolist()
            for info in infos:                                 # check everything first: all or nothing
                if _zip_is_link(info):
                    raise UnsafeArchive(_("Unsafe path in the archive: {0}").format(info.filename))
                _rel_parts(info.filename)
            sel = [i for i in infos if not i.is_dir() and wanted(i.filename)]
            _check_size(archive, dest, sum(i.file_size for i in sel), len(infos), max_bytes)
            if dry_run:
                return 0
            for info in infos:
                if not wanted(info.filename):
                    continue
                t = target_for(dest, info.filename)
                if t is None:
                    continue
                if info.is_dir():
                    t.mkdir(parents=True, exist_ok=True)
                    continue
                t.parent.mkdir(parents=True, exist_ok=True)
                with z.open(info) as src, open(t, "wb") as out:
                    shutil.copyfileobj(src, out)
                mode = (info.external_attr >> 16) & 0o777
                if mode & 0o111 and os.name != "nt":
                    t.chmod(t.stat().st_mode | 0o111)
                n += 1
        return n
    with tarfile.open(archive) as t:
        members = t.getmembers()
        for m in members:                                      # check everything first: all or nothing
            parts = _rel_parts(m.name)
            if m.issym() or m.islnk():
                if m.issym():
                    link = (PurePosixPath(*parts[:-1]) / m.linkname) if not m.linkname.startswith("/") else None
                else:
                    link = PurePosixPath(m.linkname.replace("\\", "/"))
                if link is None or ".." in PurePosixPath(os.path.normpath(str(link)).replace("\\", "/")).parts \
                        or os.path.isabs(str(link)):
                    raise UnsafeArchive(_("Unsafe link in the archive: {0} → {1}").format(m.name, m.linkname))
        sel = [m for m in members if m.isfile() and wanted(m.name)]
        _check_size(archive, dest, sum(m.size for m in sel), len(members), max_bytes)
        if dry_run:
            return 0
        links = []
        for m in members:
            if not wanted(m.name):
                continue
            if m.issym() or m.islnk():
                links.append(m)
                continue
            if not (m.isdir() or m.isfile()):
                continue                                       # devices, FIFOs …: never needed
            tg = target_for(dest, m.name)
            if tg is None:
                continue
            if m.isdir():
                tg.mkdir(parents=True, exist_ok=True)
                continue
            tg.parent.mkdir(parents=True, exist_ok=True)
            src = t.extractfile(m)
            if src is None:
                continue
            with src, open(tg, "wb") as out:
                shutil.copyfileobj(src, out)
            if m.mode & 0o111 and os.name != "nt":
                tg.chmod(tg.stat().st_mode | 0o111)
            n += 1
        for m in links:                                        # last: nothing is written through them
            tg = target_for(dest, m.name)
            if tg is None or tg.exists() or tg.is_symlink():
                continue
            parts = _rel_parts(m.name)
            if m.issym():
                src_path = dest.joinpath(*parts[:-1], *PurePosixPath(m.linkname).parts)
            else:
                src_path = dest.joinpath(*_rel_parts(m.linkname))
            if not inside(dest, src_path):
                raise UnsafeArchive(_("Unsafe link in the archive: {0} → {1}").format(m.name, m.linkname))
            tg.parent.mkdir(parents=True, exist_ok=True)
            try:
                if m.issym() and os.name != "nt":
                    os.symlink(m.linkname, tg)
                elif src_path.is_file():                       # hard link, or a symlink on Windows: a copy
                    shutil.copy2(src_path, tg)
            except OSError:
                if src_path.is_file():
                    shutil.copy2(src_path, tg)
    return n


def merge_into(src: Path, dest: Path) -> None:
    """Move everything in src into dest (folders are merged, files replaced), then remove src."""
    dest.mkdir(parents=True, exist_ok=True)
    for p in list(src.iterdir()):
        target = dest / p.name
        if p.is_dir() and not p.is_symlink() and target.is_dir() and not target.is_symlink():
            merge_into(p, target)
        else:
            if target.is_dir() and not target.is_symlink():
                shutil.rmtree(target)
            elif target.exists() or target.is_symlink():
                target.unlink()
            shutil.move(str(p), str(target))
    shutil.rmtree(src, ignore_errors=True)
