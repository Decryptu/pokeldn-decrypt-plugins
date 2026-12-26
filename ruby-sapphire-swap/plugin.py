"""pokeldn plugin: Ruby or Sapphire in place of a running FireRed or LeafGreen, built from the
player's own ROM."""
from pokeldn.plugins import Field, Tool

MENU = "Title screen: Mystery Gift, Wonder Cards, Friend. Wait on the search screen."
JOIN = "Press Start here, then pick POKELDN when it appears."


def register(api):
    api.add_tool("frlg", Tool(
        "ruby-sapphire-swap", "Ruby & Sapphire swap", "swap.py",
        "Stream your own Ruby or Sapphire ROM into a running FireRed or LeafGreen, then play it. Every "
        "console is stock; it lasts until the game is closed.",
        (("Back up first: nothing else starts until a backup exists.", ("--step", "backup")),
         (MENU, ("--step", "backup")), (JOIN, ("--step", "backup")),
         ("Keep the game open from here on: the next two parts need the same launch. Skip this part "
          "when Ruby or Sapphire has saved on this console before: its save is still there.", ("--step", "save")),
         (MENU, ("--step", "save")), (JOIN, ("--step", "save")),
         ("Turn the console's auto-sleep off and keep it charging. If the stream is cut, press A on the "
          "error screen to get back to the title, then run this part again: it goes on from where it "
          "stopped. A black screen means closing the game and starting again from part 2.", ("--step", "stream")),
         (MENU, ("--step", "stream")), (JOIN, ("--step", "stream")),
         ("Leave it. With your game file it takes about 3 hours, without about 5 hours. "
          "Ruby or Sapphire starts on its own.", ("--step", "stream")),
         ("In a later launch FireRed says the save file is corrupted, then loads its own copy: press A. "
          "Do not save in FireRed unless part 1 has run: that save replaces the Ruby or Sapphire save.",
          ("--step", "stream"))),
        fields=(
            Field("--step", "Part", "choice", default="backup",
                  choices=(("backup", "1. Back up the FireRed save"),
                           ("save", "2. Put a Ruby or Sapphire save on the console (optional)"),
                           ("stream", "3. Stream Ruby or Sapphire")),
                  help="Parts 1 to 3 in this order, without closing the game after part 2."),
            Field("--rs-save", "Ruby or Sapphire save", "file", exts=("sav",), when=("--step", "save"),
                  required=True, help="A 128 KB Ruby or Sapphire .sav. It is loaded when the game starts."),
            Field("--rom", "Your Ruby or Sapphire ROM", "file", exts=("gba", "zip"), when=("--step", "stream"),
                  required=True, help="Pokemon Ruby or Sapphire (USA, rev 0, 1 or 2), as a .gba or a .zip "
                                      "holding one. The plugin carries patches and no game."),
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
