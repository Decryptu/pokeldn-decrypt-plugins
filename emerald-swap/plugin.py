"""pokeldn plugin: Emerald in place of a running FireRed or LeafGreen, built from the player's own ROM."""
from pokeldn.plugins import Field, Tool

MENU = "Title screen: Mystery Gift, Wonder Cards, Friend. Wait on the search screen."
EMERALD_MENU = ("Emerald's title screen: Mystery Gift, Wonder Cards, Friend. No Mystery Gift there? With the Pokedex, "
                "fill in the questionnaire at a Poke Mart in Emerald: LINK TOGETHER WITH ALL. Then save.")
JOIN = "Press Start here, then pick POKELDN when it appears."


def register(api):
    api.add_tool("frlg", Tool(
        "emerald-swap", "Emerald swap", "swap.py",
        "Stream your own Emerald ROM into a running FireRed or LeafGreen, then play it. Every console is stock; "
        "it lasts until the game is closed.",
        (("Back up first: nothing else starts until a backup exists.", ("--step", "backup")),
         (MENU, ("--step", "backup")), (JOIN, ("--step", "backup")),
         ("Keep the game open from here on: the next two parts need the same launch. Skip this part "
          "when Emerald has saved on this console before: its save is still there.", ("--step", "save")),
         (MENU, ("--step", "save")), (JOIN, ("--step", "save")),
         ("Turn the console's auto-sleep off and keep it charging. If the stream is cut, press A on the "
          "error screen to get back to the title, then run this part again: it goes on from where it "
          "stopped. A black screen means closing the game and starting again from part 2.", ("--step", "stream")),
         (MENU, ("--step", "stream")), (JOIN, ("--step", "stream")),
         ("Leave it. With your game file it takes about 3 h 20 min, without about 5 h 30 min. "
          "Emerald starts on its own.", ("--step", "stream")),
         ("In a later launch FireRed says the save file is corrupted, then loads its own copy: press A. "
          "Do not save in FireRed unless part 1 has run: that save replaces Emerald's.", ("--step", "stream")),
         ("Emerald is running and you want its save on this computer. Save in Emerald first, then press "
          "START, SELECT, A and B together to get back to the title.", ("--step", "backup-emerald")),
         (EMERALD_MENU, ("--step", "backup-emerald")), (JOIN, ("--step", "backup-emerald")),
         ("Emerald is running and FireRed no longer has your save. Save in Emerald first, then press "
          "START, SELECT, A and B together to get back to the title.", ("--step", "back")),
         (EMERALD_MENU, ("--step", "back")), (JOIN, ("--step", "back")),
         ("When the console says the save is back, close the game without saving in Emerald.",
          ("--step", "back"))),
        fields=(
            Field("--step", "Part", "choice", default="backup",
                  choices=(("backup", "1. Back up the FireRed save"),
                           ("save", "2. Put an Emerald save on the console (optional)"),
                           ("stream", "3. Stream Emerald"),
                           ("backup-emerald", "4. In Emerald: back up its save"),
                           ("back", "5. In Emerald: put the FireRed save back")),
                  help="Parts 1 to 3 in this order, without closing the game after part 2. Parts 4 and 5 "
                       "are for a console that is running Emerald."),
            Field("--firered-save", "FireRed save", "file", exts=("sav",), when=("--step", "back"),
                  required=True, help="A backup part 1 made, or any FireRed or LeafGreen .sav."),
            Field("--emerald-save", "Emerald save", "file", exts=("sav",), when=("--step", "save"),
                  required=True, help="A 128 KB Emerald .sav. It is loaded when Emerald starts."),
            Field("--emerald", "Your Emerald ROM", "file", exts=("gba", "zip"), when=("--step", "stream"),
                  required=True, help="Pokemon Emerald, USA/Europe, as a .gba or a .zip holding one. "
                                      "The plugin carries a patch and no game."),
            Field("--cartridge", "Your game", "choice", default="BPRE", when=("--step", "stream"),
                  choices=(("BPRE", "English FireRed"), ("BPGE", "English LeafGreen"),
                           ("BPRF", "French FireRed"), ("BPGF", "French LeafGreen"),
                           ("BPRD", "German FireRed"), ("BPGD", "German LeafGreen"),
                           ("BPRI", "Italian FireRed"), ("BPGI", "Italian LeafGreen"),
                           ("BPRS", "Spanish FireRed"), ("BPGS", "Spanish LeafGreen")),
                  help="The game the console runs. Japanese is not supported."),
            Field("--firered", "Your game file (optional)", "file", exts=("gba", "nsp", "xci"),
                  when=("--step", "stream"),
                  help="The same game as a .gba or the game's package. It cuts the stream by 40%."),
        )))
