"""Abilities that change a hit's numbers, answer a hit, or act at a turn's end, from Showdown's public rules
(abilities.ts), in the queues pokeldn docs/sv_raid.md gives (Abilities that answer a hit)."""
from raidbattle import queue, rounds
from raidbattle.server import Unsupported

BOSS, POSITION, message = rounds.BOSS, rounds.POSITION, rounds.message
P13, P12 = 5325 / 4096, 4915 / 4096                         # Showdown's 1.3 and 1.2
AIR_LOCKS = frozenset({13, 76})                             # Cloud Nine, Air Lock: the weather stays, without effect
NEW_TYPE = {174: "Ice", 182: "Fairy", 184: "Flying", 206: "Electric"}  # Refrigerate, Pixilate, Aerilate, Galvanize
NORMALIZE, LIQUID_VOICE, SHEER_FORCE, LONG_REACH, UNSEEN_FIST = 96, 204, 125, 203, 260
PROTEAN = frozenset({168, 236})                             # Protean, Libero: once per time sent out
# abilities applied here and in rounds.py for every callback they have
APPLIED = frozenset({
    259, 239, 242, 254, 166, 219, 214, 296, 56, 281, 282, 277, 54, 101, 89, 181, 178, 292, 159, 137, 138, 244, 252, 148, 293, 87, 187, 186, 217, 249, 262, 263, 276, 200, 199, 85,
    198, 288, 289, 57, 58, 129, 112, 62, 94, 63, 169, 179, 218, 136, 231, 97, 233, 132, 105, 196, 99, 162, 147, 95,
    209, 82, 124, 139, 167, 247, 258, 291, 202, 207, 33, 34, 146, 177, 205, 109, 113, 25, 110, 104, 163, 164, 203, 260, 151, 13, 76, 96, 174, 182, 184, 206, 204, 125,
    168, 236, 27, 130, 133, 152, 154, 192, 195, 243, 270, 238, 268, 295, 280, 305, 83, 106, 215, 201, 271, 5, 24, 160,
    44, 115, 90, 98, 131, 93, 123, 61, 3, 141, 220, 290, 64, 194, 193, 6, 12, 23, 59, 22, 35, 36, 42, 71, 88, 107, 108,
    111, 116, 118, 119, 127, 149, 150, 153, 188, 189, 190, 191, 212, 221, 183, 222, 223, 226, 227, 228, 229, 250, 251, 256, 261,
    253, 269, 284, 285, 286, 287, 294, 298, 299, 300, 301, 302, 303, 304, 306, 309, 310, 32, 1, 92, 19, 14, 47, 55, 110, 120, 173,
    79, 91, 37, 74, 65, 66, 67, 68, 47, 246, 232, 77, 51, 208, 121, 225, 170, 210, 248, 241, 307, 308, 48, 60, 53, 50, 80, 8, 81, 21, 235, 234})
SPEED_TERRAIN = {207: "Electric"}                           # Surge Surfer
STAT_ANSWERS = {                                            # ability -> (what hits it, the stages it answers with)
    154: (lambda m: m["type"] == "Dark", {"atk": 1}), 192: (lambda m: True, {"def": 1}),
    195: (lambda m: m["type"] == "Water", {"def": 2}), 243: (lambda m: m["type"] in ("Fire", "Water"), {"spe": 6}),
    270: (lambda m: m["type"] == "Fire", {"atk": 1})}
BELOW_HALF = {201: ({}, {"spa": 1}), 271: ({"def": -1, "spd": -1}, {"atk": 1, "spa": 1, "spe": 1})}    # Berserk, Anger Shell


def activation(b, body, named=0):
    return queue.encode(0x25, (b,)) + queue.encode(0xC7, (b, named)) + body + queue.encode(0xC8, (b,))


def near(factor):
    return lambda battle, a, t, m: factor


def touches(battle, actor, move):
    from raidbattle import items
    return items.touching(battle, actor, move)


def low(battle, b, part=2):
    return battle.hp[b] * part <= battle.full[b]


def power(battle, actor, target, move):
    """The onBasePower factors of the user's, its allies' and the target's abilities."""
    x, y, flags, kind = battle.b[actor], battle.b[target], move["flags"], move["type"]
    a, special = x.ability, move["category"] == "Special"
    st = battle.status.get(actor, (0,))[0]
    out = [{101: 1.5 if battle.raw_power <= 60 else 0, 89: P12 if "punch" in flags else 0,
            181: P13 if touches(battle, actor, move) else 0, 178: 1.5 if "pulse" in flags else 0,
            292: 1.5 if "slicing" in flags else 0, 244: P13 if "sound" in flags else 0,
            159: P13 if "sand" in battle.sky and kind in ("Rock", "Ground", "Steel") else 0,
            137: 1.5 if st == rounds.PSN and not special else 0, 138: 1.5 if st == rounds.BRN and special else 0,
            148: P13 if target in battle.moved | battle.passed and target != actor else 0,
            SHEER_FORCE: P13 if move.get("sheer") else 0,
            293: (0, 4506, 4915, 5325, 5734, 6144)[min(5, battle.faints[actor])] / 4096}.get(a, 0),
           P12 if move.get("changed") else 0]
    allies = [i for i in battle.b if battle.hp[i] and (i == BOSS) == (actor == BOSS)]
    for i in allies:
        b = battle.b[i].ability
        out.append(1.5 if b == 252 and kind == "Steel" else P13 if i != actor and (b == 249 or b == 217 and special) else 0)
    for aura, element in ((187, "Fairy"), (186, "Dark")):
        if kind == element and any(battle.hp[i] and b.ability == aura for i, b in battle.b.items()):
            turned = any(battle.hp[i] and b.ability == 188 for i, b in battle.b.items())
            out.append(3072 / 4096 if turned else 5448 / 4096)
    if y.ability == 87 and kind == "Fire" and not rounds.breaks(battle, actor, target):
        out.append(1.25)
    return out


def attack(battle, actor, target, move):
    """The onModifyAtk and onModifySpA factors."""
    a, kind, d = battle.b[actor].ability, move["type"], battle.b[target].ability
    physical, breaks = move["category"] == "Physical", rounds.breaks(battle, actor, target)
    allies = [i for i in battle.b if battle.hp[i] and i != actor and (i == BOSS) == (actor == BOSS)]
    out = [{262: P13 if kind == "Electric" else 0, 263: 1.5 if kind == "Dragon" else 0, 276: 1.5 if kind == "Rock" else 0,
            200: 1.5 if kind == "Steel" else 0, 199: 2 if kind == "Water" else 0, 198: 2 if target in battle.fresh else 0,
            255: 1.5 if physical else 0, 288: 5461 / 4096 if physical and "sun" in battle.sky else 0,
            289: 5461 / 4096 if not physical and battle.terrain == "Electric" else 0,
            129: 0.5 if low(battle, actor) else 0, 62: 1.5 if physical and battle.status.get(actor) else 0,
            94: 1.5 if not physical and "sun" in battle.sky else 0,
            112: 0.5 if physical and battle.sent.get(actor, 0) < 5 else 0,
            57: 1.5 if not physical and any(battle.b[i].ability in (57, 58) for i in allies) else 0,
            58: 1.5 if not physical and any(battle.b[i].ability in (57, 58) for i in allies) else 0}.get(a, 0)]
    if not breaks:
        out.append(0.5 if d in (85, 199) and kind == "Fire" else 0)
    ruin = 286 if physical else 284                         # Tablets and Vessel of Ruin: everyone but their kind
    if a != ruin and any(battle.hp[i] and b.ability == ruin for i, b in battle.b.items()):
        out.append(0.75)
    if battle.boost(actor) == (1 if physical else 3):
        out.append(P13)
    return out


def defense(battle, actor, target, move, hits_def):
    d, breaks = battle.b[target].ability, rounds.breaks(battle, actor, target)
    out = [0]
    if hits_def and not breaks:
        out = [{63: 1.5 if battle.status.get(target) else 0, 169: 2, 179: 1.5 if battle.terrain == "Grassy" else 0}.get(d, 0)]
    ruin = 285 if hits_def else 287                         # Sword and Beads of Ruin
    if d != ruin and any(battle.hp[i] and b.ability == ruin for i, b in battle.b.items()):
        out.append(0.75)
    if battle.boost(target) == (2 if hits_def else 4):
        out.append(P13)
    return out


def final(battle, actor, target, move, crit, e):
    """The onModifyDamage factors, the target's then the user's."""
    a, d, flags = battle.b[actor].ability, battle.b[target].ability, move["flags"]
    out, whole = [], battle.hp[target] == battle.full[target]
    if battle.charging.get(target, (0, 0))[1] and move["name"] in ("Gust", "Twister", "Surf", "Whirlpool", "Earthquake", "Magnitude"):
        out.append(2)                                       # it finds its target in the air, under water, underground
    if not rounds.breaks(battle, actor, target):
        out += [0.5 if d == 136 and whole else 0, 0.5 if d == 244 and "sound" in flags else 0,
                (0.5 if touches(battle, actor, move) else 1) * (2 if move["type"] == "Fire" else 1) if d == 218 else 0]
    out += [0.5 if d == 231 and whole else 0, 1.5 if a == 97 and crit else 0, 1.25 if a == 233 and e > 1 else 0]
    out += [0.75 for i, b in battle.b.items() if battle.hp[i] and i != target and b.ability == 132 and
            (i == BOSS) == (target == BOSS)]
    return [0 if n == 1 else n for n in out]


def recast(battle, actor, move):
    """A move whose type its user's ability changes, and Sheer Force's, which loses its secondary effects."""
    a = battle.b[actor].ability
    fixed = move["name"] in ("Judgment", "Multi-Attack", "Natural Gift", "Revelation Dance", "Techno Blast", "Terrain Pulse",
                             "Weather Ball", "Struggle") or move["name"] == "Tera Blast" and battle.tera_of(actor)
    if a in NEW_TYPE and move["type"] == "Normal" and not fixed:
        move = dict(move, type=NEW_TYPE[a], changed=move["category"] != "Status")
    elif a == NORMALIZE and not fixed:
        move = dict(move, type="Normal", changed=move["category"] != "Status")
    elif move["name"] == "Aura Wheel" and battle.b[actor].form == 1:
        move = dict(move, type="Dark")
    elif a == LIQUID_VOICE and "sound" in move["flags"]:
        move = dict(move, type="Water")
    if a == SHEER_FORCE and move["category"] != "Status" and (move.get("secondary") or move.get("secondaries") or "sheer" in move):
        move = {k: v for k, v in move.items() if k not in ("secondary", "secondaries")}
        move["sheer"] = True
    return move


def shifting(battle, b):
    """Whether Shields Down is about to change its form."""
    x = battle.b[b]
    return x.ability == 197 and x.species == 774 and not x.transformed and battle.hp[b] and \
        (2 * battle.hp[b] <= battle.full[b]) != (x.form >= 7)


def shields(battle, b):
    """Shields Down: Minior is in its Meteor form (0-6) above half HP, in its Core form (7-13) from there down; sent in, and
    at every round's end: 0x57 (b, form, 0), 0xac (b), message 842 or 843."""
    if not shifting(battle, b):
        return b""
    x, core = battle.b[b], 2 * battle.hp[b] <= battle.full[b]
    x.form += 7 if core else -7
    x.stats = x.stats[:1] + x.forms[core][1:]
    return activation(b, queue.encode(0x57, (b, x.form, 0)) + queue.encode(0xAC, (b,)) +
                      queue.encode(0xCA, (b, 842 + core, rounds.END) + (0,) * 7))


def retyped(battle, b):
    """A new form has its species' types again: what Soak, Forest's Curse and kin made of them is gone."""
    if b in battle.old_types:
        battle.types[b] = battle.old_types.pop(b)
        battle.grown.discard(b)


def reform(battle, b, form):
    """A battler's new form with its stats; more or fewer HP at their maximum are as many more or fewer now."""
    x = battle.b[b]
    x.form = form
    retyped(battle, b)
    if x.shapes and b == rounds.BOSS:                       # its HP are the raid's
        x.stats = x.stats[:1] + x.shapes[form][1:]
    elif x.shapes:
        more = x.shapes[form][0] - x.stats[0]
        x.stats, battle.full[b] = x.shapes[form], battle.full[b] + more
        battle.hp[b] = battle.hp[b] and max(1, battle.hp[b] + more)


def iced(battle, b, form):
    """Ice Face: broken by a physical hit (form 1), whole again as the snow comes or its holder comes into it (form 0)."""
    reform(battle, b, form)
    return activation(b, queue.encode(0x57, (b, form, 1)) + queue.encode(0xAC, (b,)) + message(b, 76, b))


def relearnt(battle, b, ability):
    if battle.b[b].suppressed:                              # held back by a Gastro Acid, the new one is too
        battle.b[b].suppressed = ability
    else:
        battle.b[b].own = ability
    return queue.encode(0x5F, (b,)) + queue.encode(0x24, (b, ability)) + queue.encode(0x5E, (b, ability))


def shifted(battle, b):
    """Tera Shift: Terapagos comes in and takes its Terastal form, and Tera Shell with it."""
    x = battle.b[b]
    if (x.ability, x.species, x.form) != (307, 1024, 0) or x.transformed or not battle.hp[b]:
        return b""
    reform(battle, b, 1)
    q = queue.encode(0x57, (b, 1, 1)) + queue.encode(0xAC, (b,)) + message(b, 76, b)
    return activation(b, q) + relearnt(battle, b, 308)


MASKS = {0: 301, 1: 303, 2: 302, 3: 304}                    # Ogerpon's mask -> its Embody Aspect


def shone(battle, b):
    """What Terastallizing makes of Ogerpon and Terapagos: -> (the new form, before the 0x20 of every Terastallization;
    the new ability and its entry, after it)."""
    x = battle.b[b]
    if x.transformed or not (x.species == 1017 and x.form in MASKS or x.species == 1024 and x.form == 1):
        return b"", b""
    form, ability = (x.form + 4, MASKS[x.form]) if x.species == 1017 else (2, 309)
    x.first = 307 if x.species == 1024 else battle.born.get(b, (x.suppressed or x.own,))[0]
    reform(battle, b, form)
    entry = relearnt(battle, b, ability)
    return queue.encode(0x57, (b, form, 1)), entry + (zeroed(battle, b) if x.ability == 309 else rounds.arrival(battle, x))


def unshone(battle, b):
    """A faint gives Ogerpon and Terapagos their first form and ability back."""
    x = battle.b[b]
    if x.transformed or not (x.species == 1017 and x.form > 3 or x.species == 1024 and x.form == 2):
        return b""
    reform(battle, b, x.form - 4 if x.species == 1017 else 0)
    x.own = x.first
    battle.born.pop(b, None)
    return queue.encode(0x57, (b, x.form, 0))


def zeroed(battle, b):
    """Teraform Zero: the weather, then the terrain, are over."""
    battle.weather_left = 1
    q = rounds.weather_end(battle)
    if battle.terrain:
        battle.terrain_left = 1
        q += rounds.terrain_end(battle)
    return activation(b, q) if q else b""


def shelled(battle, actor, target, move):
    """Tera Shell: a move that finds its holder at full HP is not very effective, every hit of it; a resisted one is let be."""
    if (battle.b[target].ability, battle.b[target].species) != (308, 1024) or battle.hp[target] != battle.full[target] or move["name"] == "Struggle" or \
            target in battle.subs or rounds.breaks(battle, actor, target) or battle.matchup(move, target) < 1:
        return b""
    battle.shells.add(target)
    return activation(target, message(target, 1069, target))


def hungry(battle, order):
    """Hunger Switch: Morpeko changes form at the end of every round it acts in, unless Terastallized: 0x57 (b, form, 0), 0xac (b)."""
    q = b""
    for b in order:
        x = battle.b[b]
        if x.ability == 258 and x.species == 877 and battle.hp[b] and b not in battle.origin and not battle.tera_of(b):
            x.form ^= 1
            retyped(battle, b)
            q += queue.encode(0x57, (b, x.form, 0)) + queue.encode(0xAC, (b,))
    return q


def unshielded(battle, actor, move):
    """Unseen Fist's contact moves: 0x67 then 0x68 (A, k) for the four protections it goes through."""
    if battle.b[actor].ability != UNSEEN_FIST or "contact" not in move["flags"]:
        return b""
    side = 0 if actor == BOSS else 1                        # the side it hits
    return b"".join(queue.encode(c, (side, k)) for c in (0x67, 0x68) for k in (9, 10, 15, 16))


def protean(battle, actor, move):
    """Protean and Libero, once per time sent out: 0x1a (A, 0, type word) and message 288 inside the activation, after 0x7b;
    0xc9's last argument is then 1."""
    kind = move["type"]
    if battle.b[actor].ability not in PROTEAN or actor in battle.changed or battle.tera_of(actor) or kind == "???":
        return b""
    t = rounds.TYPES.index(kind)
    if battle.types[actor] == [kind]:                       # its only type already: 0x1a alone, and its one time is not spent
        return queue.encode(0x1A, (actor, 0, t | t << 5 | 18 << 10))
    battle.changed.add(actor)
    battle.old_types.setdefault(actor, list(battle.types[actor]))
    battle.types[actor] = [kind]
    return queue.encode(0x1A, (actor, 0, t | t << 5 | 18 << 10)) + activation(actor, message(actor, 288, actor, t))


def hurt(battle, b, by, amount, code, words):
    """Damage an ability deals: 0x01 (b, its owner, amount, code), 0x9a (b, -amount), its message."""
    if battle.b[b].ability == rounds.MAGIC_GUARD:
        return b""
    battle.hp[b] = max(0, battle.hp[b] - amount)
    return queue.encode(0x01, (b, by, amount, code)) + queue.encode(0x9A, (b, -amount & 0xFFFFFFFF)) + words


def fell(battle, b, by):
    """The knockout of a battler an effect took to 0 HP; `by` the battler that effect came from."""
    return rounds.residual_down(battle, b, by) if not battle.hp[b] else b""


def gas_in(battle, b):
    """Neutralizing Gas, first of all the entries: the field condition 9 and message 889, a second holder's 0x31."""
    if battle.b[b].own != 256 or battle.b[b].suppressed or b in battle.gas or not battle.hp[b]:
        return b""
    q = queue.encode(0x31, (9, b)) if battle.gas else queue.encode(0x69, (9, 0)) + queue.encode(0x30, (9, 0, 3 + 8 * b, b))
    battle.gas.append(b)
    return activation(b, q + queue.encode(0xCA, (b, 889, b, rounds.END) + (0,) * 6))


def gassed(battle):
    """Who stands with an ability the gas holds back."""
    return [i for i in rounds.standing(battle) if battle.b[i].own and battle.gas and not battle.b[i].ability]


def shield_mark(b):
    return queue.encode(0x1E, (b, 29)) + queue.encode(0x7D, (29, b, 0, 0))


def shielded(b):
    """An Ability Shield keeps its holder's ability: message 1015."""
    return message(b, 1015, b, 1881)


def gas_spread(battle):
    """After the first gas: each Ability Shield speaks, in id order, then the others are sorted and what their abilities
    held up (the four of Ruin) goes."""
    q = b"".join(shielded(i) + shield_mark(i) for i in rounds.standing(battle) if battle.b[i].item == 1881)
    left = rounds.speed_order(battle, gassed(battle), battle.speed)
    for k, i in enumerate(left):
        n = rounds.RUIN_FIELD.get(battle.b[i].own, 0)
        if n and battle.entered:
            q += queue.encode(0x33, (i, n))
            if not any(rounds.RUIN_FIELD.get(battle.b[o].own) == n for o in left[k + 1:]) and \
                    not any(rounds.RUIN_FIELD.get(battle.b[o].ability) == n for o in rounds.standing(battle)):
                q += queue.encode(0x6A, (n,))
    return q


def gas_out(battle, b):
    """The gas gone with its last holder: 0x6a (9), message 890, then the abilities it held back enter, in speed order."""
    if b not in battle.gas:
        return b""
    held = gassed(battle)
    battle.gas.remove(b)
    if battle.gas:
        return b""
    q = queue.encode(0x6A, (9,)) + queue.encode(0xCA, (b, 890, rounds.END) + (0,) * 7)
    battle.arriving = True                                  # Slow Start has not set in yet
    order = rounds.speed_order(battle, rounds.standing(battle), battle.speed)
    battle.arriving = False
    return q + b"".join(entering(battle, i) for i in order if i in held)


def entering(battle, b):
    """An ability its holder has just got, or got back, enters as when sent out, but for those that only do then."""
    from raidbattle import start
    x = battle.b[b]
    if x.ability in ONLY_SENT_OUT:
        return b""
    if x.ability == 54:                                     # Truant loafs at once when its holder has moved this turn
        (battle.loafing.add if b in battle.moved else battle.loafing.discard)(b)
    if x.ability == start.UNNERVE:
        return start.unnerve(x)
    copied, x.base_ability = x.base_ability, 0              # its Trace or Imposter has come already
    q = rounds.arrival(battle, x, {i: y for i, y in battle.b.items() if battle.hp[i]})
    x.base_ability = x.base_ability or copied
    return q


def given(battle, b, new, words):
    """`b`'s ability made `new`: 0x89 (b, old, new), the move's message, the gas it held up gone, 0x5f, 0x24 and 0x5e
    of the new one, 0xc8, then its entry."""
    from raidbattle import lasting
    lasting.born(battle, b)
    x = battle.b[b]
    q = queue.encode(0x89, (b, x.suppressed or x.own, new)) + words + gas_lost(battle, b)
    if x.suppressed:                                        # an ability a raid action holds back is replaced all the same
        x.suppressed = new
    else:
        x.ability = new
    q += queue.encode(0x5F, (b,)) + queue.encode(0x24, (b, new)) + queue.encode(0x5E, (b, new)) + queue.encode(0xC8, (b,))
    return q + entering(battle, b)


ONLY_SENT_OUT = frozenset((13, 76, 150, 293))               # Showdown onSwitchIn: Cloud Nine, Air Lock, Imposter, Supreme Overlord


def gas_lost(battle, b):
    """A standing holder whose ability went: 0x33 (b, 9) and what the gas held back."""
    return queue.encode(0x33, (b, 9)) + gas_out(battle, b) if b in battle.gas else b""


def inherited(battle, victim, ability):
    """Receiver and Power of Alchemy: a fallen ally's ability becomes the holder's, message 445."""
    from raidbattle import start
    q = b""
    for b in sorted(battle.b):
        x = battle.b[b]
        if x.ability not in (222, 223) or not battle.hp[b] or b == victim or (b == rounds.BOSS) != (victim == rounds.BOSS):
            continue
        if not ability or ability in rounds.CANT_SUPPRESS or ability in start.UNTRACEABLE:
            continue
        old, x.ability = x.ability, ability
        battle.lent.setdefault(b, old)
        q += queue.encode(0x25, (b,)) + queue.encode(0xC7, (b, ability)) + queue.encode(0x89, (b, old, ability))
        q += message(b, 445, victim, ability) + queue.encode(0x5F, (b,)) + queue.encode(0x24, (b, ability))
        q += queue.encode(0x5E, (b, ability)) + queue.encode(0xC8, (b,)) + start.ability_in(x, battle.b, battle.stages, battle)
        q += queue.encode(0xC8, (b,))
    return q


def drained(battle, actor, target, amount):
    """Liquid Ooze: a drain hurts the drainer, inside its activation, message 152."""
    if battle.b[actor].ability == rounds.MAGIC_GUARD:
        return b""
    return activation(target, hurt(battle, actor, target, amount, 26, message(actor, 152, actor))) + fell(battle, actor, target)


LAST_WORDS = frozenset((27, 106, 215, 241, 253, 269, 295))                               # abilities that answer the hit that knocks the boss out
DYING_WORDS = LAST_WORDS | {130, 152, 238, 254, 268}                      # and a player's Pokemon


def caught(battle, b, move):
    """Gulp Missile: Cramorant comes out of its Surf or Dive with an Arrokuda (form 1), or a Pikachu from half HP down (form 2)."""
    x = battle.b[b]
    if (x.ability, x.species, x.form) != (241, 845, 0) or x.transformed or move["name"] not in ("Surf", "Dive"):
        return b""
    x.form = 2 if 2 * battle.hp[b] <= battle.full[b] else 1
    retyped(battle, b)
    battle.catching.add(b)
    return queue.encode(0x57, (b, x.form, 0))


def spat(battle, actor, target):
    """Its catch spat at who hits it: a quarter of that one's HP, then its Defense down, or a paralysis."""
    x = battle.b[target]
    if x.species != 845 or not x.form or x.transformed:
        return b""
    prey, x.form = x.form, 0
    retyped(battle, target)
    q = queue.encode(0x57, (target, 0, 0)) + queue.encode(0xA8, (POSITION[target], POSITION[actor], 139 + prey))
    q += hurt(battle, actor, target, max(1, battle.b[actor].stats[0] // 4), 0, b"")
    if not battle.hp[actor]:                                # it falls after the one it hit
        battle.choked = True
        return q
    return q + (rounds.stat_drop(battle, target, actor, {"def": -1}) if prey == 1 else rounds.inflict(battle, target, actor, "par"))


def answer(battle, actor, target, number, move, crit, dmg, faint):
    """What the target's ability does right after a hit's secondary effects, before a knockout's commands."""
    a, x = battle.b[target].ability, battle.b[actor]
    contact, r = touches(battle, actor, move), battle.rng
    if faint and a not in DYING_WORDS - {106, 215} or a in (106, 215) and not battle.hp[target]:
        if a == 106 and contact and not any(battle.hp[i] and b.ability == 6 for i, b in battle.b.items()):
            body = hurt(battle, actor, target, max(1, x.stats[0] // 4), 22, message(actor, 135, actor))
            return activation(target, body) + fell(battle, actor, target) if body else b""
        if a == 215:
            body = hurt(battle, actor, target, dmg, 27, message(actor, 135, actor))
            return activation(target, body) + fell(battle, actor, target) if body else b""
        return b""
    if a == 241:
        return spat(battle, actor, target)
    if a in STAT_ANSWERS and STAT_ANSWERS[a][0](move):
        body = rounds.raise_stats(battle, target, STAT_ANSWERS[a][1], secondary=True)
        return activation(target, body) if body else b""
    if a == 133 and move["category"] == "Physical":         # Weak Armor
        if battle.stages[target][2] == -6 and battle.stages[target][5] == 6:
            return b""
        body = rounds.stat_drop(battle, target, target, {"def": -1}, secondary=False, own=True)
        body += rounds.raise_stats(battle, target, {"spe": 2})
        return activation(target, body) if body else b""
    if a == 83 and crit and battle.stages[target][1] < 6:   # Anger Point: +6, shown whole
        battle.stages[target][1] = 6
        return activation(target, queue.encode(0x0C, (target, 1, 6)) + queue.encode(0x92, (target, 1, 6, 0)) +
                          message(target, 160, target))
    if a == 130:                                            # Cursed Body: Disable, 30 in 100
        if 13 in battle.marks[actor] or move["name"] == "Struggle" or number not in x.moves:
            return b""
        if not r.chance(30):
            return b""
        veil = next((i for i in sorted(battle.b) if battle.b[i].ability == 165 and battle.hp[i] and (i == BOSS) == (actor == BOSS)), None)
        if veil is not None:                                # an ally's Aroma Veil
            return activation(veil, message(veil, 372, actor))
        battle.marks[actor][13] = [4, target, number]
        return activation(target, queue.encode(0x13, (actor, 13, 0, number << 9 | 34, target)) +
                          message(target, 197, actor, number))
    if a == 27:                                             # Effect Spore: a hit without contact draws too
        if "Grass" in battle.defending(actor) or x.ability == 142:
            return b""
        n = r.below(30)                                     # the status first, a sleep's turns, then the chance
        name = "slp" if n < 11 else "par" if n < 21 else "psn"
        turns = 2 + r.duration(3) if name == "slp" else 0
        body = rounds.inflict(battle, target, actor, name, turns) if contact and r.chance(30) else b""
        return activation(target, body) if body else b""
    if a in (152, 268, 254) and contact:                    # Mummy, Lingering Aroma, Wandering Spirit
        old = x.ability
        if old in rounds.CANT_SUPPRESS or old == a or not old or x.base_ability:
            return b""
        battle.lent.setdefault(actor, old)
        x.ability = a
        if a == 254:
            battle.lent.setdefault(target, a)
            battle.b[target].ability = old
            if old in rounds.CANT_SUPPRESS:
                raise Unsupported("Wandering Spirit taking an ability")
            q = queue.encode(0x8A, (target, actor, a, old)) + message(target, 169, target)
            q += queue.encode(0x58, (target, actor, old, a)) + queue.encode(0x60, (target, actor))
            from raidbattle import start                    # what it took acts at once
            return q + (start.ability_in(battle.b[target], battle.b, battle.stages, battle) if battle.hp[target] else b"")
        body = queue.encode(0x89, (actor, old, a)) + message(target, 1018 if a == 268 else 154, actor) + queue.encode(0x5F, (actor,))
        body += queue.encode(0x24, (actor, a)) + queue.encode(0x5E, (actor, a)) + queue.encode(0xC8, (actor,))
        return activation(target, body, a)
    if a == 253 and contact:                                # Perish Body
        both = [b for b in (actor, target) if 20 not in battle.marks[b] and battle.hp[b]]
        if actor not in both:
            return b""
        for b in both:
            battle.marks[b][20] = [4, target, 0]
        return b"".join(queue.encode(0x13, (b, 20, 0, 34, target)) for b in both) + \
            activation(target, queue.encode(0xCA, (target, 888, rounds.END) + (0,) * 7))
    if a == 238:                                            # Cotton Down: everyone's Speed, its owner's last
        body = b""
        for b in [*sorted(i for i in battle.b if i != target), *([target] if target != BOSS else [])]:
            if battle.hp[b]:
                body += rounds.stat_drop(battle, target, b, {"spe": -1}, secondary=False, own=b == target)
        return activation(target, body)
    if a == 269 and battle.terrain != "Grassy":             # Seed Sower
        from raidbattle import items
        shown = rounds.terrain_start(battle, "Grassy", target, bare=True)
        return activation(target, shown) + climate(battle) + items.grown(battle)
    if a == 280 or a == 277 and "wind" in move["flags"]:    # Electromorphosis, Wind Power
        return struck_by_wind(battle, target, number)
    if a == 295 and move["category"] == "Physical":         # Toxic Debris
        there = int(target != BOSS)
        if battle.hazards[there, 7] >= 2:
            return b""
        battle.hazards[there, 7] += 1
        q = queue.encode(0x4A, (there, 7, 0, 1, target)) + queue.encode(0x65, (there, 7, 0, 1, target))
        q += queue.encode(0xA9, (POSITION[target], 0 if target == BOSS else 4, 154))
        return q + activation(target, queue.encode(0xCA, (target, 655, there, rounds.END) + (0,) * 6))
    return b""


def struck_by_wind(battle, b, number):
    """Electromorphosis and Wind Power: charged for the next Electric move."""
    battle.charged.add(b)
    return activation(b, message(b, 1024, b, number)) + queue.encode(0x1E, (b, 20)) + queue.encode(0x7D, (20, b, 0, 0))


ENERGY = {281: ("sun", 1036, 1037), 282: ("Electric", 1039, 1040)}     # Protosynthesis, Quark Drive
BOOSTED = {1: 1053, 2: 1054, 3: 1055, 4: 1056, 5: 1057}
STAGE_STAT = {1: 1, 2: 2, 3: 4, 4: 5, 5: 3}                 # stage index -> stats index


def energised(battle, b, words=0):
    """Protosynthesis in the sun, Quark Drive on Electric Terrain: the battler's best stat, stages counted, up."""
    from raidbattle import rounds as r_
    best = max((1, 2, 3, 4, 5), key=lambda s: r_.staged(battle.b[b].stats[STAGE_STAT[s]], battle.stages[b][s]))
    battle.energy[b] = best
    a = battle.b[b].ability
    return activation(b, message(b, words or ENERGY[a][1], b) + message(b, BOOSTED[best], b))


def mended(battle, order=None, by=None):
    """The snow that comes, or that its holder comes into, makes a broken Ice Face whole; not a Mold Breaker's."""
    q = b""
    for b in order or sorted((i for i in sorted(battle.b) if battle.hp[i]), key=battle.speed, reverse=True):
        x = battle.b[b]
        if (x.ability, x.species, x.form) == (248, 875, 1) and "snow" in battle.sky and battle.hp[b] and not x.transformed and \
                (by is None or not rounds.breaks(battle, by, b)):
            q += iced(battle, b, 0)
    return q


def climate(battle, order=None):
    """After a weather or terrain changed: the battlers whose Protosynthesis or Quark Drive starts or ends."""
    from raidbattle import items
    q = b""
    for b in order or sorted((i for i in sorted(battle.b) if battle.hp[i]), key=battle.speed, reverse=True):
        a = battle.b[b].ability
        if a not in ENERGY or not battle.hp[b] or battle.b[b].transformed:
            continue
        up = "sun" in battle.sky if a == 281 else battle.terrain == "Electric"
        if up and b not in battle.energy:
            q += energised(battle, b)
        elif not up and b in battle.energy and b not in battle.boosted:
            del battle.energy[b]
            q += message(b, ENERGY[a][2], b) + items.energised(battle, b)       # its own Booster Energy takes over
    return q


def touch(battle, actor, target, move):
    """The user's Poison Touch or Toxic Chain after its hit: 30 in 100."""
    a = battle.b[actor].ability
    if a == rounds.POISON_TOUCH and touches(battle, actor, move) or a == 305:
        if battle.b[target].ability == rounds.SHIELD_DUST or a == 305 and battle.status.get(target):
            return b""                                      # no draw
        if battle.rng.chance(30):
            name = "tox" if a == 305 else "psn"
            body = rounds.inflict(battle, actor, target, name, chained=121)       # Toxic Chain's own count
            if body and name == "psn":                      # its own message, 157
                body = queue.encode(0x13, (target, 5, 0, 1, actor)) + queue.encode(0x90, (target, 5)) + \
                    queue.encode(0xA7, (POSITION[target], 43)) + message(actor, 157, target)
            return activation(actor, body) if body else b""
    return b""


def halved(battle, target, before):
    """Berserk and Anger Shell, after 0xd1, when a hit takes its holder to half its HP or below."""
    a = battle.b[target].ability
    if a in (193, 194) and battle.hp[target] and before * 2 > battle.full[target] >= battle.hp[target] * 2:
        raise Unsupported("Wimp Out or Emergency Exit")
    if a not in BELOW_HALF or not battle.hp[target] or before * 2 <= battle.full[target] or not low(battle, target):
        return b""
    down, up = BELOW_HALF[a]
    body = rounds.raise_stats(battle, target, up, secondary=True)
    if down:
        body += rounds.stat_drop(battle, target, target, down, secondary=True, own=True)
    return activation(target, body) if body else b""


def opportunism(battle, before):
    """Opportunist after an action that raised a foe's stats: the same raises, in its activation."""
    if battle.said and battle.said[-1] in ("Haze", "Clear Smog", "Topsy-Turvy"):           # stages brought back to 0 are no raise
        return b""
    q, was = b"", {b: list(n) for b, n in battle.stages.items()}
    names = {n: k for k, n in rounds.STATS.items()}
    for b in sorted(battle.b):
        if battle.b[b].ability == 290 and battle.hp[b]:
            up = {names[s]: n for s in names for n in [sum(max(0, was[f][s] - before[f][s]) for f in battle.b
                                                           if (f == BOSS) != (b == BOSS) and battle.hp[f])] if n}
            for stat, n in up.items():                      # one activation per stat
                body = rounds.raise_stats(battle, b, {stat: n}, secondary=True)
                q += activation(b, body) if body else b""
    return q


def cured(battle, b, by=None, own=False):
    """A status an ability takes away: 0x14 (b), 0x90 (b, 0) and the status's own message, or of the move of battler `by`;
    `own` for Shed Skin, Hydration and Healer, which show the move's but for sleep and frost."""
    cond = battle.status.pop(b)[0]
    words = {rounds.PAR: 96, rounds.SLP: 105, rounds.FRZ: 99, rounds.BRN: 91, rounds.PSN: 85}[cond]
    words -= 2 * bool(cond not in (rounds.SLP, rounds.FRZ) if own else by)
    return queue.encode(0x14, (b,)) + queue.encode(0x90, (b, 0)) + message(by or b, words, b)


# the status each ability keeps off: gone when the ability comes back
KEPT_OFF = {7: rounds.PAR, 15: rounds.SLP, 72: rounds.SLP, 17: rounds.PSN, 257: rounds.PSN, 41: rounds.BRN, 199: rounds.BRN,
            40: rounds.FRZ}


def relieved(battle):
    """After an action, a battler whose ability refuses the status it has (the ability was away) is rid of it."""
    q = b""
    for b in sorted(battle.b):
        a = battle.b[b].ability
        if not battle.hp[b]:
            continue
        if battle.status.get(b) and KEPT_OFF.get(a) == battle.status[b][0]:
            q += activation(b, cured(battle, b))
        if a == 20 and battle.confused.pop(b, None):
            q += activation(b, queue.encode(0x15, (b, 6)) + message(b, 118, b))
    return q


def cures(battle, b):
    """Shed Skin (33 in 100), Hydration in the rain and Healer (30 in 100 for each ally with a status) at a turn's end."""
    a = battle.b[b].ability
    if not battle.hp[b]:
        return b""
    if a == 61 and battle.status.get(b) and battle.rng.chance(33) or a == 93 and battle.status.get(b) and "rain" in battle.sky:
        return activation(b, cured(battle, b, own=True))
    q = b""
    if a == 131:
        ring = [rounds.BATTLER_AT[(POSITION[b] + n) % 4] for n in (1, 2, 3)] if b != BOSS else []        # from the next one on
        for i in ring:
            if battle.hp[i] and battle.status.get(i) and battle.rng.chance(30):
                q += activation(b, cured(battle, i, by=b, own=True))
    return q


def slow(battle, acted):
    """Slow Start ends with the fifth round its holder acts in: message 166."""
    q = b""
    for b in sorted(battle.b):
        if battle.b[b].ability == 112 and b in acted and battle.hp[b] and battle.sent.get(b, 0) < 5:
            battle.sent[b] = battle.sent.get(b, 0) + 1
            if battle.sent[b] == 5:
                q += message(0, 166, b)
    return q


def dazzled(battle, actor, number, position, move):
    """A priority move at the side of Dazzling, Queenly Majesty or Armor Tail: refused before it runs, message 292."""
    if move["target"] in ("self", "allySide", "allyTeam", "all", "foeSide", "adjacentAlly", "adjacentAllyOrSelf") or \
            rounds.priority(battle, actor, number) <= 0 or battle.b[actor].ability in rounds.MOLD_BREAKERS:
        return None
    for b in sorted(battle.b):
        if battle.b[b].ability in (219, 214, 296) and battle.hp[b] and (b == BOSS) != (actor == BOSS):
            from raidbattle import moves
            return moves.denied(battle, actor, number, position, move, activation(b, message(b, 292, actor, number)))
    return None


def weather_end(battle, order):
    """Rain Dish, Ice Body, Dry Skin and Solar Power at a turn's end, in speed order."""
    from raidbattle.moves import heal
    q, sky = b"", battle.sky
    for b in order:
        a, full = battle.b[b].ability, battle.b[b].stats[0]
        if not battle.hp[b]:
            continue
        cure = 16 if a == 44 and "rain" in sky or a == 115 and "snow" in sky else 8 if a == 87 and "rain" in sky else 0
        if cure and battle.hp[b] < battle.full[b]:
            if b in battle.healblock:
                raise Unsupported("a weather heal under Heal Block")
            q += activation(b, heal(battle, b, max(1, full // cure), b""))
        elif a in (87, 94) and "sun" in sky:
            by = battle.weather_by                          # the damage is the sun's, from the battler that set it
            q += activation(b, hurt(battle, b, by, max(1, full // 8), {87: 24, 94: 23}[a], b"") + fell(battle, b, by))
    return q
