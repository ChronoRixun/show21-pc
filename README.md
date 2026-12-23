# show21-pc

MLB The Show 21 (PS4, CUSA25016, base game 01.00) on Windows PC, running natively.

The original game code runs on a PS4 runtime with a Vulkan renderer. It is the same engine as
[show20-pc](https://github.com/ChronoRixun/show20-pc) and [show23-pc](https://github.com/ChronoRixun/show23-pc)
(tag `show23-0.2.0` of [ChronoRixun/show24-pc](https://github.com/ChronoRixun/show24-pc)), with
the Show 20 changes and the changes Show 21 needs. This repository holds those changes as
patches, the scripts that build the engine and start the game, and the port notes. It contains
no game files.

## Status

**0.1.1 is a TECH DEMO.** Offline Exhibition works: play it with a controller, or watch CPU vs CPU.
0.1.1 brings a precaution against a graphics crash, sweat that is drawn completely on NVIDIA cards, a log
without the text you type, a warning about FSR 4 on slower cards and a fix for GTX 10 cards (untested on a real one).
Details are in the [release notes](https://github.com/ChronoRixun/show21-pc/releases/tag/set-v0.1.1).

Diamond Dynasty is next and is unavailable in 0.1.1. Online modes are unavailable.
The launcher set includes the local server part from [show20-pc](https://github.com/ChronoRixun/show20-pc)
(the shared Diamond Dynasty server scripts). Show 21 does not use it: the game runs offline.
Press **OK** when the offline main menu says "Server could not be accessed".

| Area | State |
|---|---|
| Game files | Base game 01.00 verified |
| System functions | All 655 imports are provided in a static check. Some may be stubs |
| Boot and menus | Intro videos, title screen, controller setup and main menu work |
| Presentation | The attract game runs through the lineup intro, walkup and pitches |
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
tile. Choose **Setup** and select your unpacked game folder, then choose **Play**.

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

The first start prepares the game executable and takes a minute or two. Later starts are
faster. Saves and shader caches are kept in `play/data/`.

## Repository layout

- `engine/BASE`: the engine commit the patches apply to.
- `engine/patches/`: one patch per commit, applied in `git am` order. Patches 0001 to 0015 are the
  Show 20 series from show20-pc. Later patches are for Show 21.
- `engine/build.sh`: fetches, patches and builds the engine.
- `play/show21.sh`: starts the game.
- `docs/NOTES.md`: what was changed and why, measurements and known problems.

## Licence

The scripts and documentation are under the [MIT licence](LICENSE).
The engine patches are under [GPL-2.0-or-later](LICENSE-GPL-2.0), the licence of the
[pinned engine](https://github.com/ChronoRixun/show24-pc/tree/show23-0.2.0).
The fetched engine and its dependencies retain their own licence and copyright notices.
