# Ruby & Sapphire swap

A pokeldn tool under FireRed and LeafGreen that streams Ruby or Sapphire into a running FireRed or
LeafGreen (English, French, German, Italian or Spanish) on a stock console, over Mystery Gift, then
soft-resets into it. The game on the console is untouched: Ruby or Sapphire lasts until the game is
closed.

The plugin carries no game. `ruby_<code>.bps` and `sapphire_<code>.bps`, one per cartridge, turn the
player's own Pokemon Ruby or Sapphire (USA, rev 0, 1 or 2) into the Switch build pokeldn's
`tools/rse/ruby_switch_build.py` compiles from the public decompilation. Rev 0 and rev 1 ROMs are
promoted to rev 2 first (`<game>_rev{0,1}_to_rev2.bps`).

| part | what it does |
|---|---|
| 1 | backs the whole save chip up into the plugin's library, FireRed's copy and any Ruby/Sapphire copy; part 3 refuses to start without one |
| 2 | optional: writes a Ruby or Sapphire `.sav` beside the FireRed save; skip it when the game has saved on the console before |
| 3 | streams Ruby or Sapphire: about 3 hours with the game file, about 5 hours without |

Parts 2 and 3 run in one launch of the game: the application keeps the save in memory until a game
saves. Turn the console's auto-sleep off before part 3. After a link error, A on the error screen
goes back to the title and the next run goes on from where it stopped.

The save chip holds two copies. FireRed's newest copy keeps one slot and Ruby/Sapphire saves only in
the other, stamping `0x57535352` at offset `0xF20` of sector 0 (past Ruby/Sapphire's `0x890`-byte
SaveBlock2 and inside FireRed's `0xF24`-byte SaveBlock2) so FireRed never loads the Ruby/Sapphire
slot. On a later launch FireRed prints that the save file is corrupted, then loads its own copy.

Saving in FireRed writes over the Ruby/Sapphire slot. Run part 1 first: its backup holds both copies
and part 2 takes that file to put the Ruby/Sapphire copy back.

Ruby and Sapphire have no Wireless Adapter driver or Mystery Gift menu. The build links
`librfu_sio32id.o` and `librfu_intr.o` at the cartridge's address so the application's load-time
patches land cleanly.

## Rebuilding the patches

    cd ../../pokeldn
    ./.venv/bin/python tools/rse/ruby_switch_build.py --tree ~/pokeruby_switch --version both --cart all --cpp /opt/homebrew/bin/cpp-16
    cd -
    python tools/make_patch.py RETAIL_REV2.gba ~/pokeruby_switch/pokeruby_switch_CODE.gba ruby_code.bps
