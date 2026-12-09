"""2.1.0 server types: Paper / Folia forks, Folia + Java agent, LiteLoaderBDS and BDSX (no network: fake API data)."""

import hashlib
from pathlib import Path

import pytest

import mcsi.core.providers as P
from mcsi.core import bedrock as B
from mcsi.core import modrinth
from mcsi.core.providers import PROVIDERS
from mcsi.i18n import _

NEW_JAVA = ["gale", "leaves", "kindling", "luminol", "canvas", "tessera", "etheriummc", "foliaforall", "universalfolia"]


class Ctx:
    def __init__(self, folder: Path):
        self.folder, self.java, self.logs, self.got = folder, "", [], []

    def log(self, m):
        self.logs.append(m)

    def download(self, url, dest, sha256="", sha1="", md5=""):
        self.got.append((url, dest, sha256, sha1))
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(b"jar")


def test_new_types_are_registered_as_plugin_servers():
    for k in NEW_JAVA:
        p = PROVIDERS[k]
        assert p.kind == "plugin" and modrinth.PLUGIN_LOADERS[k]
    for k in ("luminol", "canvas", "tessera", "etheriummc", "foliaforall", "universalfolia"):
        assert "folia" in modrinth.PLUGIN_LOADERS[k]
    for k in ("liteloaderbds", "bdsx"):
        assert B.is_bedrock(k) and PROVIDERS[k].systems == ("windows",) and B.family_of(k) == "bds"


def test_every_new_type_has_an_animation_and_icon():
    from mcsi.gfx.anims import ANIM_ID
    import mcsi.ui.pages_setup as ps
    src = Path(ps.__file__).read_text(encoding="utf-8")
    for k in NEW_JAVA + ["liteloaderbds", "bdsx"]:
        assert k in ANIM_ID and f'"{k}":' in src
    ids = [v for k, v in ANIM_ID.items() if k != "legacyfabric"]
    assert len(ids) == len(set(ids))


@pytest.mark.parametrize("name,tag,title,want", [
    ("kindling-26.3-32.jar", "26.3-32", "", "26.3"),
    ("tessera-26.3-19.jar", "26.3-build.19", "", "26.3"),
    ("luminol-paperclip-1.21.11-mojmap.jar", "1.21.11-8b41a91", "", "1.21.11"),
    ("divinemc-paperclip.jar", "NVFolia/1,21.5", "", "1.21.5"),
    ("server.jar", "v2.0.0", "Gale for Minecraft 1.21.8", "1.21.8"),
    ("server.jar", "v2.0.0", "no version here", ""),
])
def test_minecraft_version_is_read_from_names(name, tag, title, want):
    assert P.mc_of(name, tag, title) == want


def test_server_jar_is_picked_over_api_and_sources():
    assets = [{"name": n} for n in ("luminol-api-1.21.11.jar", "luminol-1.21.11-sources.jar",
                                    "luminol-paperclip-1.21.11-reobf.jar", "luminol-paperclip-1.21.11-mojmap.jar")]
    assert P.pick_jar(assets)["name"] == "luminol-paperclip-1.21.11-mojmap.jar"
    assert P.pick_jar([{"name": "notes.txt"}]) is None


def test_github_releases_digest_sidecar_and_notes(monkeypatch, tmp_path):
    sha = "ab" * 32
    rels = [
        {"tag_name": "26.3-build.20", "prerelease": True, "assets": [
            {"name": "tessera-26.3-20.jar", "browser_download_url": "https://x/t20.jar"},
            {"name": "tessera-26.3-20.jar.sha256", "browser_download_url": "https://x/t20.jar.sha256"}]},
        {"tag_name": "26.3-build.19", "prerelease": True, "body": f"SHA-256: `{sha}`", "assets": [
            {"name": "tessera-26.3-19.jar", "browser_download_url": "https://x/t19.jar"}]},
        {"tag_name": "1.21.11-a", "prerelease": False, "assets": [
            {"name": "tessera-1.21.11.jar", "browser_download_url": "https://x/old.jar", "digest": "sha256:" + "cd" * 32}]},
        {"tag_name": "draft", "draft": True, "assets": [{"name": "tessera-26.4.jar", "browser_download_url": "u"}]},
    ]
    monkeypatch.setattr(P.GitHubJar, "_fetch", lambda self: rels)
    P.GitHubJar._store.clear()
    p = PROVIDERS["tessera"]
    assert p.list_versions(False) == ["1.21.11"]            # stable releases first...
    assert p.list_versions(True) == ["26.3", "1.21.11"]
    builds = p.list_builds("26.3")
    assert [b.id for b in builds] == ["26.3-build.20", "26.3-build.19"] and builds[0].recommended
    assert builds[0].label.endswith(_(" · pre-release"))      # in the app's language
    import mcsi.core.bedrock as Bm
    monkeypatch.setattr(Bm, "sums_file", lambda url, name: "ef" * 32 if url.endswith(".sha256") else "")
    c = Ctx(tmp_path)
    p.install(c, "26.3", "")
    assert c.got[-1][0] == "https://x/t20.jar" and c.got[-1][2] == "ef" * 32
    p.install(c, "26.3", "26.3-build.19")
    assert c.got[-1][2] == sha
    p.install(c, "1.21.11", "")
    assert c.got[-1][2] == "cd" * 32
    P.GitHubJar._store.clear()


def test_only_prerelease_projects_are_still_listed(monkeypatch, tmp_path):
    rels = [{"tag_name": "26.3-32", "prerelease": True, "assets": [
        {"name": "kindling-26.3-32.jar", "browser_download_url": "https://x/k.jar"}]}]
    monkeypatch.setattr(P.GitHubJar, "_fetch", lambda self: rels)
    P.GitHubJar._store.clear()
    p = PROVIDERS["kindling"]
    assert p.list_versions(False) == ["26.3"]
    c = Ctx(tmp_path)
    p.install(c, "26.3", "")
    cfg = tmp_path / "config" / "leaf-loader.yml"
    assert cfg.exists() and "auto-update" in cfg.read_text(encoding="utf-8")
    cfg.write_text("mine", encoding="utf-8")
    p.install(c, "26.3", "")                                 # an existing file is kept
    assert cfg.read_text(encoding="utf-8") == "mine"
    P.GitHubJar._store.clear()


def test_leaves_api(monkeypatch, tmp_path):
    def fake(url, *a, **k):
        if url == P.LEAVES_API:
            return {"versions": ["1.21.10", "1.21.11", "1.21.11-pre1"]}
        assert url.endswith("/versions/1.21.11/builds")
        return {"builds": [
            {"build": 150, "channel": "default", "downloads": {"application": {"name": "leaves-1.21.11.jar", "sha256": "11" * 32}}},
            {"build": 152, "channel": "experimental", "downloads": {"application": {"name": "leaves-1.21.11.jar", "sha256": "22" * 32}}}]}
    monkeypatch.setattr(P, "get_json", fake)
    p = PROVIDERS["leaves"]
    assert p.list_versions(False) == ["1.21.11", "1.21.10"]
    bs = p.list_builds("1.21.11")
    assert [b.id for b in bs] == ["152", "150"] and bs[1].recommended
    c = Ctx(tmp_path)
    p.install(c, "1.21.11", "")
    assert c.got[0][0] == P.LEAVES_API + "/versions/1.21.11/builds/150/downloads/leaves-1.21.11.jar"
    assert c.got[0][2] == "11" * 32


def test_canvas_api(monkeypatch, tmp_path):
    data = {"builds": [
        {"result": "ABORTED", "buildNumber": 1059, "downloadUrl": None, "channelVersion": "26.3"},
        {"result": "SUCCESS", "buildNumber": 1058, "downloadUrl": "https://j/1058.jar", "channelVersion": "26.3"},
        {"result": "SUCCESS", "buildNumber": 1000, "downloadUrl": "https://j/1000.jar", "channelVersion": "1.21.11",
         "isExperimental": True},
        {"result": "FAILURE", "buildNumber": 999, "downloadUrl": "https://j/999.jar", "channelVersion": "unknown"}]}
    monkeypatch.setattr(P, "get_json", lambda url, *a, **k: data)
    P.Canvas._store.clear()
    p = PROVIDERS["canvas"]
    assert p.list_versions(False) == ["26.3", "1.21.11"]
    assert [b.id for b in p.list_builds("26.3")] == ["1058"]
    assert p.list_builds("1.21.11")[0].label.endswith(_(" · experimental"))
    c = Ctx(tmp_path)
    p.install(c, "26.3", "")
    assert c.got[0][0] == "https://j/1058.jar"
    assert _("{0}: no checksum is published for it; downloaded over HTTPS only").format("Canvas") in c.logs
    P.Canvas._store.clear()


def test_folia_agent_adds_the_javaagent(monkeypatch, tmp_path):
    folia_builds = [{"id": 14, "channel": "STABLE", "downloads": {"server:default": {
        "url": "https://fill/folia.jar", "checksums": {"sha256": "33" * 32}}}}]
    agent = [{"version_number": "1.2.0", "game_versions": ["1.21.11"], "files": [
        {"primary": True, "filename": "FoliaForAll-1.2.0.jar", "url": "https://cdn/ffa.jar", "hashes": {"sha1": "44" * 20}}]}]

    def fake(url, *a, **k):
        if "modrinth" in url:
            return agent
        if url.endswith("/folia"):
            return {"versions": {"1.21": ["1.21.11", "1.21.4"]}}
        return folia_builds
    monkeypatch.setattr(P, "get_json", fake)
    P.FoliaAgent._store.clear()
    p = PROVIDERS["foliaforall"]
    assert p.list_versions(False) == ["1.21.11"]
    c = Ctx(tmp_path)
    launch = p.install(c, "1.21.11", "")
    assert launch.jvm == ["-javaagent:plugins/FoliaForAll-1.2.0.jar"]
    assert c.got[-1][0] == "https://cdn/ffa.jar" and c.got[-1][1] == tmp_path / "plugins" / "FoliaForAll-1.2.0.jar"
    assert c.got[-1][3] == "44" * 20
    P.FoliaAgent._store.clear()


def test_launch_without_agent_has_no_extra_jvm_options():
    assert P.Launch("jar", jar="server.jar").jvm == []


def test_bdsx_keeps_its_server_in_bedrock_server(tmp_path):
    inner = tmp_path / "bedrock_server"
    inner.mkdir()
    (inner / "server.properties").write_text("server-port=19140\nmax-players=7\n", encoding="utf-8")
    (inner / "worlds").mkdir()
    assert B.port_of(tmp_path, "bdsx") == 19140
    assert B.read_props(tmp_path, "bdsx")["max-players"] == "7"
    assert B.world_dirs(tmp_path, "bdsx") == [inner / "worlds"]
    assert B.settings_file(tmp_path, "bdsx") == inner / "server.properties"
    B.edit_list(tmp_path, "bdsx", "whitelist", "Steve", True)
    assert (inner / "allowlist.json").exists() and not (tmp_path / "allowlist.json").exists()
    assert B.port_of(tmp_path, "bds") == B.DEFAULT_PORT     # plain BDS: the folder itself


def test_liteloader_reads_the_bds_version_of_a_release(monkeypatch):
    import mcsi.core.net as N
    monkeypatch.setattr(N, "get_bytes", lambda url, *a, **k:
                        b"https://minecraft.azureedge.net/bin-win/bedrock-server-1.20.30.02.zip")
    p = PROVIDERS["liteloaderbds"]
    assert p.bds_for("2.16.2") == "1.20.30.02"
    monkeypatch.setattr(N, "get_bytes", lambda url, *a, **k: b"nothing")
    with pytest.raises(N.NetError):
        p.bds_for("2.16.2")


def test_merge_into_moves_and_merges(tmp_path):
    src, dest = tmp_path / "src", tmp_path / "dest"
    (src / "plugins" / "lib").mkdir(parents=True)
    (src / "plugins" / "lib" / "a.js").write_text("new")
    (src / "LiteLoader.dll").write_text("dll")
    (dest / "plugins").mkdir(parents=True)
    (dest / "plugins" / "mine.dll").write_text("keep")
    B.merge_into(src, dest)
    assert not src.exists()
    assert (dest / "plugins" / "mine.dll").read_text() == "keep"
    assert (dest / "plugins" / "lib" / "a.js").read_text() == "new" and (dest / "LiteLoader.dll").exists()


def test_node_is_checked_against_shasums(monkeypatch, tmp_path):
    import io
    import json
    import zipfile
    import mcsi.core.net as N
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("node-v20.19.0-win-x64/node.exe", b"exe")
        z.writestr("node-v20.19.0-win-x64/npm.cmd", b"cmd")
    blob = buf.getvalue()
    sha = hashlib.sha256(blob).hexdigest()
    index = [{"version": "v22.1.0", "files": ["win-x64-zip"]}, {"version": "v20.19.0", "files": ["win-x64-zip"]}]

    def fake_bytes(url, *a, **k):
        if url.endswith("index.json"):
            return json.dumps(index).encode()
        if url.endswith("SHASUMS256.txt"):
            return f"{sha}  node-v20.19.0-win-x64.zip\n".encode()
        raise AssertionError(url)
    monkeypatch.setattr(N, "get_bytes", fake_bytes)
    monkeypatch.setattr(B, "TOOLS", tmp_path)
    monkeypatch.setattr(B, "MACHINE", "amd64")
    c = Ctx(tmp_path)
    c.download = lambda url, dest, sha256="", **k: (c.got.append((url, sha256)), dest.write_bytes(blob))
    base = B.ensure_node(c)
    assert c.got == [(f"{B.NODE_DIST}/v20.19.0/node-v20.19.0-win-x64.zip", sha)]
    assert (base / "node.exe").exists() and base.name == "v20.19.0"


def test_liteloader_start_is_detected():
    # LiteLoaderBDS prints its welcome lines once the server runs; BDS's own "Server started." does not show
    assert B.READY_RE.search("19:50:12 INFO [LiteLoader] Repository: https://github.com/LiteLDev/LiteLoaderBDS")
    assert not B.READY_RE.search("19:50:10 INFO [LiteLoader] 네이티브 플러그인을 불러옵니다.")


def test_bdsx_branches_are_versions(monkeypatch):
    import mcsi.core.net as N
    vers = {"master": b'"1.21.3.01"', "1.20.61-mdisprgm": b'"1.20.61.01"', "stable": b'"1.18.12.01"'}
    monkeypatch.setattr(N, "get_bytes", lambda url, *a, **k: vers[url.split("/bdsx/bdsx/")[1].split("/bdsx/")[0]])
    B.BDSX._store.clear()
    p = PROVIDERS["bdsx"]
    assert p.list_versions(False) == ["1.21.3.01", "1.20.61.01", "1.18.12.01"]
    assert p.branch_for("1.18.12.01") == "stable" and p.branch_for("9.9") == "master"
    B.BDSX._store.clear()


def test_bdsx_gets_bds_from_minecraft_net():
    link = B.BDSX_ENV["BDSX_BDS_LINK"]
    assert link.startswith("https://www.minecraft.net/") and "%BDS_VERSION%" in link
    assert "azureedge" not in link


def test_port_holder_tells_this_server_from_another(monkeypatch, tmp_path):
    from mcsi.core import ports, servers as S
    srv = S.Server(id="x", name="x", script=str(tmp_path / "start.bat"), kind="bds")
    monkeypatch.setattr(S, "port", lambda s: 19132)
    monkeypatch.setattr(ports, "port_owner", lambda p, udp=False: (7, "bedrock_server.exe",
                                                                    str(tmp_path / "bedrock_server.exe")))
    assert S.port_holder(srv)[0] == "self"
    monkeypatch.setattr(ports, "port_owner", lambda p, udp=False: (8, "bedrock_server_mod.exe",
                                                                    str(tmp_path.parent / "other" / "b.exe")))
    assert S.port_holder(srv)[:3] == ("other", 8, "bedrock_server_mod.exe")
    monkeypatch.setattr(ports, "port_owner", lambda p, udp=False: None)
    assert S.port_holder(srv) is None


def test_logos_only_for_project_owned_pictures():
    pytest.importorskip("PyQt6.QtWidgets")
    from mcsi.ui import logos
    for k in ("kindling", "tessera", "etheriummc", "arclight", "vanilla", "bds", "folia"):
        assert not logos.has_logo(k)                     # personal avatars, Mojang, or no own picture: letter
    got = []
    logos.url_for("paper", got.append)
    assert got == ["https://avatars.githubusercontent.com/PaperMC?size=96"]
    for k in logos.GITHUB_ORG:
        assert k in PROVIDERS
    logos.LOGOS["personal"] = True                       # opt-in: the developer's own GitHub picture
    try:
        got = []
        logos.url_for("kindling", got.append)
        assert logos.has_logo("kindling") and got == ["https://avatars.githubusercontent.com/jonax1337?size=96"]
    finally:
        logos.LOGOS["personal"] = False


def test_page_snapshot_is_transparent():
    pytest.importorskip("PyQt6.QtWidgets")
    from PyQt6.QtWidgets import QApplication, QLabel
    from mcsi.ui.widgets import snapshot
    app = QApplication.instance() or QApplication([])
    w = QLabel("x")
    w.resize(40, 20)
    img = snapshot(w).toImage()
    assert img.pixelColor(39, 19).alpha() == 0 and app is not None


def test_sliding_page_is_known_while_hidden():
    pytest.importorskip("PyQt6.QtWidgets")
    from PyQt6.QtWidgets import QApplication, QStackedWidget, QWidget
    from mcsi.ui import widgets as W
    app = QApplication.instance() or QApplication([])
    stack = QStackedWidget()
    a, b = QWidget(), QWidget()
    stack.addWidget(a)
    stack.addWidget(b)
    stack.resize(200, 100)
    stack.show()
    app.processEvents()
    W.ANIM["on"] = True
    assert W.switch_page(stack, b, 1)
    tr = W.ACTIVE[-1]
    assert tr.page is b and not stack.isVisible() and 0 < tr.new_offset() <= tr.dist
    tr.a.setCurrentTime(tr.a.duration())                 # end it: the stack is back and nothing is left over
    app.processEvents()
    assert stack.isVisible() and tr not in W.ACTIVE and stack.currentWidget() is b


def test_fast_second_switch_ends_the_first_slide():
    pytest.importorskip("PyQt6.QtWidgets")
    from PyQt6.QtWidgets import QApplication, QStackedWidget, QWidget
    from mcsi.ui import widgets as W
    app = QApplication.instance() or QApplication([])
    stack = QStackedWidget()
    a, b, c = QWidget(), QWidget(), QWidget()
    for x in (a, b, c):
        stack.addWidget(x)
    stack.resize(200, 100)
    stack.show()
    app.processEvents()
    W.ANIM["on"] = True
    W.switch_page(stack, b, 1)
    first = W.ACTIVE[-1]
    W.switch_page(stack, c, 1)                          # clicked again while b was still sliding in
    assert first not in W.ACTIVE and not first.isVisible()
    assert all(t.page is stack.currentWidget() for t in W.ACTIVE if t.stack is stack)
    for t in [t for t in W.ACTIVE if t.stack is stack]:
        t.end_now()
    assert stack.currentWidget() is c and stack.isVisible()
