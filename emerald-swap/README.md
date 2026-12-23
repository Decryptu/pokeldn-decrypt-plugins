# Emerald swap

A pokeldn tool under FireRed and LeafGreen that streams Emerald into a running FireRed or LeafGreen
(English, French, German, Italian or Spanish) on a stock console, over Mystery Gift, then soft-resets into it. The game on the console is untouched: Emerald
lasts until the game is closed.

The plugin carries no game. `emerald_<code>.bps`, one per cartridge, turns the player's own Pokemon Emerald (USA, Europe),
SHA-1 `f3ae088181bf583e55daf962a92bb46f4f1d07b7`, into the Switch build pokeldn's `tools/rse` compiles
from the public decompilation.

| part | what it does |
|---|---|
| 1 | backs the whole save chip up into the plugin's library, FireRed's copy and any Emerald copy; part 3 refuses to start without one |
| 2 | optional: writes an Emerald `.sav` beside the FireRed save; skip it when Emerald has saved on the console before |
| 3 | streams Emerald: about 3 h 20 min with the game file, about 5 h 30 min without |
| 4 | Emerald running: backs the save chip up, Emerald's copy and the FireRed copy beside it |
| 5 | Emerald running: writes a FireRed or LeafGreen `.sav` back beside Emerald's save |

Parts 2 and 3 run in one launch of the game: the application keeps the save in memory until a game
saves. Turn the console's auto-sleep off before part 3. A stream cut by sleep went back to the title
screen and went on from where it stopped in the next run. After a link error, A on the error screen goes
back to the title and the next run goes on; with pokeldn 0.73.0 or older the game can stay on a black
screen instead, and then the stream starts over in a new launch.

Only English FireRed has a measured set of the blocks a session runs from. The other nine Latin
cartridges carry it by code matching (pokeldn's `tools/rse/live_blocks.py`, pokeldn 0.62.0 or later),
checked offline under unicorn and, for French FireRed, on an emulated console; the Japanese cartridges are
refused.

The save chip holds two copies. FireRed's newest copy keeps one slot and Emerald saves only in the
other, so both games stay on the console. On a later launch FireRed prints that the save file is
corrupted, then that the previous save will be loaded: its CONTINUE and MYSTERY GIFT entries work and
part 3 can run again. Emerald offers CONTINUE on its own copy, or NEW GAME with none.

Saving in FireRed writes over Emerald's slot. Run part 1 first: its backup holds both copies and part 2
takes that file to put Emerald's copy back.

An Emerald streamed by version 1.0.0 saves over FireRed's copy. FireRed then prints "The save file has
been deleted..." and offers only NEW GAME. The file is unchanged until a new game saves. Part 5 puts the
FireRed save back before that.

## Getting the FireRed save back

Parts 4 and 5 need pokeldn 0.74.0 or later and version 1.3.0 or later of this plugin's Emerald.
Emerald's own title menu needs its MYSTERY GIFT entry: with the Pokedex, fill in the questionnaire at a
Poke Mart with LINK TOGETHER WITH ALL, then save.

1. Save in Emerald, then press START, SELECT, A and B together to get back to the title.
2. Run part 5 with a backup from part 1, and choose Mystery Gift, Wonder Cards, Friend.
3. When the console says the save is back, close the game without saving in Emerald.
4. FireRed says the save file is corrupted, then loads the save that came back.

A run cut short stores nothing: the console keeps the saves it had, unless Emerald saves.

Checked on an emulated console (English FireRed) with Emerald in both slots of the chip, where FireRed
offered NEW GAME only: after part 5 FireRed showed CONTINUE on the save and MYSTERY GIFT, and Emerald's
copy was unchanged.

Measured on a retail Switch Lite with a XIAO ESP32S3 and the FireRed file: 3645 of 3645 blocks in
3 h 18 min, then an Emerald save loaded and saved in game. The run without a FireRed file is checked
under emulation only. The save slots are measured on an emulated console with the build of version
1.1.0; a retail console has run the 1.0.0 build only.

## Wireless after the stream

The application keeps the address of the cartridge's STWI status pointer from launch: `0x030030E0`
on English FireRed and LeafGreen, `0x03003030` on the other eight. Emerald keeps its own at
`0x03007988`, so a streamed Emerald found other players and then stalled on a black screen. From
version 1.3.0, `swap.py` moves Emerald's 69 references to the cartridge's address after patching. On
English cartridges that address is inside Emerald's glyph buffer, whose 30 references move to the
unused end of the interrupt handler's buffer, `0x03002F00`. The step refuses a build whose references
differ.

Measured on a retail Switch with English LeafGreen and the glyph buffer at `0x03007A00`: Emerald's
Mystery Gift, Wonder Cards, Friend received a card from pokeldn in 39 s. Version 1.3.0 places the
glyph buffer at `0x03002F00`, checked under emulation only; the other cartridges are checked offline.

## Rebuilding the patch

    cd ../../pokeldn
    ./.venv/bin/python tools/rse/emerald_switch_build.py --tree ~/pokeemerald_switch --cart CODE --cpp /opt/homebrew/bin/cpp-16
    cd -
    python tools/make_patch.py RETAIL.gba ~/pokeemerald_switch/pokeemerald_switch_CODE.gba emerald_code.bps
