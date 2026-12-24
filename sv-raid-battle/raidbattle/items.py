"""Held items in a raid battle (pokeldn docs/sv_raid.md, Held items): the factors they put on a hit, what they answer and
how they are used up. The rules are Showdown's items.ts; the commands are the game's."""
from raidbattle import queue, rounds
from raidbattle.battlers import BOSS
from raidbattle.rounds import END, POSITION, _data, message
from raidbattle.server import Unsupported

UNEVOLVED = frozenset(_data("unevolved.json"))
RESIST = {184: "Fire", 185: "Water", 186: "Electric", 187: "Grass", 188: "Ice", 189: "Fighting", 190: "Poison", 191: "Ground",
          192: "Flying", 193: "Psychic", 194: "Bug", 195: "Rock", 196: "Ghost", 197: "Dragon", 198: "Dark", 199: "Steel",
          200: "Normal", 686: "Fairy"}
PINCH = {201: 1, 202: 2, 203: 5, 204: 3, 205: 4}            # Liechi and kin: +1 to a stat at a quarter of its HP
FLAVOURS = {159: 0, 160: 3, 161: 2, 162: 4, 163: 1}         # Figy and kin: a third back, confusion for a nature that lowers this
CURES = {149: (rounds.PAR,), 150: (rounds.SLP,), 151: (rounds.PSN,), 152: (rounds.BRN,), 153: (rounds.FRZ,),
         157: (rounds.PAR, rounds.SLP, rounds.PSN, rounds.BRN, rounds.FRZ)}
CURED = {rounds.PAR: 297, rounds.SLP: 298, rounds.PSN: 296, rounds.BRN: 300, rounds.FRZ: 299}
STRUCK = {545: ("Water", 3), 546: ("Electric", 1), 648: ("Water", 4), 649: ("Ice", 1)}      # Absorb Bulb and kin
SEEDS = {881: ("Electric", 2), 882: ("Psychic", 4), 883: ("Misty", 4), 884: ("Grassy", 2)}
ORIGIN = {135: (483, "Steel", "Dragon"), 136: (484, "Water", "Dragon"), 112: (487, "Ghost", "Dragon"), 1777: (483, "Steel", "Dragon"),
          1778: (484, "Water", "Dragon"), 1779: (487, "Ghost", "Dragon")}
MASKS = frozenset((2406, 2407, 2408))
ROCKS = {"sun": 284, "rain": 285, "snow": 282, "sand": 283}
FLING = _data("fling.json")                              # item -> Fling's power, its effect on the target
BERRIES = frozenset((*range(149, 213), 686, 687, 688))
BERRY_BLOCKERS = frozenset((127, 266, 267))                 # Unnerve and the two As One
FREED = {7: 302, 11: 191}                                   # Attract, Taunt: the message of a Mental Herb
# items whose every effect is here (or that have none in a raid): rounds.callbacks leaves them out
FOCUS_BAND, STICKY_BARB, RING_TARGET, NORMAL_GEM, ABILITY_SHIELD = 230, 288, 543, 564, 1881
APPLIED = frozenset((
    0, 213, 214, 217, 219, 220, 221, 225, 232, 236, 253, 255, 256, 257, 258, 259, 265, 266, 267, 268, 269, 270, 271, 272, 273, 274,
    275, 276, 277, 278, 279, 280, 281, 282, 283, 284, 285, 286, 287, 289, 290, 291, 292, 293, 294, 295, 296, 297, 326, 327, 538,
    539, 540, 541, 542, 544, 545, 546, 547, 639, 640, 648, 649, 650, 846, 879, 880, 1118, 1119, 1120, 1121, 1122, 1123, 1882, 1883,
    1884, 1885, 1886, *SEEDS, *ORIGIN, *MASKS, *CURES, 1880, 154, 155, 156, 158, *FLAVOURS, *PINCH, 206, 207, 208, 209, 210, 211, 212,
    *RESIST, 687, 688, FOCUS_BAND, STICKY_BARB, RING_TARGET, NORMAL_GEM, ABILITY_SHIELD))


def unbuilt(item):
    """Whether an item does something in a battle that nothing here builds. One that Showdown gives no rule (a Potion,
    a Nugget), or one for taking or eating it only, does nothing while held."""
    from raidbattle import rounds, start
    return item not in start.QUIET_ITEMS | APPLIED and str(item) not in rounds.TYPE_BOOSTS and \
        bool(set(rounds.ITEMS.get(str(item), ())) - {"onTakeItem", "onEat"})


def plate(item):
    """The type of a plate, Normal for anything else: Arceus's own and Judgment's."""
    return rounds.TYPE_BOOSTS[str(item)] if 298 <= item <= 313 or item == 644 else "Normal"


def hangs_on(battle, b):
    """The draw of a hit that would knock `b` out: whether a Focus Band leaves it 1 HP."""
    if held(battle, b) == FOCUS_BAND and battle.rng.chance(10):
        return True
    battle.rng.chance(0)                                    # drawn by every knockout, after the Band's own
    return False


def shattered(battle, b, number):
    """A Normal Gem used up by its holder's move: message 685 (item, move, b), it leaves, message 1000."""
    text = queue.encode(0xCA, (b, 685, NORMAL_GEM, number, b, END) + (0,) * 4)
    return queue.encode(0x9B, (b, 0)) + text + gone(battle, b) + label(b, NORMAL_GEM)


def barbed(battle, b):
    """A Sticky Barb at a turn's end: an eighth off its holder."""
    if held(battle, b) != STICKY_BARB or not battle.hp[b] or battle.b[b].ability == rounds.MAGIC_GUARD:
        return b""
    n = max(1, battle.b[b].stats[0] // 8)
    from raidbattle import traits
    bruised(battle, b, n)
    q = queue.encode(0xA7, (POSITION[b], 4)) + queue.encode(0x01, (b, b, n, 31)) + queue.encode(0x9A, (b, -n & 0xFFFFFFFF))
    return q + message(b, 335, b, STICKY_BARB) + traits.fell(battle, b, b)


def held(battle, b):
    """The item that works for battler `b`: none under Klutz or Magic Room."""
    x = battle.b[b]
    return 0 if x.ability == 103 or 5 in battle.rooms else x.item


# --- factors -----------------------------------------------------------------------------------


def power(battle, actor, move):
    x, i, special = battle.b[actor], held(battle, actor), move["category"] == "Special"
    own = i in ORIGIN and x.species == ORIGIN[i][0] and move["type"] in ORIGIN[i][1:] or \
        i == 225 and x.species in (380, 381) and move["type"] in ("Psychic", "Dragon") or i in MASKS and x.species == 1017
    return [4505 / 4096 if i == (267 if special else 266) else 0, 4915 / 4096 if own else 0,
            4506 / 4096 if i == 1884 and "punch" in move["flags"] else 0, 5325 / 4096 if battle.gem == actor else 0]


def attack(battle, actor, move):
    x, i, physical = battle.b[actor], held(battle, actor), move["category"] == "Physical"
    return [1.5 if i == (220 if physical else 297) else 0, 2 if i == 236 and x.species == 25 or
            i == 258 and physical and x.species in (104, 105) else 0]


def defense(battle, target, hits_def):
    x, i = battle.b[target], held(battle, target)
    return [1.5 if i == 640 and not hits_def else 0, 1.5 if i == 538 and x.species in UNEVOLVED else 0,
            2 if i == 257 and hits_def and x.species == 132 and not x.transformed else 0]


def final(battle, actor, e):
    i = held(battle, actor)
    return [4915 / 4096 if i == 268 and e > 1 else 0, 5324 / 4096 if i == rounds.LIFE_ORB else 0,
            (0, 4915, 5734, 6553, 7372, 8192)[min(5, battle.repeats.get(actor, (0, 0))[1])] / 4096 if i == 277 else 0]


def speed(battle, b):
    x, i = battle.b[b], held(battle, b)
    return [1.5 if i == 287 else 0, 0.5 if x.item in (278, 215, *range(289, 295)) and 5 not in battle.rooms else 0,
            2 if i == 274 and x.species == 132 and not x.transformed else 0, 2 if b in battle.unburdened and x.ability == 84 and not x.item else 0]


def crits(battle, b):
    x, i = battle.b[b], held(battle, b)
    return (i in (232, 326)) + 2 * (i == 256 and x.species == 113 or i == 259 and x.species in (83, 865))


def aim(battle, actor, target):
    i, t = held(battle, actor), held(battle, target)
    sharp = actor in battle.sharp                           # a Micle Berry's, until this move
    return [4505 / 4096 if i == 265 else 0, 4915 / 4096 if i == 276 and target in battle.moved else 0, 4915 / 4096 if sharp else 0,
            3686 / 4096 if t == 213 else 0]                         # Lax Incense does nothing here


def softens(battle, target, move, e):
    """Whether the target's Berry halves this hit: its type, super effective unless it is Normal's."""
    i = battle.b[target].item
    return RESIST.get(i) == move["type"] and (e > 1 or i == 200) and target not in battle.subs and can_eat(battle, target)


def touching(battle, actor, move):
    """Whether a move makes contact for what answers one: not from Long Reach, Protective Pads or a Punching Glove's punch."""
    i = held(battle, actor)
    return "contact" in move["flags"] and battle.b[actor].ability != 203 and i != 880 and not (i == 1884 and "punch" in move["flags"])


# --- using an item up --------------------------------------------------------------------------


def ripe(battle, b, item=0):
    """Ripen, and the item a Berry: it counts double."""
    item = item or battle.b[b].item
    return battle.b[b].ability == 247 and (149 <= item <= 212 or item in (686, 687, 688))


def pouched(battle, b):
    """Cheek Pouch: a third of its HP for any Berry eaten, message 130 naming the ability."""
    if battle.b[b].ability != 167 or battle.hp[b] >= battle.full[b] or not battle.hp[b] or b in battle.healblock:
        return b""
    n = max(1, battle.b[b].stats[0] // 3)
    battle.hp[b] = min(battle.full[b], battle.hp[b] + n)
    return queue.encode(0x25, (b,)) + queue.encode(0xC7, (b, 0)) + queue.encode(0xA7, (POSITION[b], 51)) + \
        queue.encode(0x03, (b, n)) + queue.encode(0x9A, (b, n)) + message(b, 130, b, 167) + queue.encode(0xC8, (b,))


def opened(b, berry):
    return queue.encode_group(0xCF, bytes(5)) + queue.encode(0x9B, (b, int(berry))) + queue.encode_group(0xCF, bytes(3))


def gone(battle, b):
    """The item leaves: the mark 15, 0x26, 0x4f, 0x62, 0x1c (b, item), 0x20 (b, 8)."""
    item, battle.b[b].item = battle.b[b].item, 0
    battle.unburdened.add(b)
    battle.eaten[b] = item
    if battle.b[b].ability == 291 and (149 <= item <= 212 or item in (686, 687, 688)):
        battle.cud[b] = [item, 2]                           # Cud Chew: eaten again at the second turn end
    free = queue.encode(0x15, (b, 28)) if item in (220, 287, 297) and battle.chosen.pop(b, None) else b""
    return free + b"".join(queue.encode(c, a) for c, a in ((0x1E, (b, 15)), (0x26, (b, 0)), (0x4F, (b, 0)), (0x62, (b,)), (0x1C, (b, item)), (0x20, (b, 8))))


def label(b, item):
    return queue.encode(0xCA, (b, 1000, item, END) + (0,) * 6)


def regrown(battle, b):
    """At a turn's end: Harvest grows back the Berry its battler used up (always in the sun, else drawn at 50), Cud Chew
    eats its last one again."""
    x, q = battle.b[b], b""
    if x.ability == 139:
        item = 0 if x.item else battle.eaten.get(b, 0)
        if (149 <= item <= 212 or item in (686, 687, 688)) and ("sun" in battle.sky or battle.rng.chance(50)):
            x.item = battle.eaten.pop(b)
            battle.unburdened.discard(b)
            q = queue.encode(0x25, (b,)) + queue.encode(0xC7, (b, 0)) + message(b, 158, b, item)
            q += b"".join(queue.encode(c, a) for c, a in ((0x40, (b,)), (0x26, (b, item)), (0x4F, (b, 1)), (0x62, (b,)), (0x61, (b,)), (0xC8, (b,))))
            q += update(battle, b)
    if b in battle.cud:
        battle.cud[b][1] -= 1
        if not battle.cud[b][1] and x.ability == 291:
            lead = queue.encode(0xC7, (b, 0)) + queue.encode(0x9B, (b, 1)) + queue.encode(0xC8, (b,))
            q += bitten(battle, b, battle.cud[b][0]).replace(opened(b, True), lead, 1)
        if not battle.cud[b][1]:
            del battle.cud[b]
    return q


def spent(battle, b, body):
    """An item used up: 0x9b (b, 0) between two zero groups, its effect, message 1000, then it leaves."""
    return opened(b, False) + body + label(b, battle.b[b].item) + gone(battle, b)


def eaten(battle, b, body):
    """A Berry eaten: 0x9b (b, 1), its effect, it leaves, 0x22 (b, 0)."""
    lead = opened(b, True)
    if ripe(battle, b):
        lead = queue.encode(0xC7, (b, 0)) + queue.encode(0x9B, (b, 1)) + queue.encode(0xC8, (b,))
    return lead + body + gone(battle, b) + queue.encode(0x22, (b, 0)) + pouched(battle, b)


def halved(battle, b):
    """A Berry that softened a hit, after the hit's effects."""
    item = battle.b[b].item
    return message(b, 75, b, item) + gone(battle, b) + label(b, item) + queue.encode(0x22, (b, 0)) + pouched(battle, b)


def can_eat(battle, b):
    foes = [i for i in battle.b if (i == BOSS) != (b == BOSS) and battle.hp[i]]
    return held(battle, b) in BERRIES and battle.hp[b] > 0 and not any(battle.b[i].ability in BERRY_BLOCKERS for i in foes)


def raised(battle, b, stat, n):
    """A stat up from an item: 0x0c, 0x92, message 302 + stat (up one) or 309 + stat (up two)."""
    n = min(n * (2 if ripe(battle, b) else 1), 6 - battle.stages[b][stat])
    if n <= 0:
        return b""
    battle.stages[b][stat] += n
    battle.fed.append((b, stat, n))
    return queue.encode(0x0C, (b, stat, n)) + queue.encode(0x92, (b, stat, n, 0)) + message(b, 295 + 7 * min(n, 3) + stat, b, battle.b[b].item)


def healed(battle, b, amount):
    amount *= 2 if ripe(battle, b) else 1
    battle.hp[b] = min(battle.full[b], battle.hp[b] + amount)
    return queue.encode(0xA7, (POSITION[b], 51)) + queue.encode(0x03, (b, amount)) + queue.encode(0x9A, (b, amount)) + \
        message(b, 293, b, battle.b[b].item)


# --- what sets an item off ---------------------------------------------------------------------


def update(battle, b):
    """The Berries an HP threshold sets off, after a hit's record, a recoil or a residual."""
    i, full = battle.b[b].item, battle.full[b]
    if not can_eat(battle, b):
        return b""
    if i in (155, 158) and 2 * battle.hp[b] <= full and b not in battle.healblock:
        return eaten(battle, b, healed(battle, b, 10 if i == 155 else max(1, battle.b[b].stats[0] // 4)))
    if battle.hp[b] * (2 if battle.b[b].ability == 82 else 4) > full:      # Gluttony: at half
        return b""
    if i in FLAVOURS and b not in battle.healblock:
        nature = battle.b[b].nature
        if nature % 5 == FLAVOURS[i] and nature // 5 != nature % 5:
            raise Unsupported("a Berry its eater's nature dislikes")
        return eaten(battle, b, healed(battle, b, max(1, battle.b[b].stats[0] // 3)))
    if i in PINCH and battle.stages[b][PINCH[i]] < 6:
        return eaten(battle, b, raised(battle, b, PINCH[i], 1))
    body = boon(battle, b, i)
    return eaten(battle, b, body) if body else b""


def boon(battle, b, i):
    """What a Lansat, Starf or Micle Berry does."""
    if i == 206 and b not in battle.focused:                # Lansat: Focus Energy's mark
        battle.focused.add(b)
        return queue.encode(0x1E, (b, 9)) + queue.encode(0x7D, (9, b, 0, 0)) + message(b, 324, b, i)
    if i == 207:                                            # Starf: a random stat up two
        free = [s for s in (1, 2, 3, 4, 5) if battle.stages[b][s] < 6]
        return raised(battle, b, free[battle.rng.below(len(free))], 2) if free else b""
    if i == 209:                                            # Micle: the mark 35, until its next move
        battle.sharp.add(b)
        return queue.encode(0x13, (b, 35, 0, 61441, b)) + message(b, 333, b, i)
    return b""


def cure(battle, b):
    """A Berry that cures a major status or confusion, as it lands."""
    i = battle.b[b].item
    if i not in CURES and i != 156 or not can_eat(battle, b):
        return b""
    body, st = b"", battle.status.get(b, (0,))[0]
    if i != 156 and st in CURES[i]:
        del battle.status[b]
        body += queue.encode(0x14, (b,)) + queue.encode(0x90, (b, 0)) + message(b, CURED[st], b, i)
    if i in (156, 157) and b in battle.confused:
        del battle.confused[b]
        body += queue.encode(0x15, (b, 6)) + message(b, 301, b, i)
    return eaten(battle, b, body) if body else b""


def freed(battle, b, cond):
    """A Mental Herb against Attract or Taunt, as it lands."""
    if held(battle, b) != 219:
        return b""
    if cond not in FREED:
        raise Unsupported("a Mental Herb against that effect")
    battle.marks[b].pop(cond, None)
    return spent(battle, b, queue.encode(0x15, (b, cond)) + message(b, FREED[cond], b, 219))


def answer(battle, actor, target, move, e):
    """What the target's item does about a hit it stood: before 0xd1, after the abilities' answers."""
    i, foe, st = held(battle, target), battle.b[actor], battle.stages[target]
    if not i or not battle.hp[target]:
        return b""
    if i == 639 and e > 1 and min(st[1], st[3]) < 6:
        return spent(battle, target, raised(battle, target, 1, 2) + raised(battle, target, 3, 2))
    if i in STRUCK and move["type"] == STRUCK[i][0] and st[STRUCK[i][1]] < 6:
        return spent(battle, target, raised(battle, target, STRUCK[i][1], 1))
    if i in (211, 212) and can_eat(battle, target) and (move["category"] == "Physical") == (i == 211) and battle.hp[actor] and \
            foe.ability != rounds.MAGIC_GUARD:
        n = max(1, foe.stats[0] // 8)
        bruised(battle, actor, n)
        body = queue.encode(0x01, (actor, target, n, 28)) + queue.encode(0x9A, (actor, -n & 0xFFFFFFFF))
        from raidbattle import traits
        return eaten(battle, target, body + message(actor, 334, actor, target, i)) + traits.fell(battle, actor, target)
    if i == 208 and e > 1 and can_eat(battle, target) and battle.hp[target] < battle.full[target]:       # Enigma Berry
        return eaten(battle, target, healed(battle, target, max(1, battle.b[target].stats[0] // 4)))
    return b""


def bruised(battle, b, n):
    """HP an item takes."""
    battle.hp[b] = max(0, battle.hp[b] - n)


def helmet(battle, actor, target, move):
    """Rocky Helmet: a sixth of the attacker's HP for contact, fainted holder or not."""
    from raidbattle import traits
    x = battle.b[actor]
    if held(battle, target) != 540 or not touching(battle, actor, move) or x.ability == rounds.MAGIC_GUARD or not battle.hp[actor]:
        return b""
    n = max(1, x.stats[0] // 6)
    bruised(battle, actor, n)
    q = queue.encode(0x01, (actor, target, n, 32)) + queue.encode(0x9A, (actor, -n & 0xFFFFFFFF)) + message(actor, 141, actor)
    return q + traits.fell(battle, actor, target)


def after(battle, actor, target, move, total):
    """After the last hit and the user's recoil: the target's Kee or Maranga Berry, then the user's Shell Bell."""
    i, q = battle.b[target].item, b""
    stat = 2 if i == 687 else 4
    if i in (687, 688) and can_eat(battle, target) and (move["category"] == "Physical") == (i == 687) and battle.stages[target][stat] < 6:
        q += eaten(battle, target, raised(battle, target, stat, 1))
    if held(battle, actor) == 253 and total and 0 < battle.hp[actor] < battle.full[actor] and actor not in battle.healblock and \
            not move.get("sheer"):
        n = max(1, total // 8)
        battle.hp[actor] = min(battle.full[actor], battle.hp[actor] + n)
        q += queue.encode(0xA7, (POSITION[actor], 51)) + queue.encode(0x03, (actor, n)) + queue.encode(0x9A, (actor, n))
        q += message(actor, 295, actor, 253)
    return q


def hollow():
    """An item's effect that does nothing: its group opened, empty."""
    return b"".join(queue.encode_group(0xCF, bytes(n)) for n in (5, 4, 3))


def bitten(battle, b, item):
    """A Berry's effect on whoever eats it without holding it (Bug Bite, Pluck, Fling), then 0x22 (b, 0) twice, or once when
    it does nothing."""
    battle.b[b].item, own = item, battle.b[b].item
    body, st, kinds = b"", battle.status.get(b, (0,))[0], CURES.get(item, ())
    if battle.b[b].ability in (167, 247):
        raise Unsupported("a Berry eaten beside an ability that reads it")
    try:
        if item in (155, 158) and battle.hp[b] < battle.full[b] and b not in battle.healblock:
            body = healed(battle, b, 10 if item == 155 else max(1, battle.b[b].stats[0] // 4))
        elif item in FLAVOURS:
            if battle.hp[b] < battle.full[b] and b not in battle.healblock:
                body = healed(battle, b, max(1, battle.b[b].stats[0] // 3))
                nature = battle.b[b].nature
                if nature % 5 == FLAVOURS[item] and nature // 5 != nature % 5:
                    raise Unsupported("a Berry its eater's nature dislikes")
        elif item in PINCH:
            body = raised(battle, b, PINCH[item], 1)
        elif item in (687, 688):
            body = raised(battle, b, 2 if item == 687 else 4, 1)
        elif st in kinds:
            del battle.status[b]
            body = queue.encode(0x14, (b,)) + queue.encode(0x90, (b, 0)) + message(b, CURED[st], b, item)
        elif item in (156, 157) and b in battle.confused:
            del battle.confused[b]
            body = queue.encode(0x15, (b, 6)) + message(b, 301, b, item)
        elif item in (206, 207, 209):
            body = boon(battle, b, item)
        elif item == 154:
            raise Unsupported("a Leppa Berry eaten from someone else")
    finally:
        battle.b[b].item = own
    if (item in CURES or item == 208) and not body:                          # it cures nothing: the group is opened, empty
        return hollow() + queue.encode(0x22, (b, 0))
    twice = body or item in RESIST or item in FLAVOURS or item in (210, 211, 212)
    return (opened(b, True) + body + queue.encode(0x22, (b, 0)) if twice else b"") + queue.encode(0x22, (b, 0))


def lost(battle, b):
    """An item taken off its holder: the mark 15, 0x26, 0x4f, 0x62."""
    battle.b[b].item = 0
    battle.unburdened.add(b)
    return b"".join(queue.encode(c, a) for c, a in ((0x1E, (b, 15)), (0x26, (b, 0)), (0x4F, (b, 0)), (0x62, (b,))))


def burnt(battle, actor, target, move):
    """Incinerate on a Berry, before 0xd1."""
    item = battle.b[target].item
    if move["name"] != "Incinerate" or item not in BERRIES and item != 564 or battle.b[target].ability == 60:
        return b""
    return message(actor, 353, target, item) + lost(battle, target)


def taken(battle, actor, target, move, faint):
    """After 0xd1: Bug Bite's and Pluck's Berry, eaten by the user; Knock Off's item, which only a raid boss loses."""
    item, name = battle.b[target].item, move["name"]
    if not item or battle.b[target].ability == 60 and not faint:        # Sticky Hold
        return b""
    if name in ("Bug Bite", "Pluck") and item in BERRIES:
        return message(actor, 251, actor, item) + lost(battle, target) + bitten(battle, actor, item)
    if name == "Knock Off" and actor != BOSS:
        return message(actor, 339, actor, target, item) + lost(battle, target)
    return b""


def flying(battle, b):
    """The power of the item `b` could fling, 0 when it cannot."""
    item = held(battle, b)
    return 10 if item in BERRIES else (FLING.get(str(item)) or (0,))[0] if item else 0


def flung(battle, actor, target, item, faint):
    """Fling's item, after the hit's record: it leaves its holder, then acts on the target."""
    battle.b[actor].item = item
    q = gone(battle, actor) + label(actor, item)
    if faint:
        return q
    if item in BERRIES:
        return q + bitten(battle, target, item)
    effect = (FLING.get(str(item)) or (0, ""))[1]
    if item == 214:
        stages = battle.stages[target]
        battle.stages[target] = [max(0, n) for n in stages]
        return q + hollow() + queue.encode(0x0F, (target,))
    if effect == "flinch":
        if target != BOSS and battle.b[target].ability not in (39,):
            battle.rng.chance(100)
            battle.flinched.add(target)
            return q + opened(target, False)
        return q + hollow()
    if effect in rounds.STATUS and effect:
        body = rounds.inflict(battle, target, target, effect)
        words = {"brn": 86, "par": 92, "psn": 79, "tox": 80}[effect]
        if body:
            cond, code, _ = rounds.STATUS[effect]
            value = battle.status[target][1] & 0x1FF        # no source in Toxic's count
            battle.status[target][2] = actor
            body = queue.encode(0x13, (target, cond, 0, value, actor)) + queue.encode(0x90, (target, cond)) + \
                queue.encode(0xA7, (POSITION[target], code)) + message(actor, words, target)
        return q + (opened(target, False) + body if body else hollow())
    if effect:
        raise Unsupported("a flung item's effect")
    return q


def sung(battle, actor, move):
    """Throat Spray, after 0x7c of a sound move."""
    if held(battle, actor) != 1118 or "sound" not in move["flags"] or battle.stages[actor][3] >= 6 or not battle.hp[actor]:
        return b""
    return spent(battle, actor, raised(battle, actor, 3, 1))


def missed(battle, actor):
    """Blunder Policy, after a miss's 0x52."""
    return spent(battle, actor, raised(battle, actor, 5, 2)) if held(battle, actor) == 1121 and battle.stages[actor][5] < 6 else b""


def refilled(battle, actor, number):
    """A Leppa Berry, for a move whose last PP went: 0x0a (A, slot, 10), message 294."""
    x = battle.b[actor]
    if x.item != 154 or not can_eat(battle, actor) or number not in x.moves or x.pp[x.moves.index(number)]:
        return b""
    slot = x.moves.index(number)
    x.pp[slot] = n = 20 if ripe(battle, actor) else 10
    return eaten(battle, actor, queue.encode(0x0A, (actor, slot, n)) + message(actor, 294, actor, 154, number))


def choice(battle, b, number, thrown=0):
    """A Choice item's lock, before the move shows: 0x13 (b, 28, 0, move << 9 | 1, b)."""
    if (thrown or held(battle, b)) not in (220, 287, 297):
        return b""
    battle.chosen.setdefault(b, number) if not thrown else None
    return queue.encode(0x13, (b, 28, 0, number << 9 | 1, b))


def settle(battle, before, actor=0):
    """After an action: a White Herb for a lowered stat, a Mirror Herb for a foe's raise. `before`: the stages it started with."""
    q, fed = b"", battle.fed
    battle.fed = []
    for b in sorted(battle.b, key=lambda b: -battle.speed(b)):
        i = held(battle, b)
        if not battle.hp[b]:
            continue
        if i == 214 and any(n < 0 for n in battle.stages[b]):
            battle.stages[b] = [max(0, n) for n in battle.stages[b]]
            q += spent(battle, b, queue.encode(0x0F, (b,)) + message(b, 327, b, i))
        elif i == 1883:
            fruit = [sum(n for f, stat, n in fed if stat == s and (f == BOSS) != (b == BOSS)) for s in range(8)]
            if actor == b and not any(fruit):               # raised by its own move: it opens, empty
                raised_foe = any(battle.stages[f][s] > before[f][s] for f in battle.b if (f == BOSS) != (b == BOSS) for s in range(8))
                q += hollow() if raised_foe else b""
                continue
            up = [sum(max(0, battle.stages[f][s] - before[f][s]) for f in battle.b if (f == BOSS) != (b == BOSS) and battle.hp[f])
                  for s in range(8)] if actor != b else fruit          # or by the item the foe answered its move with
            body = b""
            for s, n in enumerate(up):
                n = min(n, 6 - battle.stages[b][s])
                if n:
                    battle.stages[b][s] += n
                    body += queue.encode(0x0C, (b, s, n)) + queue.encode(0x92, (b, s, n, 0)) + message(b, rounds.RAISE_TEXT.get(n, 24) + s, b)
            q += spent(battle, b, body + message(b, 1017, b)) if body else b""
    return q


def energised(battle, b):
    """Booster Energy as its holder comes in, without the sun or the terrain its ability waits for."""
    from raidbattle import traits
    x = battle.b[b]
    if held(battle, b) != 1880 or x.ability not in traits.ENERGY or b in battle.energy or x.transformed or \
            ("sun" in battle.sky if x.ability == 281 else battle.terrain == "Electric"):
        return b""
    battle.boosted.add(b)                                   # it outlasts the weather and the terrain
    return spent(battle, b, b"") + traits.energised(battle, b, 1035 if x.ability == 281 else 1038)


def frightened(battle, b):
    """An Adrenaline Orb after Intimidate lowered its holder's Attack."""
    return spent(battle, b, raised(battle, b, 5, 1)) if held(battle, b) == 846 and battle.stages[b][5] < 6 else b""


def grown(battle):
    """The seeds, as a terrain starts."""
    return b"".join(spent(battle, b, raised(battle, b, SEEDS[i][1], 1)) for b in sorted(battle.b) for i in (held(battle, b),)
                    if i in SEEDS and battle.hp[b] and battle.terrain == SEEDS[i][0] and battle.stages[b][SEEDS[i][1]] < 6)


def slowed(battle):
    """Room Service, as Trick Room starts: Speed down one."""
    q = b""
    for b in sorted(battle.b):
        if held(battle, b) == 1122 and battle.hp[b] and battle.stages[b][5] > -6:
            battle.stages[b][5] -= 1
            q += spent(battle, b, queue.encode(0x0D, (b, 5, 1)) + queue.encode(0x93, (b, 5, 1, 0)) + message(b, 36, b, 5))
    return q


def quick(battle, b):
    """Quick Claw (20%) or a Custap Berry at a quarter of its HP: its holder goes first in its bracket, message 332.
    -> (its queue, whether it does). The claw keeps its draw, told once, until `unclawed`."""
    i = held(battle, b)
    if i == 217:
        new = b not in battle.clawed
        if new:
            battle.clawed[b] = battle.rng.chance(20)
        return opened(b, False) + message(b, 332, b, i) if new and battle.clawed[b] else b"", battle.clawed[b]
    if i == 210 and can_eat(battle, b) and battle.hp[b] * (2 if battle.b[b].ability == 82 else 4) <= battle.full[b]:
        return eaten(battle, b, message(b, 332, b, i)), True
    return b"", False


def longer(battle, b, item):
    """What a Light Clay, a Terrain Extender or a weather rock adds: 3 turns, or 0."""
    return 3 if held(battle, b) == item else 0


def lasting_value(more):
    """A condition's value for 5 turns, or for 5 and `more` with the bits that say an item did it."""
    return 5 + more << 3 | 2 | more << 9


def sludge(battle, b):
    """Black Sludge at a turn's end: a sixteenth back for a Poison type, else an eighth off."""
    if held(battle, b) != 281 or not battle.hp[b]:
        return b""
    full = battle.b[b].stats[0]
    if "Poison" in battle.defending(b):
        if battle.hp[b] >= battle.full[b] or b in battle.healblock:
            return b""
        n = max(1, full // 16)
        battle.hp[b] = min(battle.full[b], battle.hp[b] + n)
        return queue.encode(0xA7, (POSITION[b], 51)) + queue.encode(0x03, (b, n)) + queue.encode(0x9A, (b, n)) + message(b, 295, b, 281)
    if battle.b[b].ability == rounds.MAGIC_GUARD:
        return b""
    n = max(1, full // 8)
    from raidbattle import traits
    bruised(battle, b, n)
    q = queue.encode(0xA7, (POSITION[b], 4)) + queue.encode(0x01, (b, b, n, 30)) + queue.encode(0x9A, (b, -n & 0xFFFFFFFF))
    return q + message(b, 335, b, 281) + traits.fell(battle, b, b)


def orbs(battle, b):
    """A Toxic or Flame Orb, at the very end of a turn's end."""
    i = held(battle, b)
    if i not in (272, 273) or not battle.hp[b] or battle.status.get(b):
        return b""
    from raidbattle import abilities
    cond, name, words, value = (rounds.PSN, "tox", 81, 121) if i == 272 else (rounds.BRN, "brn", 87, 1)
    if rounds.STATUS_IMMUNE_TYPES[cond] & set(battle.defending(b)) or abilities.guards(battle, b, cond) or \
            battle.terrain == "Misty" and battle.grounded(b):
        return b""
    battle.status[b] = [cond, value, b, 0, 0, i == 272]
    return queue.encode(0x13, (b, cond, 0, value, b)) + queue.encode(0x90, (b, cond)) + \
        queue.encode(0xA7, (POSITION[b], rounds.STATUS[name][1])) + message(b, words, b, i)
