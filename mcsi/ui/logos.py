"""Project logos on the server-type cards.

No logo is shipped with the app. Each one is the project's own picture where the project publishes it: the
avatar of its GitHub organisation, or its project icon on Modrinth. It is loaded from there when the card is
shown, kept in the icon cache, and used only to show which project a card installs (the logos belong to their
projects). A type keeps its letter when no project-owned picture exists, for example when the repository
belongs to a person (their avatar is a personal picture, not a project logo), or for Mojang's own servers.
Settings → "Project logos" turns them off. "Use the developer's GitHub picture" (off by default) fills the
cards of one-person projects with that person's GitHub avatar, loaded from GitHub when shown and kept in memory
only (never saved to disk).
"""

from __future__ import annotations

from ..core.net import get_json
from . import remote_icon
from .state import icon_pool, run_async

LOGOS = {"on": True, "personal": False}   # "Project logos" and "Use the developer's GitHub picture" settings

GITHUB_AVATAR = "https://avatars.githubusercontent.com/{0}?size=96"
MODRINTH_PROJECT = "https://api.modrinth.com/v2/project/{0}"

# server type -> GitHub organisation that publishes it
GITHUB_ORG = {
    "paper": "PaperMC", "purpur": "PurpurMC", "pufferfish": "pufferfish-gg", "gale": "GaleMC",
    "leaves": "LeavesMC", "luminol": "LuminolMC", "canvas": "CraftCanvasMC",
    "spigot": "SpigotMC", "bukkit": "Bukkit",
    "fabric": "FabricMC", "quilt": "QuiltMC", "legacyfabric": "Legacy-Fabric", "babric": "babric",
    "forge": "MinecraftForge", "neoforge": "neoforged", "mohist": "MohistMC",
    "levilamina": "LiteLDev", "liteloaderbds": "LiteLDev", "endstone": "EndstoneMC", "pocketmine": "pmmp",
    "powernukkitx": "PowerNukkitX", "nukkitmot": "MemoriesOfTime", "dragonfly": "df-mc", "bdsx": "bdsx",
}
# server type -> the person whose GitHub account publishes it. Their avatar is a personal picture, not a project
# logo, so it is shown only when the user turns it on, loaded from GitHub each run and never saved to disk.
GITHUB_PERSON = {"kindling": "jonax1337", "tessera": "denfry", "etheriummc": "deivaxxx", "arclight": "IzzelAliz"}
# server type -> Modrinth project (Java agents published there, from personal GitHub accounts)
MODRINTH = {"foliaforall": "folia-for-all", "universalfolia": "universalfolia"}

_urls: dict[str, str] = {}


def has_logo(key: str) -> bool:
    return key in GITHUB_ORG or key in MODRINTH or (LOGOS["personal"] and key in GITHUB_PERSON)


def url_for(key: str, cb) -> None:
    """Call cb(url) with the logo's address (right away, or once Modrinth answered)."""
    if key in GITHUB_ORG:
        cb(GITHUB_AVATAR.format(GITHUB_ORG[key]))
        return
    if LOGOS["personal"] and key in GITHUB_PERSON:
        cb(GITHUB_AVATAR.format(GITHUB_PERSON[key]))
        return
    slug = MODRINTH.get(key)
    if not slug:
        return
    if key in _urls:
        cb(_urls[key])
        return

    def ok(data):
        url = str((data or {}).get("icon_url") or "")
        if url.startswith("https://"):
            _urls[key] = url
            cb(url)
    run_async(lambda sig: get_json(MODRINTH_PROJECT.format(slug), 15), ok, lambda m: None,
              pool=icon_pool())


def apply(card, key: str) -> None:
    """Put the project's logo on a Card (it keeps its letter until the picture arrives, or when it fails)."""
    if not LOGOS["on"] or not has_logo(key):
        card.image = None
        card.update()
        return

    def got(img, card=card):
        if LOGOS["on"]:
            card.image = img
            card.update()
    url_for(key, lambda url: remote_icon.load(url, got, disk=key not in GITHUB_PERSON))
