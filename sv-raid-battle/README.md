# Tera Raid battle server

A pokeldn plugin that serves a Scarlet / Violet Tera Raid battle from the host's station
(`bin/sv_host.py --raid-serve clean`), through the plugin API's battle server. The console and the
program's Pokemon then fight one battle, with the same boss, the same HP and the same turns.

Every round is built to match the game's own bytes, because the console checks each one against its own
engine. On a round that differs, the console stops following the host and fights the battle by itself
from there, as it does without the plugin. That is also what follows a rule that nothing here builds: the
host fails the action with "But it failed!", which the console does not agree with.

## What it plays

- The start: every switch-in ability, Imposter, Trace, Booster Energy, seeds and Air Balloon.
- Moves: damage, accuracy, critical hits, multi-hit, two-turn, locking and recharging moves, fixed
  damage, protections, statuses, stat changes, hazards, screens, rooms, weather, terrains, moves that
  copy or call another, Tera Blast and the Terastallized players themselves.
- Abilities and held items, before a move, on a hit, on contact and at the turn's end.
- The raid itself: the shield, the boss's actions by HP and by time, its double action, the Tera Orb
  and its drain, faints with their time penalty, revives, cheers, the timer and both endings.

Its starts and rounds are compared, byte for byte, with those of the game's own server, on random raids with
random species, moves, abilities, items and cheers. On an emulated Scarlet 4.0.0, the console follows the
host through a lost raid and through a won one, its capture and its rewards.

The plugin also picks sensible moves for the program's Pokemon and the two trainers. It needs pokeldn 0.77.0
or later (plugin API 1.15). One console at a time can play.

In the app, the plugin adds the tool "Tera Raid (served battle)". On the command line it is
`bin/sv_host.py --raid-serve clean`.

## Sources

The battle rules come from public mechanics: the Pokemon Showdown data files and formulas, PokeAPI and
Bulbapedia. The wire format, the order of the messages and of the random draws come from pokeldn's
documentation (`docs/sv_raid.md`). The plugin holds no game code, no game addresses and nothing read
out of a game's files. The tests' fixtures are battle messages of emulated consoles, or their digests.

The files of `raidbattle/data` made by `scripts/gen_*.py`, and the type chart, come from
[Pokemon Showdown](https://github.com/smogon/pokemon-showdown)'s public data, MIT licence, copyright
Guangcong Luo and contributors.

## Tests

    POKELDN_ROOT=~/Documents/GitHub/pokeldn ~/Documents/GitHub/pokeldn/.venv/bin/python -m pytest tests -q

`tests/test_effects.py` replays battles built around one rule each and random raids against their
recorded digests. The other tests compare starts, rounds, raid action rounds and whole served battles
with recorded messages.

`tools/corpus_check.py`, `tools/battle_check.py` and `tools/replay_check.py` compare the plugin with a
folder of recorded battles, one JSON file each (`bootstrap`, `partners`, `events`). No such folder is
kept here.
