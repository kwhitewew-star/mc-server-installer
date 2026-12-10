"""Archives and files that try to escape, are damaged or have the wrong shape (2.2.0 review fixes)."""

import io
import json
import os
import tarfile
import zipfile
from pathlib import Path

import pytest

from mcsi.core import archive as A
from mcsi.core import servers as S


def _tar(path: Path, entries):
    """entries: (name, kind, data_or_target) with kind file | symlink | hardlink | dir | fifo"""
    with tarfile.open(path, "w:gz") as t:
        for name, kind, x in entries:
            ti = tarfile.TarInfo(name)
            if kind == "file":
                ti.size = len(x)
                t.addfile(ti, io.BytesIO(x))
                continue
            ti.type = {"symlink": tarfile.SYMTYPE, "hardlink": tarfile.LNKTYPE, "dir": tarfile.DIRTYPE,
                       "fifo": tarfile.FIFOTYPE}[kind]
            if kind in ("symlink", "hardlink"):
                ti.linkname = x
            t.addfile(ti)
    return path


def _zip(path: Path, entries):
    with zipfile.ZipFile(path, "w") as z:
        for name, data in entries:
            z.writestr(name, data)
    return path


# ---------------------------------------------------------------- tar
def test_symlink_out_then_file_under_it_is_refused(tmp_path):
    dest, outside = tmp_path / "server", tmp_path / "outside"
    outside.mkdir()
    arc = _tar(tmp_path / "evil.tar.gz", [("lnk", "symlink", str(outside)), ("lnk/pwned.txt", "file", b"x")])
    with pytest.raises(A.UnsafeArchive):
        A.extract(arc, dest)
    assert not (outside / "pwned.txt").exists()


def test_relative_symlink_out_is_refused(tmp_path):
    arc = _tar(tmp_path / "evil.tar.gz", [("a/lnk", "symlink", "../../outside"), ("a/lnk/x", "file", b"x")])
    with pytest.raises(A.UnsafeArchive):
        A.extract(arc, tmp_path / "server")


def test_hardlink_out_is_refused(tmp_path):
    arc = _tar(tmp_path / "evil.tar.gz", [("h", "hardlink", "../../etc/passwd")])
    with pytest.raises(A.UnsafeArchive):
        A.extract(arc, tmp_path / "server")


@pytest.mark.parametrize("name", ["../server-evil/file", "/abs/file", "C:/win/file", "a/../../b"])
def test_paths_out_are_refused(tmp_path, name):
    (tmp_path / "server").mkdir()
    arc = _tar(tmp_path / "evil.tar.gz", [(name, "file", b"x")])
    with pytest.raises(A.UnsafeArchive):
        A.extract(arc, tmp_path / "server")
    assert not (tmp_path / "server-evil").exists()


def test_link_inside_is_kept_and_specials_skipped(tmp_path):
    arc = _tar(tmp_path / "ok.tar.gz", [("lib/libphp.so.8", "file", b"so"), ("lib/libphp.so", "symlink", "libphp.so.8"),
                                         ("bin/php", "file", b"#!"), ("dev/fifo", "fifo", None)])
    A.extract(arc, tmp_path / "rt")
    assert (tmp_path / "rt/lib/libphp.so").read_bytes() == b"so"
    assert not (tmp_path / "rt/dev/fifo").exists()


def test_nothing_is_written_when_one_member_is_bad(tmp_path):
    arc = _tar(tmp_path / "mixed.tar.gz", [("good.txt", "file", b"ok"), ("../bad.txt", "file", b"x")])
    with pytest.raises(A.UnsafeArchive):
        A.extract(arc, tmp_path / "server")
    assert not (tmp_path / "server" / "good.txt").exists()


def test_existing_link_in_dest_is_not_followed(tmp_path):
    if os.name == "nt":
        pytest.skip("symlinks need extra rights on Windows")
    dest, outside = tmp_path / "server", tmp_path / "outside"
    dest.mkdir()
    outside.mkdir()
    (dest / "plugins").symlink_to(outside)                    # planted before the archive is unpacked
    arc = _zip(tmp_path / "a.zip", [("plugins/x.jar", b"x")])
    with pytest.raises(A.UnsafeArchive):
        A.extract(arc, dest)
    assert not (outside / "x.jar").exists()


# ---------------------------------------------------------------- zip
def test_zip_symlink_entry_is_refused(tmp_path):
    p = tmp_path / "l.zip"
    with zipfile.ZipFile(p, "w") as z:
        zi = zipfile.ZipInfo("lnk")
        zi.external_attr = (0o120777 << 16)
        z.writestr(zi, "/etc")
    with pytest.raises(A.UnsafeArchive):
        A.extract(p, tmp_path / "server")


def test_bedrock_extract_uses_the_safe_path(tmp_path):
    from mcsi.core import bedrock as B
    outside = tmp_path / "outside"
    outside.mkdir()
    arc = _tar(tmp_path / "php.tar.gz", [("lnk", "symlink", str(outside)), ("lnk/x", "file", b"x")])
    with pytest.raises(A.UnsafeArchive):
        B.extract(arc, tmp_path / "server")
    assert not (outside / "x").exists()


# ---------------------------------------------------------------- backups
def _server(tmp_path):
    folder = tmp_path / "server"
    folder.mkdir()
    (folder / "start.sh").write_text("echo", encoding="utf-8")
    (folder / "server.properties").write_text("level-name=world\n", encoding="utf-8")
    w = folder / "world"
    w.mkdir()
    (w / "level.dat").write_bytes(b"current")
    return S.Server(id="t", name="t", script=str(folder / "start.sh"), kind="paper")


def test_damaged_backup_leaves_the_world_in_place(tmp_path):
    srv = _server(tmp_path)
    bad = tmp_path / "broken.zip"
    bad.write_bytes(b"PK\x03\x04 this is not really a zip")
    with pytest.raises(ValueError):
        S.restore_backup(srv, S.Backup(bad, bad.stat().st_size, 0))
    assert (srv.folder / "world" / "level.dat").read_bytes() == b"current"
    assert not any(p.name.startswith((".restore-", ".old-world-")) for p in srv.folder.iterdir())


def test_unsafe_backup_leaves_the_world_in_place(tmp_path):
    srv = _server(tmp_path)
    arc = _tar(tmp_path / "evil.tar.gz", [("world/level.dat", "file", b"new"), ("../server-evil/x", "file", b"x")])
    with pytest.raises(ValueError):
        S.restore_backup(srv, S.Backup(arc, arc.stat().st_size, 0))
    assert (srv.folder / "world" / "level.dat").read_bytes() == b"current"
    assert not (tmp_path / "server-evil").exists()


def test_good_backup_replaces_the_world(tmp_path):
    srv = _server(tmp_path)
    arc = _zip(tmp_path / "w.zip", [("world/level.dat", b"restored"), ("world/region/r.0.0.mca", b"r")])
    S.restore_backup(srv, S.Backup(arc, arc.stat().st_size, 0))
    assert (srv.folder / "world" / "level.dat").read_bytes() == b"restored"
    assert any("before-restore" in b.path.name for b in S.list_backups(srv))
    assert not any(p.name.startswith((".restore-", ".old-world-")) for p in srv.folder.iterdir())


def test_check_member_compares_path_components(tmp_path):
    root = tmp_path / "server"
    root.mkdir()
    with pytest.raises(ValueError):
        S._check_member(root, "../server-evil/file")
    S._check_member(root, "world/level.dat")


# ---------------------------------------------------------------- config.json
@pytest.fixture
def cfg(tmp_path, monkeypatch):
    pytest.importorskip("PyQt6.QtWidgets")
    from mcsi.ui import state as ST
    f = tmp_path / "config.json"
    monkeypatch.setattr(ST, "CONFIG", f)
    monkeypatch.setattr(ST, "APP_DIR", tmp_path)
    return ST, f


@pytest.mark.parametrize("content", ['{"values": "broken"}', '[1, 2, 3]', '"text"', '{"ram": "lots", "fx": 5}',
                                     '{"app": {"transitions": "yes", "events_seen": 3}, "addons": ["x", {"a": 1}]}',
                                     '{"server": 7, "mc": ["1.21"], "edition": null}'])
def test_wrongly_shaped_config_still_starts(cfg, content):
    ST, f = cfg
    f.write_text(content, encoding="utf-8")
    s = ST.State.load()
    assert isinstance(s.values, dict) and isinstance(s.ram, int) and s.fx in ("high", "normal", "low", "off")
    assert isinstance(s.server, str) and isinstance(s.mc, str)
    assert all(isinstance(a, dict) for a in s.addons)
    assert "transitions" not in s.app and "events_seen" not in s.app


def test_config_is_saved_atomically(cfg, monkeypatch):
    ST, f = cfg
    s = ST.State()
    s.server = "purpur"
    s.save()
    assert json.loads(f.read_text(encoding="utf-8"))["server"] == "purpur"

    def boom(*a, **k):
        raise OSError("disk full")
    monkeypatch.setattr(ST.os, "replace", boom)        # the swap fails: the old file stays whole
    s.server = "fabric"
    s.save()
    assert json.loads(f.read_text(encoding="utf-8"))["server"] == "purpur"
    assert not f.with_name(f.name + ".tmp").exists()
