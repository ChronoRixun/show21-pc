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
