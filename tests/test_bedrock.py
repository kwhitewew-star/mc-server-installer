"""Bedrock Edition servers: settings files, player lists, console parsing and the installer's scripts."""

import json
import zipfile
from pathlib import Path
from types import SimpleNamespace

from mcsi.core import bedrock as B
from mcsi.core import bedrock_install as BI
from mcsi.core import schema
from mcsi.core.providers import PROVIDERS
from mcsi.core.runner import Runner, classify, joined, left
from mcsi.core.servers import Server


def values(**kw):
    v = schema.defaults()
    v.update(kw)
    return v


def test_all_bedrock_types_are_listed_as_bedrock():
    keys = {"bds", "levilamina", "endstone", "pocketmine", "powernukkitx", "nukkitmot", "dragonfly"}
    assert keys <= set(PROVIDERS)
    for k in keys:
        p = PROVIDERS[k]
        assert p.kind == "bedrock" and p.edition == "bedrock" and B.is_bedrock(k)
    assert not B.is_bedrock("paper")
    assert PROVIDERS["levilamina"].systems == ("windows",)
    assert PROVIDERS["powernukkitx"].uses_java and not PROVIDERS["bds"].uses_java


def test_bds_properties(tmp_path):
    v = values(**{"be:name": "My Realm", "be:gamemode": "creative", "be:allow-list": True, "be:port": 19200})
    assert B.write_settings(tmp_path, "bds", v) == ["server.properties"]
    p = B.read_props(tmp_path, "bds")
    assert p["server-name"] == "My Realm" and p["gamemode"] == "creative" and p["server-port"] == "19200"
    assert p["allow-list"] == "true" and p["white-list"] == "true"          # the dashboard's name for it
    assert B.port_of(tmp_path, "bds") == 19200
    B.write_props(tmp_path, "bds", {"white-list": False, "max-players": 5})
    p = B.read_props(tmp_path, "bds")
    assert p["allow-list"] == "false" and p["max-players"] == "5"


def test_pocketmine_and_nukkit_use_their_own_values(tmp_path):
    v = values(**{"be:gamemode": "creative", "be:difficulty": "hard", "be:allow-list": True,
                  "be:online-mode": False})
    pm = B.properties_for("pmmp", v)
    nk = B.properties_for("nukkit", v)
    assert pm["gamemode"] == "creative" and nk["gamemode"] == 1
    assert pm["difficulty"] == nk["difficulty"] == 3
    assert pm["white-list"] == "on" and pm["xbox-auth"] == "off"
    B.write_settings(tmp_path, "pocketmine", v)
    p = B.read_props(tmp_path, "pocketmine")
    assert p["white-list"] == "true" and p["online-mode"] == "false"


def test_powernukkitx_yaml_is_edited_in_place(tmp_path):
    B.write_settings(tmp_path, "powernukkitx", values(**{"be:name": 'Say "hi"', "be:max-players": 12}))
    text = (tmp_path / "pnx.yml").read_text(encoding="utf-8")
    assert "settings:" in text and "maxPlayers: 12" in text and 'motd: "Say \\"hi\\""' in text
    (tmp_path / "pnx.yml").write_text("settings:\n  # keep me\n  port: 1\n  ip: 0.0.0.0\n  maxPlayers: 3\n"
                                      "gameplay-settings:\n  pvp: false\n", encoding="utf-8")
    B.write_props(tmp_path, "powernukkitx", {"max-players": 40, "pvp": "true"})
    text = (tmp_path / "pnx.yml").read_text(encoding="utf-8")
    assert "# keep me" in text and "maxPlayers: 40" in text and "pvp: true" in text and "port: 1" in text
    assert B.read_props(tmp_path, "powernukkitx")["max-players"] == "40"
    assert B.port_of(tmp_path, "powernukkitx") == 1


def test_dragonfly_config(tmp_path):
    B.write_settings(tmp_path, "dragonfly", values(**{"be:port": 19140, "be:online-mode": False}))
    assert B.port_of(tmp_path, "dragonfly") == 19140
    B.write_props(tmp_path, "dragonfly", {"max-players": 7})
    p = B.read_props(tmp_path, "dragonfly")
    assert p["max-players"] == "7" and p["online-mode"] == "false"


def test_player_lists(tmp_path):
    B.edit_list(tmp_path, "bds", "whitelist", "Steve Two", True)
    B.edit_list(tmp_path, "bds", "whitelist", "Alex", True)
    B.edit_list(tmp_path, "bds", "whitelist", "alex", False)
    assert [e["name"] for e in B.read_list(tmp_path, "bds", "whitelist")] == ["Steve Two"]
    assert json.loads((tmp_path / "allowlist.json").read_text())[0]["ignoresPlayerLimit"] is False
    try:
        B.edit_list(tmp_path, "bds", "ops", "Steve", True)
        raise AssertionError("BDS operators need an Xbox ID")
    except ValueError:
        pass
    pm = tmp_path / "pm"
    pm.mkdir()
    B.edit_list(pm, "pocketmine", "ops", "Alex", True)
    B.edit_list(pm, "pocketmine", "bans", "Griefer", True, "griefing")
    assert B.read_list(pm, "pocketmine", "ops") == [{"name": "alex"}]
    assert B.read_list(pm, "pocketmine", "bans")[0]["reason"] == "griefing"
    nk = tmp_path / "nk"
    nk.mkdir()
    B.edit_list(nk, "nukkitmot", "bans", "Griefer", True)
    assert json.loads((nk / "banned-players.json").read_text())[0]["name"] == "griefer"


def test_console_lines():
    assert joined("[2026-11-29 21:35:02:075 INFO] Player connected: Steve Two, xuid: 2535", True) == "Steve Two"
    assert left("[INFO] Player disconnected: Alex, xuid: 1, pfid: x", True) == "Alex"
    assert joined("[12:41:10] [Server thread/INFO]: Steve joined the game", True) == "Steve"
    assert joined("[12:41:10] [Server thread/INFO]: Steve joined the game") == "Steve"       # Java still works
    assert classify("[INFO] Player connected: Steve, xuid: 1") == "join"
    for ready in ("[2026-11-29 INFO] Server started.", '[INFO] Done (7.023s)! For help, type "help"'):
        assert B.READY_RE.search(ready)


def test_runner_reads_bds_list_and_rules(tmp_path):
    r = Runner(Server("x", "x", str(tmp_path / "start.sh"), kind="bds"))
    r.state = "starting"
    for ln in ["[2026-11-29 INFO] Server started.", "There are 2/10 players online:", "Steve Two, Alex",
               "commandblockoutput = true, dodaylightcycle = false, keepinventory = true, spawnradius = 5"]:
        r._handle(ln)
    assert r.state == "running" and r.players == ["Steve Two", "Alex"] and r.max_players == 10
    assert r.rule("keepinventory") == "true" and r.rule("dodaylightcycle") == "false"
    r._handle("There are 0/10 players online:")
    assert r.players == []


def test_port_rules_and_scripts(tmp_path):
    rules = BI.port_rules(values(**{"be:port": 19132, "be:portv6": 19133}))
    assert (19132, "UDP") in [(p, pr) for p, pr, _w in rules] and (19133, "UDP") in [(p, pr) for p, pr, _w in rules]
    assert (19132, "TCP") in [(p, pr) for p, pr, _w in rules]                  # NetherNet on newer versions
    inst = SimpleNamespace(folder=tmp_path, java="/opt/java/bin/java", log=lambda m: None,
                           plan=SimpleNamespace(values=values(), server="bds"))
    BI.write_scripts(inst, B.BLaunch(win=["bedrock_server.exe"], unix=["./bedrock_server"],
                                     env={"LD_LIBRARY_PATH": "."}), [])
    sh = (tmp_path / "start.sh").read_text()
    bat = (tmp_path / "start.bat").read_text()
    assert "export LD_LIBRARY_PATH=." in sh and "./bedrock_server" in sh
    assert "bedrock_server.exe" in bat and "LD_LIBRARY_PATH" not in bat
    BI.write_scripts(inst, B.BLaunch(win=["-jar", "nukkit-mot.jar"], unix=["-jar", "nukkit-mot.jar"], java=True),
                     ["-Xmx2G"])
    assert "/opt/java/bin/java -Xmx2G -jar nukkit-mot.jar" in (tmp_path / "start.sh").read_text()
    assert BI.split_names_be("Steve Two, Alex;bad<name>") == ["Steve Two", "Alex"]


def test_extract_keeps_settings(tmp_path):
    arc = tmp_path / "bds.zip"
    with zipfile.ZipFile(arc, "w") as z:
        z.writestr("server.properties", "server-name=new\n")
        z.writestr("bedrock_server", "bin")
    out = tmp_path / "srv"
    out.mkdir()
    (out / "server.properties").write_text("server-name=mine\n")
    B.extract(arc, out, keep=("server.properties",))
    assert (out / "server.properties").read_text() == "server-name=mine\n" and (out / "bedrock_server").exists()


def test_dashboard_routes_bedrock_files(tmp_path):
    from mcsi.core import servers as S
    (tmp_path / "worlds" / "Bedrock level").mkdir(parents=True)
    (tmp_path / "start.sh").write_text("./bedrock_server\n")
    B.write_settings(tmp_path, "pocketmine", values(**{"be:max-players": 8}))
    s = Server("x", "x", str(tmp_path / "start.sh"), kind="pocketmine")
    assert S.properties(s)["max-players"] == "8" and S.port(s) == 19132
    assert S.world_dirs(s) == [tmp_path / "worlds"]
    assert S.rcon_settings(s) == (False, 0, "")
    (tmp_path / "plugins").mkdir()
    (tmp_path / "plugins" / "EssentialsPE.phar").write_text("x")
    (tmp_path / "plugins" / "readme.txt").write_text("x")
    adds = S.list_addons(s)
    assert [a.file for a in adds] == ["EssentialsPE.phar"] and adds[0].kind == "plugin"
    S.set_addon(s, adds[0], False)
    assert (tmp_path / "plugins_disabled" / "EssentialsPE.phar").exists()
    bds = Server("y", "y", str(tmp_path / "start.sh"), kind="bds")
    assert S.addon_dirs(bds) == []                  # Mojang's own packs are never listed (or turned off)


def test_wizard_steps_for_bedrock():
    from mcsi.ui.state import BEDROCK_STEPS, STEP_NAMES
    for steps in BEDROCK_STEPS.values():
        assert "addons" not in steps and "props" not in steps and "rules" not in steps
        assert all(s in STEP_NAMES for s in steps)
    assert "bedrock" in BEDROCK_STEPS["standard"]
    assert all(s.key.startswith("be:") for s in schema.BEDROCK)
    assert set(schema.BEDROCK_MANAGE) <= set(schema.BY_KEY)


def test_dragonfly_wrapper_is_shipped():
    main = Path(B.DRAGONFLY_MAIN)
    text = main.read_text(encoding="utf-8")
    assert main.is_file() and "package main" in text and 'For help, type' in text


def test_saved_server_follows_the_edition(tmp_path, monkeypatch):
    from mcsi.ui import state
    monkeypatch.setattr(state, "CONFIG", tmp_path / "config.json")
    (tmp_path / "config.json").write_text(json.dumps({"edition": "bedrock", "server": "paper", "mc": "1.21.4"}))
    s = state.State.load()
    assert s.edition == "bedrock" and s.server == "bds" and s.mc == ""
    (tmp_path / "config.json").write_text(json.dumps({"edition": "java", "server": "pocketmine"}))
    assert state.State.load().server == "paper"


def test_translated_console_lines():
    from mcsi.core.runner import joined, left
    assert B.READY_RE.search('[Server thread/INFO]: 완료(0.945초)! 도움말을 보려면 "help"')
    assert B.READY_RE.search('[INFO] 起動完了(3.2秒)！ "help"または"?"でヘルプを表示')
    assert B.READY_RE.search('加载完成 (1.2 秒)！如需帮助') and B.READY_RE.search('¡Listo (2.1s)! Escribe "help"')
    assert joined("[Server thread/INFO]: Steve이(가) 게임에 참여했습니다", True) == "Steve"
    assert joined("[INFO] Steve Two がゲームに参加しました", True) == "Steve Two"
    assert left("[INFO]: Bob 离开了游戏", True) == "Bob" and left("[INFO]: Pepe dejó el juego", True) == "Pepe"
    assert B.list_head("Command output | 0/10명 접속 중:") == (0, 10)
    assert B.list_head("[INFO] 目前有 1/20 个玩家在线：") == (1, 20)
    assert B.list_head("1 / 10 人のプレイヤーがオンラインです:") == (1, 10)
    assert B.STOPPING_RE.search("Command output | 서버 중지 중")


def test_server_language_follows_the_app():
    assert B.server_language("pocketmine", "ko") == "kor" and B.server_language("powernukkitx", "es") == "spa"
    assert B.server_language("nukkitmot", "ko") == "eng"            # no Korean in Nukkit-MOT: English
    assert B.server_language("bds", "ja") == "eng"
    assert B.properties_for("pmmp", values(), "pocketmine")["language"] in ("eng", "kor", "jpn", "chs", "spa")


def test_bedrock_command_completion():
    from mcsi.core.bedrock_complete import BedrockCompleter, items
    c = BedrockCompleter("bds", "bds", lambda: ["Steve Two", "Alex"])
    texts = lambda t: [i.text for i in c.complete(t).items]               # noqa: E731
    assert "give" in texts("gi")
    assert '"Steve Two"' in texts("give ") and "@a" in texts("give ")
    assert "diamond_sword" in texts("give @a diamond_s")
    assert texts("gamerule keepinventory ") == ["false", "true"]
    assert "zombie" in texts("summon zom") and "zombie" in texts("give @e[type=zom")
    assert "run" in texts("execute as @a r") and "give" in texts("execute as @a at @s run gi")
    assert "day" in texts("time set ")
    r = c.complete("give @a notanitem 2")
    assert r.error == "notanitem"
    assert c.complete("say hello").complete and not c.complete("give @a").complete
    assert "plugins" in [i.text for i in BedrockCompleter("pmmp", "pocketmine").complete("pl").items]
    assert [i.text for i in BedrockCompleter("dragonfly", "dragonfly").complete("").items] == ["?", "help", "list",
                                                                                              "say", "stop"]
    assert "diamond_sword" in items()


def test_bedrock_animations_exist():
    from mcsi.gfx.anims import ANIM_ID, MAP_ANIM, SHADE
    for k in B.KEYS:
        assert k in ANIM_ID and f"uAnim == {ANIM_ID[k]})" in MAP_ANIM
    assert "bedrockMat" in SHADE


def test_pufferfish_versions_from_jenkins(monkeypatch):
    import mcsi.core.providers as P
    jobs = {"jobs": [{"name": "Pufferfish-1.21"}, {"name": "Pufferfish-1.20"}, {"name": "Pufferfish-Purpur-1.18"}]}
    builds = {
        "Pufferfish-1.21": {"builds": [
            {"number": 39, "result": "SUCCESS", "artifacts": [
                {"fileName": "pufferfish-paperclip-1.21.10-R0.1-SNAPSHOT-mojmap.jar", "relativePath": "a/p.jar"}]},
            {"number": 38, "result": "FAILURE", "artifacts": []},
            {"number": 30, "result": "SUCCESS", "artifacts": [
                {"fileName": "pufferfish-paperclip-1.21.8-R0.1-SNAPSHOT-mojmap.jar", "relativePath": "a/q.jar"}]}]},
        "Pufferfish-1.20": {"builds": [{"number": 52, "result": "SUCCESS", "artifacts": [
            {"fileName": "pufferfish-paperclip-1.20.4-R0.1-SNAPSHOT-reobf.jar", "relativePath": "b/r.jar"}]}]},
    }

    def fake(url, *a, **k):
        if url.startswith(P.PUFFERFISH_CI + "/api/json"):
            return jobs
        name = url.split("/job/")[1].split("/")[0]
        assert "Purpur" not in name
        return builds[name]
    monkeypatch.setattr(P, "get_json", fake)
    P.Pufferfish._cache = (0.0, {})
    p = P.PROVIDERS["pufferfish"]
    assert p.kind == "plugin" and p.list_versions(False) == ["1.21.10", "1.21.8", "1.20.4"]
    assert [b.id for b in p.list_builds("1.21.10")] == ["39"] and p.list_builds("1.21.10")[0].recommended
    got = []

    class Ctx:
        folder = __import__("pathlib").Path("/tmp")
        log = staticmethod(lambda m: None)

        @staticmethod
        def download(url, dest, **k):
            got.append(url)
    assert p.install(Ctx, "1.20.4", "").jar == "server.jar"
    assert got == [P.PUFFERFISH_CI + "/job/Pufferfish-1.20/52/artifact/b/r.jar"]
