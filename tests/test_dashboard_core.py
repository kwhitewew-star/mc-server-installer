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


# ---------------------------------------------------------------- 1.2.0: speed, questions, Discord, schedule
def test_speed_parsing_and_lag_watch():
    from mcsi.core import perf
    st = {}
    assert perf.parse("[Server thread/INFO]: TPS from last 1m, 5m, 15m: *20.0, 19.9, 20.0", st)["tps"] == 20.0
    assert perf.parse("TPS from last 1m, 5m, 15m: 20.06, 20.0, 20.0")["tps"] == 20.0
    assert perf.parse("Target tick rate: 20.0 per second.", st) is None
    r = perf.parse("Average time per tick: 80.0ms (Target: 50.0ms)", st)
    assert r == {"tps": 12.5, "mspt": 80.0}
    assert perf.parse("Overall: Mean tick time: 2.5 ms. Mean TPS: 20.000")["mspt"] == 2.5
    assert perf.parse("Overall: 18.5 TPS (54.1 ms/tick)")["tps"] == 18.5
    assert perf.speed_command("paper") == "tps" and perf.speed_command("neoforge") == "neoforge tps"
    h = perf.History()
    events = [h.speed(t, None) for t in (19.9, 12.0, 11.0, 10.0, 10.0, 20.0)]
    assert events == [None, None, None, "lag", None, "ok"]


def test_snbt_reads_data_get_answers():
    from mcsi.core import snbt
    d = snbt.from_data_get('Steve has the following entity data: {Health: 14.5f, Pos: [1.5d, 64.0d, -3.0d], '
                           'Inventory: [{Slot: 0b, id: "minecraft:stone", count: 64}], UUID: [I; 1, -2, 3, 4], '
                           "Name: 'a \\'b\\''}")
    assert d["Health"] == 14.5 and d["Pos"] == [1.5, 64.0, -3.0] and d["UUID"] == [1, -2, 3, 4]
    assert d["Inventory"][0] == {"Slot": 0, "id": "minecraft:stone", "count": 64} and d["Name"] == "a 'b'"
    assert snbt.from_data_get("Steve has the following entity data: 20.0f") == 20.0
    assert snbt.from_data_get("No entity was found") is None


def test_discord_webhook_urls():
    from mcsi.core import discord
    assert discord.valid("https://discord.com/api/webhooks/123/abc_DEF-1")
    assert discord.valid("https://canary.discord.com/api/webhooks/1/x")
    assert not discord.valid("https://example.com/api/webhooks/1/x")
    assert not discord.valid("http://discord.com/api/webhooks/1/x")


def test_mod_updates_by_hash(tmp_path, monkeypatch):
    from mcsi.core import modupdate
    srv = S.Server("x", "x", str(tmp_path / "start.sh"), kind="fabric", mc="1.21.1")
    (tmp_path / "mods").mkdir()
    old = tmp_path / "mods" / "lithium-0.1.jar"
    old.write_bytes(b"old jar")
    (tmp_path / "mods" / "unknown.jar").write_bytes(b"not on modrinth")
    sha = modupdate.sha1_of(old)
    new_bytes = b"new jar"
    import hashlib
    new_sha = hashlib.sha1(new_bytes).hexdigest()
    calls = []

    def fake_post(url, body, **kw):
        calls.append((url, body))
        if url.endswith("/version_files"):
            return {sha: {"version_number": "0.1", "files": [{"primary": True, "hashes": {"sha1": sha}}]}}
        assert body["loaders"] == ["fabric"] and body["game_versions"] == ["1.21.1"]
        return {sha: {"version_number": "0.2", "files": [{"primary": True, "filename": "lithium-0.2.jar",
                                                          "url": "https://x/lithium-0.2.jar",
                                                          "hashes": {"sha1": new_sha}}]}}

    def fake_download(url, dest, sha1="", **kw):
        dest.write_bytes(new_bytes)

    monkeypatch.setattr(modupdate, "post_json", fake_post)
    monkeypatch.setattr(modupdate, "download", fake_download)
    items = modupdate.check(srv)
    by = {i.addon.file: i for i in items}
    assert by["lithium-0.1.jar"].has_update and by["lithium-0.1.jar"].new_version == "0.2"
    assert not by["unknown.jar"].known and not by["unknown.jar"].has_update
    done, failed = modupdate.apply(srv, items)
    assert done == [by["lithium-0.1.jar"].name] and not failed
    assert (tmp_path / "mods" / "lithium-0.2.jar").read_bytes() == new_bytes
    assert not old.exists() and list((tmp_path / modupdate.OLD_DIR).glob("*/lithium-0.1.jar"))
    srv.mc = ""
    with pytest.raises(modupdate.NoVersion):
        modupdate.check(srv)


def test_speed_command_follows_type_and_version():
    from mcsi.core import perf
    assert perf.speed_command("", None, "1.20.4") == "tick query"
    assert perf.speed_command("", None, "1.16.5") == ""
    assert perf.speed_command("neoforge", None, "1.20.1") == "forge tps"
    assert perf.UNKNOWN.search("Unknown or incomplete command, see below for error")


def test_heap_from_jcmd_output():
    g1 = (" garbage-first heap   total 6291456K, used 2097152K [0x0000000680000000, 0x0000000800000000)\n"
          "  region size 4096K, 300 young (1228800K), 20 survivors (81920K)\n"
          " Metaspace       used 123456K, committed 125000K, reserved 1179648K")
    assert R.parse_heap(g1) == 2 * 1024 ** 3                        # Metaspace is not heap
    parallel = (" PSYoungGen      total 611840K, used 1024K [0x..)\n  eden space 524800K, 19% used\n"
                " ParOldGen       total 1398272K, used 2048K [0x..)")
    assert R.parse_heap(parallel) == 3072 * 1024
    assert R.parse_heap(" ZHeap           used 1106M, capacity 4096M, max capacity 4096M") == 1106 * 1024 ** 2
    assert R.parse_heap("nothing") is None


def test_samples_keep_each_value_in_its_place():
    from mcsi.core import perf
    s = perf.Sample(t=1.0, cpu=2.0, mem=3.0, heap=4.0, players=5, tps=19.5, mspt=6.0)
    assert (s.players, s.tps, s.heap) == (5, 19.5, 4.0)


def test_heap_reading_reports_why_it_failed(tmp_path):
    fake_java = tmp_path / ("java.exe" if R.WINDOWS else "java")
    fake_java.write_text("")
    heap, why = R.heap_used(1, str(fake_java))
    assert heap is None and "jcmd" in why


def test_heap_from_java_25_jcmd_output():
    out = ("23768:\n garbage-first heap   total reserved 6291456K, committed 6291456K, used 1342528K "
           "[0x0000000680000000, 0x0000000800000000)\n region size 8192K, 137 young (1122304K), 1 survivors (8192K)\n"
           " Metaspace       used 123456K, committed 125000K, reserved 1179648K")
    assert R.parse_heap(out) == 1342528 * 1024


def test_heap_from_jstat_for_java_8():
    j8 = (" S0C    S1C    S0U    S1U      EC       EU        OC         OU       MC     MU    CCSC   CCSU   YGC "
          "    YGCT    FGC    FGCT     GCT\n512.0  512.0   0.0   256.0  32768.0  16384.0   87552.0    65536.0  "
          "4864.0 4500.1 512.0  400.0       5    0.020   0      0.000    0.020")
    assert R.parse_jstat(j8) == int((256 + 16384 + 65536) * 1024)
    assert R.parse_jstat("garbage") is None
