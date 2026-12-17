#!/usr/bin/env bash
# Start MLB The Show 21 on the patched engine.
# Usage: bash play/show21.sh <game folder>   (the folder with eboot.bin, PS4/, sce_module/, sce_sys/)
set -euo pipefail
here=$(cd -- "$(dirname -- "$0")" && pwd)
game=${1:?usage: bash play/show21.sh <game folder>}
engine="$here/../engine/work/mlb_pc"
[[ -f $engine/out/bb-probe.exe ]] || { echo "Build the engine first: bash engine/build.sh" >&2; exit 1; }
[[ -f $game/eboot.bin ]] || { echo "No eboot.bin in $game" >&2; exit 1; }
grep -q CUSA25016 "$game/sce_sys/param.sfo" 2>/dev/null ||
    echo "Warning: $game does not look like MLB The Show 21 (CUSA25016)." >&2

export BB_GAME_DIR=$game
export BB_DATA_DIR="$here/data"
export BB_PROBE="$engine/out/bb-probe.exe"
mkdir -p "$BB_DATA_DIR"
export BB_LOG_BUFFER=${BB_LOG_BUFFER:-1}
exec python "$engine/run.py"
