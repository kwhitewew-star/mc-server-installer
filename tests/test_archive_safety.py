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


# ---------------------------------------------------------------- 2.3.0 review
def test_restore_only_touches_world_folders(tmp_path):
    srv = _server(tmp_path)
    arc = _zip(tmp_path / "evil.zip", [("world/level.dat", b"restored"), ("start.sh", b"rm -rf ~"),
                                        ("server.properties", b"online-mode=false"), ("plugins/evil.jar", b"x"),
                                        ("world_backdoor/x", b"x")])
    S.restore_backup(srv, S.Backup(arc, arc.stat().st_size, 0))
    assert (srv.folder / "world" / "level.dat").read_bytes() == b"restored"
    assert (srv.folder / "start.sh").read_text(encoding="utf-8") == "echo"
    assert "level-name=world" in (srv.folder / "server.properties").read_text(encoding="utf-8")
    assert not (srv.folder / "plugins").exists() and not (srv.folder / "world_backdoor").exists()


def test_restore_without_a_world_changes_nothing(tmp_path):
    srv = _server(tmp_path)
    arc = _zip(tmp_path / "noworld.zip", [("start.sh", b"rm -rf ~")])
    with pytest.raises(ValueError):
        S.restore_backup(srv, S.Backup(arc, arc.stat().st_size, 0))
    assert (srv.folder / "world" / "level.dat").read_bytes() == b"current"
    assert (srv.folder / "start.sh").read_text(encoding="utf-8") == "echo"


def test_bedrock_world_roots(tmp_path):
    assert S.world_roots(S.Server(id="b", name="b", script=str(tmp_path / "s.bat"), kind="bds"))[0].as_posix() == "worlds"
    bx = S.world_roots(S.Server(id="x", name="x", script=str(tmp_path / "s.bat"), kind="bdsx"))[0]
    assert bx.as_posix() == "bedrock_server/worlds"
    df = S.world_roots(S.Server(id="d", name="d", script=str(tmp_path / "s.bat"), kind="dragonfly"))[0]
    assert df.as_posix() == "world"


def test_backup_with_an_unreadable_file_fails(tmp_path, monkeypatch):
    srv = _server(tmp_path)
    (srv.folder / "world" / "region").mkdir()
    (srv.folder / "world" / "region" / "r.0.0.mca").write_bytes(b"r")
    real = zipfile.ZipFile.write

    def write(self, filename, arcname=None, *a, **k):
        if str(arcname).endswith(".mca"):
            raise PermissionError("locked")
        return real(self, filename, arcname, *a, **k)
    monkeypatch.setattr(zipfile.ZipFile, "write", write)
    monkeypatch.setattr(S.time, "sleep", lambda s: None)
    with pytest.raises(S.BackupError) as e:
        S.create_backup(srv)
    assert e.value.skipped and "r.0.0.mca" in e.value.skipped[0]
    assert not S.list_backups(srv)                                    # nothing that looks like a good backup
    assert not list(S.backup_dir(srv).glob("*.part"))


def test_modpack_does_not_write_through_an_existing_link(tmp_path):
    if os.name == "nt":
        pytest.skip("symlinks need extra rights on Windows")
    from mcsi.core import modpack as M
    folder, outside = tmp_path / "server", tmp_path / "outside"
    folder.mkdir()
    outside.mkdir()
    (folder / "plugins").symlink_to(outside)
    p = _zip(tmp_path / "pack.zip", [("overrides/plugins/x.jar", b"x"), ("overrides/config/a.toml", b"a")])
    with zipfile.ZipFile(p) as z, pytest.raises(M.PackError):
        M._extract_dir(z, "overrides", folder)
    assert not (outside / "x.jar").exists()


def test_archive_bigger_than_allowed_is_refused(tmp_path):
    big = _zip(tmp_path / "bomb.zip", [("a.bin", b"\0" * 2_000_000)])     # compresses to a few KB
    with pytest.raises(A.UnsafeArchive):
        A.extract(big, tmp_path / "out", max_bytes=1_000_000)
    assert not (tmp_path / "out" / "a.bin").exists()


def test_archive_bigger_than_the_free_disk_is_refused(tmp_path, monkeypatch):
    arc = _zip(tmp_path / "a.zip", [("a.bin", b"\0" * 10_000)])
    monkeypatch.setattr(A, "_free_bytes", lambda d: 100)               # almost no space left
    with pytest.raises(A.UnsafeArchive):
        A.extract(arc, tmp_path / "out")


def test_too_many_entries_are_refused(tmp_path, monkeypatch):
    arc = _zip(tmp_path / "many.zip", [(f"f{i}", b"") for i in range(30)])
    monkeypatch.setattr(A, "MAX_FILES", 10)
    with pytest.raises(A.UnsafeArchive):
        A.extract(arc, tmp_path / "out")


# ---------------------------------------------------------------- world layouts (vanilla, Bukkit, plugin worlds)
def test_vanilla_style_world_with_dimensions_inside(tmp_path):
    srv = _server(tmp_path)
    arc = _zip(tmp_path / "v.zip", [("world/level.dat", b"v"), ("world/DIM-1/region/r.0.0.mca", b"n"),
                                     ("world/DIM1/region/r.0.0.mca", b"e"), ("world/datapacks/p/pack.mcmeta", b"{}")])
    S.restore_backup(srv, S.Backup(arc, arc.stat().st_size, 0))
    assert (srv.folder / "world/DIM-1/region/r.0.0.mca").read_bytes() == b"n"
    assert (srv.folder / "world/datapacks/p/pack.mcmeta").exists()


def test_plugin_worlds_are_backed_up_and_restored(tmp_path):
    srv = _server(tmp_path)
    lobby = srv.folder / "lobby"
    (lobby / "region").mkdir(parents=True)
    (lobby / "level.dat").write_bytes(b"lobby")
    (srv.folder / "plugins").mkdir()
    (srv.folder / "plugins" / "level.dat").write_bytes(b"not a world")
    assert [d.name for d in S.world_dirs(srv)] == ["world", "lobby"]
    b = S.create_backup(srv)
    with zipfile.ZipFile(b.path) as z:
        assert "lobby/level.dat" in z.namelist() and not any(n.startswith("plugins/") for n in z.namelist())
    arc = _zip(tmp_path / "mv.zip", [("world/level.dat", b"w2"), ("lobby/level.dat", b"lobby2"),
                                      ("resource/level.dat", b"res"), ("plugins/level.dat", b"x"),
                                      ("plugins/evil.jar", b"x"), ("sneaky/level.dat", b"x"), ("sneaky/run.sh", b"x"),
                                      ("world/evil.jar", b"x")])
    S.restore_backup(srv, S.Backup(arc, arc.stat().st_size, 0))
    assert (lobby / "level.dat").read_bytes() == b"lobby2"
    assert (srv.folder / "resource" / "level.dat").read_bytes() == b"res"          # a plugin world from the backup
    assert (srv.folder / "plugins" / "level.dat").read_bytes() == b"not a world"   # never a world
    assert not (srv.folder / "plugins" / "evil.jar").exists()
    assert not (srv.folder / "sneaky").exists()                                     # had a program in it
    assert not (srv.folder / "world" / "evil.jar").exists()                         # programs never restored


def test_world_container_from_bukkit_yml(tmp_path):
    srv = _server(tmp_path)
    import shutil
    shutil.rmtree(srv.folder / "world")
    (srv.folder / "bukkit.yml").write_text("settings:\n  world-container: worlds\n", encoding="utf-8")
    (srv.folder / "worlds" / "world").mkdir(parents=True)
    (srv.folder / "worlds" / "world" / "level.dat").write_bytes(b"c")
    assert S.world_dirs(srv) == [srv.folder / "worlds" / "world"]
    arc = _zip(tmp_path / "c.zip", [("worlds/world/level.dat", b"c2"), ("world/level.dat", b"wrong place")])
    S.restore_backup(srv, S.Backup(arc, arc.stat().st_size, 0))
    assert (srv.folder / "worlds/world/level.dat").read_bytes() == b"c2"


def test_world_container_cannot_point_outside(tmp_path):
    srv = _server(tmp_path)
    for bad in ("../elsewhere", "/abs", "C:/x"):
        (srv.folder / "bukkit.yml").write_text(f"settings:\n  world-container: '{bad}'\n", encoding="utf-8")
        assert S.world_container(srv) == ""


def test_big_modpacks_are_not_limited_by_file_count():
    assert A.MAX_FILES >= 5_000_000


def test_world_missing_from_the_backup_is_kept(tmp_path):
    srv = _server(tmp_path)
    lobby = srv.folder / "lobby"
    lobby.mkdir()
    (lobby / "level.dat").write_bytes(b"keep me")
    arc = _zip(tmp_path / "old.zip", [("world/level.dat", b"restored")])        # made before "lobby" existed
    S.restore_backup(srv, S.Backup(arc, arc.stat().st_size, 0))
    assert (srv.folder / "world/level.dat").read_bytes() == b"restored"
    assert (lobby / "level.dat").read_bytes() == b"keep me"


# ---------------------------------------------------------------- Java 26.1+ world format
NEW_WORLD = [("world/level.dat", b"L"), ("world/players/data/u.dat", b"p"), ("world/data/minecraft/maps/1.dat", b"m"),
             ("world/dimensions/minecraft/overworld/region/r.0.0.mca", b"o"),
             ("world/dimensions/minecraft/the_nether/region/r.0.0.mca", b"n"),
             ("world/dimensions/minecraft/the_end/data/minecraft/ender_dragon_fight.dat", b"e"),
             ("world/dimensions/minecraft/overworld/paper-world.yml", b"y"),
             ("world/dimensions/myplugin/pvp_arena/region/r.0.0.mca", b"a")]


def test_new_world_format_is_backed_up_and_restored(tmp_path):
    srv = _server(tmp_path)
    srv.mc = "26.3"
    arc = _zip(tmp_path / "new.zip", NEW_WORLD)
    S.restore_backup(srv, S.Backup(arc, arc.stat().st_size, 0))
    w = srv.folder / "world"
    assert (w / "dimensions/minecraft/the_nether/region/r.0.0.mca").read_bytes() == b"n"
    assert (w / "dimensions/myplugin/pvp_arena/region/r.0.0.mca").read_bytes() == b"a"   # plugin world (Paper 26.1+)
    assert (w / "players/data/u.dat").exists() and (w / "dimensions/minecraft/overworld/paper-world.yml").exists()
    b = S.create_backup(srv)
    with zipfile.ZipFile(b.path) as z:
        assert "world/dimensions/myplugin/pvp_arena/region/r.0.0.mca" in z.namelist()


def test_new_world_format_is_refused_on_an_older_server(tmp_path):
    srv = _server(tmp_path)
    srv.mc = "1.21.11"
    arc = _zip(tmp_path / "new.zip", NEW_WORLD)
    with pytest.raises(ValueError) as e:
        S.restore_backup(srv, S.Backup(arc, arc.stat().st_size, 0))
    assert "26.1" in str(e.value)
    assert (srv.folder / "world" / "level.dat").read_bytes() == b"current"


def test_old_format_backup_on_a_new_server_is_allowed(tmp_path):
    srv = _server(tmp_path)                               # Paper 1.21 style: three folders
    srv.mc = "26.3"                                       # the server converts it on its next start
    arc = _zip(tmp_path / "old.zip", [("world/level.dat", b"o"), ("world_nether/DIM-1/region/r.0.0.mca", b"n"),
                                       ("world_nether/level.dat", b"n"), ("world_the_end/level.dat", b"e")])
    S.restore_backup(srv, S.Backup(arc, arc.stat().st_size, 0))
    assert (srv.folder / "world_nether/DIM-1/region/r.0.0.mca").read_bytes() == b"n"
    assert (srv.folder / "world_the_end/level.dat").exists()


def test_paper_26_world_container_in_paper_global(tmp_path):
    srv = _server(tmp_path)
    (srv.folder / "config").mkdir()
    g = srv.folder / "config" / "paper-global.yml"
    g.write_text("misc:\n  world-container: .\n", encoding="utf-8")        # Paper 26's default
    assert S.world_container(srv) == ""
    g.write_text("misc:\n  world-container: worlds\n", encoding="utf-8")
    assert S.world_container(srv) == "worlds"


def test_inside_does_not_depend_on_realpath_of_missing_folders(tmp_path, monkeypatch):
    # On Windows, realpath() of a folder that does not exist yet can come back in another form than once it
    # exists (parallel modpack downloads create "mods" meanwhile); "mods/x.jar" must still count as inside.
    real = os.path.realpath

    def odd(p, *a, **k):
        return real(p, *a, **k) if os.path.exists(p) else "/elsewhere" + str(p)
    monkeypatch.setattr(A.os.path, "realpath", odd)
    root = tmp_path / "a"
    assert A.inside(root, root / "mods" / "x.jar")             # nothing exists yet
    root.mkdir()
    assert A.inside(root, root / "mods" / "x.jar")             # root exists, mods not
    assert not A.inside(root, tmp_path / "a-evil" / "x.jar")
