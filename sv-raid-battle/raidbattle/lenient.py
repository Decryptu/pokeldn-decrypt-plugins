"""How a served battle goes on past a rule nothing here builds. The exact rules always run first. When they
refuse, the round is built once more from the same state in a lenient battle: the action that refused fails
with the game's own "But it failed!", and a part of the turn's end that refuses is left out. The checks
(tests, tools) call the exact rules themselves, so a refusal still shows there."""
import copy

from raidbattle import queue
from raidbattle.server import Unsupported

TRIES = 24


def _back(battle, kept, notes):
    """The battle as it was in `kept`, which stays usable."""
    battle.__dict__.clear()
    battle.__dict__.update(copy.deepcopy(kept))
    battle.notes = notes


def soft(battle, part, *args):
    """`part(battle, *args)`, one piece of a round; nothing when it refuses in a lenient battle."""
    if not battle.lenient:
        return part(battle, *args)
    kept, notes = copy.deepcopy(battle.__dict__), battle.notes
    try:
        return part(battle, *args)
    except Exception as why:                                # a crash here must not end a battle being played either
        _back(battle, kept, notes)
        notes.append(f"{getattr(part, '__name__', 'part')}: {why!r}")
        return b""


def opened(bootstrap, partners):
    """The battle at its start; when its exact opening refuses, once more with the events that refuse left out."""
    from raidbattle import battlers
    try:
        return battlers.battle(bootstrap, partners)
    except Exception as why:
        battle = battlers.battle(bootstrap, partners, lenient=True)
        battle.notes.append(f"start: {why!r}")
        return battle


def unbuilt(battle, e):
    """The queue of an action left out: a move fails with message 567, anything else does nothing."""
    from raidbattle.rounds import END
    if not e.moving():
        return b""
    battle.moved.add(e.actor)
    for held in (battle.locked, battle.charging):
        if e.actor in held:
            held.pop(e.actor) if isinstance(held, dict) else held.discard(e.actor)
    q = queue.encode(0xCA, (e.actor, 567, e.actor, END) + (0,) * 6) + queue.encode(0x52, (e.actor, 0))
    return q + queue.encode(0x5B, (e.actor, e.move)) * 2 + queue.encode(0x1E, (e.actor, 0))


def served(part, battle, *args):
    """`part(battle, *args)` (rounds.build, raid_round or revive) for a battle being played."""
    kept, notes, refused = copy.deepcopy(battle.__dict__), battle.notes, set()
    for _ in range(TRIES):
        try:
            out = part(battle, *args)
            battle.lenient, battle.refused = False, set()
            return out
        except Exception as why:
            at, again = battle.running, battle.lenient
            notes.append(f"{part.__name__}: {why!r}")
            _back(battle, kept, notes)
            if again and at is None:                        # outside every action, twice
                break
            battle.lenient, battle.running = True, None
            refused |= set() if at is None else {at}
            battle.refused = refused
    raise Unsupported(notes[-1])
