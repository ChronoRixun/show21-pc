# show21-pc

MLB The Show 21 (PS4, CUSA25016, base game 01.00) on Windows PC, running natively.

The original game code runs on a PS4 runtime with a Vulkan renderer. It is the same engine as
[show20-pc](https://github.com/ChronoRixun/show20-pc) and [show23-pc](https://github.com/ChronoRixun/show23-pc)
(tag `show23-0.2.0` of [ChronoRixun/show24-pc](https://github.com/ChronoRixun/show24-pc)), with
the Show 20 changes and the changes Show 21 needs. This repository holds those changes as
patches, the scripts that build the engine and start the game, and the port notes. It contains
no game files.

## Status (early work)

| Area | State |
|---|---|
| Game files | Base game 01.00 checked: package hashes match, executable and modules are unencrypted |
| System functions | All 655 the game imports are provided by the engine (static check; some may be stubs) |
| Boot, menus | Intro videos, title screen, first-launch setup (favourite team, gameplay style, difficulty) and the main menu, by controller input. The attract game behind the menu runs through the lineup intro and pitches without a device loss |
| Exhibition game | CPU vs CPU plays (10 minutes, 28 pitches, no device loss); mostly 40-60 FPS with one slow stretch (5-15 FPS) under study. Playing by hand not yet tried |
| Diamond Dynasty, online modes | Not available |

## Disclaimer

This is an unofficial fan project. It is not affiliated with, endorsed by or sponsored by Sony
Interactive Entertainment, San Diego Studio, Major League Baseball, the MLB Players Association
or any of their partners. "MLB The Show" and the related names are trademarks of their owners;
they appear here only to say which game this port works with.

- This repository does not include game files and never will.
- You need your own legally obtained copy of the game, unpacked to a folder (the one with
  `eboot.bin`, `PS4\`, `sce_module\` and `sce_sys\`). This project does not provide game files,
  decryption keys or tools that bypass copy protection, or explain how to get them.

## Build the engine

Requirements: Windows 10/11 64-bit, a Vulkan 1.3 GPU, Git and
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

The scripts and documentation in this repository are under the MIT licence (`LICENSE`). The
engine patches modify GPL-2.0-or-later code and are under the same licence as the engine
(see the engine's `LICENSE`).
