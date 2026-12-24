"""The battle-start message (0x11): its body is a command queue (pokeldn docs/sv_raid.md, The server
command queue). Each battler is sent out in id order; then the switch-in events run in speed order."""
from raidbattle import queue
from raidbattle.battlers import QUIET_ABILITIES
from raidbattle.server import Unsupported

PRESSURE, OWN_TEMPO, INNER_FOCUS, INTIMIDATE, DEFIANT, FRISK = 46, 20, 39, 22, 128, 119
CONTRARY, COMPETITIVE, MIRROR_ARMOR, SPA = 126, 172, 240, 3
UNNERVE, ANTICIPATION = 127, 107
MESSAGE_UNNERVE, MESSAGE_ANTICIPATION = 679, 145
BOSS = 2
ATK = 1
# a target's answer to Intimidate: Own Tempo and Inner Focus block it, Contrary turns it into a raise,
# Defiant and Competitive raise a stat 2, Mirror Armor sends it back; these are refused
STEADFAST = frozenset({12, 20, 39, 52, 113})                # Oblivious, Own Tempo, Inner Focus, Hyper Cutter, Scrappy: message 69
INTIMIDATE_ANSWERS = STEADFAST | {29, 73, 86, 155, 230, 275, 283, OWN_TEMPO, INNER_FOCUS, CONTRARY, DEFIANT, COMPETITIVE, MIRROR_ARMOR}
# a drop that only Intimidate's answers are known for
SYRUP_REFUSED = frozenset((29, 73, 86, 126, 128, 172, 230, 240))      # Clear Body and kin, Simple, Contrary, Defiant, Competitive, Mirror Armor
# switch-in abilities measured on the oracle corpus: ability -> its event
ANNOUNCED = {104: 147, 164: 167, 163: 168, 213: 446}        # Mold Breaker, Teravolt, Turboblaze, Comatose
WEATHER_LOCK, MESSAGE_WEATHER_LOCK = frozenset({13, 76}), 590   # Cloud Nine, Air Lock
# raises its own stat one stage: ability -> (stat, message, the 0x22 that follows it or None)
SELF_BOOST = {234: (1, 11, 4), 235: (2, 12, 5), 301: (5, 1062, None), 302: (1, 1063, None), 303: (4, 1064, None), 304: (2, 1065, None)}
DOWNLOAD, SUPERSWEET_SYRUP, EVASION = 88, 306, 7
# weather: ability -> (weather, message after it or None); 1 sun, 2 rain, 3 snow, 4 sand
WEATHER = {70: (1, None), 2: (2, None), 117: (3, None), 45: (4, None), 288: (1, 1041)}
# terrain: ability -> (terrain, message, its command); 2 Misty, 3 Electric, 4 Psychic
WORDS = {112: 165, 186: 378, 187: 379, 188: 388}          # Slow Start, Dark Aura, Fairy Aura, Aura Break
RUIN = {284: (10, 1021), 285: (11, 1020), 286: (12, 1022), 287: (13, 1023)}      # the four of Ruin: 0x69, 0x30, their message
AS_ONE, CURIOUS_MEDICINE, COSTAR, FOREWARN = {266: 264, 267: 265}, 261, 294, 108
TERRAIN = {229: (1, 704, 0xCA), 228: (2, 706, 0xCA), 226: (3, 708, 0xCA), 227: (4, 828, 0xCA), 289: (3, 1043, 0xCB)}
# quiet at switch-in in the oracle corpus, beyond battlers.QUIET_ABILITIES
QUIET_TOO = frozenset({
    16, 21, 23, 25, 40, 59, 64, 73, 90, 96, 99, 111, 113, 116, 122, 123, 129, 134, 136, 138, 147, 152, 160, 161, 162, 169, 174, 176, 179, 182, 183, 184, 185, 192, 193, 194, 200, 204, 205, 207, 208, 209, 210, 211, 214, 215, 217, 219, 221, 222, 224, 225, 230, 231, 233, 236, 237, 238, 239, 240, 242, 244, 248, 249, 251, 253, 254, 255, 257, 258, 259, 263, 264, 268, 269, 271, 275, 276, 278, 280, 283, 290, 293, 296, 297, 300, 301, 307, 308, 309, 310})
AIR_BALLOON = 541
OGERPON = 1017
TRACE, IMPOSTER, MESSAGE_TRANSFORM = 36, 150, 213
# Showdown abilities.ts, flags failstrace and notrace: never copied
UNTRACEABLE = frozenset({36, 59, 121, 122, 149, 150, 161, 176, 197, 208, 209, 210, 211, 213, 222, 223, 225, 248, 256,
                         258, 266, 267, 278, 279, 281, 282, 301, 302, 303, 304, 307, 308, 309, 310})
SHIELDS_DOWN = 197
QUIET_ITEMS = frozenset({0, 234, 247, 270, 275})           # and items.APPLIED
MESSAGE_PRESSURE, MESSAGE_AIR_BALLOON = 162, 137
END = 0xFFFF0000


def message(battler, text, *params):
    """Command 0xcb: a battle message `text` about `battler`, its parameters ended by END."""
    args = (battler, text, *params, END)
    return queue.encode(0xCB, args + (0,) * (10 - len(args)))


def send_out(b):
    return b"".join([queue.encode(0x3D, (b.id - 1,)), queue.encode(0x16, (b.id - 1, 0, 0, 0)),
                     queue.encode(0x5E, (b.id, b.base_ability or b.own)), halves(b), queue.encode(0x61, (b.id,)),
                     queue.encode(0x6B, (b.id,)), queue.encode(0x4E, (b.id,))])


def halves(b):
    """As One names the two abilities it is made of: Unnerve, then Chilling or Grim Neigh."""
    return b"".join(queue.encode(0x5E, (b.id, a)) for a in (UNNERVE, AS_ONE[b.ability])) if b.ability in AS_ONE else b""


def ability_event(b, body, shown=0):
    """An ability's activation: 0x25 and 0xc7 open it, 0xc8 closes it; Unnerve shows its id in 0xc7."""
    return queue.encode(0x25, (b.id,)) + queue.encode(0xC7, (b.id, shown)) + body + queue.encode(0xC8, (b.id,))


def unnerve(b):
    """Unnerve runs before every speed-ordered event; message 679 names the foes' side (1 the boss's)."""
    args = (b.id, MESSAGE_UNNERVE, int(b.id != BOSS), END)
    return ability_event(b, queue.encode(0xCA, args + (0,) * (10 - len(args))), UNNERVE)


def anticipation(b, battlers, battle):
    """Anticipation shudders (message 145) when a foe knows a damaging move super effective on it, or
    a one-hit KO move (Showdown abilities.ts, anticipation)."""
    from raidbattle import rounds
    if battle is None:
        raise Unsupported("Anticipation needs the battlers' types")
    for f in foes(b, battlers):
        for m in f.moves:
            move = rounds.MOVES.get(m)
            if not m or move is None:
                continue
            if "ohko" in move["callbacks"] or (move["category"] != "Status" and battle.effectiveness(move["type"], b.id) > 1):
                return ability_event(b, message(b.id, MESSAGE_ANTICIPATION, b.id))
    return b""


def forewarn(b, battlers, battle):
    """Forewarn names the strongest move of its foes (message 144), one drawn among equals (Showdown abilities.ts)."""
    from raidbattle import rounds
    best, moves = 1, []
    for f in foes(b, battlers):
        for m in f.moves:
            move = rounds.MOVES.get(m)
            if not m or move is None:
                continue
            n = 150 if "ohko" in move["callbacks"] else 120 if move["name"] in ("Counter", "Mirror Coat", "Metal Burst") else \
                move["basePower"] or (80 if move["category"] != "Status" else 1)
            if n > best:
                best, moves = n, []
            if n == best:
                moves.append((f.id, m))
    if len(moves) > 1 and battle is None:
        raise Unsupported("Forewarn needs the battle's generator")
    if battle is None:
        f, m = moves[0]
    else:                                                   # the body is built twice, its draw is one
        if b.id not in battle.forewarned:
            battle.forewarned[b.id] = moves[battle.rng.below(len(moves)) if len(moves) > 1 else 0]
        f, m = battle.forewarned[b.id]
    return ability_event(b, message(b.id, 144, f, m))


def side_message(b, text):
    """Command 0xca: a message about `b` with no other parameter."""
    return queue.encode(0xCA, (b.id, text, END) + (0,) * 7)


def boost(b, stat, text, stages):
    stages[b.id][stat] += 1
    return queue.encode(0x0C, (b.id, stat, 1)) + queue.encode(0x92, (b.id, stat, 1, 0)) + message(b.id, text, b.id)


def download(b, battlers, stages):
    """Download raises Attack when the foes' Defense totals less than their Special Defense, else
    Special Attack (Showdown abilities.ts, download)."""
    fs = foes(b, battlers)
    stat = 1 if sum(f.stats[2] for f in fs) < sum(f.stats[5] for f in fs) else 3
    return ability_event(b, boost(b, stat, 10 + stat, stages))


def syrup(b, battlers, stages, battle=None):
    """Supersweet Syrup: message 1066, then each foe in id order loses 1 evasion (message 38); 0x22 (b, 8)."""
    out = message(b.id, 1066, b.id)
    for f in foes(b, battlers):
        if f.ability in SYRUP_REFUSED and battle is not None:
            from raidbattle import rounds
            out += rounds.stat_drop(battle, b.id, f.id, {"evasion": -1}, secondary=False)
            continue
        if f.ability in SYRUP_REFUSED:
            raise Unsupported(f"battler {f.id}'s ability {f.ability} answers Supersweet Syrup")
        out += queue.encode(0x0D, (f.id, EVASION, 1)) + queue.encode(0x93, (f.id, EVASION, 1, 0))
        out += message(b.id, 38, f.id, EVASION)
        stages[f.id][EVASION] -= 1
    return ability_event(b, out) + queue.encode(0x22, (b.id, 8))


WEATHER_NAMES = {1: "sun", 2: "rain", 3: "snow", 4: "sand"}
PROTOSYNTHESIS, QUARK_DRIVE = 281, 282


def weather(b, field, battle=None):
    w, text = WEATHER[b.ability]
    if WEATHER_NAMES[w] in field:                           # already there: only Orichalcum Pulse says so
        return ability_event(b, message(b.id, text + 1, b.id)) if text and (battle is None or battle.sky) else b""
    field.clear()
    field.add(WEATHER_NAMES[w])
    out = queue.encode(0x6A, (0,)) + queue.encode(0x69, (0, w)) + queue.encode(0x79, (w, 5, 0, b.id, 0))
    out += queue.encode(0x88, (w, b.id, 0))
    if battle is not None:
        from raidbattle import traits
        from raidbattle import items
        out += traits.mended(battle, None, b.id) if w == 3 else b""
        out += traits.climate(battle)                       # a change of weather is when a Booster Energy goes
        out += b"".join(items.energised(battle, i) for i in sorted(battle.b, key=battle.speed, reverse=True) if battle.b[i].ability == PROTOSYNTHESIS)
    return ability_event(b, out + (message(b.id, text, b.id) if text else b""))


def terrain(b, battle):
    t, text, command = TERRAIN[b.ability]
    if battle is not None and battle.terrain == {1: "Grassy", 2: "Misty", 3: "Electric", 4: "Psychic"}[t]:
        return ability_event(b, message(b.id, text + 1, b.id)) if command == 0xCB else b""      # Hadron Engine says so
    if battle is not None:
        battle.terrain, battle.terrain_left = {1: "Grassy", 2: "Misty", 3: "Electric", 4: "Psychic"}[t], 5
    out = queue.encode(0x32, (t, 0, 42, b.id)) + queue.encode(0x6A, (8,)) + queue.encode(0xB2, (0,))
    out += queue.encode(0xAA, (t,)) + queue.encode(0x69, (8, t))
    out += side_message(b, text) if command == 0xCA else message(b.id, text, b.id)
    return ability_event(b, out)


def foes(b, battlers):
    return [x for i, x in sorted(battlers.items()) if (i == BOSS) != (b.id == BOSS)]


def lower_attack(source, target, stages):
    n = 2 if target.ability == 86 else 1                    # Simple
    stages[target.id][ATK] -= n
    return queue.encode(0x0D, (target.id, ATK, n)) + queue.encode(0x93, (target.id, ATK, n, 0)) + \
        message(source.id, 39 if n > 1 else 32, target.id, ATK)


def raise_stat(b, stat, n, text, stages, source=None):
    stages[b.id][stat] += n
    return queue.encode(0x0C, (b.id, stat, n)) + queue.encode(0x92, (b.id, stat, n, 0)) + \
        message((source or b).id, text, b.id)


def intimidate(b, battlers, stages, battle=None):
    """Intimidate: each foe in id order loses 1 Attack, through 0x0d, 0x93 and message 32. A foe's
    answer (Showdown abilities.ts) runs at once, inside the Intimidate event."""
    out = b""
    for f in foes(b, battlers):
        if f.item == 1882 and f.ability != MIRROR_ARMOR:    # Clear Amulet
            out += message(f.id, 1016, f.id, 1882)
        elif f.ability in STEADFAST:
            out += ability_event(f, message(f.id, 69, f.id))
        elif f.ability in (29, 73, 230):                    # Clear Body, White Smoke, Full Metal Body
            out += ability_event(f, message(f.id, 68, f.id))
        elif f.ability == 275:                              # Guard Dog
            out += ability_event(f, raise_stat(f, ATK, 1, 11, stages)) + queue.encode(0xC8, (f.id,))
        elif f.ability == CONTRARY:
            out += raise_stat(f, ATK, 1, 11, stages, source=b)
        elif f.ability == MIRROR_ARMOR:
            if b.ability != INTIMIDATE or any(x.ability == MIRROR_ARMOR for x in foes(f, battlers)):
                raise Unsupported(f"battler {f.id}'s Mirror Armor sends Intimidate back")
            out += ability_event(f, lower_attack(f, b, stages))
        else:
            out += lower_attack(b, f, stages)
            if f.item == 846 and battle is not None:
                from raidbattle import items
                kept, battle.stages = battle.stages, stages
                out += items.frightened(battle, f.id)
                battle.stages = kept
            if f.ability == DEFIANT:
                out += ability_event(f, raise_stat(f, ATK, 2, 18, stages))
            elif f.ability == COMPETITIVE:
                out += ability_event(f, raise_stat(f, SPA, 2, 20, stages))
            elif f.ability == 155:                          # Rattled
                out += ability_event(f, raise_stat(f, 5, 1, 15, stages))
    return out


def frisk(b, battlers):
    """Frisk: the first foe holding an item in id order is named with message 146, each later one 752."""
    held = [f for f in foes(b, battlers) if f.item]
    if not held:
        return b""
    out = message(0, 146, b.id, held[0].id, held[0].item)
    for f in held[1:]:
        args = (0, 752, f.id, f.item, END)
        out += queue.encode(0xCA, args + (0,) * (10 - len(args)))
    return ability_event(b, out)


def traceable(b, battlers, battle):
    """The foe whose ability a Trace copies: the boss, or the player the boss's draws; None without one."""
    foes = [battlers[i] for i in sorted(battlers) if (i == BOSS) != (b.id == BOSS) and battlers[i].ability not in UNTRACEABLE]
    if b.id == BOSS and battle is None:
        raise Unsupported("the boss's Trace needs the battle's generator")
    return (foes[battle.rng.below(len(foes))] if b.id == BOSS else foes[0]) if foes else None


def trace(battlers, battle, only=None):
    """Trace copies a foe's ability once, before the switch-in events: a player's the boss's, the boss's
    one of the players it can copy, picked by below(N) in id order (Showdown abilities.ts, trace). Only an
    ability quiet at switch-in is copied."""
    for b in sorted(battlers.values(), key=lambda b: b.id):
        if b.ability != TRACE or b.base_ability or only and b is not only or b.item == 1881:
            continue
        source = traceable(b, battlers, battle)
        if source is None:
            continue
        b.base_ability, b.ability, b.traced_from = TRACE, source.ability, source.id


def traced(b, late=b"", then=b""):
    """Trace's event, the copied ability's own inside it: 0x89 names it, message 128 the source, 0x24 and 0x5e set the copied ability."""
    a = b.ability
    body = queue.encode(0x89, (b.id, TRACE, a)) + message(b.id, 128, b.traced_from, a) + queue.encode(0x5F, (b.id,))
    body += queue.encode(0x24, (b.id, a)) + queue.encode(0x5E, (b.id, a)) + queue.encode(0xC8, (b.id,)) + late + then
    return ability_event(b, body, a)


def imposter(b, battlers, battle):
    """Imposter as its holder's switch-in comes, in speed order: a player's copies the boss, the boss's battler 1,
    unless that one is a copy itself."""
    source = battlers.get(1 if b.id == BOSS else BOSS)
    if source is None or b.ability != IMPOSTER or b.base_ability or source.transformed:
        return
    if b.id == BOSS and source.species in (1017, 1024):     # no one Terastallized turns into Ogerpon or Terapagos
        return
    if battle is None:
        b.ability, b.gender, b.transformed = source.ability, source.gender, source.id
    else:
        from raidbattle import utility
        utility.become(battle, b.id, source.id)
    b.base_ability = IMPOSTER


def transformed(b):
    """Imposter's event: 0x59 names the copied battler, 0x5e sets its ability, message 213."""
    body = queue.encode(0x59, (b.id, b.transformed)) + queue.encode(0x5D, (b.id,)) + queue.encode(0x5F, (b.id,))
    body += queue.encode(0x5E, (b.id, b.ability)) + halves(b) + queue.encode(0xAF, (b.id, b.transformed))
    return ability_event(b, body + message(b.id, MESSAGE_TRANSFORM, b.id, b.transformed))


def shut(b, battlers, battle):
    """A Trace its holder's own Ability Shield stops: message 1015, under the ability it would have taken."""
    source = traceable(b, battlers, battle)
    return ability_event(b, message(b.id, 1015, b.id, 1881), source.own) if source else b""


def waited(battlers, stages, battle, by, again=False, faster=None):
    """A Trace that found nothing waits, and copies as soon as a foe, `by`, has an ability it can take, the fastest first.
    `again`: a shielded one that Imposter copied says so once more. `faster`: only those faster than `by`, or only the others."""
    out = b""
    for w in sorted(battle.waiting, key=lambda w: (-battle.speed(w.id), battle.fastest.index(w.id))) if battle is not None else ():
        if (w.id == BOSS) == (by.id == BOSS) or again and not (w.item == 1881 and w.transformed) or \
                faster is not None and faster != (battle.speed(w.id) >= battle.speed(by.id)):
            continue
        if w.item == 1881:
            out += shut(w, battlers, battle)
            continue
        was, w.base_ability = w.base_ability, 0             # Imposter's, when it copied its Trace
        trace(battlers, battle, w)
        if w.base_ability:
            battle.waiting.remove(w)
            out += copied(w, battlers, stages, battle)
        else:
            w.base_ability = was
    return out


def copied(b, battlers, stages, battle):
    """A Trace that copied, and what the ability it took does as it comes."""
    late = waited(battlers, stages, battle, b)
    return traced(b, late, (unnerve(b) if b.ability == UNNERVE else ability_in(b, battlers, stages, battle)) +
                  (costar(b, battlers, stages) if b.ability == COSTAR and b.id != BOSS else b"")) + \
        waited(battlers, stages, battle, b, True)


def switch_in(b, battlers, stages, battle=None):
    from raidbattle import items
    out = b""
    imposter(b, battlers, battle)
    if b.base_ability == IMPOSTER and b.ability == TRACE and battle is not None:       # the Trace it copied copies in turn
        if b.item == 1881:
            battle.waiting.append(b)
            return transformed(b) + shut(b, battlers, battle)
        out, b.base_ability = transformed(b), 0
        trace(battlers, battle, b)
        if not b.base_ability:
            b.base_ability = IMPOSTER
            battle.waiting.append(b)
            return out
    if b.ability == TRACE and not b.base_ability and b.item == 1881:    # its own Ability Shield stops the copy
        q = shut(b, battlers, battle)
        if not q and battle is not None:
            battle.waiting.append(b)
        out += q
    elif b.base_ability == TRACE:
        out += copied(b, battlers, stages, battle)
    elif b.base_ability == IMPOSTER:
        out += transformed(b) + waited(battlers, stages, battle, b, faster=True) + (unnerve(b) if b.ability == UNNERVE else ability_in(b, battlers, stages, battle))
        out += costar(b, battlers, stages) if b.ability == COSTAR and b.id != BOSS else b""
        out += waited(battlers, stages, battle, b, faster=False)
    else:
        out += ability_in(b, battlers, stages, battle)
    if b.item == AIR_BALLOON:
        out += message(b.id, MESSAGE_AIR_BALLOON, b.id)
    elif items.unbuilt(b.item):
        raise Unsupported(f"battler {b.id}'s item {b.item} is not known at switch-in")
    return out


NEXT = {1: 3, 3: 4, 4: 5, 5: 1}                             # the ally a Costar copies


def costar(b, battlers, stages):
    """Costar takes the next ally's stages: 0x0e, 0x1f (b, 9), 0x1f (b, 31), message 338."""
    near = NEXT[b.id]
    stages[b.id][:] = list(stages[near])
    out = queue.encode(0x0E, (b.id, *(6 + n for n in stages[near][1:]), 0)) + queue.encode(0x1F, (b.id, 9))
    return out + queue.encode(0x1F, (b.id, 31)) + ability_event(b, message(b.id, 338, b.id, near))


def late(ordered, battlers, stages, battle):
    """After every switch-in event, in speed order: Costar, a traced one again, and Opportunist."""
    from raidbattle.rounds import RAISE_TEXT
    out = b""
    for b in ordered:
        if b.ability == COSTAR and b.id != BOSS:
            out += costar(b, battlers, stages)
    was = {i: list(x) for i, x in stages.items()}
    for b in ordered:
        up = [sum(max(0, was[f.id][s]) for f in foes(b, battlers)) for s in range(8)] if b.ability == 290 else []
        body = b"".join(raise_stat(b, s, n, RAISE_TEXT.get(n, 24) + s, stages) for s, n in enumerate(up) if n)
        out += ability_event(b, body) if body else b""
    return out


def ability_in(b, battlers, stages, battle):
    out = b""
    if battle is not None:
        battle.once.add((b.id, b.ability))                  # this ability had its entry
    field = battle.field if battle is not None else set()
    if b.ability == TRACE and b.item == 1881:               # an Ability Shield lets it copy nothing
        source = battlers.get(BOSS)
        if b.id != BOSS and source and source.own not in UNTRACEABLE:
            out += ability_event(b, message(b.id, 1015, b.id, 1881), source.own)
    elif b.ability == ANTICIPATION:
        out += anticipation(b, battlers, battle)
    elif b.ability == UNNERVE:
        pass
    elif b.ability == FRISK:
        out += frisk(b, battlers)
    elif b.ability == INTIMIDATE:
        out += ability_event(b, intimidate(b, battlers, stages, battle))
    elif b.ability == PRESSURE:
        out += ability_event(b, message(b.id, MESSAGE_PRESSURE, b.id))
    elif b.ability in ANNOUNCED:
        out += ability_event(b, message(b.id, ANNOUNCED[b.ability], b.id))
    elif b.ability in WEATHER_LOCK:
        out += ability_event(b, side_message(b, MESSAGE_WEATHER_LOCK))
    elif b.ability in WORDS:
        out += ability_event(b, message(b.id, WORDS[b.ability], b.id))
    elif b.ability == IMPOSTER:                             # nothing it can copy, or a copied one
        pass
    elif b.ability in RUIN:
        n, text = RUIN[b.ability]
        there = b.transformed and any(x.ability == b.ability and x is not b for x in battlers.values())
        out += ability_event(b, (queue.encode(0x31, (n, b.id)) if there else
                                 queue.encode(0x69, (n, 0)) + queue.encode(0x30, (n, 0, 3 + 8 * b.id, b.id))) +
                             queue.encode(0xCA, (b.id, text, b.id, n, END) + (0,) * 5))
    elif b.ability in AS_ONE:
        out += ability_event(b, message(b.id, 482, b.id)) + unnerve(b)
    elif b.ability == CURIOUS_MEDICINE and b.id != BOSS:
        ring = [NEXT[b.id], NEXT[NEXT[b.id]], NEXT[NEXT[NEXT[b.id]]], b.id]
        out += b"".join(queue.encode(0x11, (i,)) for i in ring if i in battlers)
        for i in battlers:
            if i not in (BOSS, b.id):
                stages[i][:] = [0] * 8
    elif b.ability == FOREWARN:
        out += forewarn(b, battlers, battle)
    elif b.ability in (301, 302, 303, 304) and b.species != OGERPON:
        pass
    elif b.ability in SELF_BOOST:
        stat, text, after = SELF_BOOST[b.ability]
        out += ability_event(b, boost(b, stat, text, stages))
        out += queue.encode(0x22, (b.id, after)) if after else b""
    elif b.ability == DOWNLOAD:
        out += download(b, battlers, stages)
    elif b.ability == SUPERSWEET_SYRUP:
        out += syrup(b, battlers, stages, battle)
    elif b.ability in WEATHER:
        new = WEATHER_NAMES[WEATHER[b.ability][0]] not in field
        out += weather(b, field, battle)
        if battle is not None and new:
            battle.weather_by, battle.weather_left = b.id, 5
    elif b.ability in TERRAIN:
        out += terrain(b, battle)
    elif b.ability == SHIELDS_DOWN:
        if battle is None and (b.form >= 7) != (2 * b.hp <= b.stats[0]):
            raise Unsupported(f"battler {b.id}'s Shields Down changes its form")     # with a battle: traits.shields, after the others
    elif b.ability not in QUIET_ABILITIES | QUIET_TOO | {0, 256, OWN_TEMPO, INNER_FOCUS, CURIOUS_MEDICINE, COSTAR, TRACE}:      # a Trace left with nothing to copy
        raise Unsupported(f"battler {b.id}'s ability {b.ability} acts on switch-in")
    return out


def body(battlers, stages=None, battle=None):
    """-> the 0x11 body for {id: Battler}; `stages` ({id: [0] * 8}) gets the stat stages it sets;
    `battle` (rounds.Battle) gives the types Anticipation reads."""
    from raidbattle import traits
    if battle is not None and battle.start_body is not None:
        return battle.start_body
    stages = stages if stages is not None else {i: [0] * 8 for i in battlers}
    if battle is not None:                                  # sorted before Trace draws, and once: the body is built twice
        from raidbattle.rounds import speed_order
        if battle.switch_order is None:
            battle.arriving = True                          # Slow Start has not set in yet
            battle.switch_order = speed_order(battle, sorted(battlers), battle.speed)
            battle.arriving = False
        ordered = [battlers[i] for i in battle.switch_order]
    else:
        ordered = sorted(battlers.values(), key=lambda b: -b.speed)
    if battle is None:
        trace(battlers, battle)
    out = b"".join(send_out(battlers[i]) for i in sorted(battlers))
    if battle is not None:
        def gas(b):                                         # the first gas is out before a second one comes
            first = not battle.gas
            return traits.gas_in(battle, b.id) + (traits.gas_spread(battle) if first and battle.gas else b"")

        first = battle.fastest = sorted(battlers, key=lambda i: (-battle.speed(i), i))       # tied ones by id
        fumes = [b for b in ordered if b.ability == 256]
        tied = any(b.ability == 307 and battle.speed(b.id) == battle.speed(first[0]) and b.id < ordered[0].id for b in ordered)
        ahead = ordered[0].ability == 256 and not tied      # the first one's gas is ahead of every Tera Shift, no other's
        out += b"".join(gas(b) for b in fumes[:ahead]) + b"".join(traits.shifted(battle, i) for i in first)
        out += b"".join(gas(b) for b in fumes[ahead:])
    unnerving = [b for b in ordered if b.ability == UNNERVE and not b.base_ability]
    out += b"".join(unnerve(b) for b in unnerving)
    acting, speeds = b"", []
    for b in ordered:
        if battle is not None:                              # a Trace copies, and draws, as its turn comes
            trace(battlers, battle, b)
        try:
            shown = switch_in(b, battlers, stages, battle)
            if battle is not None and b.ability == TRACE and not b.base_ability and b.item != 1881:
                battle.waiting.append(b)
        except Unsupported as why:
            if battle is None or not battle.lenient:
                raise
            battle.notes.append(f"start: {why!r}")
            shown = b""
        if battle is not None and battle.gas and b.item == 1881:
            shown += traits.shield_mark(b.id)
        acting, speeds = acting + shown, speeds + [b.speed] * bool(shown)
        if battle is not None and shown and b.ability in TERRAIN:
            acting += traits.climate(battle)
    if battle is None and len(set(speeds)) != len(speeds):
        raise Unsupported("a speed tie among switch-in events without the battle's generator")
    if battle is not None:
        acting += b"".join(traits.shields(battle, b.id) for b in ordered)
    out += acting + late(ordered, battlers, stages, battle)
    if battle is not None:
        battle.entered = True
    if battle is not None:                                  # Booster Energy waits for every ability
        from raidbattle import items
        out += b"".join(items.energised(battle, b.id) for b in sorted(battlers.values(), key=lambda b: (-battle.speed(b.id), b.id)))
    if battle is not None:                                  # a terrain's seeds, a White Herb after Intimidate
        from raidbattle import items
        out += items.grown(battle) + items.settle(battle, {i: [0] * 8 for i in battlers})
        battle.start_body = out + queue.encode(0x2B, (0,))
        return battle.start_body
    return out + queue.encode(0x2B, (0,))
