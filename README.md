# show21-pc

MLB The Show 21 (PS4, CUSA25016, base game 01.00) on Windows PC, running natively.

The original game code runs on a PS4 runtime with a Vulkan renderer. It is the same engine as
[show20-pc](https://github.com/ChronoRixun/show20-pc) and [show23-pc](https://github.com/ChronoRixun/show23-pc)
(tag `show23-0.2.0` of [ChronoRixun/show24-pc](https://github.com/ChronoRixun/show24-pc)), with
the Show 20 changes and the changes Show 21 needs. This repository holds those changes as
patches, the scripts that build the engine and start the game, and the port notes. It contains
no game files.

## Status

**0.2.0-beta.1 is a BETA with Diamond Dynasty**, offline and against the computer: create a team with its own uniform and logo,
play games that pay Stubs and XP, open packs, climb a ladder with 25 legends. Our own server for it runs on your PC; see
[server/](server/README.md). Moments, Showdown, Conquest, Events, Ranked, the Community Market and games against other players aren't
there. Details are in the [release notes](https://github.com/ChronoRixun/show21-pc/releases/tag/set-v0.2.0-beta.1).

**0.1.2 is the stable version**: a tech demo with offline Exhibition, played with a controller or watched as CPU vs CPU
([release notes](https://github.com/ChronoRixun/show21-pc/releases/tag/set-v0.1.2)). There, press **OK** when the main menu says
"Server could not be accessed".

| Area | State |
|---|---|
| Game files | Base game 01.00 verified |
| System functions | All 655 imports are provided in a static check. Some may be stubs |
| Boot and menus | Intro videos, title screen, controller setup and main menu work |
| Presentation | The attract game runs through the lineup intro, walkup and pitches |
| Diamond Dynasty (beta) | Team, squad, packs, ladder, Team Affinity, Daily Missions, exchanges and games against the computer. One full nine-inning game and several short ones, without a crash |
| Offline Exhibition | Plays with a controller (Xbox controller, pause menu and settings overlay checked) and as CPU vs CPU, to the final box score. More than 2.5 hours of test games without a crash. About 55-60 FPS with warm shader caches, but only about 27 FPS while you bat; the first games after install are slower while shaders compile |

Tested on one PC (Windows 11, NVIDIA RTX 5070).

## Disclaimer

This is an unofficial fan project. It is not affiliated with, endorsed by or sponsored by Sony
Interactive Entertainment, San Diego Studio, Major League Baseball, the MLB Players Association
or any of their partners. "MLB The Show" and the related names are trademarks of their owners;
they appear here only to say which game this port works with.

- This repository does not include game files and never will.
- You need your own legally obtained copy of the game, unpacked to a folder (the one with
  `eboot.bin`, `PS4\`, `sce_module\` and `sce_sys\`). This project does not provide game files,
  decryption keys or tools that bypass copy protection, or explain how to get them.

## Requirements

- Your own legally obtained, unpacked PS4 disc dump of MLB The Show 21 (CUSA25016, base game 01.00).
- Windows 10/11 64-bit and a Vulkan 1.3 GPU.

## Play with the show-pc launcher

The [show-pc launcher](https://github.com/ChronoRixun/show-pc-launcher) (1.9.14 and later) has an MLB The Show 21
tile. Choose **Set up** and select your unpacked game folder. If the page then shows **Download engine and server**, choose it. Then choose **Play**.
For solo Diamond Dynasty, first update the launcher to the latest beta. In **Settings > Launcher**, set **Update channel** to **Beta**. Choose **Check for updates**, then **Update** and **Restart now** when offered.

On the Show 21 page, open **Manage updates**, select **Beta** and choose **Check for updates**. Choose **Download**, then **Update engine and server**. Press **Play**.

To keep other games on Stable, set their own channels to **Stable**. If you change the launcher channel back to **Stable**, leave Show 21 on **Beta** and choose **Keep the beta** when prompted.

## Build the engine

For a manual build, install Git and
[MSYS2](https://www.msys2.org) with the CLANG64 toolchain and libraries listed in the engine's
README (the `pacman` line under "Building").

In the **MSYS2 CLANG64** shell, from this repository:

```bash
bash engine/build.sh            # clones the engine at the pinned commit, applies engine/patches, builds
```

The engine ends up in `engine/work/mlb_pc` (executable `out/bb-probe.exe`).

## Play

```bash
bash play/show21.sh /c/Games/CUSA25016
```

This starts the game offline. Diamond Dynasty needs the local server and is set up by the launcher.

The first start prepares the game executable and takes a minute or two. Later starts are
faster. Saves and shader caches are kept in `play/data/`.

## Repository layout

- `engine/BASE`: the engine commit the patches apply to.
- `engine/patches/`: one patch per commit, applied in `git am` order. Patches 0001 to 0015 are the
  Show 20 series from show20-pc. Later patches are for Show 21.
- `engine/build.sh`: fetches, patches and builds the engine.
- `server/`: the local server for Diamond Dynasty (Python, standard library only).
- `play/show21.sh`: starts the game.
- `docs/NOTES.md`: what was changed and why, measurements and known problems.

## Licence

The scripts, the server and the documentation are under the [MIT licence](LICENSE).
The engine patches are under [GPL-2.0-or-later](LICENSE-GPL-2.0), the licence of the
[pinned engine](https://github.com/ChronoRixun/show24-pc/tree/show23-0.2.0).
The fetched engine and its dependencies retain their own licence and copyright notices.
