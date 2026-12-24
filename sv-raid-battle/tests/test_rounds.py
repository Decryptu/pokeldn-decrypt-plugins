"""A battle's first round, built from its command, against those an oracle server sent: equal or
refused, never different. The cases are battles whose start body the plugin builds; records carry
their bytes with trailing zero bytes trimmed."""
import json
import sys
from pathlib import Path

from conftest import POKELDN
sys.path.insert(0, POKELDN)
from raidbattle import battlers, rounds  # noqa: E402
from raidbattle.server import Unsupported  # noqa: E402

CASES = json.loads((Path(__file__).parent / "data" / "first_rounds.json").read_text())


def unpack(h, n=None):
    raw = bytes.fromhex(h)
    return raw + bytes((n or len(raw)) - len(raw))


def test_first_rounds_are_equal_or_refused():
    equal = 0
    for case in CASES:
        n = case["sizes"]
        battle = battlers.battle(unpack(case["bootstrap"], n["bootstrap"]), [unpack(p, n["partner"]) for p in case["partners"]])
        command = unpack(case["command"], rounds.COMMAND)
        try:
            got, _ = rounds.build(battle, command[0x19], command)
        except Unsupported:
            continue
        assert got == unpack(case["round"], rounds.BODY), case["file"]
        equal += 1
    assert equal >= 272


RUNS = json.loads((Path(__file__).parent / "data" / "round_runs.json").read_text())


def test_round_runs_in_sand_are_equal():
    """Battles under a sandstorm, Sand Stream's or Sand Spit's, each round built in order from the
    console's commands up to the first the plugin refused when the fixture was made."""
    for case in RUNS:
        n = case["sizes"]
        battle = battlers.battle(unpack(case["bootstrap"], n["bootstrap"]), [unpack(p, n["partner"]) for p in case["partners"]])
        for c, want in zip(case["commands"], case["rounds"]):
            command = unpack(c, rounds.COMMAND)
            got, _ = rounds.build(battle, command[0x19], command)
            assert got == unpack(want, rounds.BODY), case["file"]
        assert "sand" in battle.field, case["file"]


TIES = json.loads((Path(__file__).parent / "data" / "tie_runs.json").read_text())


def test_round_runs_with_speed_ties_are_equal():
    """Oracle battles with two battlers at one Speed: the battle start's sort, the action sorts, the
    round's and the turn's end sorts drawn and ordered as the oracle did, each round built in order up to
    the first the plugin refused when the fixture was made (pokeldn docs/sv_raid.md, Speed ties)."""
    for case in TIES:
        n = case["sizes"]
        battle = battlers.battle(unpack(case["bootstrap"], n["bootstrap"]), [unpack(p, n["partner"]) for p in case["partners"]])
        for c, want in zip(case["commands"], case["rounds"]):
            command = unpack(c, rounds.COMMAND)
            got, _ = rounds.build(battle, command[0x19], command)
            assert got == unpack(want, rounds.BODY), case["file"]
    assert sum(len(c["rounds"]) for c in TIES) >= 130


RAIDS = json.loads((Path(__file__).parent / "data" / "raid_runs.json").read_text())


def test_round_runs_with_raid_actions_are_equal():
    """Oracle battles whose rounds hold the boss's raid actions (a raid action round, or a raid action an
    HP trigger adds inside a round) or knockouts, each round built in order: a command's round from the
    command, a raid action round from the actions the oracle queued, a revive (message 0x23) for its slot."""
    for case in RAIDS:
        n = case["sizes"]
        battle = battlers.battle(unpack(case["bootstrap"], n["bootstrap"]), [unpack(p, n["partner"]) for p in case["partners"]])
        for item in case["rounds"]:
            if "revive" in item:
                got = rounds.revive(battle, item["revive"])
            elif "raid" in item:
                got, _ = rounds.raid_round(battle, [tuple(w) for w in item["raid"]])
            else:
                command = unpack(item["command"], rounds.COMMAND)
                got, _ = rounds.build(battle, command[0x19], command)
            assert got == unpack(item["round"], rounds.BODY), case["file"]
    assert sum(1 for c in RAIDS for r in c["rounds"] if "raid" in r) >= 1
    assert sum(1 for c in RAIDS for r in c["rounds"] if "revive" in r) >= 10


def test_a_command_with_no_body_builds_an_empty_round():
    """A shield raised over an open menu: the console closes it and answers with a bare header. The round has no action and
    does not count towards the turn's end."""
    from raidbattle import queue
    case = CASES[0]
    battle = battlers.battle(unpack(case["bootstrap"], case["sizes"]["bootstrap"]),
                             [unpack(p, case["sizes"]["partner"]) for p in case["partners"]])
    bare = bytes([6]) + bytes(0x1F)
    turns = battle.turns
    got, _ = rounds.build(battle, 0, bare)
    assert len(got) == rounds.BODY and battle.turns == turns and not any(got[0x230:0x235])
    size = int.from_bytes(got[0x238:0x23C], "little")
    codes = [code for code, _ in queue.decode(got[0x23C:0x23C + size])]
    assert 0x75 not in codes and 0xC9 not in codes
