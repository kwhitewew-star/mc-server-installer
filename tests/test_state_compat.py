"""state.json stays readable by older versions of the app (they stop with KeyError on an unknown server type)."""

import json

import pytest

pytest.importorskip("PyQt6.QtWidgets")

from mcsi.ui import state as ST  # noqa: E402

# server types the old apps know (copied from their providers lists; see ST.LEGACY_SERVERS)
V1_0_JAVA = {"vanilla", "paper", "purpur", "folia", "spigot", "bukkit", "fabric", "quilt", "legacyfabric",
             "babric", "forge", "neoforge", "mohist", "youer", "arclight", "banner"}
V2_0_BEDROCK = {"bds", "levilamina", "endstone", "pocketmine", "powernukkitx", "nukkitmot", "dragonfly"}


@pytest.fixture
def cfg(tmp_path, monkeypatch):
    f = tmp_path / "state.json"
    monkeypatch.setattr(ST, "CONFIG", f)
    monkeypatch.setattr(ST, "APP_DIR", tmp_path)
    return f


def test_legacy_set_matches_old_apps():
    assert ST.LEGACY_SERVERS == V1_0_JAVA | V2_0_BEDROCK


@pytest.mark.parametrize("key,edition,old", [("kindling", "java", "paper"), ("pufferfish", "java", "paper"),
                                             ("bdsx", "bedrock", "bds"), ("purpur", "java", "purpur"),
                                             ("levilamina", "bedrock", "levilamina")])
def test_old_apps_get_a_type_they_know(cfg, key, edition, old):
    s = ST.State()
    s.edition, s.server, s.mc, s.build = edition, key, "26.3", "26.3-32"
    s.save()
    d = json.loads(cfg.read_text(encoding="utf-8"))
    assert d["server"] == old                                   # what 2.0.x / 1.x read
    if old != key:
        assert d["mc"] == "" and d["build"] == ""               # no other type's version or build for it
    back = ST.State.load()                                      # this version gets the real choice back
    assert (back.server, back.mc, back.build) == (key, "26.3", "26.3-32")


def test_unknown_type_from_a_newer_app_falls_back(cfg):
    cfg.write_text(json.dumps({"edition": "java", "server": "some-future-loader", "mc": "99.1",
                               "current": {"server": "another-future-loader", "mc": "99.1"}}), encoding="utf-8")
    s = ST.State.load()
    assert (s.server, s.mc) == ("paper", "")
