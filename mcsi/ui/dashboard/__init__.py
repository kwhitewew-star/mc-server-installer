"""Server dashboard: the servers you run, with console, players, world, settings, backups and mods.

A server is a start script (.bat/.cmd/.sh). Started here, the script runs inside the app (its console shows
up here and commands go straight to it). Started elsewhere, the dashboard follows logs/latest.log and sends
commands over RCON.
"""

from .common import ActionRow, Dot, LINE_COLORS, NoWheelDouble, Panel, STATE_TEXT, Segmented, Tab, combo, needs_running, pretty, scroll, section, small_btn, spin  # noqa: F401
from .controller import BUKKIT, Controller, EXTRA_COMMANDS, VERSION_RE, _Bridge  # noqa: F401
from .console import ConsoleTab  # noqa: F401
from .players import ATTRIBUTES, ATTR_DEFAULTS, EFFECTS, ITEMS, ListsTab, PlayersTab, attribute_list, effect_list  # noqa: F401
from .world import QuickTab, RULE_LABELS  # noqa: F401
from .manage import AddonsTab, AutoTab, BackupTab, KEEP_ON_RESET, ManageTab, SettingsTab  # noqa: F401
from .speed import Chart, SpeedTab, Tile  # noqa: F401
from .gauges import CubeGauge, CubeRow, DashBackdrop  # noqa: F401
from .window import Dashboard, ServerItem  # noqa: F401

# re-exported for the rest of the app (an __all__ is what pyflakes reads as "used")
__all__ = [
    "ActionRow",
    "Dot",
    "LINE_COLORS",
    "NoWheelDouble",
    "Panel",
    "STATE_TEXT",
    "Segmented",
    "Tab",
    "combo",
    "needs_running",
    "pretty",
    "scroll",
    "section",
    "small_btn",
    "spin",
    "BUKKIT",
    "Controller",
    "EXTRA_COMMANDS",
    "VERSION_RE",
    "_Bridge",
    "ConsoleTab",
    "ATTRIBUTES",
    "ATTR_DEFAULTS",
    "EFFECTS",
    "ITEMS",
    "ListsTab",
    "PlayersTab",
    "attribute_list",
    "effect_list",
    "QuickTab",
    "RULE_LABELS",
    "AddonsTab",
    "AutoTab",
    "BackupTab",
    "KEEP_ON_RESET",
    "ManageTab",
    "SettingsTab",
    "Chart",
    "SpeedTab",
    "Tile",
    "CubeGauge",
    "CubeRow",
    "DashBackdrop",
    "Dashboard",
    "ServerItem",
]
