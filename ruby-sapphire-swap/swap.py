#!/usr/bin/env python3
"""The Ruby & Sapphire swap tool: a backup, an optional Ruby/Sapphire save, and the stream, each
through bin/frlg_mg_host.py. Ruby or Sapphire comes from the player's ROM (USA rev 0, 1 or 2) and
the patch for the console's cartridge."""
import argparse
import hashlib
import os
import queue
import sys
import time
import zipfile

HERE = os.path.dirname(os.path.abspath(__file__))
PLUGIN = "ruby-sapphire-swap"

# Accepted retail ROMs: sha1 -> (game, revision). Rev 0 and 1 are promoted to rev 2 first.
ROMS = {
    "f28b6ffc97847e94a6c21a63cacf633ee5c8df1e": ("ruby", 0),       # Pokemon Ruby (USA) rev 0
    "610b96a9c9a7d03d2bafb655e7560ccff1a6d894": ("ruby", 1),       # Pokemon Ruby (USA) rev 1
    "5b64eacf892920518db4ec664e62a086dd5f5bc8": ("ruby", 2),       # Pokemon Ruby (USA) rev 2
    "3ccbbd45f8553c36463f13b938e833f652b793e4": ("sapphire", 0),   # Pokemon Sapphire (USA) rev 0
    "4722efb8cd45772ca32555b98fd3b9719f8e60a9": ("sapphire", 1),   # Pokemon Sapphire (USA) rev 1
    "89b45fb172e6b55d51fc0e61989775187f6fe63c": ("sapphire", 2),   # Pokemon Sapphire (USA) rev 2
}

# The cartridge each Switch title carries, by game code; the patch builds Ruby/Sapphire for that cartridge.
CARTRIDGES = {
    "BPRE": ("English FireRed", "baa452d0b24629dd7782cfc07a8984085dde1311"),
    "BPGE": ("English LeafGreen", "62b9fc77549dbc67032eb6cbd0ea6ad3b825690f"),
    "BPRF": ("French FireRed", "07566b82dbd2a91321698f730f6400ae4c56ddf1"),
    "BPGF": ("French LeafGreen", "9f774956dfbad7f69ddb91fb91d2c26e54408f75"),
    "BPRD": ("German FireRed", "8dd70575fae5a089598832a153723497fcabc9bc"),
    "BPGD": ("German LeafGreen", "3c229e8d0daa43a7a3d1822323d4b2f2cd70390a"),
    "BPRI": ("Italian FireRed", "923a9f8ce93e66c756cff4a325d2248a7b2f53eb"),
    "BPGI": ("Italian LeafGreen", "24a4b7084658a7aa51100d92f7540d376a27ac75"),
    "BPRS": ("Spanish FireRed", "faf64fc6cdf417fee2f1005103a5a64bd2033918"),
    "BPGS": ("Spanish LeafGreen", "0d2a0026898375895dfd7ea139ceae90324add8f"),
}
OLD_BUILDS = ()
NEEDS_APP_CART = (0, 62, 0)                                   # the live blocks of every cartridge but BPRE
PACING = ("--block-repeat", "1", "--inter-block-gap-frames", "8")
WARNING = ("Ruby or Sapphire lasts until the game is closed. Its saves stay on the console beside your "
           "FireRed save. On the next launch FireRed says the save file is corrupted, then loads its own "
           "copy: press A. Saving in FireRed replaces the Ruby or Sapphire save, so back up first: part 1 "
           "keeps both.")


def build_parser():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--step", choices=("backup", "save", "stream"), default="backup")
    parser.add_argument("--keys", default="", help="prod.keys")
    parser.add_argument("--rs-save", default="")
    parser.add_argument("--rom", default="")
    parser.add_argument("--firered", default="")
    parser.add_argument("--cartridge", choices=tuple(CARTRIDGES), default="BPRE")
    parser.add_argument("--agree", action="store_true", help="agree to the warning with no pop-up")
    return parser


def retail_rom(path):
    """-> (game, revision, bytes) for `path`, a .gba or a .zip holding one; SystemExit on mismatch."""
    try:
        if zipfile.is_zipfile(path):
            with zipfile.ZipFile(path) as archive:
                names = [n for n in archive.namelist() if n.lower().endswith(".gba")]
                if len(names) != 1:
                    sys.exit("That .zip must hold exactly one .gba.")
                rom = archive.read(names[0])
        else:
            with open(path, "rb") as handle:
                rom = handle.read()
    except (OSError, zipfile.BadZipFile) as exc:
        sys.exit(f"Could not read {os.path.basename(path)}: {exc}")
    digest = hashlib.sha1(rom).hexdigest()
    found = ROMS.get(digest)
    if found is None:
        sys.exit("This is not a Ruby or Sapphire ROM the patches fit: it needs Pokemon Ruby or Sapphire "
                 "(USA, rev 0, 1 or 2) with no patch applied.")
    return found[0], found[1], rom


def build_name(game, code):
    return f"{game}_switch_{code.lower()}_1_0.gba"            # named per patch: a cached build outlives an update


def built_rom(path, folder, code="BPRE"):
    """-> (game, patched ROM path in `folder`), built once."""
    import bps
    game, rev, rom = retail_rom(path)
    target = os.path.join(folder, build_name(game, code))
    for old in OLD_BUILDS:
        if os.path.exists(os.path.join(folder, old)):
            os.remove(os.path.join(folder, old))
    if not os.path.exists(target):
        print(f"Patching your {game.capitalize()} ROM.", flush=True)
        if rev != 2:
            with open(os.path.join(HERE, f"{game}_rev{rev}_to_rev2.bps"), "rb") as handle:
                rom = bps.apply(rom, handle.read())
        with open(os.path.join(HERE, f"{game}_{code.lower()}.bps"), "rb") as handle:
            rom = bps.apply(rom, handle.read())
        with open(target + ".part", "wb") as handle:
            handle.write(rom)
        os.replace(target + ".part", target)
    return game, target


def firered_base(path, keys, folder, code="BPRE"):
    """-> the path of the console's cartridge, or "none": the stream then goes with no help from it."""
    if not path:
        print("No game file: the stream takes about 5 hours.", flush=True)
        return "none"
    from pokeldn.switch import cartridge
    try:
        rom = cartridge.read(path, keys)
    except (OSError, ValueError, KeyError, StopIteration) as exc:
        sys.exit(f"Could not read {os.path.basename(path)}: {exc}")
    name, sha1 = CARTRIDGES[code]
    if hashlib.sha1(rom).hexdigest() != sha1:
        found = rom[0xAC:0xB0].decode("ascii", "replace")
        sys.exit(f"That file is not {name} from the Switch title"
                 + (f" (it holds {CARTRIDGES[found][0]}: pick that game)" if found in CARTRIDGES else "")
                 + ". Leave the file empty to go without it.")
    target = os.path.join(folder, f"{code.lower()}.gba")
    with open(target, "wb") as handle:
        handle.write(rom)
    return target


def agreed(args, game):
    from pokeldn import popup
    if args.agree:
        return True
    if not popup.available():
        print(WARNING)
        sys.exit("Pass --agree to go on.")
    answers, answer = queue.Queue(), []
    popup.set_dispatcher(answers.put)
    popup.confirm("Before you stream", WARNING, f"Stream {game.capitalize()}", "Not now", tone="warning",
                  on_agree=lambda: answer.append(True), on_disagree=lambda: answer.append(False),
                  on_dismiss=lambda: answer.append(False))
    while not answer:
        try:
            answers.get(timeout=0.5)()
        except queue.Empty:
            pass
    return answer[0]


def check_app(needs=NEEDS_APP_CART, why="this one streams only into English FireRed"):
    import pokeldn
    if tuple(int(n) for n in pokeldn.__version__.split(".")[:3]) < needs:
        sys.exit(f"Update pokeldn to {'.'.join(map(str, needs))} first: {why}.")


def check_app_saves_rs():
    """--save-restore-rs was added to pokeldn alongside this plugin."""
    from pokeldn.frlg.save import sav
    if not hasattr(sav, "rs_first"):
        sys.exit("Update pokeldn first: this one cannot write a Ruby or Sapphire save.")


def session(args, *flags):
    from pokeldn.plugins import run_launcher
    return run_launcher("bin/frlg_mg_host.py", ["--live", "--keys", args.keys, "--version", "firered", *flags])


def backup(args, library, folder):
    path = os.path.join(library, f"FireRed {time.strftime('%Y-%m-%d %H%M%S')}.sav")
    status = session(args, "--save-backup", path, "--save-resume-dir", os.path.join(folder, "partial"))
    if status == 0:
        print(f"Your FireRed save is in {path}. Keep the game open, or close it: part 3 works either way.")
    return status


def stream(args, library, folder):
    if not any(name.endswith(".sav") for name in os.listdir(library)):
        sys.exit("Back up the FireRed save first: choose part 1.")
    if args.cartridge != "BPRE":
        check_app(NEEDS_APP_CART, "this one streams only into English FireRed")
    game, rom = built_rom(args.rom, folder, args.cartridge)
    base = firered_base(args.firered, args.keys, folder, args.cartridge)
    if not agreed(args, game):
        return 0
    status = session(args, "--rom-transfer", rom, "--rom-base", base, *PACING)
    if status == 0:
        from pokeldn import panel
        panel.show("swap", f"{game.capitalize()} is running", [
            "It lasts until the game is closed; a soft reset is safe.",
            "Save in the game, and keep the application open."], tone="ok")
    return status


def main(argv=None):
    args = build_parser().parse_args(argv)
    from pokeldn.plugins import data_folder, library_folder
    folder, library = data_folder(PLUGIN), library_folder(PLUGIN)
    os.makedirs(folder, exist_ok=True)
    os.makedirs(library, exist_ok=True)
    if args.step == "backup":
        return backup(args, library, folder)
    if args.step == "save":
        if not args.rs_save:
            sys.exit("Choose the Ruby or Sapphire save.")
        check_app_saves_rs()
        return session(args, "--save-restore-rs", args.rs_save)
    if not args.rom:
        sys.exit("Choose your Ruby or Sapphire ROM.")
    return stream(args, library, folder)


if __name__ == "__main__":
    sys.exit(main())
