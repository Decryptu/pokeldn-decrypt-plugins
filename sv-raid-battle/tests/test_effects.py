"""Battles built around one rule each (a move, an ability, an item, a side effect at the turn's end) and random raids, equal to
the oracle's byte for byte: the start body and every round's body are kept as digests. Records and commands carry their bytes with
trailing zero bytes trimmed; a number in place of a command is the slot whose fainted Pokemon comes back."""
import hashlib
import json
from pathlib import Path
import sys

import pytest

from conftest import POKELDN
sys.path.insert(0, POKELDN)
from raidbattle import battlers, rounds, start  # noqa: E402

CASES = json.loads((Path(__file__).parent / "data" / "effects.json").read_text())
BOOTSTRAP, PARTNER, COMMAND = 2720, 344, 0xE8


def unpack(h, n):
    raw = bytes.fromhex(h)
    return raw + bytes(n - len(raw))


def digest(body):
    return hashlib.sha256(bytes(body)).hexdigest()


@pytest.mark.parametrize("index", range(len(CASES)))
def test_a_battle_equals_the_oracle(index):
    case = CASES[index]
    battle = battlers.battle(unpack(case["bootstrap"], BOOTSTRAP), [unpack(p, PARTNER) for p in case["partners"]])
    assert digest(start.body(battle.b, None, battle)) == case["start"]
    for n, (what, want) in enumerate(case["rounds"], 1):
        if isinstance(what, int):
            got = rounds.revive(battle, what)
        else:
            command = unpack(what, COMMAND)
            got, _ = rounds.build(battle, command[0x19], command)
        assert digest(got) == want, f"round {n}"


def test_a_rule_nothing_builds_fails_its_move_and_the_battle_goes_on(monkeypatch):
    """The exact round refuses; served, the refusing action says "But it failed!" and the next round is played."""
    from raidbattle import lenient, queue
    from raidbattle.server import Unsupported
    case = next(c for c in CASES if len([r for r in c["rounds"] if isinstance(r[0], str)]) == len(c["rounds"]) >= 2)
    battle = battlers.battle(unpack(case["bootstrap"], BOOTSTRAP), [unpack(p, PARTNER) for p in case["partners"]])
    start.body(battle.b, None, battle)
    first, second = (unpack(what, COMMAND) for what, _ in case["rounds"][:2])
    player = next(a for a, _, _ in rounds.actions(first) if a != battlers.BOSS)
    real = rounds.use

    def use(battle, actor, number, position):
        if actor == player:
            raise Unsupported("a rule nothing builds")
        return real(battle, actor, number, position)
    monkeypatch.setattr(rounds, "use", use)
    body, _ = lenient.served(rounds.build, battle, first[0x19], first)
    size = int.from_bytes(body[0x238:0x23C], "little")
    said = [args[:2] for code, args in queue.decode(body[0x23C:0x23C + size]) if code == 0xCA]
    assert (player, 567) in said
    assert battle.notes and "a rule nothing builds" in battle.notes[-1]
    monkeypatch.setattr(rounds, "use", real)
    assert not battle.lenient and len(lenient.served(rounds.build, battle, second[0x19], second)[0]) == len(body)
