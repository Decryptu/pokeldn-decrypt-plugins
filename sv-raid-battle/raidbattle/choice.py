"""The moves the stations the host keeps for itself use: its own Pokemon, the two partners and the boss. Each
possible round is played on a copy of the battle by the exact rules, with other random numbers: a round they
refuse is left out, a player takes the move that costs the boss the most HP, the boss draws one of its moves."""
import copy
import random
import struct

from raidbattle import rng, rounds
from raidbattle.battlers import SLOT
from raidbattle.rounds import BOSS, MOVES, POSITION
from raidbattle.server import Unsupported

BATTLER = {s: b for b, s in SLOT.items()}
NEXT = {1: 3, 3: 4, 4: 5, 5: 1}
ALL = 10                            # the aim of a move on everyone or on a side (docs/sv_raid.md, Actions)
SELF = ("self", "adjacentAllyOrSelf")
WIDE = ("all", "allySide", "allyTeam", "allies", "foeSide")
STATUS_WEIGHT = 0.5                 # the boss's draw: a status move against a damaging one
WORST = -1e9


def aim(actor, number, foe):
    """-> the position a command of `actor`'s move `number` against `foe` names."""
    target = MOVES[number]["target"]
    if target in SELF:
        return POSITION[actor]
    if target in WIDE:
        return ALL
    if target == "adjacentAlly" and actor != BOSS:
        return POSITION[NEXT[actor]]
    return POSITION[foe]


def usable(battle, b):
    """-> the moves battler `b` may choose now."""
    x = battle.b[b]
    if b in battle.locked:                                  # Outrage and kin
        return [battle.locked[b][0]]
    if b in battle.charging:
        return [battle.charging[b][0]]
    moves = [m for m, pp in zip(x.moves, x.pp) if m and pp and MOVES.get(m)]
    marks = battle.marks[b] if b in battle.marks else {}
    if x.item in (220, 287, 297) and battle.chosen.get(b) in moves:                 # a Choice item
        moves = [battle.chosen[b]]
    if 13 in marks:                                         # Disable
        moves = [m for m in moves if m not in marks[13]]
    if 11 in marks or x.item == 640:                        # Taunt, an Assault Vest
        moves = [m for m in moves if MOVES[m]["category"] != "Status"]
    return moves


def played(battle, slot, move, boss_move, draws):
    """The round these two moves make -> (HP the boss lost, HP the player lost), or None when the exact rules refuse it."""
    b = BATTLER[slot]
    body = bytearray(0xE8)
    body[0], body[0x19], body[0x20] = 6, slot, 2 if boss_move else 1
    struct.pack_into("<QQ", body, 0x28, 1 | aim(b, move, BOSS) << 4 | move << 8, b)
    if boss_move:
        struct.pack_into("<QQ", body, 0x38, 1 | aim(BOSS, boss_move, b) << 4 | boss_move << 8, BOSS)
    trial = copy.deepcopy(battle)
    trial.lenient, trial.rng = False, rng.Random(draws.getrandbits(64))
    try:
        rounds.build(trial, slot, bytes(body))
    except (Unsupported, ArithmeticError, LookupError, TypeError, ValueError, AttributeError):
        return None
    return battle.hp[BOSS] - trial.hp[BOSS], battle.hp[b] - trial.hp[b]


def choose(battle, slot, draws=random):
    """-> (move, position, the boss's move, its position) for the round of the player at `slot`."""
    b = BATTLER[slot]
    foes = usable(battle, BOSS) or [m for m in battle.b[BOSS].moves if m][:1]
    weight = {m: STATUS_WEIGHT if MOVES.get(m, {}).get("category") == "Status" else 1.0 for m in foes}
    order = sorted(dict.fromkeys(foes), key=lambda m: draws.random() ** (1 / weight[m]), reverse=True)
    mine = usable(battle, b) or [m for m in battle.b[b].moves if m][:1]
    for boss_move in order:
        best = None
        for move in dict.fromkeys(mine):
            shown = played(battle, slot, move, boss_move, draws)
            if shown is None:
                continue
            score = shown[0] if shown[0] > 0 else -1 if MOVES[move]["category"] == "Status" else -2
            if battle.hp[b] and shown[1] >= battle.hp[b] and "selfdestruct" in MOVES[move]["callbacks"]:
                score = WORST                               # not at the price of its own faint
            if best is None or score > best[0]:
                best = (score, move)
        if best is not None:
            return best[1], aim(b, best[1], BOSS), boss_move, aim(BOSS, boss_move, b)
    return mine[0], aim(b, mine[0], BOSS), order[0], aim(BOSS, order[0], b)
