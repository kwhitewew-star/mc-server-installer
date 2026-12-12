# Changelog

## 2.4.0

Minor internal cleanup and some added tests. Honestly I put this together late last night and don't
fully remember everything I changed — nothing user-facing.

## 2.3.0

**Second round of review fixes: backups and modpacks.**

- **Restoring a backup only restores worlds.** Only world folders are taken from a backup; anything else in it
  (`start.bat`, `server.properties`, plugins …) is ignored, and program or script files (`.jar`, `.exe`, `.sh`,
  `.dll`, `.py` …) are never written, even inside a world folder. World folders are:
  - the level name, plus `_nether` and `_the_end` for Bukkit-style servers (vanilla, Fabric and Forge keep the
    dimensions inside the one folder, which is covered the same way);
  - inside `bukkit.yml`'s `world-container` when it is set (a path leading outside the server is ignored);
  - any other folder with a `level.dat` at its top (Multiverse and other plugin worlds), unless it is a known
    non-world folder (`plugins`, `mods`, `config`, `libraries` …) or holds a program file;
  - Bedrock: `worlds` (BDSX `bedrock_server/worlds`, Dragonfly `world`).
  - **Java 26.1+ format**: vanilla 26.1 moved every dimension into the world folder
    (`world/dimensions/minecraft/overworld`, `the_nether`, `the_end`; players in `world/players`), and Paper
    26.1+ does the same, also for plugin worlds (`world/dimensions/<namespace>/<key>`). One world folder holds
    them all, so it is backed up and restored as one. Paper 26 keeps `world-container` in
    `config/paper-global.yml`, which is read too. Checked on a real Paper 26.4 server: back up, damage the
    world, restore, start again: same regions and `level.dat`, loads without errors.
  - A 26.1+ world cannot be loaded by an older server (the server would start a new world over it): restoring
    one onto a server running a version before 26.1 is refused and nothing changes. An older-format backup on a
    26.1+ server is allowed: the server converts it on its next start.
  Only the worlds the backup brings are replaced: a world missing from an older backup stays. A backup with no
  world for the server changes nothing and says which folders it looked for.
- **Backups include plugin worlds** (any folder with a `level.dat`, and worlds inside `world-container`).
- **Modpacks no longer write through a link already in the server folder** (a `plugins` or `mods` link that
  points elsewhere). Modpack files now go through the same checks as every other archive.
- **A backup that could not read a file is not saved.** Before, unreadable files (locked, no permission) were
  skipped and the backup still showed as done. Now each file is checked first (with one retry for a file that
  is busy for a moment); if any still cannot be read, no backup file is kept and the message lists them.
- **Archives that would fill the disk are refused before unpacking**: the unpacked size is checked against the
  free space (keeping 512 MB spare) and an optional limit, and archives with more than 500,000 entries are
  refused. The entry limit is high (10 million) on purpose: large modpacks and worlds hold hundreds of thousands
  of files; the free-space check is what protects the disk. A zip entry cannot write more than the size it
  declares. Applies to modpack files too.
- **Windows: modpack files were wrongly called unsafe.** While parallel downloads were creating `mods`, the
  "is it inside the server folder" check compared a real path of a folder that did not exist yet with one that
  did, and Windows returns those in different forms, so `mods/m5.jar` looked outside (caught by the Windows
  release tests). The check now resolves only the part that exists, appends the rest, and compares folder by
  folder in the OS's letter case.
- 19 new tests for these cases (tampered backup, backup without a world, vanilla / Bukkit / plugin-world /
  world-container / 26.1+ layouts, a world missing from an old backup, unreadable file, modpack through a link, size
  and file-count limits, the Windows path case).

## 2.2.0

**Safety and reliability fixes from a code review.**

- **Archives can no longer write outside their folder, on any Python version.** All unpacking (Bedrock
  servers and runtimes, Java runtimes, backups, LeviLamina mod zips) now goes through one checked extractor
  (`mcsi/core/archive.py`). It refuses absolute paths, `..` and drive letters; compares paths by folder, not by
  text (so `server-evil` is not "inside" `server`); never writes through a link, including one already on
  disk; keeps tar links only when they point inside (PHP's library links still work) and makes them last; skips
  devices and FIFOs; refuses zip entries marked as links; and checks every entry before writing anything.
  Before, Pythons without the tar "data" filter only rejected `..`, so a link pointing outside followed by a
  file under it could land outside the server folder.
- **Restoring a damaged backup no longer removes the world.** The backup is now unpacked and checked in a
  temporary folder first. Only then is the current world saved ("before-restore" backup) and swapped out; a
  failure while swapping puts the old world back. Before, the world was moved away first, so a damaged backup
  left the server without a world.
- **config.json of the wrong shape no longer stops the app.** Valid JSON with wrong types (`"values": "broken"`,
  a list, `"ram": "lots"`, a text setting where a switch is expected …) falls back to the defaults for those
  entries instead of raising at start-up.
- **config.json is written safely**: to a temporary file first, flushed to disk, then swapped in, so a crash or
  a full disk mid-save cannot leave a half-written file that resets every setting.
- 23 new tests with hostile and broken inputs: links and paths leading out, hard links, FIFOs, links planted in
  the destination, a damaged and an unsafe backup, wrongly shaped config files and a failing save.

## 2.1.3.1

- **No leftover picture when switching fast.** Clicking again while a slide was still playing (My servers ↔
  Install a server, or dashboard tabs) switched the page at once underneath, but the first slide kept playing
  its picture of the page you had just left on top, then jumped to the real one at the end. A new switch now
  ends the running slide first, so the picture always matches the page that is really there (a fast-click test
  saw the wrong picture 13 times before, 0 now).

## 2.1.3

- **Older versions of the app start again after you used this one.** Every version keeps your last choices in
  the same `config.json`. After picking one of the newer server types (Kindling, Pufferfish, BDSX…), an older
  version (2.0.x, 1.x) opened later stopped right away with `KeyError: 'kindling'`, because it did not know
  that type. The file now keeps the "server" entry to a type every released version knows (Paper, or BDS for
  Bedrock) and stores the real choice separately, so this version still reopens on the type you picked and an
  older one opens on Paper / BDS. Checked by starting the real 2.0.2 app on a file written by 2.1.3.
- Going the other way, a server type this version does not know (saved by a future one) no longer stops it
  either: it starts on Paper / BDS.
- If an older version still stops with `KeyError`, open 2.1.3 once and close it: that rewrites the file.

## 2.1.2.1

- **No more bright flash between the installer and the dashboard** (My servers ↔ Install a server). During the
  slide the page is hidden behind its snapshot, and hidden panels used to drop out of the 3D view's frosted
  glass, so for a moment the whole window lost its darker glass and lit up (measured: from 88 to 120 average
  brightness), then fell back when the slide ended. Panels of the page that is sliding in now keep their frosted
  glass for the whole slide, moving with the snapshot, so the brightness stays steady. The same applies to the
  installer's pages and the dashboard's tabs.

## 2.1.2

- **No more bright flash when changing pages.** The slide used snapshots of the pages, and Qt filled their
  background with its light default colour, so every page change flashed light grey over the dark glass. The
  snapshots are now taken on a transparent background, so the slide looks like the page itself.
- **Project logos on the server-type cards** instead of letters (Paper's paper plane, Fabric's scroll, Purpur's
  cube…). Nothing is copied into the app: each logo is the project's own GitHub organisation picture, or its
  Modrinth icon for FoliaForAll and UniversalFolia, loaded from there when the card is shown, cached, and used
  only to show which project the card installs. The logos belong to their projects. Types whose repository
  belongs to a person (Kindling, Tessera, EtheriumMC, Arclight), Folia, Youer, Banner and Mojang's own servers
  keep their letter. Settings → Display → "Project logos" turns them off.
- **"Use the developer's GitHub picture"** (Settings → Display, off by default): for the one-person projects
  (Kindling, Tessera, EtheriumMC, Arclight) the card shows that person's GitHub profile picture instead of a
  letter. Since it is a personal picture and not a project logo, it is loaded from GitHub each time it is shown,
  kept in memory only and never written to disk.

## 2.1.1

**Fixes from the first real installs of LiteLoaderBDS and BDSX, smoother screens, fewer buttons.**

- **LiteLoaderBDS** no longer waits forever after its first start. LiteLoader takes over the console, so BDS's own
  "Server started." line never shows; the app now also recognises LiteLoader's welcome lines (printed once the
  server runs), both during the install and on the dashboard.
- **BDSX** installs again: its installer still downloads BDS from `minecraft.azureedge.net`, which Mojang shut
  down, so it ended with exit code 4294967295 (-1). The app now points it at the same files on `minecraft.net`.
  BDSX also offers **three versions** now: it has no releases, but each branch targets one BDS version
  (master → 1.21.3.01, 1.20.61 → 1.20.61.01, stable → 1.18.12.01).
- **Dashboard, Start does nothing**: when the port was taken by *another* program — very often a second Bedrock
  server, since they all use 19132 — the dashboard "connected" to it instead of starting, and looked stuck. It
  now says which program holds the port (name, PID, folder) and how to fix it, and only connects when the
  program runs from this server's own folder.
- **Leftover buttons when changing pages**: the page area used to be hidden during the slide, so the Back / Next
  buttons jumped up for a moment and, over the 3D view, could leave an image behind. The page area now keeps its
  place, and the window repaints when the slide ends.
- **Smoother screens**: the page slide is softer (the old page fades out first, the new one follows), and the
  same animation now plays between the installer and the dashboard, between dashboard tabs and between the
  sections of Server management.
- **Fewer buttons**:
  - Install finished: one big "Manage it in the dashboard" button, with quiet links under it (start in a
    window, copy address, port forwarding, open folder, start over) instead of seven buttons in a row.
    A failed install leads with "Change settings and try again".
  - Dashboard: one ＋ next to "My servers" (install a new server / add an existing one) instead of two big
    buttons; Restart only shows while the server runs (and is also in the ⋯ menu).
  - Server management → Settings: name, memory, ⋯ (default values, RCON) and Save on one row; the message line
    only appears when there is something to say.

## 2.1.0

**Eleven more server types (26 Java Edition, 9 Bedrock Edition).**

- **Paper forks**: **Gale** (tuned for speed, no gameplay changes), **Leaves** (keeps vanilla tricks, with fake
  players; from Leaves' own download API, checked against its SHA-256) and **Kindling** (a Leaf fork whose world
  generation keeps up with elytras). Kindling's jar starts through Leaf's launcher, which stops on the very first
  start to write `config/leaf-loader.yml`: the app writes that file with the launcher's defaults, so the first run
  goes straight to the server.
- **Folia forks**: **Luminol** (survival and anarchy, with Folia fixes), **Canvas** (from CanvasMC's build API),
  **Tessera** and **EtheriumMC** (also runs Spigot plugins).
- **Folia + a Java agent**: **FoliaForAll** and **UniversalFolia** install Folia and put the agent from Modrinth
  (checked against its SHA-1) in `plugins/`; `-javaagent:plugins/<jar>` is added to the start command, so most
  Paper plugins load. Only Minecraft versions the agent supports are offered.
- Gale, Luminol, Tessera, EtheriumMC and Kindling come from their GitHub releases: the Minecraft version is read
  from each file name (or the tag), the server jar is picked over API / sources jars, and the file is checked
  against GitHub's SHA-256, a `.sha256` file next to it or the hash in the release notes. Projects that only
  publish pre-releases (Kindling, Tessera) are listed anyway and say so. Canvas' builds publish no checksum,
  which the log says.
- **Bedrock**: **LiteLoaderBDS** (LeviLamina's predecessor; each release runs on the one old BDS it was built for,
  read from the release itself, e.g. 2.16.2 → BDS 1.20.30.02; PeEditor makes `bedrock_server_mod.exe`) and
  **BDSX** (BDS + JavaScript/TypeScript plugins: the app downloads a portable Node.js 20 checked against
  `SHASUMS256.txt`, gets BDSX and lets its installer download its BDS; it starts through `bdsx.bat`, and the
  dashboard reads its settings, lists and worlds from `bedrock_server/`). Both are Windows only.
- Each new type has its own 3D animation: Gale's pinwheel in the wind, a leaves block shedding leaves, Luminol's
  lantern, a canvas being painted, mosaic tiles setting into Tessera's panel, EtheriumMC's crystal in two rings,
  Kindling's sticks catching fire, plugin cubes joining a leaf (FoliaForAll), a globe with a leaf in orbit
  (UniversalFolia), a feather landing on bedrock (LiteLoaderBDS) and a Node.js hexagon docking on it (BDSX).
- The dashboard treats every new Java type as a Paper-family server (TPS, plugin list, Modrinth plugins for
  Paper or Folia as fits), and the warnings on the version page explain the Folia, agent, pre-release and old
  Bedrock version caveats.
- README: the developer is Korean.

**🏅 A first in this project's history: a failing test.** Before this release, `pytest` on the developer's PC
said `2 failed, 164 passed` — the first test failure the project has ever had. Two new tests expected the
English words "pre-release" and "experimental" in build labels, but on a PC whose app language is Korean those
labels are, correctly, "테스트판" and "실험적". The app was right and the tests were wrong: they now compare with
the translated text, and pass in all five languages. Nothing was released until they did.

> 🇰🇷 이 프로젝트 역사상 첫 번째 테스트 실패가 나왔습니다 (2 failed, 164 passed). 앱이 한국어라 빌드 이름이
> "테스트판", "실험적"으로 제대로 번역됐는데, 새 테스트가 영어 단어를 기대했던 것이 원인입니다. 앱이 아니라 테스트가
> 틀렸고, 이제 5개 언어 모두에서 통과합니다. 고친 다음에 출시했습니다.

## 2.0.2.1

- **Pufferfish** (a Paper fork tuned for big servers; Paper plugins work) is a new plugin server type.
  Versions 1.17.1 – 1.21.10 and their builds come from Pufferfish's Jenkins (one job per Minecraft line, the
  version read from each build's file name); it installs and runs like Paper, with the TPS / plugin
  commands of the dashboard and Paper/Spigot/Bukkit plugins from Modrinth. It has its own 3D animation: a
  pufferfish swims in, puffs up into a spiky ball and lets the air out again. Its Jenkins publishes no
  checksum, which the install log says.

## 2.0.2

**Security: every downloaded program is checked before it is used.**

- **Event loaders.** The SHA-256 of each jar shipped with the app is now built into it, and a jar is only
  installed after it matched: the bundled copy against that pinned hash, a downloaded one against the hash
  in `events.json`. Before, a remote event without a checksum was downloaded unchecked. Now a new event must
  come with a valid SHA-256, a remote entry cannot swap a built-in loader's jar without one, file and release
  names that could point outside their folder (`../`) are refused, and a jar that fails its check is
  deleted instead of installed (also a changed bundled copy). The install log shows the checked hash.
  `scripts/build_events.py` says when a rebuilt jar needs its pinned hash updated.
- **Bedrock downloads.** lip is checked against its `SHA256SUMS`, uv against its `.sha256` file, the Go
  toolchain against Go's checksum database (sum.golang.org, the same check `go` makes), and PocketMine-MP,
  its PHP and PowerNukkitX against the SHA-256 GitHub keeps for each release file. BDS was already checked;
  Dragonfly's libraries are checked by Go and Endstone's by uv. Nukkit-MOT's Jenkins publishes no checksum:
  the log says so. A mismatch stops the install and the file is not kept.

**Bedrock wording.** Force stop on a Bedrock server no longer says it "ends Java", the memory gauge and the
Performance tab show the server program's memory (it has no Java limit) instead of "held by Java" or 0, the
first install step is "Checking the system" when no Java is involved, and the Java port check no longer
blocks the Bedrock steps.

## 2.0.1

Bedrock servers get what Java servers already had.

- **3D animations for all seven Bedrock types** when one is picked: BDS (a bedrock block slams down with a
  shockwave), LeviLamina (mod cubes spiral in and plug into the server), Endstone (an end stone block rises
  inside spinning crystal frames), PocketMine-MP (a pickaxe strikes a stone block and cracks it),
  PowerNukkitX (a power core charges and sends out energy rings), Nukkit-MOT (phones of many versions fan
  out from one server) and Dragonfly (a dragonfly darts in and hovers).
- **The app's five languages on the servers too.** PocketMine-MP and PowerNukkitX are set to English,
  Korean, Japanese, Chinese or Spanish to match the app; Nukkit-MOT to Japanese or Chinese where it has them
  (English otherwise). LeviLamina already follows the Windows language. The dashboard now understands
  these servers in every one of those languages: "ready", players joining and leaving, the player list and
  "stopping" are read from their translated messages.
- **Full command completion on Bedrock**, from the command list Mojang publishes (bedrock-samples, built
  into the app by `scripts/build_bedrock_data.py`): all 84 commands and their overloads, items, blocks,
  entities, effects, enchantments, game rules and every other list, players (names with spaces are
  quoted), selectors with their options (`@e[type=zombie]`), `~ ~ ~` coordinates, `execute ... run`
  chains, the syntax still expected and the word that does not fit. PocketMine, Nukkit, Endstone and
  LeviLamina add their own console commands (plugins, status, ban, ...); Dragonfly offers the few it knows.
  The Players tab gives Bedrock items and effects.

## 2.0.0

A major version: the installer and the dashboard now handle two editions of Minecraft, each with its own
servers, runtimes, settings files and console.

**Bedrock Edition servers.** The start page now asks first which Minecraft you play, **Java Edition** or
**Bedrock Edition**, and "Server type" shows only that edition's servers (limited-time event loaders appear
in both). Bedrock offers seven server types, for players on phones, consoles and Windows:

- **Bedrock Dedicated Server**: Mojang's official server. Versions and checksums come from the
  EndstoneMC/bedrock-server-data list (Mojang's own download list as a fallback); settings, allow list and
  permissions are kept when a server is updated in place.
- **LeviLamina** (Windows): BDS with the LeviLamina mod loader, set up by its package manager `lip`, which the
  app downloads and keeps in its tools folder.
- **Endstone**: BDS with Python and C++ plugins. `uv` makes a private Python 3.13 in the server folder and
  installs the chosen Endstone version; Endstone fetches the matching BDS on the first start.
- **PocketMine-MP**: with PocketMine's own PHP build for the release (the version comes from the release's
  `build_info.json`). On a PC without IPv6 the first start turns IPv6 off and tries again.
- **PowerNukkitX** (Java 21) and **Nukkit-MOT** (Java 17+, builds from its Jenkins): Java servers, with the
  usual Java picker, memory and JVM options.
- **Dragonfly** (experimental): a Go library, so the app downloads a Go toolchain from the Go module proxy
  and builds a small server with it. The app's version adds a console (stop, list, say) so the dashboard can
  run it.

The wizard skips the mods step for them and shows one **Bedrock settings** page (name, game mode,
difficulty, players, allow list, Xbox sign-in, cheats, permissions, ports, world, distances), written to
each type's own file: `server.properties` (with each type's own values), `pnx.yml` or `config.toml`. The
first run checks that the server starts, then the allow list and operators are written to its own lists.
The router and the firewall get UDP 19132/19133 and TCP 19132 (NetherNet on newer versions), and
`open_firewall.bat` also lets Minecraft on the same PC join (loopback exemption). Mojang's download site
needs a browser-like request, which the app now sends to it.

In the dashboard, Bedrock servers have their own ready / join / leave / player list lines, the server
process is found by its name (bedrock_server, php, dragonfly or java), backups pause saving with
`save hold` / `save-off`, and the console completes Bedrock commands. Players: Bedrock's `effect`, `xp`
and `give` syntax, names with spaces, no ban list on BDS. Lists: `allowlist.json` / `permissions.json` on
BDS, `ops.txt` / `white-list.txt` / ban lists on PocketMine and Nukkit. World: Bedrock's game rules on
BDS (read back from one `gamerule`), Nukkit's names, none on PocketMine. Settings show each type's own
file; plugins and mods are `.phar` (PocketMine), `.jar` (Nukkit), `.whl` (Endstone) or folders (LeviLamina).
Java-only parts (RCON, player details, TPS, Modrinth updates) are hidden for them.

- Fixed: long tile titles in the Performance tab could make the page wider than the window (Spanish).

## 1.2.0

Four new things in the server dashboard.

- **Performance** (new tab, or click the cubes): TPS, CPU, memory and players over the last 5 minutes,
  15 minutes or hour, each in its own chart with the exact value under the mouse. TPS comes from the
  server itself every 10 seconds: `tps` on Paper / Spigot / Purpur, `forge tps` / `neoforge tps`, and
  `tick query` on vanilla and Fabric from 1.20.3 (vanilla before that shows CPU and memory only). The
  answers stay out of the console. Below 15 TPS for 30 seconds the dashboard warns about lag and says when
  it is over.
- **Discord notifications.** Paste a channel webhook (Automation) and choose what to send: server started,
  stopped or crashed, lag, players joining or leaving, finished backups, scheduled restarts. "Send a test"
  checks it right away.
- **Scheduled tasks** (Automation): announcements or console commands every day at a set time, or every
  N minutes while the server runs. Untick one to pause it; "Run selected now" tries it.
- **Player details** (Players → ⓘ Details): game mode, world and position (copy a `/tp` to that spot),
  health, hunger, experience, active effects, armor and off hand, the whole inventory with the selected
  hotbar slot, and the ender chest. Read with `/data get entity`, for both the old and the 1.21.5+ layout.
- **Mod and plugin updates** (Mods · plugins): "Check for updates" finds every jar on Modrinth by its
  SHA-1 and shows which ones have a newer build for this server's version and loader, which are up to date
  and which are not on Modrinth. "Update all" (with the server stopped) installs them; the old jars are
  kept in `.mcsi_old_addons`. "Ready for it?" checks a different Minecraft version before you move the
  server to it: which mods and plugins already have a build for it, and which don't yet.
- If a server does not understand the speed command, the dashboard stops asking instead of filling the
  console with "Unknown command".
- **Memory shows what the game really uses.** The RAM cube and the memory chart used to show everything the
  Java process holds, which sits at or above the -Xmx limit (Java reserves the whole limit early, more so
  with -Xms = -Xmx, and needs some memory outside it), so it always looked full, e.g. "6.4 of 6 GB". The
  dashboard now asks Java itself (`jcmd GC.heap_info`, part of every JDK, every 10 seconds; both the old and
  the Java 25 answer format, and `jstat` on Java 8) and shows the
  heap in use, with the whole process as a second number. With a JRE only it falls back to the old number
  and explains why it sits near 100% (with the reason jcmd gave, if it was tried). CPU below 10% shows a
  decimal, so an idle server reads 0.4% rather than 0%.
- Fixed: opening the World tab made small empty windows flash up for a moment (one per game rule). A new
  test opens every dashboard screen and fails if any widget appears as a window of its own.

## 1.1.1

Polish for the dashboard.

- Settings: "Defaults" moved next to "Save settings", so the search box has room again at the smallest
  window size.
- The header no longer jumps by a few pixels when a server starts or stops.
- Player lists and backups sit in a card like the mod list, and an empty list says so.
- **3D on old graphics drivers.** Drivers that only understand an older shader language (GLSL 1.30) used to
  fall back to 2D; the shaders now switch to that language when needed. (Qt's own very old software OpenGL,
  used when there is no graphics driver at all, is far too slow for 3D and goes straight to 2D, as before.)
- **3D never freezes the window.** With software OpenGL the 3D view starts at a new "Low" quality and
  20 frames per second. If frames still take too long, quality steps down by itself (High → Normal → Low),
  and as a last resort the app switches to the 2D background, so clicks and typing always respond.
- 3D errors now record which OpenGL driver and version were in use (in `gl_error.log`), to tell a driver
  problem from a bug.
- Inside: the dashboard code is split into one file per tab (`mcsi/ui/dashboard/`), and release builds reuse
  downloaded packages, so they finish sooner.

## 1.1.0

The big one: a **server dashboard** ("🖥 My servers" at the top of the window).

- **Your servers in one place.** Servers installed with the app are added automatically; add any other
  server by choosing its start script (`start.bat`, `run.bat`, `.cmd` or `.sh`). Each shows whether it is
  running and how many players are online.
- **Start / Stop / Restart / Force stop.** The start script runs inside the app: its console appears in the
  dashboard and commands go straight to it. Stop saves the world properly, even with `pause` or an
  auto-restart loop at the end of the script.
- **Servers started outside the app** (double-clicked `start.bat`) are recognised by their port: the
  dashboard follows `logs/latest.log` and sends commands over **RCON**. New installs turn RCON on with a random
  password (local use only; the RCON port is never opened in the firewall or router); for older servers one
  click turns it on.
- **3D look.** The dashboard has its own OpenGL scene: a flight over an endless block world whose glow
  follows the server's state, seen through frosted glass panels. CPU, memory and players are real rendered
  glass cubes that turn slowly and fill up from 0 to 100 (amber, then red when nearly full). With 3D effects
  off, a 2D backdrop and painted cubes are used instead. Every button in the app is a 3D key that sinks
  when pressed.
- CPU and memory are measured in the background from the server's real Java process (also for servers
  started outside the app, and when `java.exe` is only Oracle's small launcher).
- Clean layout: one power button (Start ↔ Stop), ⟳ and ⋯ next to the name; four sections — **Console**,
  **Players**, **World** and **Server management** (settings, player lists, backups, mods · plugins,
  automation in a small side menu). Force stop, internet address, port forwarding, folders and latest.log
  are in the ⋯ menu.
- **Console:** live log coloured by type (errors, warnings, chat, joins), filters, search, auto-scroll,
  command box with history (↑ ↓).
- **Command completion like the in-game chat.** The console completes from the real command tree of the
  server's Minecraft version (1.13 – 26.x): every command and sub-command, online players and `@a[…]`
  selector options, every item / block / entity / effect / enchantment / attribute / sound / biome id of
  that version, block states (`oak_stairs[facing=…]`), item components (`diamond_sword[enchantments={…}]`,
  or `{Enchantments:[…]}` before 1.20.5), NBT keys for `/summon` and `/data` with the spelling that version
  uses, text components, coordinates and game rules. Below the list is the syntax still expected, or the
  word that does not fit. Tab takes a suggestion, ↑ ↓ move through them. The data of a version (~70 KB,
  the game's own report via misode/mcmeta) is downloaded once; a recent version ships with the app for
  offline use. A server added by its script gets its version from its own log.
- **Players:** choose the target once (a player, everyone, or a typed name), then every action is one line
  with its value and one button: game mode, heal (hearts), feed (hunger bars), experience (amount, levels or
  points), give an effect (which, seconds or forever, level), remove an effect (one or all), give an item
  (id × count), attributes, OP, kick / ban / unban with a reason. Effects, attributes and item ids are the
  full lists of the server's version, and commands are written the way that version expects
  (`generic.max_health` before 1.21.2, `max_health` after; `infinite` only where it exists). ↺ puts an
  attribute back to its normal value.
- **World:** time, weather, difficulty, announcements and server tasks in the same one-line style; **every
  game rule of the server's version** as switches and numbers, with a search box (current values are read
  from the server; the rule names are the ones that version uses).
- **Player lists** (under Server management): OP, whitelist, ban and IP-ban lists (as commands while running,
  in the files while stopped, with the right UUID for online and offline mode); whitelist on/off.
- **Settings:** every server.properties option with the same editor as the installer, plus the keys the
  file has that the app does not know (from mods or newer versions). Only changed keys are written; comments
  stay. "Defaults" fills in the standard values (port, world and RCON are kept) and nothing changes until
  you save. Also memory (RAM) for every place it is set, dashboard name, RCON.
- Fixed: settings lists (here and in the installer) scrolled far past the last row.
- **Backups:** back up now (saving is paused while the zip is made when the server runs), list, restore
  (the current world is backed up first), delete, open folder; old automatic backups are pruned.
- **Mods · plugins:** every jar with its real name, switch on/off (moved to `mods_disabled` /
  `plugins_disabled`, never deleted), add files.
- **Automation (while the app is open):** restart after a crash, daily restart at a set time with warnings
  5 min / 1 min / 10 s before, automatic backups every 15 min – 12 h.
- Quitting the app with servers running asks first and stops them cleanly.
- The done page has **Open in dashboard**.

## 1.0.5

- New: **modpacks**. A "📦 Modpacks" section on the server type step:
  - **Modrinth modpack**: search Modrinth, pick a version, and the `.mrpack` is downloaded and installed.
    Results look like on modrinth.com: the pack's icon, author, tags (loader, categories, newest Minecraft
    version), downloads, followers and when it was last updated; sort by relevance / downloads / follows /
    recently updated / newest, and more results load as you scroll. The chosen pack's icon shows on its card.
    Every file is checked against its SHA-1/SHA-512 and `overrides/` + `server-overrides/` are applied;
    client-only mods are sorted out afterwards (see "Client-only mods, safely" below).
  - **Modpack file**: open a `.mrpack`, a CurseForge modpack `.zip`, or a CurseForge **server pack** `.zip`.
    - Server packs install with no key: the loader (Forge / NeoForge / Fabric / Quilt) and its version are
      read from the pack, the server is installed fresh, and the pack's mods and configs are copied in.
    - CurseForge modpacks (`manifest.json`) need a free CurseForge API key (asked once, saved). Mods whose
      authors block third-party downloads are listed with links in `MANUAL_DOWNLOADS.txt` in the server
      folder; resource packs and shaders are skipped, client-only mods are sorted out after install.
  - **CurseForge modpack** (new card and tab next to Modrinth): search CurseForge like Modrinth (icons, tags,
    downloads, last update, sorting, endless scrolling). When the author made a **server pack** for the
    chosen version, that is installed (everything inside, nothing blocked); otherwise the modpack zip.
    - Like Prism Launcher / GDLauncher, the official .exe carries the app's own CurseForge API key, so users
      don't need one. It is added only at build time from the `CF_API_KEY` Actions secret and never stored
      in the repository. Running from source, paste your own key (or set `MCSI_CF_KEY`).
    - The key is also sent to CurseForge's download CDN (`x-api-key`), as CurseForge now asks apps to.
  - Minecraft version, loader and loader version come from the pack, so the Version and Mods steps are
    skipped. The server folder is named after the pack.
  - Ports needed by mods in the pack (e.g. Simple Voice Chat) are opened automatically like before.
- Path checks: files in a pack can't write outside the server folder.
- Reinstalling into a folder where an earlier attempt's server is still running: that server (started by
  this app, still a Java process) is stopped first; a server holding the world lock is reported instead of
  failing halfway. Replacing a downloaded file now waits for antivirus scans (Windows "Access is denied").
- **Much faster modpack installs**: mods download 8 at a time, like launchers do, and every file goes into a
  shared cache (checked by SHA-1, kept under 4 GB). Reinstalling or making a second server with the same pack
  reuses the files instead of downloading them again; files already in the folder are kept when they match.
- The Forge installer's thousands of "Slim / Patching / Checksum" lines are folded in the log.
- **Client-only mods, safely.** After a modpack is installed every jar in `mods/` is read (Fabric/Quilt
  `environment`, Forge/NeoForge `mods.toml` dependencies, Jar-in-Jar libraries). Client-only mods
  (marked by the mod itself, by the modpack, or on a short list of well-known ones like Oculus/Embeddium)
  are moved to `mods_disabled/`, **unless a mod that stays on the server needs them** (required, not
  client-side dependency, followed through chains). Nothing is deleted, and the folder has a README.
  Mods the pack marked client-only are now downloaded too, so this check can keep the ones that are needed.
- A note on the done page when a pack contains **e4mc** (it gives the server a public `*.e4mc.link` address).
- **When the first start fails**, the server's log (and crash report) is read:
  - a client-only mod that crashed it (`invalid dist DEDICATED_SERVER`, "Suspected Mod", ...) is moved to
    `mods_disabled/` and the server is started again (if no other mod needs it);
  - a missing mod is named, with a pointer to `MANUAL_DOWNLOADS.txt` when there is one;
  - harmless "invalid dist" warnings that big packs print while starting fine are ignored: only a real
    exception with that mod in its stack trace gets a mod moved;
  - Forge 1.20.1's "X (modid) has failed to load correctly" list (with § colour codes) and
    "Failed to create mod instance" are understood, so several client-only mods are removed in one retry;
  - a crashed server whose Java keeps running (some mods leave threads alive) is no longer waited on for
    15 minutes: the installer stops a few seconds after "Failed to start the minecraft server";
  - otherwise the lines that say why (`Caused by`, `requires ...`) are shown instead of the bottom of a stack trace.
- Mod search icons (and modpack icons) are now rounded and cached on disk for a week, so they show up instantly next time.

## 1.0.4.1

- Fixed: long release notes in the update notice were cut off at the bottom and could not be scrolled.
  They are now shown formatted, in a scrollable box.

## 1.0.4

- New: **picture guide for manual port forwarding**. Twelve drawn steps, each filled in with your own router
  address, this PC's IP and the ports, with a pointer showing where to click: how it works, the router's port
  forwarding rule and DHCP reservation, then a **Windows Defender Firewall inbound rule made by hand**
  (Control Panel → Advanced settings → Inbound Rules → New Rule → Port → TCP 25565 → Allow → name → Finish),
  and the test from outside. The text version is still one click away.
- Automatic port forwarding now works the way established programs do it (miniupnpc, libtorrent,
  Syncthing, Windows' own NAT API):
  - the UPnP search goes out of every network adapter (VPN / Hyper-V / VirtualBox adapters no longer hide the
    router) and straight to the default gateway;
  - the right router is picked like miniupnpc's "valid IGD": connected, with a routable external IP,
    preferring the default gateway;
  - more lease fallbacks, and our own stale mapping (this PC got a new IP) is replaced instead of failing
    with error 718; someone else's mapping is never touched;
  - **PCP / NAT-PMP** fallback (UDP 5351) for routers with UPnP off;
  - on Windows, a last try through the system's UPnP service (HNetCfg.NATUPnP).
  - a PC that has a public IP itself (no router, straight on the ISP line) is recognised: nothing to
    forward, only the firewall matters.
- Fixed: ports below 1024 were accepted. Server, RCON and query ports now must be 1024–65535 (lower ports
  belong to system services); RCON can't share the game port; a port already in use on this PC is pointed
  out on the Location step and in the review. Old saved values are clamped.
- Downloads behave like a download manager: if the server stops sending for 20 s or drops the connection,
  the installer reconnects and continues where it stopped (up to 5 times), and the log shows size, speed and time left.
- Fixed: reading the output of netsh / PowerShell on Korean (cp949) and other non-UTF-8 Windows crashed a
  background thread and lost the result (gateway address, firewall check, Windows UPnP).
- New: **Windows Firewall rules are added during install** (one administrator prompt, skipped when the rules
  already exist; checked with Get-NetFirewallRule). The done page warns when they could not be added. Can be turned off under Manage & launch; open_firewall.bat is still written.

## 1.0.3

- New: **update notice**. At startup the installer checks GitHub and offers the new version
  (Download / Later / Skip this version). Can be turned off in ⚙ Settings.
- New: **limited-time event loaders**. Joke server types that appear only around their event:
  Pumpkin Loader (Halloween), Jingle Loader (Christmas), Firework Loader (New Year),
  Cocoa Loader (Valentine's Day), Prank Loader (April Fools' Day) and UFO Loader (World UFO Day).
  Each has its own 3D animation (UFO Loader has the UFO borrow the menu for a moment). Pick one and press
  Next: only the folder, review, install and done steps remain, and the folder opens when it is done.
  Its `start.bat`/`start.sh` opens a window with a short 3D animation (drawn in plain Java) and exits;
  without a screen it plays a console animation instead. Every loader has its own
  GitHub release (`event-halloween`, ...). A notice announces a new event loader once. New events can be added later without
  an app update. *⚙ Settings → Show event loaders all year* shows them any time.
- README: step-by-step help for the "Windows protected your PC" warning.
- CI: GitHub Actions updated to the Node.js 24 versions.

## 1.0.2

- Fixed: the 3D (OpenGL) background did not start in the 1.0.1 `.exe` ("3D effects: not supported").
  The bundled PyOpenGL 3.1.10 returns uniform names as a byte array on Windows, which the code did not expect.
- Fixed: the 3D background failed (`NullFunctionError`) when Qt renders with a different OpenGL DLL than
  the system one, e.g. its software fallback on virtual machines, remote desktop or weak drivers.
- A failed 3D start is no longer saved as "Off": the installer tries again on the next launch, and
  clicking "3D effects" retries right away.
- The "3D effects: not supported" button now shows the reason; details are written to
  `~/.mc_server_installer/gl_error.log`.
- Release builds are now tested with a real (software) OpenGL renderer before they are published.

## 1.0.1

- Windows release builds: a single-file `.exe`, a portable zip and a source zip are attached to each
  GitHub release automatically.
- App icon, and the installer now shows its own icon in the taskbar.
- Switching the language restarts correctly from the packaged `.exe`.

## 1.0.0

First public release.

- 16 server types: Vanilla, Paper, Purpur, Folia, Spigot, Bukkit, Fabric, Quilt, Legacy Fabric, Babric,
  Forge, NeoForge, Mohist, Youer, Arclight, Banner.
- Quick / Standard / Detailed setup modes covering 144 settings.
- Modrinth search with automatic dependency resolution, plus local files.
- Automatic Java detection and Temurin JDK download.
- Automatic UPnP port forwarding with a manual guide filled in for your network.
- Verified first run that applies game rules, ops and whitelist.
- English (default), Korean, Japanese, Simplified Chinese and Spanish.
- OpenGL glass background with per-server-type animations, with a 2D fallback.
