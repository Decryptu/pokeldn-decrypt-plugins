"""The moves the host's own Pokemon, the partners and the boss use in a served battle."""
import json
import os
import random
import sys

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
POKELDN = os.environ.get("POKELDN_ROOT") or os.path.join(HERE, "..", "..", "..", "pokeldn")
if not os.path.isdir(os.path.join(POKELDN, "pokeldn")):
    pytest.skip("needs a pokeldn checkout", allow_module_level=True)
sys.path.insert(0, POKELDN)
from raidbattle import choice, rounds  # noqa: E402
from raidbattle.server import Server  # noqa: E402

CASES = json.loads(open(os.path.join(HERE, "data", "battles.json")).read())


def server(case):
    return Server(bytes.fromhex(case["bootstrap"]), [bytes.fromhex(p) for p in case["partners"]])


def test_a_choice_is_one_of_the_moves_and_leaves_the_battle_as_it_was():
    for case in CASES[:6]:
        s = server(case)
        before = (dict(s.battle.hp), s.battle.rng.count, s.battle.turns)
        for slot in (0, 3, 4):
            move, position, boss_move, boss_position = s.choose(slot)
            assert move in s.battle.b[choice.BATTLER[slot]].moves
            assert boss_move in s.battle.b[rounds.BOSS].moves
            assert position in range(11) and boss_position in range(11)
        assert (dict(s.battle.hp), s.battle.rng.count, s.battle.turns) == before


def test_a_choice_follows_the_marks_on_the_battler():
    s = server(CASES[0])
    b = s.battle.b[1]
    moves = [m for m in b.moves if m]
    s.battle.locked[1] = [moves[-1], 2, 1]
    assert choice.usable(s.battle, 1) == [moves[-1]]
    del s.battle.locked[1]
    b.pp = [0] + list(b.pp[1:])
    assert moves[0] not in choice.usable(s.battle, 1)


def test_the_aim_of_a_move():
    named = {m["name"]: int(n) for n, m in rounds.MOVES.items()} if isinstance(next(iter(rounds.MOVES)), str) else \
        {m["name"]: n for n, m in rounds.MOVES.items() if m}
    assert choice.aim(1, named["Tackle"], rounds.BOSS) == rounds.POSITION[rounds.BOSS]
    assert choice.aim(rounds.BOSS, named["Tackle"], 3) == rounds.POSITION[3]
    assert choice.aim(3, named["Swords Dance"], rounds.BOSS) == rounds.POSITION[3]
    assert choice.aim(4, named["Reflect"], rounds.BOSS) == choice.ALL


def test_the_same_battle_draws_the_same_choices():
    case = CASES[0]
    assert [server(case).choose(0) for _ in range(2)] == [server(case).choose(0)] * 2
    assert isinstance(server(case).draws, random.Random)
