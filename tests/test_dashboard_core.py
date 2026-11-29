"""Server dashboard core: server list, server.properties, RCON, backups, mods, RAM, the runner."""

import json
import os
import socket
import struct
import sys
import threading
import time
import zipfile
from pathlib import Path

import pytest

from mcsi.core import props, rcon, runner as R, servers as S

FAKE_JAVA = Path(__file__).parent / "fakejava" / "bin" / "java"
posix = pytest.mark.skipif(os.name == "nt", reason="uses a bash start script")


def make_server(tmp_path, name="srv", script="start.sh", body=None, extra_props=""):
    d = tmp_path / name
    d.mkdir()
    (d / script).write_text(body or f'#!/usr/bin/env bash\nexec "{sys.executable}" "{FAKE_JAVA}" -jar server.jar nogui\n')
    (d / "server.properties").write_text(
        "#Minecraft server properties\nmotd=Hello \\u00e9\nserver-port=%d\nlevel-name=world\n%s" % (
            _free_port(), extra_props))
    return S.add_script(str(d / script))


def _free_port() -> int:
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    p = s.getsockname()[1]
    s.close()
    return p


# ------------------------------------------------------------------ properties
def test_properties_roundtrip_keeps_everything_else(tmp_path):
    p = tmp_path / "server.properties"
    p.write_text("#comment\nmotd=Caf\\u00e9 \\: x\nmax-players=20\nunknown-key=1\n")
    d = props.read(p)
    assert d["motd"] == "Café : x" and d["max-players"] == "20"
    props.update(p, {"max-players": 8, "white-list": True, "motd": "새 서버"})
    text = p.read_text()
    assert text.startswith("#comment\n") and "unknown-key=1" in text and "white-list=true" in text
    assert props.read(p)["motd"] == "새 서버" and props.read(p)["max-players"] == "8"
    assert props.typed("true", False) is True and props.typed("x", 3) == 3


# ------------------------------------------------------------------ server list
def test_add_script_registry(tmp_path):
    s = make_server(tmp_path)
    assert s.name == "srv" and S.load()[0].script == s.script
    assert S.add_script(s.script).id == s.id                       # no duplicates
    with pytest.raises(ValueError):
        S.add_script(str(tmp_path / "srv" / "server.properties"))
    s.name = "My SMP"
    S.update(s)
    assert S.load()[0].name == "My SMP"
    S.remove(s.id)
    assert S.load() == []


def test_install_info_and_scripts_in(tmp_path):
    d = tmp_path / "x"
    d.mkdir()
    for n in ("run.bat", "start.bat", "start.sh", "notes.txt"):
        (d / n).write_text("x")
    (d / "mcsi_install.json").write_text(json.dumps({"server": "paper", "mc": "1.21.4"}))
    names = [p.name for p in S.scripts_in(d)]
    assert "notes.txt" not in names and len(names) == 3
    s = S.add_script(str(d / "start.sh"))
    assert (s.kind, s.mc) == ("paper", "1.21.4")


def test_enable_rcon_and_ram(tmp_path):
    s = make_server(tmp_path)
    (s.folder / "user_jvm_args.txt").write_text("-Xms4G\n-Xmx4G\n-XX:+UseG1GC\n")
    (s.folder / "start.bat").write_text('"java" -Xms2G -Xmx6144M -jar server.jar nogui\r\n')
    port, pw = S.enable_rcon(s)
    on, p2, pw2 = S.rcon_settings(s)
    assert on and p2 == port and pw2 == pw and len(pw) == 24
    assert S.get_ram(s) in (4, 6)
    S.set_ram(s, 8)
    assert "-Xms8G" in (s.folder / "user_jvm_args.txt").read_text() and "-Xmx8G" in (s.folder / "user_jvm_args.txt").read_text()
    bat = (s.folder / "start.bat").read_text()
    assert "-Xmx8G" in bat and "-Xms2G" in bat                      # Xms differed: kept


# ------------------------------------------------------------------ backups
def test_backup_restore_prune(tmp_path):
    s = make_server(tmp_path)
    w = s.folder / "world"
    (w / "region").mkdir(parents=True)
    (w / "level.dat").write_bytes(b"A")
    (w / "session.lock").write_bytes(b"lock")
    (s.folder / "world_nether").mkdir()
    (s.folder / "world_nether" / "n.dat").write_bytes(b"N")
    b = S.create_backup(s)
    with zipfile.ZipFile(b.path) as z:
        names = set(z.namelist())
    assert "world/level.dat" in names and "world_nether/n.dat" in names and "world/session.lock" not in names
    (w / "level.dat").write_bytes(b"B")
    S.restore_backup(s, b)
    assert (w / "level.dat").read_bytes() == b"A"
    assert any("before-restore" in x.path.name for x in S.list_backups(s))
    s.settings["backup_keep"] = 2
    for i in range(4):
        time.sleep(1.05)
        S.create_backup(s)
    plain = [x for x in S.list_backups(s) if "before-restore" not in x.path.name]
    assert len(plain) == 2


def test_backup_without_world(tmp_path):
    s = make_server(tmp_path)
    with pytest.raises(ValueError):
        S.create_backup(s)


# ------------------------------------------------------------------ mods / plugins
def test_addons_toggle(tmp_path):
    s = make_server(tmp_path)
    (s.folder / "plugins").mkdir()
    with zipfile.ZipFile(s.folder / "plugins" / "ess.jar", "w") as z:
        z.writestr("plugin.yml", "name: EssentialsX\nversion: 2\n")
    (s.folder / "mods").mkdir()
    with zipfile.ZipFile(s.folder / "mods" / "lith.jar", "w") as z:
        z.writestr("fabric.mod.json", json.dumps({"id": "lithium", "name": "Lithium"}))
    items = {a.file: a for a in S.list_addons(s)}
    assert items["ess.jar"].name == "EssentialsX" and items["lith.jar"].name == "Lithium"
    a = S.set_addon(s, items["lith.jar"], False)
    assert (s.folder / "mods_disabled" / "lith.jar").exists() and not a.enabled
    S.set_addon(s, a, True)
    assert (s.folder / "mods" / "lith.jar").exists()


# ------------------------------------------------------------------ player lists
def test_offline_uuid_matches_java():
    # Java: UUID.nameUUIDFromBytes("OfflinePlayer:Notch".getBytes(UTF_8))
    assert S.offline_uuid("Notch") == "b50ad385-829d-3141-a216-7e7d7539ba7f"


def test_edit_lists_offline(tmp_path):
    s = make_server(tmp_path, extra_props="online-mode=false\n")
    S.edit_list(s, "ops", "Steve", True)
    S.edit_list(s, "bans", "Griefer", True, "griefing")
    S.edit_list(s, "ipbans", "1.2.3.4", True)
    ops = S.read_list(s, "ops")
    assert ops[0]["name"] == "Steve" and ops[0]["level"] == 4 and ops[0]["uuid"] == S.offline_uuid("Steve")
    assert S.read_list(s, "bans")[0]["reason"] == "griefing" and S.read_list(s, "ipbans")[0]["ip"] == "1.2.3.4"
    S.edit_list(s, "ops", "steve", False)
    assert S.read_list(s, "ops") == []


# ------------------------------------------------------------------ RCON
class FakeRcon(threading.Thread):
    def __init__(self, password="pw"):
        super().__init__(daemon=True)
        self.sock = socket.socket()
        self.sock.bind(("127.0.0.1", 0))
        self.sock.listen(1)
        self.port = self.sock.getsockname()[1]
        self.password = password
        self.got = []

    def run(self):
        c, _a = self.sock.accept()

        def recv():
            n = struct.unpack("<i", c.recv(4))[0]
            data = b""
            while len(data) < n:
                data += c.recv(n - len(data))
            rid, kind = struct.unpack("<ii", data[:8])
            return rid, kind, data[8:-2].decode()

        def send(rid, kind, body):
            d = struct.pack("<ii", rid, kind) + body.encode() + b"\0\0"
            c.sendall(struct.pack("<i", len(d)) + d)

        rid, kind, body = recv()
        if body != self.password:
            send(-1, 2, "")
            return
        send(rid, 2, "")
        while True:
            try:
                rid, kind, body = recv()
            except Exception:
                return
            self.got.append(body)
            send(rid, 0, "There are 0 of a max of 20 players online:" if body == "list" else f"ok {body}")


def test_rcon_client():
    srv = FakeRcon()
    srv.start()
    with rcon.Rcon("127.0.0.1", srv.port, "pw") as r:
        assert r.command("list").startswith("There are 0")
        assert r.command("time set day") == "ok time set day"
    assert srv.got == ["list", "time set day"]
    bad = FakeRcon()
    bad.start()
    with pytest.raises(rcon.RconError):
        rcon.Rcon("127.0.0.1", bad.port, "nope").connect()


# ------------------------------------------------------------------ log parsing
def test_classify_and_players():
    assert R.classify("[12:00:00] [Server thread/WARN]: Can't keep up!") == "warn"
    assert R.classify("[12:00:00] [Server thread/ERROR]: boom") == "error"
    assert R.classify("[12:00:00] [Server thread/INFO]: <Steve> hi") == "chat"
    assert R.classify("[12:00:00] [Server thread/INFO]: Steve joined the game") == "join"
    assert R.parse_players("[Server thread/INFO]: There are 2 of a max of 20 players online: Steve, Alex") == \
        ["Steve", "Alex"]
    assert R.parse_players("There are 0 of a max of 10 players online:") == []
    assert R.parse_players("There are 1/20 players online: default: §aSteve") == ["Steve"]


# ------------------------------------------------------------------ running a script
def wait(pred, t=15):
    end = time.time() + t
    while time.time() < end:
        if pred():
            return True
        time.sleep(0.05)
    return False


@posix
def test_runner_start_command_stop(tmp_path):
    s = make_server(tmp_path)
    lines, states = [], []
    r = R.Runner(s, lines.append, states.append)
    r.start()
    assert wait(lambda: r.state == "running"), lines
    r.send("join")
    r.send("list")
    assert wait(lambda: r.players == ["Steve"] and r.max_players == 20), lines
    r.send("gamerule keepInventory")
    assert wait(lambda: r.rule("keepInventory") == "true")
    r.stop()
    assert wait(lambda: r.state == "stopped"), states
    assert not r.crashed and "running" in states and states[-1] == "stopped"


@posix
def test_runner_crash_and_pause_script(tmp_path):
    body = (f'#!/usr/bin/env bash\nFAKE_FAIL=javaver "{sys.executable}" "{FAKE_JAVA}" -jar server.jar nogui\n'
            'echo "Press any key to continue . . ."\nread x\n')
    s = make_server(tmp_path, body=body)
    r = R.Runner(s)
    r.start()
    assert wait(lambda: r.state == "stopped", 20)
    assert r.crashed


@posix
def test_runner_attach_follows_log(tmp_path):
    s = make_server(tmp_path)
    (s.folder / "logs").mkdir()
    log = s.folder / "logs" / "latest.log"
    log.write_text("[x] old line\n")
    lines = []
    r = R.Runner(s, lines.append)
    r.attach()
    assert r.state == "attached" and not r.can_command        # RCON is off
    with open(log, "a") as f:
        f.write("[12:00:00] [Server thread/INFO]: Alex joined the game\n")
    assert wait(lambda: "Alex" in r.players)
    r.detach()
    assert r.state == "stopped"


def test_properties_write_when_replace_is_refused(tmp_path, monkeypatch):
    """Windows refuses os.replace while another program has server.properties open: write into it instead."""
    p = tmp_path / "server.properties"
    p.write_text("white-list=false\n")
    real = os.replace

    def refuse(a, b):
        raise PermissionError(5, "Access is denied")

    monkeypatch.setattr(os, "replace", refuse)
    props.update(p, {"white-list": True})
    monkeypatch.setattr(os, "replace", real)
    assert props.read(p)["white-list"] == "true" and not (tmp_path / "server.properties.tmp").exists()
    os.chmod(p, 0o444)                                    # read-only file: made writable first
    props.update(p, {"motd": "x"})
    assert props.read(p)["motd"] == "x"


def test_stats_are_sampled_in_the_background(tmp_path, monkeypatch):
    """CPU needs the same process object between samples (a fresh one always says 0%)."""
    psutil = pytest.importorskip("psutil")
    s = make_server(tmp_path)
    r = R.Runner(s)
    me = psutil.Process()
    found = []
    monkeypatch.setattr(r, "_find_java", lambda: (found.append(1), me)[1])
    r.state = "running"
    assert r.stats() == {}                                   # nothing measured yet, and no waiting
    end = time.time() + 6
    while time.time() < end and "cpu" not in r.stats():
        sum(i * i for i in range(200000))                    # keep this process busy
    st = r.stats()
    assert st["rss"] > 1_000_000 and 0 <= st["cpu"] <= 100
    end = time.time() + 4
    while time.time() < end and r.stats()["cpu"] == 0:
        sum(i * i for i in range(200000))
    assert r.stats()["cpu"] > 0 and r._jproc is me             # one process object, reused
    r.state = "stopped"
