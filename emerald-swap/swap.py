#!/usr/bin/env python3
"""The Emerald swap tool: a backup, an optional Emerald save, the stream, then from inside Emerald a
backup and the way back to the FireRed save, each through bin/frlg_mg_host.py. Emerald comes from the
player's ROM and the patch for the console's cartridge."""
import argparse
import hashlib
import os
import queue
import struct
import sys
import time
import zipfile

HERE = os.path.dirname(os.path.abspath(__file__))
PLUGIN = "emerald-swap"
EMERALD_SHA1 = "f3ae088181bf583e55daf962a92bb46f4f1d07b7"    # Pokemon Emerald (USA, Europe)
# The cartridge each Switch title carries, by game code; the patch builds Emerald for that cartridge.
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
OLD_BUILDS = (
    "emerald_switch_bpre.gba",
    "emerald_switch_bpre_1_1.gba",
    *(f"emerald_switch_{code.lower()}_1_2.gba" for code in CARTRIDGES),
)
# The application caches the cartridge's &gSTWIStatus at launch and its bkpt #0x52 hook reads the
# STWI status through it: the literal of IntrSIO32 + 0x314's ldr, 0x03003030 in French FireRed and
# LeafGreen (gMain + 0xD60, so 0x030030E0 in English). A streamed Emerald keeps the cartridge's
# address or wireless finds the adapter and never exchanges a packet.
HOST_STWI_STATUS = {code: 0x030030E0 if code.endswith("E") else 0x03003030 for code in CARTRIDGES}
EMERALD_STWI_STATUS = 0x03007988                              # 69 literals in every Switch build
EMERALD_STWI_REFS = 69
# 0x030030E0 lies inside Emerald's gCurGlyph; on English cartridges it moves into IntrMain_Buffer
# (0x03002850..0x03003050), of which IntrMain uses the first 0x15C bytes [src/main.c:316].
EMERALD_GLYPH_BASE = 0x030030B0
EMERALD_GLYPH_SIZE = 0x84
EMERALD_GLYPH_NEW = 0x03002F00
EMERALD_GLYPH_REFS = {0x030030B0: 25, 0x030030D0: 2, 0x030030F0: 2, 0x03003110: 1}
EMERALD_CODE_END = 0x00300000                                 # past it, a matching word is data
NEEDS_APP_CART = (0, 62, 0)                                   # the live blocks of every cartridge but BPRE
PACING = ("--block-repeat", "1", "--inter-block-gap-frames", "8")
NEEDS_APP = (0, 57, 1)                                        # keeps FireRed's copy on a second Emerald save
WARNING = ("Emerald lasts until the game is closed. Its saves stay on the console beside your FireRed "
           "save. On the next launch FireRed says the save file is corrupted, then loads its own copy: "
           "press A. Saving in FireRed replaces the Emerald save, so back up first: part 1 keeps both.")


def build_parser():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--step", choices=("backup", "save", "stream", "backup-emerald", "back"), default="backup")
    parser.add_argument("--keys", default="", help="prod.keys")
    parser.add_argument("--emerald-save", default="")
    parser.add_argument("--firered-save", default="")
    parser.add_argument("--emerald", default="")
    parser.add_argument("--firered", default="")
    parser.add_argument("--cartridge", choices=tuple(CARTRIDGES), default="BPRE")
    parser.add_argument("--agree", action="store_true", help="agree to the warning with no pop-up")
    return parser


def emerald_rom(path):
    """-> the retail ROM in `path`, a .gba or a .zip holding one; SystemExit says what is wrong."""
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
    if hashlib.sha1(rom).hexdigest() != EMERALD_SHA1:
        sys.exit("This is not the Emerald the patch fits: it needs Pokemon Emerald (USA, Europe), "
                 f"SHA-1 {EMERALD_SHA1}, with no patch applied.")
    return rom


def _is_ldr_literal(rom, off):
    """True if a Thumb or ARM PC-relative LDR within reach loads the word at `off`."""
    for pc in range(max(0, off - 1024), off, 2):
        half = struct.unpack_from("<H", rom, pc)[0]
        if half & 0xF800 == 0x4800 and ((pc + 4) & ~3) + ((half & 0xFF) << 2) == off:
            return True
    for pc in range(max(0, off - 4104) & ~3, off, 4):
        word = struct.unpack_from("<I", rom, pc)[0]
        if word & 0x0F7F0000 == 0x051F0000:
            imm = word & 0xFFF
            if pc + 8 + (imm if word >> 23 & 1 else -imm) == off:
                return True
    return False


def _literals(rom, low, high):
    """-> {value: [offsets]} of the code's literals in [low, high); ValueError on any other word."""
    found = {}
    for index, (word,) in enumerate(struct.iter_unpack("<I", rom[:EMERALD_CODE_END])):
        if low <= word < high:
            if not _is_ldr_literal(rom, index * 4):
                raise ValueError(f"0x{word:08X} at 0x{index * 4:06X} is not an LDR literal")
            found.setdefault(word, []).append(index * 4)
    return found


def _counted(found, expected):
    got = {value: len(offsets) for value, offsets in found.items()}
    if got != expected:
        raise ValueError(f"expected literals {_hexes(expected)}, found {_hexes(got)}")


def _hexes(counts):
    return ", ".join(f"0x{value:08X} x{count}" for value, count in sorted(counts.items()))


def align_stwi_status(rom, code):
    """-> `rom`, a Switch Emerald build, with &gSTWIStatus at cartridge `code`'s address.
    ValueError when the build's literals are not the ones counted here."""
    if len(rom) != 0x1000000 or rom[0xAC:0xB0] != b"BPEE" or rom[0xBC] != 0x0A:
        raise ValueError("expected a 16 MB Switch Emerald build (BPEE, revision 10)")
    target = HOST_STWI_STATUS[code]
    out = bytearray(rom)
    moves = {EMERALD_STWI_STATUS: target}
    stwi = _literals(rom, EMERALD_STWI_STATUS, EMERALD_STWI_STATUS + 4)
    _counted(stwi, {EMERALD_STWI_STATUS: EMERALD_STWI_REFS})
    found = dict(stwi)
    if EMERALD_GLYPH_BASE <= target < EMERALD_GLYPH_BASE + EMERALD_GLYPH_SIZE:
        if _literals(rom, EMERALD_GLYPH_NEW, EMERALD_GLYPH_NEW + EMERALD_GLYPH_SIZE):
            raise ValueError(f"0x{EMERALD_GLYPH_NEW:08X} is already in use")
        glyph = _literals(rom, EMERALD_GLYPH_BASE, EMERALD_GLYPH_BASE + EMERALD_GLYPH_SIZE)
        _counted(glyph, EMERALD_GLYPH_REFS)
        found.update(glyph)
        moves.update({value: value - EMERALD_GLYPH_BASE + EMERALD_GLYPH_NEW for value in glyph})
    for value, offsets in found.items():
        for off in offsets:
            struct.pack_into("<I", out, off, moves[value])
    return bytes(out)


def build_name(code):
    return f"emerald_switch_{code.lower()}_1_3.gba"            # named per patch: a cached build outlives an update


def built_rom(path, folder, code="BPRE"):
    """-> the patched ROM's path in `folder`, built once."""
    import bps
    target = os.path.join(folder, build_name(code))
    for old in OLD_BUILDS:
        if os.path.exists(os.path.join(folder, old)):
            os.remove(os.path.join(folder, old))
    if not os.path.exists(target):
        print("Patching your Emerald ROM.", flush=True)
        with open(os.path.join(HERE, f"emerald_{code.lower()}.bps"), "rb") as handle:
            rom = bps.apply(emerald_rom(path), handle.read())
        try:
            rom = align_stwi_status(rom, code)
        except ValueError as exc:
            sys.exit(f"The patched Emerald is not the build this version knows ({exc}). "
                     "Reinstall the plugin.")
        with open(target + ".part", "wb") as handle:
            handle.write(rom)
        os.replace(target + ".part", target)
    else:
        emerald_rom(path)
    return target


def firered_base(path, keys, folder, code="BPRE"):
    """-> the path of the console's cartridge, or "none": the stream then goes with no help from it."""
    if not path:
        print("No game file: the stream takes about 5 h 30 min.", flush=True)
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


def agreed(args):
    from pokeldn import popup
    if args.agree:
        return True
    if not popup.available():
        print(WARNING)
        sys.exit("Pass --agree to go on.")
    answers, answer = queue.Queue(), []
    popup.set_dispatcher(answers.put)
    popup.confirm("Before you stream", WARNING, "Stream Emerald", "Not now", tone="warning",
                  on_agree=lambda: answer.append(True), on_disagree=lambda: answer.append(False),
                  on_dismiss=lambda: answer.append(False))
    while not answer:
        try:
            answers.get(timeout=0.5)()
        except queue.Empty:
            pass
    return answer[0]


def check_app(needs=NEEDS_APP, why="this one can write over the FireRed save"):
    import pokeldn
    if tuple(int(n) for n in pokeldn.__version__.split(".")[:3]) < needs:
        sys.exit(f"Update pokeldn to {'.'.join(map(str, needs))} first: {why}.")


def check_app_serves_emerald():
    """Save sessions with a console that runs Emerald came after pokeldn 0.73.0."""
    from pokeldn.frlg.gift import save_transfer
    if not hasattr(save_transfer, "restore_code_under_emerald"):
        sys.exit("Update pokeldn first: this one has no save backup or restore while Emerald runs.")


def session(args, *flags, running="firered"):
    from pokeldn.plugins import run_launcher
    return run_launcher("bin/frlg_mg_host.py", ["--live", "--keys", args.keys, "--version", running, *flags])


def backup(args, library, folder):
    path = os.path.join(library, f"FireRed {time.strftime('%Y-%m-%d %H%M%S')}.sav")
    status = session(args, "--save-backup", path, "--save-resume-dir", os.path.join(folder, "partial"))
    if status == 0:
        print(f"Your FireRed save is in {path}. Keep the game open, or close it: part 3 works either way.")
    return status


def backup_from_emerald(args, library, folder):
    check_app_serves_emerald()
    path = os.path.join(library, f"Emerald {time.strftime('%Y-%m-%d %H%M%S')}.sav")
    status = session(args, "--save-backup", path, "--save-resume-dir", os.path.join(folder, "partial-emerald"),
                     running="emerald")
    if status == 0:
        print(f"Your Emerald save, and the FireRed save beside it, are in {path}. Part 2 takes this file.")
    return status


def back(args):
    """The FireRed save beside Emerald's, from inside Emerald: FireRed loads it at the next launch."""
    check_app_serves_emerald()
    status = session(args, "--save-restore", args.firered_save, running="emerald")
    if status == 0:
        from pokeldn import panel
        panel.show("swap", "Your FireRed save is back", [
            "Close the game now, without saving in Emerald.",
            "FireRed says the save file is corrupted, then loads your save: press A."], tone="ok")
    return status


def stream(args, library, folder):
    if not any(name.endswith(".sav") and not name.startswith("Emerald ") for name in os.listdir(library)):
        sys.exit("Back up the FireRed save first: choose part 1.")
    if args.cartridge != "BPRE":
        check_app(NEEDS_APP_CART, "this one streams only into English FireRed")
    rom = built_rom(args.emerald, folder, args.cartridge)
    base = firered_base(args.firered, args.keys, folder, args.cartridge)
    if not agreed(args):
        return 0
    status = session(args, "--rom-transfer", rom, "--rom-base", base, *PACING)
    if status == 0:
        from pokeldn import panel
        panel.show("swap", "Emerald is running", [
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
    if args.step == "backup-emerald":
        return backup_from_emerald(args, library, folder)
    if args.step == "back":
        if not args.firered_save:
            sys.exit("Choose the FireRed save.")
        return back(args)
    if args.step == "save":
        if not args.emerald_save:
            sys.exit("Choose the Emerald save.")
        check_app()
        return session(args, "--save-restore-emerald", args.emerald_save)
    if not args.emerald:
        sys.exit("Choose your Emerald ROM.")
    return stream(args, library, folder)


if __name__ == "__main__":
    sys.exit(main())
