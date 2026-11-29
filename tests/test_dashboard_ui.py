"""The dashboard window itself (offscreen Qt): every screen opens, and nothing flashes up as a stray window.

A widget that is shown before it has a parent appears for a moment as a little window of its own; the
World tab once did that 59 times (one per game rule) every time it was built.
"""

import json

import pytest

pytest.importorskip("PyQt6.QtWidgets")

from PyQt6.QtCore import QEvent, QObject  # noqa: E402
from PyQt6.QtWidgets import QApplication, QDialog, QMenu  # noqa: E402

from mcsi.core import servers as S  # noqa: E402


class Spy(QObject):
    """Records every top-level window that appears, except menus, dialogs and the window under test."""

    def __init__(self, main):
        super().__init__()
        self.main, self.seen = main, []

    def eventFilter(self, o, e):
        if e.type() == QEvent.Type.Show and getattr(o, "isWindow", lambda: False)() and o is not self.main \
                and not isinstance(o, (QDialog, QMenu)) \
                and type(o).__name__ not in ("QComboBoxPrivateContainer", "QTipLabel"):
            self.seen.append(type(o).__name__)
        return False


@pytest.fixture
def app():
    return QApplication.instance() or QApplication([])


def pump(app, n=20):
    for _ in range(n):
        app.processEvents()


def test_every_dashboard_screen_opens_without_stray_windows(app, tmp_path, monkeypatch):
    from mcsi.ui import state
    monkeypatch.setattr(state, "CONFIG", tmp_path / "config.json")
    (tmp_path / "config.json").write_text(json.dumps({"fx": "off", "app": {"check_updates": False}}))
    d = tmp_path / "srv"
    d.mkdir()
    (d / "start.sh").write_text("#!/bin/sh\necho hi\n")
    (d / "mcsi_install.json").write_text(json.dumps({"server": "paper", "mc": "1.21.4", "ram_gb": 4}))
    (d / "server.properties").write_text("server-port=25999\nmotd=Hi\n")
    S.add_script(str(d / "start.sh"), "Test")

    from mcsi.ui.dashboard import Dashboard
    dash = Dashboard(SimpleState())
    dash.resize(1000, 680)
    dash.show()
    spy = Spy(dash)
    app.installEventFilter(spy)
    try:
        pump(app)
        for key, _text, _cls in Dashboard.TABS:
            dash.show_tab(key)
            pump(app)
        manage = dash.tabs["manage"]
        for i in range(manage.nav.count()):
            manage.nav.setCurrentRow(i)
            pump(app)
        world = dash.tabs["world"]
        dash.show_tab("world")
        world.rule_find.setText("fire")
        pump(app)
        world.rule_find.setText("")
        pump(app)
        assert world.rules, "the World tab lists the version's game rules"
    finally:
        app.removeEventFilter(spy)
        for c in dash.ctls.values():
            c.shutdown()
        dash.close()
    assert spy.seen == [], f"widgets flashed up as their own windows: {spy.seen[:5]}"


class SimpleState:
    """The bits of the app settings the dashboard reads."""
    fx = "off"

    def save(self):
        pass
