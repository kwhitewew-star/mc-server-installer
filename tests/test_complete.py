"""Console completion: follows the command tree of the server's version (the bundled one here)."""

import gzip
import json

import pytest

from mcsi.core import mcdata
from mcsi.core.complete import Completer


@pytest.fixture(scope="module")
def c():
    d = mcdata.bundled()
    assert d.commands.get("children"), "the bundled command data is missing"
    return Completer(d, lambda: ["Steve", "Alex"], ("tps",))


def texts(c, line):
    return [i.text for i in c.complete(line).items]


def test_commands_and_literals(c):
    assert texts(c, "ga") == ["gamemode", "gamerule"]
    assert "creative" in texts(c, "gamemode ")
    assert "tps" in texts(c, "tp")                           # the server software's own commands
    r = c.complete("gamemode ")
    assert r.usage.startswith("<gamemode>") and not r.complete
    assert c.complete("gamemode creative").complete
    assert texts(c, "/minecraft:give ")[:2] == ["Steve", "Alex"]


def test_players_selectors_and_ids(c):
    assert texts(c, "gamemode creative St") == ["Steve"]
    assert "@a[" in texts(c, "kill @a")
    assert "type=" in texts(c, "kill @e[")
    assert texts(c, "kill @e[type=item,dist") == ["distance="]
    assert "!minecraft:zombie" in texts(c, "kill @e[type=!zom")
    assert texts(c, "kill @a[gamemode=sp") == ["spectator"]
    assert "minecraft:diamond_sword" in texts(c, "give Steve dia")
    assert texts(c, "effect give @a sp") == ["minecraft:speed"]
    it = c.complete("give Steve dia").items[0]
    assert it.start == len("give Steve ") and it.space      # replaces the word being typed


def test_coordinates_blocks_and_rules(c):
    assert "~ ~ ~" in texts(c, "tp ")
    assert texts(c, "tp ~ ")[0] == "~ ~"
    assert texts(c, "setblock ~ ~ ~ oak_stairs[") == ["facing=", "half=", "shape=", "waterlogged="]
    assert "north" in texts(c, "setblock ~ ~ ~ oak_stairs[facing=")
    assert texts(c, "gamerule keep_inventory ") == ["true", "false"]
    assert texts(c, "execute as @a run gamer") == ["gamerule"]


def test_item_components_and_nbt(c):
    assert "enchantments=" in texts(c, "give Steve diamond_sword[ench")
    assert "sharpness:" in texts(c, "give Steve diamond_sword[enchantments={")
    assert texts(c, "give Steve diamond_sword[enchantments={sharpness:5,unb") == ["unbreaking:"]
    assert "powered:" in texts(c, "summon creeper ~ ~ ~ {")
    assert texts(c, "summon creeper ~ ~ ~ {powered:") == ["1b", "0b"]
    assert '"minecraft:max_health"' in texts(c, 'summon zombie ~ ~ ~ {attributes:[{id:"minecraft:max_h')
    assert texts(c, "summon zombie ~ ~ ~ {equipment:{head:{")[:2] == ["id:", "count:"]
    assert "text:" in texts(c, "tellraw @a {")
    assert "Health" in texts(c, "data get entity @s ")


def test_errors_only_for_known_commands(c):
    r = c.complete("gamemode banana")
    assert r.error == "banana" and not r.items
    assert c.complete("give Steve diamond 5 extra").error == "extra"
    assert c.complete("someplugin do things").error == ""    # may be a plugin's command
    assert c.complete("say hello there").complete


def test_names_follow_the_version(tmp_path, monkeypatch):
    """Older versions spell things differently: the tree and the NBT names follow the data."""
    b = mcdata.bundled()
    old = json.loads(json.dumps({"format": mcdata.FORMAT, "version": "1.20.1", "commands": b.commands,
                                 "registries": {"item": ["diamond_sword"], "enchantment": ["sharpness"],
                                                "attribute": ["generic.max_health"], "entity_type": ["zombie"]},
                                 "blocks": {}}))
    monkeypatch.setattr(mcdata, "DATA_DIR", tmp_path)
    monkeypatch.setattr(mcdata, "_memory", {})
    (tmp_path / "1.20.1.json.gz").write_bytes(gzip.compress(json.dumps(old).encode()))
    d = mcdata.get("1.20.1")
    assert d.version == "1.20.1" and d.exact
    c = Completer(d)
    assert texts(c, "give @s diamond_sword")[0] == "diamond_sword{"          # NBT, not components
    assert "Enchantments:" in texts(c, "give @s diamond_sword{")
    assert texts(c, "attribute @s gen") == ["minecraft:generic.max_health"]
    assert "ActiveEffects:" in texts(c, "summon zombie ~ ~ ~ {Act")
    assert '"text":' in texts(c, "tellraw @a {")                             # JSON before 1.21.5


def test_which_data_a_version_gets(tmp_path, monkeypatch):
    monkeypatch.setattr(mcdata, "DATA_DIR", tmp_path)
    monkeypatch.setattr(mcdata, "_memory", {})
    assert mcdata.get("1.12.2") is None                      # before the command rewrite: no tree
    assert mcdata.tag("1.13.2") == "1.14"
    stand_in = mcdata.get("1.19.4")
    assert stand_in.version == mcdata.bundled().version and not stand_in.exact
    assert mcdata.get(mcdata.bundled().version).exact
    legacy = Completer(None, lambda: ["Steve"])
    assert "gamemode" in [i.text for i in legacy.complete("ga").items]
    assert [i.text for i in legacy.complete("op St").items] == ["Steve"]


def test_item_without_a_player_gets_a_target():
    """`give iron_b`: the player was left out, so the item completes with a target in front."""
    d = mcdata.bundled()
    assert "@a minecraft:iron_block" in texts(Completer(d, lambda: ["Steve", "Alex"]), "give iron_b")
    one = Completer(d, lambda: ["Steve"])
    assert "Steve minecraft:iron_block" in texts(one, "give iron_b")
    assert texts(one, "effect give spe") == ["Steve minecraft:speed"]
    assert texts(one, "give St") == ["Steve"]                # a real player's name still wins
