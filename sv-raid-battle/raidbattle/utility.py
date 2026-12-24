"""Moves that change a battler's type, copy it, call another move, or act on what a battler holds in its
moveset (Showdown moves.ts), in the queues pokeldn docs/sv_raid.md gives (Moves of their own)."""
from raidbattle import queue, rounds
from raidbattle import abilities
from raidbattle.moves import (reached, willing, aimed, blocked, condition, denied, failed, half_up, heal, lift, misses, mates, on,
                              quiet_boosts, side, text, worked, closing, opening)
from raidbattle.attacks import cleared, retyped
from raidbattle.server import Unsupported

BOSS, POSITION, STATS, TYPES, MOVES = rounds.BOSS, rounds.POSITION, rounds.STATS, rounds.TYPES, rounds.MOVES
message = rounds.message
ATTRACT, TORMENT, ENCORE, TAR = 7, 12, 23, 42
AURORA_VEIL = 17
SOURCE_VALUE = {b: b << 3 | 3 for b in (1, 2, 3, 4, 5)}     # a condition held by another battler: 1 is 11, 2 is 19


def foe(battle, actor, position, name):
    target = aimed(battle, actor, position)
    if target is None or side(target) == side(actor):
        raise Unsupported(f"{name} on that target")
    return target


def nope(battle, actor, number, position, move, head=b"", landed=1):
    """A move that ran and did nothing: message 567."""
    return failed(battle, actor, number, position, move, text(actor, 567), landed, head)


# --- types -------------------------------------------------------------------------------------


@on("Soak", "Magic Powder", "Forest's Curse")
def retype(battle, actor, number, position, move):
    """A foe's type changed: 0x1a and message 288 (T, type), or a Grass type added: 0x1b (T, 11, A) and 289."""
    target = foe(battle, actor, position, move["name"])
    stop = blocked(battle, actor, target, number, position, move) or misses(battle, actor, target, number, position, move)
    if stop:
        return stop
    if battle.tera_of(target):                              # a Terastallized Pokemon keeps its type
        return nope(battle, actor, number, position, move)
    if move["name"] == "Forest's Curse":
        if "Grass" in battle.types[target]:
            return nope(battle, actor, number, position, move)
        battle.old_types.setdefault(target, list(battle.types[target]))
        battle.types[target] = battle.types[target] + ["Grass"]
        battle.grown.add(target)
        q = queue.encode(0x1B, (target, TYPES.index("Grass"), actor)) + message(target if actor == BOSS else actor, 289, target, TYPES.index("Grass"))
        return worked(battle, actor, number, position, move, q, position, 0)
    kind = "Water" if move["name"] == "Soak" else "Psychic"
    if battle.types[target] == [kind]:                      # written all the same, then it failed
        return failed(battle, actor, number, position, move, retyped(battle, target, [kind, kind]) + text(actor, 567))
    q = retyped(battle, target, [kind, kind]) + message(target if actor == BOSS else actor, 288, target, TYPES.index(kind))
    return worked(battle, actor, number, position, move, q, position, 0)


@on("Conversion", "Conversion 2")
def conversion(battle, actor, number, position, move):
    """The user takes its first move's type, or a random one that resists the target's last move."""
    if battle.tera_of(actor) and move["name"] == "Conversion":
        return nope(battle, actor, number, position, move)
    if move["name"] == "Conversion":
        kind = MOVES[battle.b[actor].moves[0]]["type"]
        if kind in battle.types[actor]:
            return nope(battle, actor, number, position, move)
        where, cls = POSITION[actor], 7
    else:
        from raidbattle.typechart import multiplier
        last = battle.last_move.get(rounds.BATTLER_AT.get(position))
        if not last:
            return nope(battle, actor, number, position, move)
        kinds = [t for t in TYPES[:18] if t not in battle.types[actor] and multiplier(MOVES[last]["type"], t) < 1]
        if not kinds:
            return nope(battle, actor, number, position, move)
        kind, where, cls = kinds[battle.rng.below(len(kinds))], position, 0
        if battle.tera_of(actor):                           # its new type is drawn all the same
            return nope(battle, actor, number, position, move)
    q = retyped(battle, actor, [kind, kind]) + message(actor, 288, actor, TYPES.index(kind))
    return worked(battle, actor, number, position, move, q, where, cls)


@on("Reflect Type")
def reflect_type(battle, actor, number, position, move):
    """The target's types, a raid boss's Tera type: 0x1a and message 348."""
    target = foe(battle, actor, position, move["name"])
    if actor == BOSS or battle.tera_of(actor):
        return nope(battle, actor, number, position, move)
    if target != BOSS:
        raise Unsupported("Reflect Type on a player")
    same = battle.types[actor] == battle.defending(target)
    q = retyped(battle, actor, (battle.defending(target) * 2)[:2])
    if same:
        return failed(battle, actor, number, position, move, q + text(actor, 567))
    q += message(actor, 348, actor, target)
    return worked(battle, actor, number, position, move, q, position, 0)


# --- a battler's whole self -----------------------------------------------------------------------


def become(battle, actor, target):
    """`actor` turned into `target`, by Transform or Imposter (Showdown transformInto)."""
    x, y = battle.b[actor], battle.b[target]
    battle.origin[actor] = (x.species, x.form, x.stats, x.moves, x.pp, x.own, x.gender)
    battle.old_types.setdefault(actor, list(battle.types[actor]))
    x.species, x.form, x.ability, x.gender, x.transformed = y.species, y.form, y.own, y.gender, target
    x.stats, x.moves, x.pp = x.stats[:1] + tuple(y.stats[1:]), tuple(y.moves), [5 if m else 0 for m in y.moves]
    battle.types[actor], battle.stages[actor] = list(battle.types[target]), list(battle.stages[target])
    for marks in (battle.focused, battle.grown):            # and Focus Energy
        (marks.add if target in marks else marks.discard)(actor)
    if target in battle.cheered:
        battle.cheered[actor] = battle.cheered[target]
    battle.stockpile[actor], battle.stocked[actor] = battle.stockpile[target], list(battle.stocked[target])     # its stockpile too


@on("Transform")
def transform(battle, actor, number, position, move):
    """The target copied (Showdown transformInto): its species, stats but HP, stages, types, ability and moves at 5 PP."""
    target = foe(battle, actor, position, move["name"])
    x, y = battle.b[actor], battle.b[target]
    if rounds.away(battle, actor, target, move):
        return failed(battle, actor, number, position, move, message(actor, 73, target), 0)
    if x.transformed or y.transformed or target in battle.subs or y.species in (1017, 1024) and battle.tera_of(actor):
        return nope(battle, actor, number, position, move)
    if battle.tera_of(actor) and actor != BOSS or x.suppressed or y.suppressed:
        raise Unsupported("Transform by a Terastallized or suppressed battler")
    slot = x.moves.index(number) if number in x.moves else None             # its PP goes before its moves change
    paid = (rounds.spend(battle, actor, number) if actor != BOSS else b"") + rounds.pp(battle, 0x07, actor, number) if slot is not None else b""
    become(battle, actor, target)
    q = queue.encode(0x59, (actor, target)) + queue.encode(0x5D, (actor,)) + queue.encode(0x5F, (actor,))
    q += queue.encode(0x5E, (actor, y.own)) + queue.encode(0xAF, (actor, target)) + message(actor, 213, actor, target)
    q += rounds._traits.entering(battle, actor)
    battle.loafing.discard(actor)                           # Truant lets it act next
    out = queue.decode(worked(battle, actor, number, position, move, q, position, 0, flag=1))
    return paid + b"".join(queue.encode(c, a) for c, a in out if c not in (0x05, 0x07))


def restored(battle, b):
    """A faint undoes Transform."""
    if b in battle.origin:
        x = battle.b[b]
        x.species, x.form, x.stats, x.moves, x.pp, x.ability, x.gender = battle.origin.pop(b)
        x.transformed = x.base_ability = 0
        battle.born.pop(b, None)                            # what moves had made of the copy
        battle.lent.pop(b, None)


# --- moves that call another ---------------------------------------------------------------------


def call(battle, actor, number, position, move, inner, words=None):
    """`inner` used in place of `number`: the caller's record with no 0x7b, then the move as if commanded, its
    0x1d and first 0x5b still naming the caller; Metronome says message 619 where the move's 0xc9 would be."""
    m = MOVES[inner]
    own = m["target"] in ("self", "allySide", "allyTeam", "allies", "all", "adjacentAllyOrSelf", "foeSide")
    rival = BOSS if actor != BOSS else next((b for b in sorted(battle.b) if b != BOSS and any(e.actor == b for e in battle.entries)
                                             and battle.hp[b]), None)
    if m["target"] == "adjacentAlly" or rival is None or battle.calling:
        raise Unsupported(f"{move['name']} calling {m['name']}")
    if actor == BOSS and not own and m["target"] not in ("allAdjacent", "allAdjacentFoes"):
        battle.rng.next()                                   # its target, drawn though only one is there
    battle.calling = (inner, battle.slot(actor, number), number)
    battle.caller = number
    head = rounds.handler(battle, (actor, inner), 0x72000, last=False)
    battle.caller = 0
    # a player's field or side move goes to position 10; the boss aims all it calls at its foe
    aim = POSITION[rival] if actor == BOSS or not own else position if m["target"] in ("self", "adjacentAllyOrSelf") else 10
    head += queue.encode(0xC9, (actor, 0, number, position, 0))
    head += queue.encode(0x7E, (0, 0, 0, 0, 0, 0)) + queue.encode(0x7E, (1, 0, 0, 0, 0, 0)) + queue.encode(0x7E, (2, 7, 7, 7, 7, 7))
    head += queue.encode(0x8B, (POSITION[actor], position, number, TYPES.index(move["type"]), 0, 0, 0, 0, 7, 0))
    try:
        used = rounds.use(battle, actor, inner, aim)
        spread = m["target"] in ("allAdjacent", "allAdjacentFoes")
        if spread:
            used = b"".join(queue.encode(c, (*a[:3], 10, a[4]) if c == 0xC9 else a) for c, a in queue.decode(used))
    finally:
        battle.calling = None
    battle.called = inner                                   # what a Copycat after it repeats
    q, fives = b"", 0
    for c, a in queue.decode(used):
        if words and c == 0xC9:
            q += text(actor, words, inner)
            continue
        if c == 0x1D and a[0] == actor:
            a = (a[0], aim if own else 10 if spread and actor != BOSS else a[1], *a[2:6], number)
        if c == 0x5B and a == (actor, inner):
            fives += 1
            a = (actor, number if fives == 1 else inner)
        q += queue.encode(c, a)
    return head + q


@on("Sleep Talk")
def sleep_talk(battle, actor, number, position, move):
    """A random one of the sleeper's other moves."""
    x = battle.b[actor]
    if battle.status.get(actor, (0,))[0] != rounds.SLP:
        return denied(battle, actor, number, position, move)
    ready = [m for m in x.moves if m and m != number and not {"nosleeptalk", "charge"} & set(MOVES[m]["flags"])]
    if not ready:
        return denied(battle, actor, number, position, move)
    return call(battle, actor, number, position, move, ready[battle.rng.below(len(ready))])


@on("Metronome")
def metronome(battle, actor, number, position, move):
    """A move drawn below 920 until one that Metronome may call comes up."""
    for _ in range(500):
        m = MOVES.get(battle.rng.below(920))
        if m and "metronome" in m["flags"] and m.get("isNonstandard") not in ("Past", "LGPE", "Gmax", "Future"):
            break
    inner = next(k for k, v in MOVES.items() if v is m)
    return call(battle, actor, number, position, move, inner, 619)


@on("Copycat")
def copycat(battle, actor, number, position, move):
    """The last move used in the battle."""
    last = battle.newest
    if not last or "failcopycat" in MOVES[last]["flags"]:
        return nope(battle, actor, number, position, move)
    return call(battle, actor, number, position, move, last)


@on("Mimic", "Sketch")
def mimic(battle, actor, number, position, move):
    """The target's last move written over this one: 0x27 (A, slot, 0, 1 when it is for good, move), message 225."""
    if move["name"] == "Mimic" and actor != BOSS:
        return denied(battle, actor, number, position, move)
    target = aimed(battle, actor, position)
    stop = target and blocked(battle, actor, target, number, position, move)
    if stop:
        return stop
    x, m = battle.b[actor], battle.last_move.get(target)
    for_good = move["name"] == "Sketch"
    if for_good:
        m = battle.latest.get(target, m)
    if not m or m in x.moves or number not in x.moves or ("nosketch" if for_good else "failmimic") in MOVES[m]["flags"]:
        return nope(battle, actor, number, position, move)
    at = x.moves.index(number)
    if not for_good:
        battle.learnt.setdefault(actor, (tuple(x.moves), list(x.pp)))
    q = queue.encode(0x27, (actor, at, 0, int(for_good), m)) + rounds.message(0 if for_good else actor, 225, actor, m)
    q = worked(battle, actor, number, position, move, q, position, 0)       # its own PP first, from the slot it still has
    x.moves, x.pp = (*x.moves[:at], m, *x.moves[at + 1:]), [*x.pp[:at], 5, *x.pp[at + 1:]]
    return q


@on("Instruct")
def instruct(battle, actor, number, position, move):
    """The target uses its last move again right after, message 444; the boss never does."""
    target = aimed(battle, actor, position)
    stop = target and blocked(battle, actor, target, number, position, move)
    if stop:
        return stop
    x, m = battle.b.get(target), battle.last_move.get(target)
    if target == BOSS or not m or m not in x.moves or not x.pp[x.moves.index(m)] or \
            {"failinstruct", "charge", "recharge"} & set(MOVES[m]["flags"]) or target in battle.charging or target in battle.locked or \
            target in battle.free:                          # it was charging as the round began
        return nope(battle, actor, number, position, move)
    battle.instructed = again = rounds.Entry(target, rounds.Entry.MOVE, move=m, position=battle.positions.get(target, POSITION[BOSS]))
    again.again = True
    return worked(battle, actor, number, position, move, rounds.handler(battle, (target, m), 0), position, 0)


# --- marks -----------------------------------------------------------------------------------------


@on("Attract", "Torment")
def drawn(battle, actor, number, position, move):
    """A raid boss shrugs both off, message 72. On a player: condition 7 or 12."""
    name = move["name"]
    target = foe(battle, actor, position, name)
    stop = blocked(battle, actor, target, number, position, move)
    if stop:
        return stop
    if target == BOSS:
        alike = name == "Attract" and battle.b[actor].gender + battle.b[target].gender != 1
        return failed(battle, actor, number, position, move, message(target if alike else actor, 72, target), 0)
    x = battle.b[target]
    calm = abilities.shielded(battle, target, actor, name)
    if calm:
        return failed(battle, actor, number, position, move, calm, 0)
    cond = ATTRACT if name == "Attract" else TORMENT
    if cond == ATTRACT and battle.b[actor].gender + x.gender != 1:
        return failed(battle, actor, number, position, move, message(target, 72, target), 0)
    if cond in battle.marks[target]:
        return nope(battle, actor, number, position, move, landed=0)
    missed = misses(battle, actor, target, number, position, move)
    if missed:
        return missed
    battle.marks[target][cond] = [0, actor, 0]
    if cond == ATTRACT:
        q = condition(battle, target, cond, SOURCE_VALUE[actor], actor)
        q += queue.encode(0xA7, (POSITION[target], 48)) + message(actor, 110, target)
        from raidbattle import items
        q += items.freed(battle, target, cond)
        if items.held(battle, target) == 280:               # Destiny Knot: a raid boss shrugs it off
            q += message(target, 72, actor)
    else:
        q = condition(battle, target, cond, 1, actor) + message(actor, 192, target)
    return worked(battle, actor, number, position, move, q, position, 0)


@on("Encore")
def encore(battle, actor, number, position, move):
    """A raid refuses it from a player. From the boss: condition 23 with the move and its turns, message 186, 187 at its end."""
    if actor != BOSS and battle.bouncing:                   # sent back at a boss: it only fails
        return misses(battle, actor, foe(battle, actor, position, move["name"]), number, position, move) or \
            failed(battle, actor, number, position, move, text(actor, 567), 0)
    if actor != BOSS:
        return denied(battle, actor, number, position, move)
    target = foe(battle, actor, position, move["name"])
    stop = blocked(battle, actor, target, number, position, move) or misses(battle, actor, target, number, position, move)
    if stop:
        return stop
    x, last = battle.b[target], battle.last_move.get(target)
    if not last or last not in x.moves or "failencore" in MOVES[last]["flags"] or not x.pp[x.moves.index(last)] or \
            ENCORE in battle.marks[target]:
        return nope(battle, actor, number, position, move)
    calm = abilities.shielded(battle, target, actor, "Encore")
    if calm:
        return failed(battle, actor, number, position, move, calm)
    turns = 4 if target in battle.moved else 3
    battle.marks[target][ENCORE] = [turns, actor, last]
    q = condition(battle, target, ENCORE, last << 9 | turns << 3 | 2, actor) + message(actor, 186, target)
    return worked(battle, actor, number, position, move, q, position, 0)


@on("Spite")
def spite(battle, actor, number, position, move):
    """Four PP off the target's last move; a raid boss spends none."""
    target = foe(battle, actor, position, move["name"])
    stop = blocked(battle, actor, target, number, position, move) or misses(battle, actor, target, number, position, move)
    if stop:
        return stop
    x, last = battle.b[target], battle.last_move.get(target)
    if target == BOSS or last not in x.moves or not x.pp[x.moves.index(last)]:
        return nope(battle, actor, number, position, move)
    i = x.moves.index(last)
    lost = min(4, x.pp[i])
    x.pp[i] -= lost
    q = queue.encode(0x05, (target, i, lost)) + message(actor, 212, target, last, lost)
    return worked(battle, actor, number, position, move, q, position, 0)


# --- HP and stages ----------------------------------------------------------------------------------


@on("Pain Split")
def pain_split(battle, actor, number, position, move):
    """Both battlers' HP set to their mean, the boss's counted at its record's scale; the user first, message 610."""
    from raidbattle.attacks import plain_hp
    target = foe(battle, actor, position, move["name"])
    stop = blocked(battle, actor, target, number, position, move) or misses(battle, actor, target, number, position, move)
    if stop:
        return stop
    if target in battle.subs or battle.healblock:
        raise Unsupported("Pain Split into a Substitute or under Heal Block")
    mean, q = (plain_hp(battle, actor) + plain_hp(battle, target)) // 2, b""
    for b in (actor, target):
        n = mean - plain_hp(battle, b)
        battle.hp[b] = min(battle.full[b], battle.hp[b] + n)
        if n >= 0:
            q += (queue.encode(0x03, (b, n)) if n else b"") + queue.encode(0x9A, (b, n))
        elif n < 0:
            q += queue.encode(0x01, (b, actor, -n, 16)) + queue.encode(0x9A, (b, n & 0xFFFFFFFF))
    return worked(battle, actor, number, position, move, q + text(actor, 610), position, 0)


@on("Heal Pulse", "Floral Healing")
def heal_other(battle, actor, number, position, move):
    """Half the target's HP, rounded; two thirds from Floral Healing in Grassy Terrain."""
    target = aimed(battle, actor, position)
    if target is None and actor != BOSS and position in rounds.BATTLER_AT:       # an ally down
        return failed(battle, actor, number, position, move, text(actor, 567), 0)
    if target is None or target == actor:
        raise Unsupported(f"{move['name']} on that target")
    stop = blocked(battle, actor, target, number, position, move)
    if stop:
        return stop
    if move["name"] == "Floral Healing" and battle.terrain == "Grassy" or target in battle.healblock or target in battle.subs or \
            battle.b[actor].ability == 178:                 # Mega Launcher
        raise Unsupported(f"{move['name']} changed by the field")
    if battle.hp[target] >= battle.full[target]:
        return failed(battle, actor, number, position, move, message(0, 287, target))
    q = heal(battle, target, half_up(battle.b[target].stats[0], 2), message(0, 130, target))
    return worked(battle, actor, number, position, move, q, position, 0)


@on("Shell Smash")
def shell_smash(battle, actor, number, position, move):
    quiet_boosts(battle, actor)
    q = rounds.stat_drop(battle, actor, actor, {"def": -1, "spd": -1}, secondary=False, own=True)
    q += lift(battle, actor, actor, {"atk": 2, "spa": 2, "spe": 2})
    return worked(battle, actor, number, position, move, q, POSITION[actor], 7)


@on("Spicy Extract")
def spicy_extract(battle, actor, number, position, move):
    target = foe(battle, actor, position, move["name"])
    stop = blocked(battle, actor, target, number, position, move)
    if stop:
        return stop
    quiet_boosts(battle, target)
    up, down = battle.stages[target][1], battle.stages[target][2]
    if up == 6 and down == -6:
        return failed(battle, actor, number, position, move, message(actor, 53, target) + message(actor, 61, target), 0)
    q = lift(battle, actor, target, {"atk": 2}) + rounds.stat_drop(battle, actor, target, {"def": -2}, secondary=False)
    return worked(battle, actor, number, position, move, q, position, 0)


@on("Parting Shot", "Tar Shot", "Defog")
def plain_drops(battle, actor, number, position, move):
    """Parting Shot (nobody switches in a raid), Defog, and Tar Shot, whose condition 42 (message 463) doubles a Fire
    move's effect on a target that is not Terastallized."""
    target = foe(battle, actor, position, move["name"])
    stop = blocked(battle, actor, target, number, position, move)
    if stop:
        return stop
    boosts = {"Parting Shot": {"atk": -1, "spa": -1}, "Tar Shot": {"spe": -1}, "Defog": {"evasion": -1}}[move["name"]]
    if all(battle.stages[target][STATS[k]] == -6 for k in boosts):
        raise Unsupported(f"{move['name']} at a limit")
    missed = misses(battle, actor, target, number, position, move)
    if missed:
        return missed
    q = rounds.stat_drop(battle, actor, target, boosts, secondary=False)
    if move["name"] == "Tar Shot" and not battle.tera_of(target) and TAR not in battle.marks[target]:
        battle.marks[target][TAR] = [0, actor, 0]
        q += condition(battle, target, TAR, 1, actor) + message(actor, 463, target, actor)
    if move["name"] == "Defog":                             # the target's side cleared, the user's of its hazards, the terrain
        q += rounds.swept(battle, actor, side(target), (0, 1, 2, 3, 6, 7, 8, 14, 17)) + rounds.swept(battle, actor, side(actor))
        q += cleared(battle) if battle.terrain else b""
    return worked(battle, actor, number, position, move, q, position, 0)


# --- the side and the party -------------------------------------------------------------------------


@on("Aurora Veil")
def aurora_veil(battle, actor, number, position, move):
    """Reflect and Light Screen in one, only in snow: side condition 17, messages 631 and 633."""
    s = side(actor)
    if "snow" not in battle.sky:
        return denied(battle, actor, number, position, move)
    if AURORA_VEIL in battle.sides[s]:
        return nope(battle, actor, number, position, move)
    from raidbattle import items
    more = items.longer(battle, actor, 269)                 # Light Clay
    battle.sides[s][AURORA_VEIL] = [5 + more, actor]
    turns = items.lasting_value(more)
    q = queue.encode(0x4A, (s, AURORA_VEIL, 0, turns, actor)) + queue.encode(0x65, (s, AURORA_VEIL, 0, turns, actor))
    return worked(battle, actor, number, position, move, q + text(actor, 631, s), 10, 12)


@on("Heal Bell", "Aromatherapy")
def heal_bell(battle, actor, number, position, move):
    """Message 608, then the statuses of the user's side cured, each with its own message."""
    from raidbattle import traits
    group, q = willing(battle, actor, mates(battle, actor)) if move["name"] == "Heal Bell" else (mates(battle, actor), b"")
    ill = [b for b in group if battle.status.get(b)]
    if not ill:
        return failed(battle, actor, number, position, move, q or text(actor, 567), 1, text(actor, 608))
    for b in ill:
        q += traits.cured(battle, b, actor, own=True)
    return worked(battle, actor, number, position, move, q, POSITION[BOSS] if actor == BOSS else 10, 6, flag=1, head=text(actor, 608))


@on("Dragon Cheer")
def dragon_cheer(battle, actor, number, position, move):
    """The user's allies strike critical hits more often: mark 31, one stage, two for a Dragon type; message 336."""
    allies = [b for b in mates(battle, actor) if b != actor]
    if not allies or all(b in battle.cheered or b in battle.focused for b in allies):
        return nope(battle, actor, number, position, move, landed=0)
    if any(b in battle.cheered or b in battle.focused for b in allies):
        raise Unsupported("Dragon Cheer on some of its allies")
    q = b"".join(queue.encode(0x1E, (b, 31)) + queue.encode(0x7D, (31, b, 0, 0)) for b in allies)
    for b in allies:
        n = 2 if "Dragon" in battle.defending(b) else 1
        battle.cheered[b] = n
        q += queue.encode(0x1E, (b, 31)) + queue.encode(0x7D, (31, b, 0, 0)) + queue.encode(0x12, (b, n))
        q += queue.encode(0x92, (b, 8, n, 0)) + message(actor, 336, b)
    return worked(battle, actor, number, position, move, q, 10, 6)


@on("Corrosive Gas")
def corrosive_gas(battle, actor, number, position, move):
    """Nobody around holds an item it can melt: message 477 per battler."""
    around = [b for b in sorted(battle.b) if b != actor and battle.hp[b]] if actor != BOSS else \
        [b for b in (aimed(battle, actor, position),) if b and battle.hp[b]]
    if actor != BOSS and any(battle.b[b].item for b in around):
        raise Unsupported("Corrosive Gas on a held item")
    hit = [b for b in around if rounds.lands(battle, actor, move, b)]
    q = b"".join(message(actor, 73, b) for b in around if b not in hit)
    return failed(battle, actor, number, position, move, q + b"".join(message(actor, 477, b) for b in hit))


@on("Poison Gas")
def poison_gas(battle, actor, number, position, move):
    target = BOSS if actor != BOSS else aimed(battle, actor, position)
    if not target or not battle.hp[target]:
        raise Unsupported("Poison Gas on nobody")
    stop = blocked(battle, actor, target, number, position, move)
    if stop:
        return stop
    if rounds.cannot(battle, actor, target, rounds.PSN) and not battle.status.get(target):
        return rounds.immune(battle, actor, target, number, move, position, fail=72)
    stop = abilities.status_stop(battle, actor, target, rounds.PSN)
    if stop:
        return failed(battle, actor, number, position, move, stop, 0)
    missed = misses(battle, actor, target, number, position, move)
    if missed:
        return missed
    q = rounds.inflict(battle, actor, target, "psn")
    return worked(battle, actor, number, position, move, q, POSITION[target], 5)


@on("Chilly Reception")
def chilly_reception(battle, actor, number, position, move):
    """Message 1030 before the move, then Snowscape's queue; nobody switches in a raid."""
    return message(actor, 1030, actor) + rounds.weather_use(battle, actor, number, position, dict(move, name="Snowscape"))


@on("Ally Switch")
def ally_switch(battle, actor, number, position, move):
    """Refused in a raid, its count (0x35's 5) written at 0 on both sides of the refusal the first time, then only after."""
    count = queue.encode(0x35, (actor, 5, 0))
    first = actor not in battle.switching                   # not its last move already
    return count * first + denied(battle, actor, number, position, move, text(actor, 567, actor) + count)


@on("Hold Hands", "Revival Blessing", "Shed Tail", "Whirlwind", "Roar")
def idle(battle, actor, number, position, move):
    if move["name"] in ("Whirlwind", "Roar"):
        target = aimed(battle, actor, position)
        stop = target and blocked(battle, actor, target, number, position, move)
        if stop:
            return stop
    return nope(battle, actor, number, position, move)


@on("Magnetic Flux")
def refused(battle, actor, number, position, move):
    """Both defenses raised for those of the user's side with Plus or Minus."""
    group, gone = reached(battle, actor, mates(battle, actor), move)
    group, q = willing(battle, actor, group)
    group = [b for b in group if battle.b[b].ability in (57, 58)]
    if not group and not q:
        return failed(battle, actor, number, position, move, gone + text(actor, 567), 0)
    if any(battle.stages[b][s] == 6 for b in group for s in (2, 4)):
        raise Unsupported("Magnetic Flux at a limit")
    q = gone + q
    for b in group:
        quiet_boosts(battle, b)
        q += lift(battle, actor, b, move.get("boosts") or {"def": 1, "spd": 1})
    return worked(battle, actor, number, position, move, q, POSITION[actor] if actor == BOSS else 10, 6)


@on("Guillotine", "Horn Drill", "Fissure", "Sheer Cold")
def one_hit(battle, actor, number, position, move):
    """A one-hit knockout: message 74 on a raid boss or a target of a higher level, else 30% and a point per level
    between them (20% from Sheer Cold's user that is no Ice type)."""
    target = aimed(battle, actor, position)
    if target is None:
        return rounds.immune(battle, actor, rounds.BATTLER_AT[position], number, move, position, gone=True)
    a, t = battle.b[actor], battle.b[target]
    from raidbattle import lasting
    guarded = lasting.shielding(battle, actor, target, number, position, move)
    if guarded:
        return guarded
    if move["type"] == "Ground" and rounds.floats(battle, actor, target):
        return rounds.immune(battle, actor, target, number, move, position, levitate=True)
    if battle.matchup(move, target) == 0:
        return failed(battle, actor, number, position, move, message(actor, 72, target) + queue.encode(0x52, (actor, 3)), 0)
    if move["name"] == "Sheer Cold" and "Ice" in battle.defending(target):
        return failed(battle, actor, number, position, move, message(actor, 72, target), 0)
    if target == BOSS or a.level < t.level:                 # a raid boss and a higher level shrug it off
        return failed(battle, actor, number, position, move, message(actor, 74, target) + queue.encode(0x52, (actor, 1)), 0)
    if t.ability == rounds.STURDY and not rounds.breaks(battle, actor, target):
        words = rounds._traits.activation(target, message(target, 72, target))
        return failed(battle, actor, number, position, move, words + queue.encode(0x52, (actor, 1)), 0)
    if target in battle.subs:
        raise Unsupported("a one-hit knockout into what stops it")
    base = 20 if move["name"] == "Sheer Cold" and "Ice" not in battle.types[actor] else 30
    if not battle.rng.chance(min(100, base + a.level - t.level)):
        return rounds.immune(battle, actor, target, number, move, position, missed=True)
    from raidbattle import items
    sash = battle.hp[target] == battle.full[target] and items.held(battle, target) == rounds.FOCUS_SASH
    band = not sash and items.hangs_on(battle, target)
    lost, mtype = battle.hp[target] - (sash or band), TYPES.index(move["type"])
    e = battle.matchup(move, target)
    shown = 2 if e > 1 else 3 if e < 1 else 1               # super effective, resisted, neither
    changing = rounds._traits.protean(battle, actor, move)
    q = opening(battle, actor, number, position, int(bool(changing))) + queue.encode(0x7B, (number, battle.rounds, actor)) + changing
    q += queue.encode_group(0xCF, bytes(20))
    q += queue.encode(0x7E, (0, 0, 0, 0, 0, 0)) + queue.encode(0x7E, (1, 0, 0, 0, 0, 0)) + queue.encode(0x7E, (2, 7, 7, 7, 7, 7))
    q += queue.encode(0x8B, (POSITION[actor], POSITION[target], number, mtype, 0, 0, 1, 0, 0, 0))
    q += queue.encode(0x02, (target, actor, lost, 5)) + queue.encode(0x8D, (target, shown, number))
    if sash:
        q += queue.encode(0x9B, (target, 0)) + message(target, 326, target, rounds.FOCUS_SASH) + items.gone(battle, target)
        q += items.label(target, rounds.FOCUS_SASH)
    elif band:
        q += items.opened(target, False) + message(target, 326, target, items.FOCUS_BAND)
    else:
        q += queue.encode(0x8F, (target,))
    q += queue.encode(0x42, (target, actor, POSITION[actor], mtype, 1 if move["category"] == "Physical" else 2, number, lost))
    if sash or band:
        battle.hp[target] = 1
    else:
        q += rounds.player_down(battle, target, actor, number)
        q += rounds.after_knockout(battle, actor) if a.ability in rounds.AFTER_KNOCKOUT else b""
    q += queue.encode(0x7C, ()) + rounds.pp(battle, 0x08, actor, number)
    return q + closing(actor, number, position, move, 1)
