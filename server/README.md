# Local server for MLB The Show 21

This server runs on the player's own PC and answers what the game asks for in Diamond Dynasty: sign-in, team, squad, cards, packs, programs and the results of games against the computer. It listens on 127.0.0.1 only. It has nothing to do with the original servers, and nothing in it can be bought with real money.

It began as a copy of the server in [show23-pc](https://github.com/ChronoRixun/show23-pc) and was changed for Show 21 (PS4, CUSA25016, version 1.00).

## What works

- Creating a team, its uniform and its logo. The logo stays after a restart.
- Squad, player cards and pictures from the player's own game folder, 25 legends of the disc among them.
- Games against the computer that pay Stubs, XP and mission progress.
- The ladder "Legends and Inning Bosses" with its choice packs, Team Affinity (six divisions), Daily Missions.
- The pack shop and exchanges.
- An optional import of the public card data of the 2021 season.

Moments, Showdown, Conquest, Extra Innings, Battle Royale, Events, Ranked, collections, the Community Market and games against other players are not available. Their pages are empty or say so.

## Commands

Only Python's standard library is needed.

```text
python olserver.py run --install <install folder>            listen on 127.0.0.1, ports 10000 and 10080
python olserver.py gen-certs --install <install folder>      make this install's own certificate authority and certificate
python olserver.py build-roster --install <install folder>   build the cards from the game folder (also happens at the first start)
python olserver.py import-cards --install <install folder>   optional import of the special cards, without pictures
python olserver.py selftest --install <install folder>       a round trip against itself
```

`run` also takes `--stop-file=<absolute path>`: create that file to end the server cleanly. `import-cards` ends with 0 when it worked, 2 when the connection failed (start it again, finished pages are kept) and 1 for anything else.

## Where things are

| What | Where in the install folder |
|---|---|
| The game folder | read from `data/games/CUSA25016/game.json`, never changed |
| Diamond Dynasty progress, team logo, certificates and keys | `data/profiles/default/server/` |
| Special-card import | `data/import-cache/` |
| Logs | `data/logs/` |

The certificate authority is made on this PC and used by the game's engine only. It isn't installed in Windows.

## The progress and its copies

- Every change and its reward are saved in one write. A change that can't be saved is kept and tried again.
- `state.json` is the progress, `state.backup.json` a copy of the last good save, `state.previous.json` the progress of the last start. A damaged or missing `state.json` is replaced by the newest good copy; a damaged file is kept too.
- If a start finds a `state.json` with other progress than the backup, it keeps that backup as `state.backup-<time>.json` first.
- Only one server at a time uses a progress file. A second one waits ten seconds and then refuses to start.
- To start over, close the game and the launcher, then move every file whose name starts with `state.` to another folder.

## Files

| Path | Contents |
|---|---|
| `olserver.py` | connection, messages and all answers |
| `roster_decode.py` | reads the game's roster files: players, looks, pitches |
| `card_import.py`, `card_link.py` | the optional card import, and which card belongs to which player on the disc |
| `progress_file.py` | saving and recovering the progress |
| `manual_mode.py`, `pvp_match.py` | shared code of the other Shows; games against other players are switched off here |
| `content/` | the ladder, missions, choice packs and programs, written for this project |
| `replies/`, `tables/` | fixed answers, and the names and numbers of the game's messages |

Comments in the code name places in the game's program (for example `0x9c7ef0`) where a value is read. They are for version 1.00.
