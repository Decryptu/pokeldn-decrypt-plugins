"""Abilities that stop, absorb or turn back a move, from Showdown's public rules (abilities.ts), in the queues
pokeldn docs/sv_raid.md gives (Abilities that answer a move)."""
from raidbattle import queue, rounds
from raidbattle.server import Unsupported

BOSS, POSITION, message = rounds.BOSS, rounds.POSITION, rounds.message
MAGIC_BOUNCE, GOOD_AS_GOLD, OVERCOAT, SOUNDPROOF, BULLETPROOF, WIND_RIDER, OWN_TEMPO = 156, 283, 142, 43, 171, 274, 20
FLASH_FIRE = 18
HEALS = {10: "Electric", 11: "Water", 87: "Water", 297: "Ground"}      # Volt and Water Absorb, Dry Skin, Earth Eater
RAISES = {78: ("Electric", 5, 1), 31: ("Electric", 3, 1), 114: ("Water", 3, 1), 157: ("Grass", 1, 1),
          273: ("Fire", 2, 2)}                              # Motor Drive, Lightning Rod, Storm Drain, Sap Sipper, Well-Baked Body
ANSWERS = frozenset({*HEALS, *RAISES, FLASH_FIRE, GOOD_AS_GOLD, OVERCOAT, SOUNDPROOF, BULLETPROOF, WIND_RIDER, MAGIC_BOUNCE,
                     OWN_TEMPO, 12, 165, 240, 126, 86, 128, 172, 29, 73, 230, 51, 52, 145})
P, S, B, F = rounds.PAR, rounds.SLP, rounds.BRN, rounds.FRZ
STATUS_BLOCKS = {7: {P}, 15: {S}, 72: {S}, 175: {S}, 17: {rounds.PSN}, 257: {rounds.PSN}, 41: {B}, 199: {B}, 270: {B}, 40: {F},
                 213: {P, S, B, F, rounds.PSN}, 272: {P, S, B, F, rounds.PSN}}
SAME = {S: 106, P: 95, B: 90, rounds.PSN: 84}               # a status move on a target that has that status
GUARDED = {1: 69, 2: 70, 6: 71}                             # Hyper Cutter, Big Pecks, Keen Eye


def activation(b, body):
    """What an ability does, between its 0x25, 0xc7 and its 0xc8."""
    return queue.encode(0x25, (b,)) + queue.encode(0xC7, (b, 0)) + body + queue.encode(0xC8, (b,))


def refused(battle, actor, number, position, move, why):
    from raidbattle.moves import failed
    if move["name"] == "Toxic" and "Poison" in battle.defending(actor):       # a Poison type's sure Toxic keeps its mark around it
        why = queue.encode(0x13, (actor, 29, 0, 10, actor)) + why + queue.encode(0x15, (actor, 29))
    from raidbattle.attacks import released
    battle.at_once += released(battle, actor, move)         # a charged move's user is out first
    return failed(battle, actor, number, position, move, why, 0)


def shielded(battle, target, actor, name):
    """Oblivious (all but Disable, Encore) or an Aroma Veil on its side against Attract, Taunt, Torment, Disable and Encore: the
    0x25 group of the ability that stops it, or None."""
    if ignored(battle, actor, target):
        return None
    if battle.b[target].ability == 12 and name in ("Attract", "Taunt"):
        return activation(target, message(target, 72, target)) + (queue.encode(0x52, (actor, 2)) if name == "Taunt" else b"")
    veil = next((i for i in sorted(battle.b) if battle.b[i].ability == 165 and battle.hp[i] and (i == BOSS) == (target == BOSS)), None)
    return activation(veil, message(veil, 372, target)) if veil else None


def ignored(battle, actor, target=None):
    """Mold Breaker and kin; Mycelium Might for the status move it is using. An Ability Shield holds against them."""
    if target is not None and battle.b[target].item == 1881:
        return False
    a = battle.b[actor].ability
    return a in rounds.MOLD_BREAKERS or battle.piercing == actor or a == rounds.MYCELIUM_MIGHT and battle.musing == actor


def answers(battle, actor, target, number, position, move):
    """The queue of a move the target's ability answers in place of being hit, or None: 0x52 (A, 2) after most."""
    if battle.terrain == "Psychic" and (actor == BOSS) != (target == BOSS) and rounds.priority(battle, actor, number) > 0 and \
            battle.grounded(target):
        return refused(battle, actor, number, position, move, message(target, 439, target))
    from raidbattle import items
    if actor != target and "powder" in move["flags"] and items.held(battle, target) == 650:      # Safety Goggles
        return refused(battle, actor, number, position, move, message(target, 377, target, 650, number) + queue.encode(0x52, (actor, 2)))
    if actor == target:
        return None
    x, flags, status = battle.b[target], move["flags"], move["category"] == "Status"
    a, kind = 0 if ignored(battle, actor, target) else x.ability, move["type"]
    if a == MAGIC_BOUNCE and "reflectable" in flags and status:
        return bounced(battle, actor, target, number, position, move)
    if status and move.get("status") in ("psn", "tox") and not ignored(battle, actor):      # an ally's Pastel Veil, before the accuracy
        veil = next((b for b in sorted(battle.b) if b != target and battle.b[b].ability == 257 and battle.hp[b] and
                     (b == BOSS) == (target == BOSS)), None)
        if veil:
            return refused(battle, actor, number, position, move, activation(veil, message(veil, 72, target)))
    body, tail = None, queue.encode(0x52, (actor, 2))
    if HEALS.get(a) == kind:
        body = message(target, 72, target)
        if battle.hp[target] < battle.full[target]:
            from raidbattle.moves import heal
            if target in battle.healblock:
                raise Unsupported("an absorbing ability under Heal Block")
            body = heal(battle, target, max(1, x.stats[0] // 4), message(target, 130, target))
    elif a in RAISES and RAISES[a][0] == kind or a == WIND_RIDER and "wind" in flags:
        _, stat, n = RAISES.get(a, ("", 1, 1))
        n = min(n, 6 - battle.stages[target][stat])
        body = message(target, 72, target)
        if n:
            battle.stages[target][stat] += n
            body = queue.encode(0x0C, (target, stat, n)) + queue.encode(0x92, (target, stat, n, 0))
            body += message(target, rounds.RAISE_TEXT[n] + stat, target)
    elif a == FLASH_FIRE and kind == "Fire":
        body = message(target, 72, target)
        if target not in battle.fired:
            battle.fired.add(target)
            body = message(target, 142, target) + queue.encode(0x1E, (target, 13)) + queue.encode(0x7D, (13, target, 0, 0))
    elif a == GOOD_AS_GOLD and status or a == OVERCOAT and "powder" in flags or a == SOUNDPROOF and "sound" in flags:
        body = message(target, 72, target)
    elif a == BULLETPROOF and "bullet" in flags:
        body, tail = message(target, 72, target), b""
    if body is not None:
        return refused(battle, actor, number, position, move, activation(target, body) + tail)
    if status and "powder" in flags and "Grass" in battle.defending(target):
        return refused(battle, actor, number, position, move, message(actor, 72, target))
    if status and battle.b[actor].ability == rounds.PRANKSTER and "Dark" in battle.defending(target) and \
            (actor == BOSS) != (target == BOSS) and not unraised(battle):
        return refused(battle, actor, number, position, move, message(actor, 72, target))
    return None


def unraised(battle):
    """Whether a raid action's move goes through to a Dark type: the priority read is the boss's own move's, 0 once that
    move ran this round with none; before it ran, or past a move with some, Prankster counts as having raised it."""
    own = next((e.move for e in battle.entries if e.actor == BOSS and e.kind == e.MOVE and e.done), None) if battle.scripted else None
    return own is not None and rounds.priority(battle, BOSS, own) <= 0


def i0(rows):
    return next(i for i, (c, _) in enumerate(rows) if c == 0x7B)


def bounced(battle, actor, target, number, position, move):
    """Magic Bounce: the move is refused, 0x52 (A, 2), then its target uses it on its user: message 247, the record on,
    0x5c (T, move)."""
    if battle.bouncing:
        return None
    first = refused(battle, actor, number, position, move, queue.encode(0x52, (actor, 2)))
    known = rounds.pp(battle, 0x08, target, number)         # its new user has it in its own moveset
    battle.bouncing = True
    try:
        back = queue.decode(rounds.status_use(battle, target, number, POSITION[actor]))
    finally:
        battle.bouncing = False
    i = next((i for i, (c, _) in enumerate(back) if c == 0x7B), -1) + 1
    if not i:                                               # a move raids refuse: only its message
        back, known = [(c, a) for c, a in back if c in (0xCA, 0xCB)], b""
    j = next((i for i, (c, _) in enumerate(back) if c == 0x7C), None)
    if not i:
        j = len(back) - 1
    elif j is None:                                           # turned back, it fails: only its message
        j = next(i for i, (c, _) in enumerate(back) if i >= i0(back) and c in (0x08, 0x52)) - 1
        j += back[j + 1][0] == 0x52 and back[j + 1][1][1] in (1, 2, 3)   # and the mark of a move an ability or a type stopped
        known = b""
    q = activation(target, message(target, 247, target, number))
    if number in rounds.HANDLER_MOVES:                      # its handler is registered for its new user
        q += queue.encode(0x5A, (target, number, battle.speed(target, raw=True)))
    q += b"".join(queue.encode(c, a) for c, a in back[i:j + 1]) + known
    return first[:-7] + q + queue.encode(0x5C, (target, number)) + queue.encode(0x1E, (actor, 0))


def sweet_veil(battle, target):
    """The holder of the Sweet Veil that keeps `target` awake: itself first, else an ally."""
    return next((i for i in sorted(battle.b, key=lambda i: i != target) if battle.b[i].ability == 175 and battle.hp[i] and
                 (i == BOSS) == (target == BOSS)), None)


def status_stop(battle, actor, target, cond):
    """What stops a status move's major status on a target its types allow: its body, or None. A status it already has,
    its ability, Safeguard (269), Misty or Electric Terrain (386, 380 inside the mark 17 or 16)."""
    if battle.status.get(target):
        return message(actor, SAME[cond], target) if battle.status[target][0] == cond and cond in SAME else \
            queue.encode(0xCA, (actor, 567, rounds.END) + (0,) * 7)
    sweet = sweet_veil(battle, target) if cond == S else None
    if sweet and not ignored(battle, actor):                # Sweet Veil: message 373 from its holder
        return activation(sweet, message(sweet, 373, target))
    if not ignored(battle, actor, target) and guards(battle, target, cond):
        veil = veiled(battle, target)                       # message 371 from its holder
        return activation(veil, message(veil, 371, target)) if veil else activation(target, message(target, 72, target))
    return fields(battle, actor, target, cond)


def fields(battle, actor, target, cond=None):
    """Safeguard and the terrains against a status (or, with no `cond`, confusion)."""
    if rounds.SAFEGUARD in battle.sides[int(target == BOSS)] and (actor == BOSS) != (target == BOSS) and \
            battle.b[actor].ability != 151:
        return message(target, 269, target)
    t = battle.terrain
    if (t == "Misty" or t == "Electric" and cond == rounds.SLP) and battle.grounded(target):
        n, words = (17, 386) if t == "Misty" else (16, 380)
        return queue.encode(0x1E, (target, n)) + queue.encode(0x7D, (n, target, 0, 0)) + queue.encode(0x1F, (target, n)) + \
            message(0, words, target)
    return None


def veiled(battle, b):
    """The battler whose Flower Veil covers `b`, a Grass type on its side; else None."""
    if "Grass" in battle.defending(b):
        return next((i for i in sorted(battle.b) if battle.b[i].ability == 166 and battle.hp[i] and (i == BOSS) == (b == BOSS)), None)
    return None


def flash(battle, actor, target, cond=None):
    """What a terrain shows as it stops a secondary's status: 0x1e and 0x7d; Safeguard shows nothing."""
    out = queue.decode(fields(battle, actor, target, cond))
    return b"".join(queue.encode(c, a) for c, a in out[:2]) if out[0][0] == 0x1E else b""


def held_off(battle, actor, target):
    """Whether the target's Good as Gold is at work against this user."""
    return battle.b[target].ability == GOOD_AS_GOLD and not ignored(battle, actor, target)


def golden(battle, actor, target, number, position, move):
    """Good as Gold refuses an ally's status move too."""
    from raidbattle import traits
    return refused(battle, actor, number, position, move,
                   traits.activation(target, rounds.message(target, 72, target)) + queue.encode(0x52, (actor, 2)))


def guards(battle, target, cond):
    """Whether the target's ability keeps a major status off."""
    a = battle.b[target].ability
    if a == 197 and battle.b[target].form < 7 and not battle.b[target].transformed:       # Shields Down, in its Meteor form
        return True
    if veiled(battle, target) or a == 102 and "sun" in battle.sky:                    # Leaf Guard
        return True
    return cond in STATUS_BLOCKS.get(a, ())


def shifted(battle, b, boosts):
    """Contrary turns stat changes round, Simple doubles them."""
    n = {126: -1, 86: 2}.get(battle.b[b].ability, 1)
    return {k: d * n for k, d in boosts.items()}


def stuck(battle, actor, b, boosts):
    """The messages of a stat move none of whose changes can happen: 52 + stat at +6, 59 + stat at -6; else None."""
    q = b""
    turned = shifted(battle, b, boosts)
    for k, _ in rounds.ordered(boosts):
        stat, up = rounds.STATS[k], turned[k] > 0
        if battle.stages[b][stat] != (6 if up else -6):
            return None
        q += message(actor, (52 if up else 59) + stat, b)
    return q


def stat_stop(battle, actor, target, boosts):
    """What keeps a foe's status move from lowering anything: Mist (270), Clear Body (68), the guard of the one stat."""
    if 3 in battle.sides[int(target == BOSS)] and battle.b[actor].ability != 151:
        return message(target, 270, target)
    from raidbattle import items
    if items.held(battle, target) == 1882:                  # Clear Amulet
        return message(target, 1016, target, 1882)
    if ignored(battle, actor, target):
        return None
    a = battle.b[target].ability
    if a in rounds.CLEAR_BODIES:
        return activation(target, message(target, 68, target))
    if a in rounds.STAT_GUARD and all(rounds.STATS[k] == rounds.STAT_GUARD[a] for k in boosts):
        return activation(target, message(target, GUARDED[rounds.STAT_GUARD[a]], target))
    veil = veiled(battle, target)
    if veil and any(d < 0 for d in boosts.values()):
        return activation(veil, message(veil, 371, target))
    return None
