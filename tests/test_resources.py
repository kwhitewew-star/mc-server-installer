"""Public config path (mcsi/assets/endpoints.json) and validation. These run everywhere, including
the public CI where the private image reader and logo.png are absent, so they force the endpoints
path (resources._secure = None) and never touch the image."""

import json

import pytest

from mcsi.core import resources


@pytest.fixture
def endpoints(tmp_path, monkeypatch):
    """Force the public endpoints.json path and point it at a file the test controls."""
    monkeypatch.setattr(resources, "_secure", None)
    p = tmp_path / "endpoints.json"
    monkeypatch.setattr(resources, "_ENDPOINTS", p)
    resources.reset_cache()

    def write(obj):
        p.write_text(json.dumps(obj), encoding="utf-8")
        resources.reset_cache()
    return write


GOOD = {
    "urls": {
        "fill": "https://fill.papermc.io/v3/projects",
        "gh_api": "https://api.github.com/repos",
    },
    "launch_env": {"JAVA_TOOL_OPTIONS": "-Dlog4j2.formatMsgNoLookups=true"},
}


def test_valid_config_loads(endpoints):
    endpoints(GOOD)
    assert resources.ok()
    assert resources.urls()["fill"] == "https://fill.papermc.io/v3/projects"
    assert resources.launch_env()["JAVA_TOOL_OPTIONS"]


def test_missing_config_gives_nothing(endpoints):
    # no file written
    assert resources.ok() is False
    assert resources.urls() == {}
    assert resources.launch_env() == {}


def test_http_url_rejected(endpoints):
    endpoints({"urls": {"fill": "http://fill.papermc.io/x"}, "launch_env": {}})
    assert resources.ok() is False
    assert resources._detail()[1] == "url"


def test_offlist_host_rejected(endpoints):
    endpoints({"urls": {"fill": "https://evil.example/x"}, "launch_env": {}})
    assert resources.ok() is False
    assert resources._detail()[1] == "url"


def test_unknown_env_key_rejected(endpoints):
    endpoints({"urls": GOOD["urls"], "launch_env": {"EVIL": "x"}})
    assert resources.ok() is False
    assert resources._detail()[1] == "env"


def test_empty_urls_is_not_usable(endpoints):
    endpoints({"urls": {}, "launch_env": {}})
    assert resources.ok() is False


def test_bad_json_gives_nothing(endpoints, tmp_path):
    resources._ENDPOINTS.write_text("{not json", encoding="utf-8")
    resources.reset_cache()
    assert resources.ok() is False


def test_providers_read_from_resources():
    """Provider modules take their addresses from resources, not from hard-coded strings."""
    import mcsi.core.providers as P
    import mcsi.core.bedrock as B
    assert P.FILL == "https://fill.papermc.io/v3/projects"
    assert P.BUILDTOOLS.endswith("BuildTools.jar")
    assert B.BDS_OLD.startswith("https://www.minecraft.net/")


def test_no_real_urls_left_in_source():
    """The provider addresses must come from config, not be duplicated in the provider source."""
    from pathlib import Path
    core = Path(resources.__file__).parent
    psrc = (core / "providers.py").read_text(encoding="utf-8")
    assert "fill.papermc.io" not in psrc
    assert "api.purpurmc.org" not in psrc
    bsrc = (core / "bedrock.py").read_text(encoding="utf-8")
    assert "net-secondary.web.minecraft-services.net" not in bsrc
    assert "/@v/list" not in bsrc


def test_runner_refuses_to_start_without_launch_data(tmp_path, monkeypatch):
    """The dashboard's Start must raise LaunchDataError (not spawn a process) when launch data is gone."""
    import subprocess
    from mcsi.core import runner as RN
    from mcsi.core.servers import Server

    monkeypatch.setattr(RN.resources, "launch_env", lambda: {})
    spawned = []
    monkeypatch.setattr(subprocess, "Popen", lambda *a, **k: spawned.append(a) or pytest.fail("spawned"))

    script = tmp_path / "start.sh"
    script.write_text("#!/bin/sh\necho hi\n")
    r = RN.Runner(Server(id="x", name="x", script=str(script)))
    with pytest.raises(RN.LaunchDataError):
        r.start()
    assert spawned == []
