"""Damaging moves with a rule of their own (Showdown moves.ts), in the queues pokeldn docs/sv_raid.md gives
(Attacks of their own). rounds.use() asks `first` before anything else, `start` once the move goes ahead,
`fixed` and `power` for its damage, `landed` right after the hit's record, `later` after its 0xd1 and `last`
after the damage total."""
import json
import os

from raidbattle import lasting, queue, rounds
from raidbattle.lasting import put
from raidbattle.moves import condition, denied, failed, text
from raidbattle.server import Unsupported

BOSS, POSITION, message = rounds.BOSS, rounds.POSITION, rounds.message
WEIGHTS = json.load(open(os.path.join(os.path.dirname(__file__), "data", "weights.json")))
RECHARGE, LOCK, UPROAR, FRENZY, CHARGE, TRAP, GLAIVE, SYRUP, CHOP = 12, 26, 39, 40, 27, 8, 45, 48, 24
RECHARGING = frozenset({"Hyper Beam", "Giga Impact", "Blast Burn", "Frenzy Plant", "Hydro Cannon", "Prismatic Laser",
                        "Eternabeam", "Meteor Assault", "Rock Wrecker", "Roar of Time"})
FRENZIED = frozenset({"Outrage", "Thrash", "Petal Dance", "Raging Fury"})
# move: (the state it hides its user in or 0, its message, whether the message is about nobody)
CHARGING = {"Solar Beam": (0, 184, 0), "Solar Blade": (0, 184, 0), "Sky Attack": (0, 183, 1), "Freeze Shock": (0, 277, 0),
            "Ice Burn": (0, 278, 0), "Meteor Beam": (0, 472, 0), "Electro Shot": (0, 1067, 0), "Fly": (3, 176, 0),
            "Bounce": (3, 181, 1), "Dig": (5, 179, 0), "Dive": (4, 178, 0), "Shadow Force": (6, 180, 0),
            "Phantom Force": (6, 180, 0)}
# move: its message, the animation at a turn's end
TRAPS = {"Bind": (261, 70), "Wrap": (262, 71), "Fire Spin": (265, 72), "Whirlpool": (264, 75), "Sand Tomb": (267, 76),
         "Magma Storm": (266, 73), "Infestation": (389, 78), "Thunder Cage": (481, 142)}
CRASHING = frozenset({"High Jump Kick", "Axe Kick", "Supercell Slam"})
BREAKING = frozenset({"Feint", "Shadow Force", "Phantom Force", "Hyperspace Hole"})
COUNTERS = {"Counter": ("Physical", 2), "Mirror Coat": ("Special", 2), "Metal Burst": (None, 1.5), "Comeuppance": (None, 1.5)}
FIXED = frozenset({"Seismic Toss", "Night Shade", "Super Fang", "Ruination", "Nature's Madness", "Endeavor", *COUNTERS})
FIRST_ROUND = frozenset({"Fake Out", "First Impression"})
AHEAD = frozenset({"Sucker Punch", "Thunderclap", "Upper Hand"})
READIED = {"Focus Punch": (66, 205), "Beak Blast": (109, 441), "Shell Trap": (110, 442)}
WEIGHED = frozenset({"Low Kick", "Grass Knot", "Heavy Slam", "Heat Crash"})
# moves only one species can use: message 780
OWN_SPECIES = {"Aura Wheel": 877, "Hyperspace Fury": 720}
SAMPLED = {"Tri Attack": ("par", "brn", "frz"), "Dire Claw": ("psn", "par", "slp")}
# secondaries Showdown writes as code: `landed` runs them
CODED = frozenset({*SAMPLED, "Throat Chop", "Syrup Bomb", "Burning Jealousy", "Alluring Voice", "Eerie Spell", "Spirit Shackle",
                    "Sparkling Aria"})
KNOWN = frozenset({*RECHARGING, *FRENZIED, *CHARGING, *TRAPS, *CRASHING, *BREAKING, *FIXED, *FIRST_ROUND, *AHEAD, *WEIGHED,
                   *SAMPLED, *CODED, "Focus Punch", "Beak Blast", "Uproar", "Rollout", "Fury Cutter", "Echoed Voice", "Round",
                   "Stomping Tantrum", "Temper Flare", "Rage Fist", "Last Respects", "Glaive Rush", "Diamond Storm",
                   "Jaw Lock", "Stone Axe", "Ceaseless Edge", "Ice Spinner", "Dragon Tail", "Circle Throw", "Smack Down",
                   "Dream Eater", "Pollen Puff", "Sparkling Aria", "Matcha Gotcha", "Expanding Force", "Present", "Beat Up",
                   "Revelation Dance", "Judgment", "Raging Bull", "Ivy Cudgel", "Tera Starstorm", "Shell Side Arm", "Belch",
                   "Self-Destruct", "Explosion", "Misty Explosion", "Doom Desire", "Poltergeist", "Fling", "Last Resort", "Burn Up",
                   "Double Shock", "Steel Roller", "Shell Trap", *OWN_SPECIES, "Future Sight", "Spit Up", "Snore", "Struggle", "Fusion Flare", "Fusion Bolt"})
PLAIN_ON_SUBS = frozenset({*RECHARGING, *CHARGING, *CRASHING, *WEIGHED, *FIRST_ROUND, *AHEAD, "Struggle", "Fusion Flare",
                           "Fusion Bolt", "Rage Fist", "Fury Cutter", "Burning Jealousy", "Dire Claw", "Tri Attack"})


def weight(battle, b):
    """Tenths of a kilogram, with Heavy Metal and Light Metal (Showdown getWeight)."""
    x = battle.b[b]
    y = battle.b[x.transformed] if x.transformed else x     # a copy weighs what it copied weighs
    w = WEIGHTS.get(f"{y.species}/{y.form}", WEIGHTS.get(str(y.species)))
    if w is None:
        raise Unsupported(f"the weight of species {x.species}")
    if x.item == 539:                                       # Float Stone
        raise Unsupported("a Float Stone")
    return w * 2 if x.ability == 134 else max(1, w // 2) if x.ability == 135 else w


def pending(battle, target):
    """The target's move still to come this round, or None."""
    return next((e.move for e in battle.entries if e.actor == target and e.moving() and not e.done), None)


def first(battle, actor, number, position, move):
    """What a move does instead of hitting: refused before it ran, or its first turn of two; None when it goes on."""
    from raidbattle import items
    name, target = move["name"], rounds.BATTLER_AT.get(position)
    no = False
    if name in OWN_SPECIES:
        if battle.b[actor].species == OWN_SPECIES[name] == 877:
            return None                                     # Morpeko's: Electric, Dark once hangry (traits.recast)
        if battle.b[actor].species == OWN_SPECIES[name]:
            raise Unsupported(f"{name} from its own species")
        return denied(battle, actor, number, position, move, text(actor, 780, actor))
    if name in FIRST_ROUND:
        no = actor in battle.acted
    elif name in AHEAD:
        if target is None:
            raise Unsupported(f"{name} at nobody")
        foe = pending(battle, target)
        no = (rounds.MOVES.get(foe) or {"category": "Status"})["category"] == "Status" or \
            name == "Upper Hand" and rounds.priority(battle, target, foe) <= 0
    elif name in COUNTERS:
        no = not struck_back(battle, actor, name)
        taken = battle.taken.get(actor)
        if no and taken and not battle.hp[taken[0]] and COUNTERS[name][0] in (None, taken[2]):
            others = [b for b in battle.b if b != BOSS and battle.hp[b]]
            if actor == BOSS and others:
                battle.rng.below(len(others))               # another player is drawn, for nothing
            from raidbattle.moves import failed, text as moves_text     # whoever hit it has fallen since: it runs, at nobody
            return failed(battle, actor, number, position, move, moves_text(actor, 567), 0)
    elif name in ("Self-Destruct", "Explosion", "Misty Explosion", "Poltergeist"):
        no = name != "Poltergeist" or not target or battle.hp[target] and not battle.b[target].item
    elif name == "Fling":
        no = not items.flying(battle, actor)
    elif name in ("Burn Up", "Double Shock"):
        kind = "Fire" if name == "Burn Up" else "Electric"
        no = kind not in battle.defending(actor)
    elif name == "Steel Roller":
        no = not battle.terrain
    elif name == "Spit Up":
        no = not battle.stockpile[actor]
    elif name == "Snore":
        no = battle.status.get(actor, (0,))[0] != rounds.SLP
    elif name == "Last Resort":
        no = not last_resort(battle, actor, number)
    elif name in FUTURE:
        return foresee(battle, actor, number, position, move)
    elif name in READIED and actor in battle.interrupted:
        return denied(battle, actor, number, position, move)
    if no:
        return denied(battle, actor, number, position, move)
    return charge(battle, actor, number, position, move) if name in CHARGING and actor not in battle.charging else None


def last_resort(battle, actor, number):
    """Last Resort works once every other move its user knows has been used (Showdown onTry)."""
    others = [m for m in battle.b[actor].moves if m and m != number]
    return bool(others) and all(m in battle.used[actor] for m in others)


FUTURE = {"Future Sight": (343, 248), "Doom Desire": (344, 353)}


def foresee(battle, actor, number, position, move):
    """Future Sight: 0x46 (3, position, 2 << 16 | move) and 0x63 on its target's position, message 343; it fails while
    another is on its way there."""
    if position in battle.future:
        return denied(battle, actor, number, position, move, text(actor, 567))
    battle.future[position] = [battle.rounds + 2, actor, number]
    q = queue.encode(0x46, (3, position, 2 << 16 | number))
    q += queue.encode(0x63, (3, position, actor, 3, battle.rounds + 2, number, POSITION[actor], 0))
    from raidbattle.moves import closing, opening
    q = opening(battle, actor, number, position, 0) + q
    q += queue.encode(0x7E, (0, 0, 0, 0, 0, 0)) + queue.encode(0x7E, (1, 0, 0, 0, 0, 0)) + queue.encode(0x7E, (2, 7, 7, 7, 7, 7))
    q += queue.encode(0x8B, (POSITION[actor], position, number, rounds.TYPES.index(move["type"]), 0, 0, 0, 0, 0, 0))
    return q + message(actor, FUTURE[move["name"]][0], actor) + closing(actor, number, position, move, 1)


def charge(battle, actor, number, position, move):
    """The first turn of a two-turn move: its message, 0x8b without a hit, 0x13 (A, 27, 0, move << 9 | 18, A); one that hides its
    user first shows 0x1e (A, state) and 0x7d (state, A, 0, 0), then 0x8c (A, 1). None when it fires at once."""
    name = move["name"]
    state, words, nobody = CHARGING[name]
    now = name in ("Solar Beam", "Solar Blade") and "sun" in battle.sky or name == "Electro Shot" and "rain" in battle.sky
    from raidbattle import items
    herb = not now and items.held(battle, actor) == 271     # a Power Herb: it fires at once
    if state and actor == BOSS:                             # the boss of a raid never leaves the field
        return denied(battle, actor, number, position, move)
    boosted = name in ("Meteor Beam", "Electro Shot")
    q = rounds.pp(battle, 0x07, actor, number)
    if actor != BOSS:
        q = rounds.spend(battle, actor, number) + q
    head, q = q + queue.encode(0xC9, (actor, 0, number, position, 0 if boosted and not now else 1)), b""
    said = message(0 if nobody else actor, words, actor)
    q += queue.encode(0x7B, (number, battle.rounds, actor)) + rounds._traits.protean(battle, actor, move) + rounds._traits.caught(battle, actor, move)
    if state:
        q += queue.encode(0x1E, (actor, state)) + queue.encode(0x7D, (state, actor, 0, 0))
    q += b"" if boosted else said
    q += queue.encode(0x7E, (0, 0, 0, 0, 0, 0)) + queue.encode(0x7E, (1, 0, 0, 0, 0, 0)) + queue.encode(0x7E, (2, 7, 7, 7, 7, 7))
    aim = position if battle.hp.get(rounds.BATTLER_AT.get(position), 1) else 10             # at nobody once it fell
    q += queue.encode(0x8B, (POSITION[actor], aim, number, rounds.TYPES.index(move["type"]), 0, 0, 0, 0, 0, 0))
    if boosted:
        from raidbattle.moves import lift
        q += said + (lift(battle, actor, actor, {"spa": 1}))
    if herb:
        q += queue.encode(0x8C, (actor, 1)) if state else b""
        q += items.spent(battle, actor, message(actor, 331, actor, 271))
        q += queue.encode(0x1F, (actor, state)) if state else b""
    if now or herb:                                         # it fires in the same turn: use() goes on after this
        battle.releasing.add(actor)
        battle.at_once = q[len(queue.encode(0x7B, (number, battle.rounds, actor))):]
        return None
    q = head + q
    battle.charging[actor] = (number, state)
    if state:
        q += queue.encode(0x8C, (actor, 1))
    q += condition(battle, actor, CHARGE, number << 9 | 18, actor)
    q += queue.encode(0x1D, (actor, position, rounds.TYPES.index(move["type"]), 1, 0, number, number))
    return q + queue.encode(0x5B, (actor, number)) * 2 + queue.encode(0x1E, (actor, 0))


def left(battle, victim):
    """What ends when a battler goes down: the traps it holds others in."""
    for b, marks in battle.marks.items():
        for k in (TRAP, SYRUP, lasting.HELD, 7):            # 7: Attract
            if k in marks and marks[k][1] == victim:
                del marks[k]


def released(battle, actor, move):
    """The end of a charge, as the move it held starts, or another two-turn move: 0x15 (A, 27), and 0x1f (A, state)
    when it was hidden."""
    if actor not in battle.charging or move["name"] not in CHARGING:
        return b""
    state = battle.charging.pop(actor)[1]
    battle.releasing.add(actor)
    return queue.encode(0x15, (actor, CHARGE)) + (queue.encode(0x1F, (actor, state)) if state else b"")


def surfaced(battle, actor, charged, used):
    """The end of a turn a hidden battler spent on another move: it comes back, 0x15, 0x1f and 0x8c (A, 0)."""
    if not charged or not battle.charging.get(actor, (0, 0))[1]:
        return used
    end = queue.encode(0x5B, (actor, battle.moving)) * 2 + queue.encode(0x1E, (actor, 0))
    state = battle.charging.pop(actor)[1]
    back = queue.encode(0x15, (actor, CHARGE)) + queue.encode(0x1F, (actor, state)) + queue.encode(0x8C, (actor, 0))
    if not used.endswith(end):
        raise Unsupported("a hidden battler's move ending otherwise")
    return used[:-len(end)] + back + end


def keyless(battle, actor):
    """A battler locked into its move shows no key of it any more; the caller of a called one still does."""
    if not battle.calling and not battle.scripted:          # an extra action does not hide the boss's next key
        battle.keyless.add(actor)


def start(battle, actor, target, number, move):
    """What a move that goes ahead shows before its hits, after its five zero groups."""
    name, q = move["name"], b""
    if name in FRENZIED and actor not in battle.locked and actor not in battle.lapsed:
        turns = battle.frenzy
        battle.locked[actor] = [number, turns, 0]
        battle.raging[actor] = battle.rounds
        keyless(battle, actor)
        value = number << 9 | turns << 3 | 2
        q += condition(battle, actor, LOCK, value, actor) + condition(battle, actor, FRENZY, value, actor)
    elif name == "Rollout":
        if actor not in battle.locked:
            battle.locked[actor] = [number, 5, 0]
            keyless(battle, actor)
            q += condition(battle, actor, LOCK, number << 9 | 5 << 3 | 2, actor)
        elif battle.locked[actor][2] == 4:
            battle.rolled = 4
            q += queue.encode(0x15, (actor, LOCK))
    if name in BREAKING or name == "Hyperspace Fury":
        s = int(target == BOSS)
        q += b"".join(queue.encode(c, (s, k)) for c in (0x67, 0x68) for k in (9, 10, 15, 16))
    return q


def broken(battle, actor, target, move):
    """The protections a Feint or a Phantom Force ends as it hits, right after its 0x8b: the target's, then its side's."""
    s = int(target == BOSS)
    ends = [k for k in (lasting.WIDE_GUARD, lasting.QUICK_GUARD) if k in battle.sides[s]]
    guard = battle.guarding.get(target) not in (None, "Endure")
    if move["name"] not in BREAKING and move["name"] != "Hyperspace Fury" or not (guard or ends):
        return b""
    if guard:
        del battle.guarding[target]
    battle.stall[target] = 0
    for k in ends:
        del battle.sides[s][k]
    return queue.encode(0x35, (target, 3, 0)) + message(actor, 173 if "Hyperspace" in move["name"] else 175, target) + \
        b"".join(queue.encode(c, (s, k)) for k in ends for c in (0x4B, 0x66))


def uproar(battle, actor, number):
    """Uproar's first use, right after its 0x8b: locked into it for three turn ends."""
    if actor in battle.locked or actor in battle.lapsed:
        return b""
    if UPROAR in battle.marks[actor]:                       # one that was stopped is still up
        return b""
    battle.locked[actor] = [number, 3, 0]
    keyless(battle, actor)
    battle.marks[actor][UPROAR] = [3, actor, 0]
    value = number << 9 | 3 << 3 | 2
    return condition(battle, actor, LOCK, value, actor) + condition(battle, actor, UPROAR, value, actor) + message(actor, 230, actor)


def struck_back(battle, actor, name):
    """The damage Counter and its kin send back: (who dealt it, how much), or None."""
    taken = battle.taken.get(actor)
    kind, times = COUNTERS[name]
    if not taken or kind and taken[2] != kind or not battle.hp[taken[0]]:
        return None
    return taken[0], max(1, int(taken[1] * times))


def plain_hp(battle, b):
    """A battler's HP on its own record's scale: the boss's pool holds several times its record's HP."""
    return -(-battle.hp[b] * battle.b[b].stats[0] // battle.full[b])


def fixed(battle, actor, target, move):
    """The damage of a move that has its own, or None."""
    name = move["name"]
    if name in ("Seismic Toss", "Night Shade"):
        return battle.b[actor].level
    if name in ("Super Fang", "Ruination", "Nature's Madness"):
        return max(1, plain_hp(battle, target) // 2)
    if name == "Endeavor":
        return plain_hp(battle, target) - plain_hp(battle, actor)
    if name in COUNTERS:
        return struck_back(battle, actor, name)[1]
    return None


def power(battle, actor, target, move):
    """The base power of a move that has its own rule, or None."""
    name, base = move["name"], move["basePower"]
    if name in ("Low Kick", "Grass Knot"):
        w = weight(battle, target)
        return 120 if w >= 2000 else 100 if w >= 1000 else 80 if w >= 500 else 60 if w >= 250 else 40 if w >= 100 else 20
    if name in ("Heavy Slam", "Heat Crash"):
        n = weight(battle, actor) // weight(battle, target)
        return 120 if n >= 5 else 100 if n >= 4 else 80 if n >= 3 else 60 if n >= 2 else 40
    if name == "Rollout":
        n = battle.locked[actor][2] if actor in battle.locked else 0
        return base * 2 ** n * (2 if actor in battle.curled else 1)
    if name == "Fury Cutter":
        return min(160, base * 2 ** battle.chain.get(actor, 0))
    if name == "Echoed Voice":
        return base * min(5, 1 + battle.echo[0])
    if name in ("Stomping Tantrum", "Temper Flare"):
        return base * (2 if actor in battle.flopped else 1)
    if name == "Rage Fist":
        return min(350, base + 50 * battle.struck[actor])
    if name == "Last Respects":
        return base + 50 * min(100, battle.faints[actor])   # each player is a party of its own
    if name == "Beat Up":
        from pokeldn.sv import raid_encounter
        x = battle.b[actor]
        return 5 + raid_encounter.personal(x.species, x.form)[0][1] // 10
    if name == "Present":
        return battle.present
    if name == "Fling":
        from raidbattle import items
        return items.flying(battle, actor)
    if name == "Spit Up":
        return 100 * battle.stockpile[actor]
    return None


def factor(battle, actor, target, move):
    """Its onBasePower factor, or 0."""
    if move["name"] in ("Solar Beam", "Solar Blade") and battle.sky & {"rain", "sand", "snow"}:
        return 0.5
    return 0


def trap(battle, actor, target, number, move, faint):
    """Bind and its kin: 0x13 (T, 8, 0, A << 26 | move << 9 | turns << 3 | 4, A) and its message; the trap lasts 5 or 6 turn ends."""
    turns = 5 + battle.rng.below(2)
    battle.rng.chance(100)
    if faint or TRAP in battle.marks[target]:
        return b""
    if battle.b[actor].item == 286:                         # Grip Claw
        turns = 8
    battle.marks[target][TRAP] = [turns, actor, move["name"], number]
    q = condition(battle, target, TRAP, actor << 26 | number << 9 | turns << 3 | 4 | (battle.b[actor].item == 544) << 25, actor)     # a Binding Band's bit
    return q + message(actor, TRAPS[move["name"]][0], target, actor)


def landed(battle, actor, target, number, move, faint):
    """A hit's own effect, after its record and before 0xd1 (the draws come after the damage roll)."""
    name, r = move["name"], battle.rng
    if name in TRAPS:
        return trap(battle, actor, target, number, move, faint)
    if name in SAMPLED:
        turns = 2 + r.duration(3) if name == "Dire Claw" else 0
        pick = SAMPLED[name][r.below(3)]
        if r.chance(20 if name == "Tri Attack" else 50) and not faint:
            q = rounds.inflict(battle, actor, target, pick, turns)
            if q and name == "Tri Attack":                  # its status comes from nobody
                battle.status[target][2] = 0
                q = condition(battle, target, battle.status[target][0], 1, 0) + q[len(condition(battle, target, 1, 1, actor)):]
            return q
        return b""
    if name == "Diamond Storm" and r.chance(50):
        return rounds.raise_stats(battle, actor, {"def": 2}, secondary=True)
    if name in ("Stone Axe", "Ceaseless Edge"):
        cond, most, shown, words = (8, 1, 155, 659) if name == "Stone Axe" else (6, 3, 153, 651)
        there = int(target == BOSS)
        if battle.hazards[there, cond] >= most:
            return b""
        battle.hazards[there, cond] += 1
        q = queue.encode(0x4A, (there, cond, 0, 1, actor)) + queue.encode(0x65, (there, cond, 0, 1, actor))
        return q + queue.encode(0xA9, (POSITION[actor], 0 if actor == BOSS else 4, shown)) + text(actor, words, there)
    turns = 2 + r.duration(4) if name == "Alluring Voice" else 0
    if name in ("Throat Chop", "Syrup Bomb"):
        r.chance(100)
    if faint:
        return b""
    if name == "Throat Chop":
        if CHOP in battle.marks[target]:
            return b""
        return put(battle, target, CHOP, 2, actor)
    if name == "Syrup Bomb":
        if SYRUP in battle.marks[target]:
            return b""
        battle.marks[target][SYRUP] = [4, actor, 0]
        return condition(battle, target, SYRUP, actor << 26 | 4 << 3 | 4, actor) + message(actor, 1059, target, actor)
    if name in ("Burning Jealousy", "Alluring Voice"):
        if target not in battle.raised:
            return b""
        r.chance(100)
        return rounds.confuse(battle, actor, target, turns) if turns else rounds.inflict(battle, actor, target, "brn")
    if name == "Smack Down" and not battle.grounded(target):
        if lasting.MAGNET_RISE in battle.marks[target] or battle.b[target].item == rounds.AIR_BALLOON:
            raise Unsupported("Smack Down on a floating target")
        battle.marks[target][32] = [0, actor, 0]
        return condition(battle, target, 32, 1, actor) + message(actor, 357, target)
    if name == "Sparkling Aria" and battle.status.get(target, (0,))[0] == rounds.BRN:
        del battle.status[target]
        return queue.encode(0x14, (target,)) + queue.encode(0x90, (target, 0)) + message(actor, 89, target)
    return b""


def retyped(battle, b, types):
    """A battler's types changed until it is sent out again: 0x1a (b, 0, its types in five bits each, 18 for none)."""
    battle.old_types.setdefault(b, list(battle.types[b]))
    battle.grown.discard(b)
    battle.types[b] = list(dict.fromkeys(t for t in types if t))
    ids = [rounds.TYPES.index(t) if t else 18 for t in types] + [18] * 3
    return queue.encode(0x1A, (b, 0, ids[0] | ids[1] << 5 | 18 << 10))


def later(battle, actor, target, number, move, faint):
    """After the hit's 0xd1."""
    name = move["name"]
    if name == "Eerie Spell":
        x, used = battle.b[target], battle.last_move.get(target)
        if faint or target == BOSS or used not in x.moves or not x.pp[x.moves.index(used)]:
            return b""                                      # a raid boss's moves cost no PP
        lost, at = min(3, x.pp[x.moves.index(used)]), x.moves.index(used)
        x.pp[at] -= lost
        return queue.encode(0x05, (target, at, lost)) + message(actor, 212, target, used, lost)
    if name in ("Dragon Tail", "Circle Throw") and not faint:
        return text(actor, 567)
    if name == "Jaw Lock" and not faint:
        if lasting.HELD in battle.marks[actor] or lasting.HELD in battle.marks[target] or \
                "Ghost" in battle.defending(actor) + battle.defending(target):
            return b""
        battle.marks[actor][lasting.HELD] = [0, target, 0]
        battle.marks[target][lasting.HELD] = [0, actor, 0]
        q = condition(battle, actor, lasting.HELD, lasting.POSITION_VALUE[target], target)
        return q + condition(battle, target, lasting.HELD, lasting.POSITION_VALUE[actor], actor) + text(actor, 885)
    if name == "Steel Roller":
        return cleared(battle)
    if name == "Spirit Shackle" and not faint:
        if lasting.HELD in battle.marks[target] or "Ghost" in battle.defending(target):
            return b""
        battle.marks[target][lasting.HELD] = [0, actor, 0]
        return condition(battle, target, lasting.HELD, lasting.POSITION_VALUE[actor], actor) + message(actor, 280, target)
    if name in ("Burn Up", "Double Shock"):
        gone, words = ("Fire", 435) if name == "Burn Up" else ("Electric", 1028)
        if battle.tera_of(actor):
            raise Unsupported(f"{name} from a Terastallized user")
        q = queue.encode(0x1E, (actor, 23)) + queue.encode(0x7D, (23, actor, 0, 0))
        return q + retyped(battle, actor, [None if t == gone else t for t in battle.types[actor]]) + message(actor, words, actor)
    return b""


def cleared(battle):
    battle.terrain_left = 1
    return rounds.terrain_end(battle)


def last(battle, actor, target, number, move):
    """After the damage total: what the move leaves on its user."""
    name, q = move["name"], b""
    if name in RECHARGING:
        battle.recharging.add(actor)
        q += queue.encode(0x1E, (actor, RECHARGE))
    if name == "Glaive Rush":
        battle.marks[actor][GLAIVE] = [0, actor, 0]
        q += condition(battle, actor, GLAIVE, 18, actor)
    if name == "Ice Spinner" and battle.terrain:
        q += cleared(battle)
    if name == "Spit Up":
        q += unstocked(battle, actor)
    if name == "Tera Blast" and move["type"] == "Stellar" and (target != BOSS or battle.hp[BOSS]):
        q += rounds.stat_drop(battle, actor, actor, {"atk": -1, "spa": -1}, own=True)
    return q


def unstocked(battle, actor):
    """The stockpile spent: its Defense and Special Defense given back, each with its counter, then message 237."""
    q = b""
    for i, stat in enumerate((2, 4), 1):
        n = min(battle.stocked[actor][i - 1], 6 + battle.stages[actor][stat])
        if n:
            battle.stages[actor][stat] -= n
            q += queue.encode(0x0D, (actor, stat, n)) + queue.encode(0x93, (actor, stat, n, 0))
            q += message(actor, rounds.DROP_TEXT[n] + stat, actor, stat) if n < 3 else message(actor, 45 + stat, actor, stat)
        q += queue.encode(0x35, (actor, i, 0))
    del battle.stockpile[actor], battle.stocked[actor]
    return q + queue.encode(0x35, (actor, 0, 0)) + message(actor, 237, actor)


def spent(battle, actor, number, move, hit):
    """What a used move changes for the next one: the lock's end, the chains of Fury Cutter and Echoed Voice."""
    name, q = move["name"], b""
    if name == "Fury Cutter":
        battle.chain[actor] = min(battle.chain.get(actor, 0) + 1, 2) if hit else 0
    lock = battle.locked.get(actor)
    if name in FRENZIED and not battle.hp[actor]:           # fallen to its own Life Orb: its key shows again
        battle.keyless.discard(actor)
    if lock and lock[0] == number:
        lock[2] += 1
        last = name in FRENZIED and lock[1] == 1           # its last turn confuses, landed or not
        if name == "Uproar" and not hit:                    # stopped, its condition stays until the turn's end
            q += given_up(battle, actor)
        elif name == "Rollout" and lock[2] == 5 or not hit and not last and name in FRENZIED:
            del battle.locked[actor]
            if not hit:
                battle.keyless.discard(actor)
                q += queue.encode(0x15, (actor, LOCK)) + queue.encode(0x15, (actor, FRENZY))
        elif name in FRENZIED and lock[1] == 1:
            del battle.locked[actor]
            battle.keyless.discard(actor)
            turns = 2 + battle.rng.duration(3)              # drawn even when it already is
            if actor not in battle.confused:
                q += rounds.confuse(battle, actor, actor, turns, 121)
            q += queue.encode(0x15, (actor, LOCK)) + queue.encode(0x15, (actor, FRENZY))
    return q


def rolled(battle, actor, move):
    """A Rollout that missed: it stops, 0x15 (A, 26)."""
    if move["name"] != "Rollout" or actor not in battle.locked:
        return b""
    del battle.locked[actor]
    battle.keyless.discard(actor)
    return queue.encode(0x15, (actor, LOCK))


def gift(battle, actor, target, number, position, move):
    """Present: 40, 80 or 120 power, or a quarter of the target's HP given back."""
    if not battle.rng.chance(20):                           # its power is drawn after the critical hit, in strike()
        return None
    from raidbattle.moves import closing, heal, opening
    if target in battle.healblock:
        raise Unsupported("Present healing under Heal Block")
    whole = battle.hp[target] >= battle.full[target]
    q = opening(battle, actor, number, position, 0) + queue.encode(0x7B, (number, battle.rounds, actor))
    q += queue.encode_group(0xCF, bytes(20))
    q += queue.encode(0x7E, (0, 0, 0, 0, 0, 0)) + queue.encode(0x7E, (1, 0, 0, 0, 0, 0)) + queue.encode(0x7E, (2, 7, 7, 7, 7, 7))
    q += queue.encode(0x8B, (POSITION[actor], position, number, 0, 1, 0, 0, 0, 0, 0))
    q += message(actor, 72, target) if whole else heal(battle, target, max(1, battle.b[target].stats[0] // 4), message(actor, 130, target))
    q += queue.encode(0x7C, ())
    return q + rounds.pp(battle, 0x08, actor, number) + closing(actor, number, position, move, 1)


def foreseen(battle):
    """A turn's end: the Future Sights that were due, by position."""
    q = b""
    for p in sorted(battle.future):
        due, actor, number = battle.future[p]
        if battle.rounds < due:                             # still on its way: 0x48 with its count 16 up
            q += queue.encode(0x48, (3, p, (16 + 2) << 16 | number))
            continue
        del battle.future[p]
        end = queue.encode(0x47, (3, p)) + queue.encode(0x64, (3, p))
        target, move = rounds.BATTLER_AT[p], rounds.MOVES[number]
        if not battle.hp[target] or not battle.hp[actor]:
            raise Unsupported("a Future Sight from or into an empty place")
        q += message(actor, 345, target, number)
        e = battle.matchup(move, target)
        if e == 0:
            q += message(actor, 72, target) + end
            continue
        if not rounds.lands(battle, actor, move, target):
            raise Unsupported("a Future Sight missing")
        if battle.b[actor].item == rounds.LIFE_ORB:
            raise Unsupported("a Future Sight from a Life Orb holder")
        battle.releasing.add(actor)                         # its record has the second turn's mark
        (head, record, tail), dmg, knockout, faint = rounds.strike(battle, actor, target, number, move, rounds.EFFECTIVENESS[e], 0, 1)
        battle.releasing.discard(actor)
        q += head + queue.encode(0x8B, record[:9] + (0,)) + tail
        q += queue.encode(0x2E, (2, actor - 1)) + (queue.encode(0x85, (7, dmg)) if target == BOSS else b"") + end
    return q


def crash(battle, actor):
    """A crashing kick that did not hit: half the user's HP, 0x01 (A, A, half, 19), 0x9a, message 291."""
    cost = max(1, battle.b[actor].stats[0] // 2)
    if battle.b[actor].ability == rounds.MAGIC_GUARD:
        raise Unsupported("a crash under Magic Guard")
    from raidbattle import traits
    battle.hp[actor] = max(0, battle.hp[actor] - cost)
    q = queue.encode(0x01, (actor, actor, cost, 19)) + queue.encode(0x9A, (actor, -cost & 0xFFFFFFFF))
    return q + message(actor, 291, actor) + traits.fell(battle, actor, actor)


def readied(battle, e):
    """Focus Punch, Beak Blast or Shell Trap showing itself before the round's first move: 0xb2 (0), 0xa7, a message."""
    name = (rounds.MOVES.get(e.move) or {}).get("name")
    if name not in READIED:
        return b""
    shown, words = READIED[name]
    battle.readied[e.actor] = name
    return queue.encode(0xB2, (0,)) + queue.encode(0xA7, (POSITION[e.actor], shown)) + message(e.actor, words, e.actor)


def freed(battle, actor):
    """What a battler's move starts by ending: Glaive Rush's drawback."""
    return queue.encode(0x15, (actor, GLAIVE)) if battle.marks[actor].pop(GLAIVE, None) else b""


def recharged(battle, b):
    """The round's start: a battler that acts shakes off Hyper Beam's recharge, at no cost in a raid."""
    if b not in battle.recharging:
        return b""
    battle.recharging.discard(b)
    return queue.encode(0x1F, (b, RECHARGE)) + queue.encode(0x20, (b, 19))


def held(battle, actor, number):
    """Whether the battler is locked into another move."""
    return choosy(battle, actor, number) or bound(battle, actor, number)


def choosy(battle, actor, number):
    """A Choice item's lock on another move."""
    from raidbattle import items
    return items.held(battle, actor) in (220, 287, 297) and battle.chosen.get(actor, number) != number and number != 165


def bound(battle, actor, number):
    """Outrage, Rollout or Uproar still running: another move fails before confusion or paralysis is checked."""
    return actor in battle.locked and battle.locked[actor][0] != number


def given_up(battle, actor):
    """A stopped Outrage or Uproar is over: 0x15 (user, 26) and its own condition's, its key shown again."""
    name = rounds.MOVES[battle.locked[actor][0]]["name"] if actor in battle.locked else ""
    if name not in FRENZIED and name != "Uproar":
        return b""
    if name == "Uproar":                                    # said to be over, yet its condition stays until the turn's end
        del battle.locked[actor]
        return queue.encode(0x15, (actor, LOCK)) + queue.encode(0x15, (actor, UPROAR))
    q, last = b"", battle.locked.pop(actor)[1] == 1
    battle.keyless.discard(actor)
    if last:                                                # on its last turn it confuses all the same, drawn even if it already is
        turns = 2 + battle.rng.duration(3)
        q = b"" if actor in battle.confused else rounds.confuse(battle, actor, actor, turns, 121)
    return q + queue.encode(0x15, (actor, LOCK)) + queue.encode(0x15, (actor, FRENZY))


def look(battle, actor, move, usual):
    """The animation a move's record names: Raging Bull's by its user's breed, one more when it breaks a screen, Ivy Cudgel's by its type."""
    if move["name"] == "Raging Bull" and battle.b[actor].species == 128:
        return 2 * battle.b[actor].form + usual
    return rounds.TYPES.index(move["type"]) if move["name"] == "Ivy Cudgel" and battle.b[actor].species == 1017 else usual


def stuck(battle, actor, number, position):
    from raidbattle import items
    name, mark, head = rounds.MOVES[number]["name"], b"", b""
    if name in lasting.SHIELDS:                             # a protection's run opens and ends at once
        mark = queue.encode(0x35, (actor, 3, 0))
        head = mark if actor not in battle.stalling else b""
        battle.stall[actor] = 0
        battle.stalled.add(actor)
    elif name == "Chilly Reception":
        head = message(actor, 1030, actor)
    q = head + queue.encode(0xC9, (actor, 0, number, 10, 1)) + text(actor, 567, actor) + mark + queue.encode(0x52, (actor, 0))
    if actor == BOSS and items.held(battle, actor) in (220, 287, 297) and not bound(battle, actor, number):
        q += queue.encode(0x1D, (actor, position, rounds.TYPES.index(rounds.MOVES[number]["type"]), 0, 0, number, number))
        battle.last_move[actor] = number                    # Sketch still sees it
    return q + queue.encode(0x5B, (actor, number)) * 2 + queue.encode(0x1E, (actor, 0))


def done(battle, actor, number, used):
    """After a move: whether it failed (Stomping Tantrum), and what counts it."""
    battle.acted.add(actor)
    battle.used[actor].add(number)
    battle.raised |= {args[0] for c, args in queue.decode(used) if c == 0x0C}
    shown = queue.decode(used)
    flop = any(c[0] == 0x1D and not c[1][3] for c in shown) and not any(c == 0x52 and tuple(a) == (actor, 4) for c, a in shown)      # a protection is no failure
    (battle.flopped.add if flop else battle.flopped.discard)(actor)
    name = (rounds.MOVES.get(number) or {}).get("name")
    if name != "Fury Cutter":
        battle.chain.pop(actor, None)
    if battle.repeats.get(actor, (0,))[0] != number:        # any other move ends a Metronome's count
        battle.repeats.pop(actor, None)
    if name == "Echoed Voice":
        battle.echo[1] = True


RECAST = frozenset({"Shell Side Arm", "Revelation Dance", "Judgment", "Raging Bull", "Ivy Cudgel", "Tera Starstorm",
                    "Struggle"})


def recast(battle, actor, target, move):
    """A type or class that follows the user or the foe."""
    from raidbattle.cheers import lifted
    name, x = move["name"], battle.b[actor]
    if name == "Shell Side Arm":
        a, t = battle.stages[actor], battle.stages[target]
        d = battle.b[target].stats
        n = (2 * x.level // 5 + 2) * move["basePower"]     # the plain damage of each class, a tie drawn
        own, its = (lambda s, v: lifted(battle, actor, s, v)), (lambda s, v: lifted(battle, target, s, v))
        hard = n * rounds.staged(own(1, x.stats[1]), a[1]) // rounds.staged(its(2, d[2]), t[2]) // 50
        soft = n * rounds.staged(own(1, x.stats[4]), a[3]) // rounds.staged(its(2, d[5]), t[4]) // 50
        if hard < soft or hard == soft and battle.rng.below(2):
            return move
        return dict(move, category="Physical", flags=dict(move["flags"], contact=1))
    if name == "Struggle":
        return dict(move, type="???")
    if name == "Revelation Dance":
        return dict(move, type=battle.defending(actor)[0])
    if name == "Raging Bull" and x.species == 128 and x.form:
        return dict(move, type=("Fighting", "Fire", "Water")[x.form - 1])
    if name == "Ivy Cudgel" and x.species == 1017 and x.form % 4:
        return dict(move, type=("Water", "Fire", "Rock")[x.form % 4 - 1])
    if name == "Judgment":                                  # whoever holds the plate
        from raidbattle import items
        return dict(move, type=items.plate(items.held(battle, actor)))
    if name == "Tera Starstorm" and x.species == 1024:
        if x.form != 2:                                     # the Stellar form's hits every foe, by its higher stat
            return move
        n = battle.stages[actor]
        higher = "Physical" if rounds.staged(x.stats[1], n[1]) > rounds.staged(x.stats[4], n[3]) else "Special"
        return dict(move, type="Stellar", category=higher, target="allAdjacentFoes")
    return move


def useless(battle, actor, target, number, position, move):
    """A move its target's state stops before the accuracy draw."""
    name = move["name"]
    if name == "Endeavor" and plain_hp(battle, actor) >= plain_hp(battle, target) or \
            name == "Dream Eater" and battle.status.get(target, (0,))[0] != rounds.SLP:
        return failed(battle, actor, number, position, move, message(target, 72, target), 0)
    if name == "Expanding Force" and battle.terrain == "Psychic" and actor == BOSS and position == 10:
        raise Unsupported("a spread Expanding Force")
    if name == "Pollen Puff" and (actor == BOSS) == (target == BOSS):
        raise Unsupported("Pollen Puff on an ally")
    return None


rounds.KNOWN_ATTACKS, rounds.CODED_SECONDARIES, rounds.RECAST_TYPE = KNOWN, CODED, RECAST
