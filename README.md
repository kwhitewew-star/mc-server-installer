# MC Server Installer

> **The developer is Korean.** (개발자는 한국인입니다.)

**English** · [한국어](README.ko.md)

A step-by-step desktop installer for Minecraft Java Edition and Bedrock Edition servers. You pick a server type and a version,
adjust as many or as few settings as you like, and it downloads everything, writes the config, opens your
router's port and starts the server once to check that it works.

![Server type animations](docs/screenshots/server-animations.webp)

*Each server type plays its own animation: Paper's paper plane, CraftBukkit's lava bucket, Fabric's cloth, Forge's anvil, Purpur's blocks, Arclight's lightning.*

## Features

- **26 Java Edition server types**: Vanilla, Paper, Purpur, Pufferfish, Gale, Leaves, Kindling, Spigot, Bukkit ·
  Folia and its forks Luminol, Canvas, Tessera, EtheriumMC, plus FoliaForAll and UniversalFolia (Folia with a Java
  agent that lets most Paper plugins load) · Fabric, Quilt, Legacy Fabric, Babric, Forge, NeoForge · hybrids
  Mohist, Youer, Arclight, Banner.
  Version and build lists come live from each project's official API (Mojang, PaperMC Fill v3, Purpur, Leaves,
  CanvasMC, Fabric/Quilt meta, Forge/NeoForge Maven, MohistMC, Pufferfish Jenkins, Modrinth, GitHub releases),
  and every download is checked against the checksum its project publishes.
- **9 Bedrock Edition server types** (players on phones, consoles and Windows; pick Java or Bedrock on the start page): Mojang's official
  **Bedrock Dedicated Server**, **LeviLamina** (BDS + mod loader, through its `lip` package manager; Windows),
  **LiteLoaderBDS** (LeviLamina's predecessor, on the old BDS 1.20 it was built for; Windows), **BDSX** (BDS +
  JavaScript/TypeScript plugins with a portable Node.js; Windows),
  **Endstone** (BDS + Python/C++ plugins, in its own Python made by `uv`), **PocketMine-MP** (with
  PocketMine's own PHP), **PowerNukkitX** and **Nukkit-MOT** (Java), and **Dragonfly** (Go: the app builds
  a small server program with it, console included). Whatever a type needs (PHP, Python, Go, Node.js, lip) is
  downloaded for it; nothing is installed system-wide. One Bedrock settings page is written to each type's
  own file (`server.properties`, `pnx.yml`, `config.toml`), UDP ports are opened in the router and firewall,
  and the dashboard knows each type's console, player lists, game rules, plugins and worlds.
- **Three setup modes**: Quick (type, version, folder), Standard (43 common settings) and Detailed
  (all 144 options: the full `server.properties`, game rules and launch options), with search and grouping.
- **Version-aware**: knows the year-based 26.x versions, the Java each version needs, properties that moved
  to game rules in 1.21.9 and the snake_case game rule names of 1.21.11+.
- **Mods & plugins** from Modrinth, filtered to your loader and version, with required dependencies added
  automatically. Local `.jar`/`.zip` files work too.
- **Server dashboard** ("🖥 My servers"): every server you run, added automatically or by picking its start
  script (.bat/.cmd/.sh). Start/stop/restart, live console with commands, players (OP, kick, ban, game mode,
  whitelist and ban lists), quick actions (time, weather, difficulty, game rules, effects, items,
  announcements), server.properties and RAM, backups with restore, mods/plugins on/off, daily restart and
  automatic backups. Servers started outside the app are followed through their log and RCON.
- **Performance**: TPS, CPU, memory and players over the last hour, with a lag warning. **Discord**
  notifications (start, stop, crash, lag, joins, backups), **scheduled** announcements and commands, a
  **player details** window (position, health, inventory, ender chest) and **mod / plugin updates** from
  Modrinth, including a check before moving the server to another Minecraft version.
- **Command completion**: the dashboard console completes from the real command tree of the server's version (commands, players, selectors, item / block / entity ids, block states, item components, NBT). Per-version data is fetched once from [misode/mcmeta](https://github.com/misode/mcmeta).
- **Modpacks** from **Modrinth** and **CurseForge**: search them in the app (icons, tags, downloads, last
  update, sorting) or open a `.mrpack` / CurseForge `.zip` / server pack. Version, loader and mods come from
  the pack; client-only mods are skipped. On CurseForge the author's **server pack** is used when there is one.
  Mods whose authors block other apps go to `MANUAL_DOWNLOADS.txt` with links.
- **Java**: finds installed Java (including the Minecraft Launcher's) and can download Temurin JDK for you.
- **Port forwarding**: opens the needed ports automatically (UPnP on every adapter, then PCP / NAT-PMP, then
  Windows' own UPnP service) and adds Windows Firewall rules. If the router doesn't allow it,
  a 12-step picture guide walks through it with the exact values for your network (router address, this PC's
  IP, every port and protocol): the router's forwarding rule, a Windows Firewall inbound rule made by hand,
  where the menu is on common routers, and how to recognize double NAT / CGNAT.
- **Extras**: `start.bat`/`start.sh` with optional auto-restart, Aikar's flags, backup scripts,
  a firewall script, desktop shortcut, server icon, ops and whitelist.
- **Verified first run**: starts the server once, applies game rules / ops / whitelist through the console,
  then stops it cleanly.
- **Languages**: English, 한국어, 日本語, 简体中文, Español.
- Glass UI with a real-time OpenGL background (refraction, particles, a short animation for each server
  type). It falls back to a plain 2D background when OpenGL isn't available.
- **Update notice**: tells you when a new version is out (can be turned off in ⚙ Settings).
- **Limited-time event loaders**: joke "server types" that appear only around Halloween, Christmas,
  New Year, Valentine's Day, April Fools' Day and World UFO Day, each with its own 3D animation.
  They install in a few clicks; their `start.bat` opens a short 3D animation window. Turn on
  *⚙ Settings → Show event loaders all year* to see them any time.

| Mods & plugins | Port forwarding guide |
| --- | --- |
| ![Mods and plugins](docs/screenshots/addons.png) | ![Port forwarding](docs/screenshots/port_guide.png) |

## Download

Get the latest version from **[Releases](https://github.com/kwhitewew-star/mc-server-installer/releases/latest)**:

| File | What it is |
| --- | --- |
| `MC-Server-Installer-x.y.z.exe` | Windows 10/11, single file. Just double-click. |
| `MC-Server-Installer-x.y.z-portable.zip` | Windows folder version. Unzip and run `MC-Server-Installer.exe`; starts faster. |
| `mc-server-installer-x.y.z-source.zip` | Source code (see below). |

Java is not required in advance: the installer can download it.

### "Windows protected your PC"

The `.exe` is not code-signed yet, so Microsoft Defender SmartScreen warns about it the first time:

1. In the blue "Windows protected your PC" window, click **More info**.
2. Click the **Run anyway** button that appears.

Some antivirus programs also flag single-file Python apps by mistake. If that happens, use the
portable zip or run from source, and feel free to report it in
[Issues](https://github.com/kwhitewew-star/mc-server-installer/issues).

## Running from source

You need **Python 3.10 or newer**.

**Windows**: double-click `run.bat`. It installs the Python packages on first launch.

**Linux / macOS**:

```bash
./run.sh
```

**Manually**:

```bash
python -m pip install -r requirements.txt
python run.py            # or: python -m mcsi
```

The language can be changed in **⚙ Settings → Language**. Settings are stored in
`~/.mc_server_installer/config.json`.

By installing a server you accept the [Minecraft EULA](https://aka.ms/MinecraftEULA); the installer asks
for this before it starts.

## Connection test

If version lists don't load, run `selftest.bat` (or `python scripts/selftest.py`). It checks every
provider's API and writes `selftest_result.txt`, which is handy to attach to a bug report.

## Project layout

```
mcsi/
  core/        installer engine, no GUI code
    providers.py   version lists and install logic for every server type
    installer.py   the install pipeline (download → config → extras → first run → UPnP)
    schema.py      every setting: server.properties, game rules, launch and extras
    modrinth.py    Modrinth search and dependency resolution
    upnp.py        UPnP IGD port forwarding (standard library only)
    java.py        Java detection and Temurin download
    events.py      limited-time event loaders (built-in list + events.json from the "events" release)
    update.py      new-version check
    servers.py     dashboard: server list, server.properties, backups, mods, RAM, player lists
    runner.py      dashboard: runs a start script, reads its console, follows a server started elsewhere
    bedrock.py     Bedrock Edition server types: downloads, runtimes, settings files, player lists
    bedrock_install.py   the install pipeline for Bedrock servers
    bedrock_complete.py  Bedrock console completion (from Mojang's command list in assets/)
    perf.py        dashboard: TPS commands per server type, reading their answers, lag watch
    snbt.py        dashboard: reads /data get answers (player details)
    modupdate.py   dashboard: mod / plugin updates and version readiness, by SHA-1 on Modrinth
    discord.py     dashboard: Discord webhook notifications
    rcon.py        RCON client
    modpack.py, modscan.py, cfkey.py   modpacks, client-only mod check, CurseForge key
    net.py, versions.py
  ui/          PyQt6 windows, pages and widgets
  gfx/         OpenGL background, GLSL shaders and server animations
  i18n/        translation catalogs (<code>.json)
  assets/      app icon, bundled event loader jars, the Dragonfly server's main.go, Bedrock command list
events/src/    the event loader (one small Java program, built per event)
scripts/       selftest.py, screenshots.py, i18n_sync.py, build_exe.py, build_events.py
tests/         offline tests with fake APIs and a fake Java
```

## Feedback

Found a bug or have an idea? [Open an issue](https://github.com/kwhitewew-star/mc-server-installer/issues/new/choose): there are forms for bug reports and feature requests (English or Korean).

## Development

```bash
python -m pip install -r requirements-dev.txt
python -m pytest              # offline: fake APIs, fake Java, fake UPnP router
python -m pyflakes mcsi scripts tests
python scripts/screenshots.py ko      # walk through every page offscreen, check for clipped layouts
python scripts/build_exe.py           # build the .exe / portable zip / source zip into dist/ (needs pyinstaller)
```

### Releasing

Bump `__version__` in `mcsi/__init__.py`, add a section to `CHANGELOG.md`, commit, then push a tag:

```bash
git tag v1.0.1
git push origin v1.0.1
```

The *Release* workflow builds the Windows files on GitHub and attaches them to the release.

### CurseForge API key

CurseForge only lets apps use its API (search, mod downloads) with an API key, so, like Prism Launcher and
GDLauncher, the official builds carry the app's own key:

1. Apply for a third-party key at [console.curseforge.com](https://console.curseforge.com/) for
   *MC Server Installer* (describe the app and link this repository) and wait for approval.
2. Add it to the repository as an Actions secret named **`CF_API_KEY`**
   (*Settings → Secrets and variables → Actions → New repository secret*).
3. The *Release* workflow passes it to `scripts/build_exe.py`, which writes `mcsi/core/_cf_embedded.py`
   (git-ignored) for PyInstaller and deletes it after the build. The key never goes into the repository.

Key order at runtime (`mcsi/core/cfkey.py`): the user's own key from the modpack window, then the
`MCSI_CF_KEY` environment variable, then the built-in key. Running from source without any key, CurseForge
search asks for a key, and CurseForge server packs still install from a file. The key is also sent to
CurseForge's CDN (`x-api-key` on `*.forgecdn.net`) as CurseForge asks downloaders to. Never use another
app's key: it breaks CurseForge's terms and gets the key revoked.

### Event loaders

The event list is built into `mcsi/core/events.py`. `python scripts/build_events.py` (needs a JDK)
compiles `events/src/EventLoader.java` into one jar per event, copies them into `mcsi/assets/events/` and
writes `dist/events/`: the list (`events.json`) and, for every loader, its own release folder
(`event-halloween`, `event-christmas`, ...) with the jar and release notes. Publish them all with:

```powershell
powershell -ExecutionPolicy Bypass -File dist\events\publish.ps1
```

Every one of these releases is a **pre-release**, so none of them ever becomes "latest". The app reads
`events.json` from the `events` release at startup and downloads each jar from its own release, so dates
can be changed and new events added without a new app version. To preview a date, set
`MCSI_EVENT_DATE=2026-10-31` before starting the app.

### Translations

All UI text is written in English and wrapped in `_("...")`. Each language is a JSON file in `mcsi/i18n/`
that maps the English text to the translation; missing entries fall back to English.

```bash
python scripts/i18n_sync.py           # what's missing in each language
python scripts/i18n_sync.py --new de  # start a new language
```

Then add the code to `LANGUAGES` in `mcsi/i18n/__init__.py`. Keep placeholders such as `{0}` and
`{1:,}` and any HTML tags exactly as they are; `tests/test_i18n.py` checks this.

## License

[MIT](LICENSE). Not an official Minecraft product. Not approved by or associated with Mojang or Microsoft.
Server software is downloaded from each project's own servers and remains under its own license.

## Project logos

The app ships no third-party logos. The server-type cards show each project's own GitHub organisation picture
(or its Modrinth icon), loaded from GitHub / Modrinth when the card is shown. These logos and names belong to
their projects and are used only to identify the software a card installs; this app is not affiliated with or
endorsed by them. Settings → Display → "Project logos" switches them off. For one-person projects the card
keeps a letter unless you turn on "Use the developer's GitHub picture"; that picture is loaded from GitHub each
time and never saved.

