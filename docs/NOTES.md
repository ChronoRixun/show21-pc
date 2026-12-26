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

## 2026-12-17: slow stretches, game title, a full game

- Slow stretches (2-15 FPS for 20-45 s) had the GPU idle about 99 of every 108 ms per frame.
  Pipelining compute packets (Show 20's switch) removed the draws' compute drains but made frames
  slower, so it was not taken. Show 21 asks for texture LOD statistics, which went unanswered
  ("Unimplemented IT_GET_LOD_STATS"). Patch 0019 answers them like Show 20 (512-pixel cap) and
  handles Show 21's own reply-slot flip. `BB_SHOW21_LOD_STATS=0` turns it off. Measured 10-minute
  CPU games, share of samples under 15 FPS: 18%, 16% and 2% without it; 9% and 0% with it.
- Patch 0020 (from Show 20) names the running game in the settings overlay and the error dialog
  title ("MLB The Show 21").
- A 1-inning CPU exhibition plays to the final box score and the post-game menu: no device loss,
  in-game median 56 FPS, 95% of samples at 30 or more.
- Patch 0021 (from Show 24) adds up texture sizes in 64 bits. Show 24 holds some texture descriptions of
  several GB that no real texture has; in 32 bits their size came out small, the staging buffer was too
  small for the copy, and the graphics card could be lost. Such textures are left out now, with a log line
  that says "more than can be real". Neither these textures nor the crash have been seen in Show 21; it is a
  precaution, because the code is the same. Patch 0022 is its test
  (`ninja -C out/gpu image-limits-test`).
- Patch 0023: `BB_JOBS=<n>` limits the build jobs on Windows, as it did on Linux.
- Patches 0024 to 0026 are from Show 20. 0024 hides the restart button when `BB_RESTART_COMMAND` is not set and logs only the length
  of a typed text. 0025 warns about FSR 4 on GTX cards, on cards with less than 7680 MiB and on other cards without accelerated 8-bit dot
  products, and changes a saved FSR 4 to FSR 3.1 once. 0026 lowers manual centroid interpolation for Pascal cards and adds optional crash
  logs for GTX cards. Not tried on such cards in Show 21. With `BB_FORCE_PASCAL_INTERP=1`
  on an RTX 5070 the game ran for 8 minutes at Dodger Stadium: 11 different shaders rewritten, none refused, no fault. Other stadiums are
  untested in a game. Show 23 needed an extra case for a shader at Fenway; a check of all 1,044 pixel shaders of Show 21, without a game,
  found none that needs it (translation only). Use a separate data folder for that: the switch
  makes the shader store incompatible and it is wiped. Tests: `fsr4-guard-test`, `pascal-interp-test`.
- Patches 0027 to 0029: the sweat surface on heads and necks in close-ups (compute shader 005abde3, marching cubes). NVIDIA cards add as if
  all lanes of a subgroup reserved the same number of slots, so some triangles were counted but never written. A compare-exchange loop
  fixes it. Counted in two CPU games: 631,575 of 4,284,512 triangles never written without the fix, 0 of 976,288 with it (surfaces of up to
  892 triangles; larger ones did not come up with the fix on). `BB_SURFACE_CAS=0` turns it off. The skinning fix in the same file stays off
  in Show 21 (`BB_SKIN_COHERENT=1` turns it on), because the fault it cures has not been seen here. Test: `surface-fixes-test`.
- Patches 0030 and 0031: depth images with 16 bits of depth plus stencil (D16UnormS8Uint). Graphics cards without that format, our
  RTX 50 cards among them, keep them in a wider one with 4 bytes per point. A copy to or from a buffer then moved 4 bytes per point
  where the game had reserved 2, and so ran past its part of the buffer. The repair existed for Show 20 only; it now covers Show 21:
  such copies move 2 bytes per point and are checked against the buffer. Each one (the first 20) leaves a line "Promoted depth copy"
  in the log. Found in Show 22; not seen in Show 21's offline game so far.
- Patches 0032 to 0038 let the game sign in to a server on the same PC (`--show21-local-ca <ca.pem>`). The game's own program is checked
  first; without the option nothing changes. On the way: two answers of the JSON library that crashed the main menu's maintenance notice,
  and the number of waiting bytes of a connection.
- Patches 0041 to 0044: the stock uniform textures are read back after compression, so that a created team wears its uniform.
- Patch 0045: an empty number box starts at 1. Patches 0035, 0039 and 0040 are switches for tests.
- Patches 0046 and 0047 (from Show 23): a save request is counted before the worker starts. Without it, the game could wait forever on the
  loading picture at the start.
- Patch 0048 (from Show 24): every copy between images and buffers is checked against its buffer; one that would pass the end is left out,
  with a line "Copy check". None was left out in our Show 21 games. In Diamond Dynasty, the repair of patch 0030 is needed: before the
  stadium choice, one copy would have passed the end of its buffer.
- Patch 0049 only writes a log line.
- Patches 0050 to 0054, 0056 and 0057 (from Show 23) protect saves: one that can't be read is never taken for a new one and stays closed
  until the next start; the same for plain player files in download0, such as the ballplayer (CBP13_0.DAT); blocked writes are tried again;
  closing waits for a write; with several saves the player chooses from a list, and nothing is replaced without a second question.
  Tried in Show 21 with a locked ballplayer file, with nine rosters (the limit) and with a March to October campaign.
- Patch 0055: damaged entries of the shader cache are left out before use.
- Patch 0058: signed in, the game keeps the ballplayer, settings, unlocked sounds, statistics and small lists under other file names than
  offline (CBP13_<account>.DAT instead of CBP13_0.DAT, and so on). At the first start signed in, each kind is copied once if the account has
  none of it. Without this, a player of 0.1.2 would find "J. Random" instead of the own ballplayer, in a career, too.
- Known: gloves, shoes and catcher's gear can look blotchy or mirror-like in close-ups.
- Known: with a controlled batter the frame rate falls to about 27 FPS (Exhibition at Dodger Stadium, RTX 5070, 5-second windows with the batter's
  camera). The time goes into recording about 3,700 draws and 3,000 compute jobs per frame.
