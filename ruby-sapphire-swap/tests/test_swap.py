"""The patch reader, the shipped Ruby/Sapphire patches, and what the tool passes to the launcher."""
import hashlib
import os
import types
import zipfile

import pytest

import bps
import swap

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


@pytest.mark.parametrize("game", ("ruby", "sapphire"))
@pytest.mark.parametrize("code", sorted(swap.CARTRIDGES))
def test_the_shipped_patch_expects_16_mb_rom_and_makes_the_16_mb_build(game, code):
    with open(os.path.join(HERE, f"{game}_{code.lower()}.bps"), "rb") as handle:
        patch = handle.read()
    source_size, at = bps._varint(patch, 4)
    target_size, at = bps._varint(patch, at)
    assert (source_size, target_size) == (0x1000000, 0x1000000)


@pytest.mark.parametrize("game", ("ruby", "sapphire"))
@pytest.mark.parametrize("rev", (0, 1))
def test_the_revision_upgrade_patches_are_16_mb_to_16_mb(game, rev):
    with open(os.path.join(HERE, f"{game}_rev{rev}_to_rev2.bps"), "rb") as handle:
        patch = handle.read()
    source_size, at = bps._varint(patch, 4)
    target_size, at = bps._varint(patch, at)
    assert (source_size, target_size) == (0x1000000, 0x1000000)


@pytest.fixture
def folders(tmp_path, monkeypatch):
    import pokeldn.plugins as plugins
    data, library = tmp_path / "data", tmp_path / "library"
    monkeypatch.setattr(plugins, "data_folder", lambda _: data)
    monkeypatch.setattr(plugins, "library_folder", lambda _: library)
    calls = []
    monkeypatch.setattr(plugins, "run_launcher", lambda script, argv: calls.append((script, argv)) or 0)
    return data, library, calls


def test_the_stream_needs_a_backup(folders, tmp_path):
    with pytest.raises(SystemExit, match="Back up"):
        swap.main(["--step", "stream", "--rom", str(tmp_path / "r.gba"), "--agree"])
    assert not folders[2]


def test_the_backup_lands_in_the_library(folders):
    data, library, calls = folders
    assert swap.main(["--step", "backup", "--keys", "K"]) == 0
    script, argv = calls[0]
    assert script == "bin/frlg_mg_host.py" and argv[:4] == ["--live", "--keys", "K", "--version"]
    assert argv[argv.index("--save-backup") + 1].startswith(str(library))


def test_the_save_step_passes_save_restore_rs(folders, tmp_path):
    _, _, calls = folders
    assert swap.main(["--step", "save", "--rs-save", str(tmp_path / "r.sav"), "--keys", "K"]) == 0
    assert "--save-restore-rs" in calls[0][1]


def test_the_stream_promotes_rev0_and_builds_once_from_a_zip(folders, tmp_path, monkeypatch):
    data, library, calls = folders
    library.mkdir()
    (library / "FireRed.sav").write_bytes(b"\0")
    rom = b"retail-ruby-rev0" * 16
    monkeypatch.setitem(swap.ROMS, hashlib.sha1(rom).hexdigest(), ("ruby", 0))
    with zipfile.ZipFile(tmp_path / "r.zip", "w") as archive:
        archive.writestr("readme.txt", "x")
        archive.writestr("ruby.gba", rom)
    applied = []
    monkeypatch.setitem(__import__("sys").modules, "bps", types.SimpleNamespace(
        apply=lambda source, patch: applied.append(len(patch)) or (b"rev2" if len(applied) == 1 else b"built")))
    import pokeldn.panel
    monkeypatch.setattr(pokeldn.panel, "show", lambda *a, **k: None)
    for _ in range(2):
        assert swap.main(["--step", "stream", "--rom", str(tmp_path / "r.zip"), "--keys", "K", "--agree"]) == 0
    assert len(applied) == 2  # rev0->rev2 then rev2->switch, cached on second call
    argv = calls[0][1]
    assert argv[argv.index("--rom-base") + 1] == "none"
    assert argv[argv.index("--rom-transfer") + 1] == str(data / swap.build_name("ruby", "BPRE"))
    assert (data / swap.build_name("ruby", "BPRE")).read_bytes() == b"built"
    assert argv[-4:] == ["--block-repeat", "1", "--inter-block-gap-frames", "8"]
