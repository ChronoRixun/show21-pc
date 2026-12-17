# Show 21 port notes

## 2026-12-17: starting point

- Game: MLB The Show 21, PS4, CUSA25016, base game 01.00 (SDK 8.008). Checked from the owner's
  own disc dump: the package's image digest and signatures match, and the executable and its five
  bundled modules (libc, libSceFace, libSceFios2, libSceHand, libSceS3DConversion) have no
  encrypted segments.
- Engine: the Show 20 engine series (patches 0001 to 0015). Show 20 needed 122 new system
  functions. A static check finds that Show 21's 655 imports are all provided already.
- Graphics: Show 21 gets the same fix set as Show 20 (deep cube arrays as volumes, position output
  declaration, surface-stream zeroing, compare-exchange atomics; no 1088-entry texture tables)
  until its own shaders are measured.

## 2026-12-17: first boots

- First boot: the intro videos played at 60 FPS, then the game crashed about 45 s in. With
  unbuffered logs (`BB_LOG_BUFFER=0`), the last line was a `sceKernelMemoryPoolBatch` commit
  failing with ENOMEM (0x8002000c).
- Cause: Show 21 expands a 136 MiB memory pool (`sceKernelMemoryPoolExpand`, 64 KiB alignment)
  and commits 64 KiB pages from it. The engine marked expanded memory as pool backing only for
  Show 20, so Show 21's pool had no pages to commit. Patch 0017 gives CUSA25016 the same
  classification. `BB_POOL_TRACE=1` prints the pool calls.
- With 0017 the game reaches the title screen ("Press any button to enter") and runs its attract
  screens for the whole 3-minute run: 1,292 pool commits, none failed, and a steady 60 FPS.

## 2026-12-17: input, main menu, lineup intro

- Controller input works. One Cross leaves the title screen. A new profile then goes through three
  setup steps (favourite team, gameplay style, difficulty) and reaches the main menu
  (`GameModesMain`, the same screen name as Show 20). "Server could not be accessed" is expected.
- Device lost at the first lineup intro (the attract game behind the menu): a GPU write to 0x0.
  GPU checkpoints (`BB_GPU_CHECKPOINTS=1`) put the last dispatch at the ambient cube-probe
  reduction cs c49475730a75ab71. That is the same oversized 16x16x6 workgroup reduction that
  Show 20 and Show 22 needed folded. Patch 0018 adds Show 21's hash. With it, a 6-minute run from
  the title to the main menu ran the attract game through the lineup intro, the walkup and
  pitches, with no device loss.
- The frame rate in that run is not a measurement: checkpoints were on, and they slow the GPU a
  lot.

## 2026-12-17: CPU vs CPU exhibition

- Route: main menu, then the network-error popup that always opens offline (OK), then three
  downs to Play Now > Exhibition. Team select starts with the controller in the middle, so both
  teams are CPU. Accepting the stadium and the options starts the game (Rays at Dodgers by
  default).
- 10-minute measured run, alone, with GPU checkpoints off: 28 pitches and 7 batters, no device
  loss. Frame rate from the first walkup: median 52, mean 43, 79% of the 3-second samples at 30
  or more. One stretch of about 45 s fell to 5-15 FPS (cause not yet known). Shader caches were
  warm from one earlier run.
