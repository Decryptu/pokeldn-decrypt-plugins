"""Moves whose effect outlives them (Showdown moves.ts), in the queues pokeldn docs/sv_raid.md gives
(Effects that last): protection for a round, marks on a battler that a turn's end acts on, side and field
conditions, abilities and stats changed until its battler faints."""
from raidbattle import abilities, queue, rounds
from raidbattle.moves import (willing, aimed, blocked, condition, denied, failed, heal, lift, mark, misses, on, pay,
                              quiet_boosts, side, text, worked)
from raidbattle.server import Unsupported

BOSS, POSITION, STATS = rounds.BOSS, rounds.POSITION, rounds.STATS
message = rounds.message
LEECH_SEED, INGRAIN, AQUA_RING, YAWN, TAUNT, DISABLE = 18, 21, 36, 14, 11, 13
MAGNET_RISE, LOCK_ON, HELD, GASTRO_ACID = 31, 30, 22, 16
MIST, SPIKES, TOXIC_SPIKES, STEALTH_ROCK, WIDE_GUARD, QUICK_GUARD, STICKY_WEB = 3, 6, 7, 8, 9, 10, 14
GRAVITY, WONDER_ROOM, MAGIC_ROOM, FAIRY_LOCK = 2, 4, 5, 7


def put(battle, b, cond, turns, source, extra=0):
    """A mark on battler b: condition `cond`, for `turns` turn ends (0: until it faints)."""
    battle.marks[b][cond] = [turns, source, extra]
    return condition(battle, b, cond, (turns << 3 | 2 if turns else 1) | extra, source)


def born(battle, b):
    """Keeps a battler's ability and stats as it was sent out, before a move changes them: a faint gives them back."""
    x = battle.b[b]
    battle.born.setdefault(b, (x.suppressed or x.own, x.stats))


def foe(battle, actor, position, name):
    target = aimed(battle, actor, position)
    if target is None or side(target) == side(actor):
        raise Unsupported(f"{name} on that target")
    return target


# --- protection --------------------------------------------------------------------------------

PROTECTIONS = frozenset({"Protect", "Detect", "Spiky Shield", "Baneful Bunker", "Silk Trap", "Burning Bulwark", "Endure",
                         "King's Shield", "Obstruct"})
SHIELDS = ("Protect", "Detect", "Spiky Shield", "Baneful Bunker", "Silk Trap", "Burning Bulwark", "Endure")


@on(*SHIELDS)
def protect(battle, actor, number, position, move):
    """Protection for the round: 0x35 (A, 3, n), n the uses in a row; it works below(3 ** n) = 0 of the time.
    0x35 (A, 3, 0) opens it after another move."""
    head = b""
    if actor not in battle.stalling:
        battle.stall[actor] = 0
        head = queue.encode(0x35, (actor, 3, 0))
    battle.stalled.add(actor)
    n = battle.stall[actor]
    last = all(e.done or e.actor == actor or not e.moving() for e in battle.entries)
    if n and battle.rng.below(3 ** min(n, 6)) or last:
        battle.stall[actor] = 0
        if move["name"] == "Burning Bulwark":
            battle.scorching.discard(actor)
        why = text(actor, 567, actor) + queue.encode(0x35, (actor, 3, 0))
        return head + denied(battle, actor, number, position, move, why)
    battle.stall[actor] += 1
    battle.guarding[actor] = move["name"]
    battle.keyless.add(actor)
    count = queue.encode(0x35, (actor, 3, battle.stall[actor]))
    q = message(actor, 170, actor) + count if move["name"] == "Endure" else count + message(actor, 172, actor)
    if move["name"] == "Burning Bulwark":
        battle.scorching.add(actor)
    else:
        q += leftover(battle, actor)
    return head + worked(battle, actor, number, position, move, q, POSITION[actor], 7)


def leftover(battle, actor):
    """Burning Bulwark never lets go in the game: its user's later protections and Splashes count and speak once more."""
    if actor not in battle.scorching:
        return b""
    battle.stall[actor] = battle.stall.get(actor, 0) + 1
    battle.guarding.setdefault(actor, "Protect")
    return queue.encode(0x35, (actor, 3, battle.stall[actor])) + message(actor, 172, actor)


@on("Wide Guard", "Quick Guard")
def side_guard(battle, actor, number, position, move):
    cond, words = (WIDE_GUARD, 663) if move["name"] == "Wide Guard" else (QUICK_GUARD, 665)
    battle.stalled.add(actor)
    s = side(actor)
    last = all(e.done or e.actor == actor or not e.moving() for e in battle.entries)
    if last:
        head = b"" if actor in battle.stalling and battle.stall[actor] else queue.encode(0x35, (actor, 3, 0))
        return denied(battle, actor, number, position, move, head + text(actor, 567, actor))
    if cond in battle.sides[s]:
        q = b""
        if cond == WIDE_GUARD:
            battle.stall[actor] += 1
            q = queue.encode(0x35, (actor, 3, battle.stall[actor]))
        return failed(battle, actor, number, position, move, q + text(actor, 567))
    battle.sides[s][cond] = [1, actor]
    battle.stall[actor] += 1
    q = queue.encode(0x4A, (s, cond, 0, 10, actor)) + queue.encode(0x65, (s, cond, 0, 10, actor))
    q += text(actor, words, s) + queue.encode(0x35, (actor, 3, battle.stall[actor]))
    return worked(battle, actor, number, position, move, q, 10, 12)


def shielding(battle, actor, target, number, position, move):
    """What a target's protection does to a move aimed at it: -> the queue of the stopped move, or None. A
    contact move also takes the shield's answer."""
    if side(actor) == side(target) or "protect" not in move["flags"]:
        return None
    guard, head, words = battle.guarding.get(target), b"", 174
    if guard == "Endure":
        guard = None
    if not guard:
        s = battle.sides[side(target)]
        if WIDE_GUARD in s and move["target"] in ("allAdjacentFoes", "allAdjacent"):
            raise Unsupported("a spread move into Wide Guard")
        if QUICK_GUARD not in s or rounds.priority(battle, actor, number) <= 0:
            return None
        head, words = queue.encode(0xB2, (0,)), 259
    sure = move["name"] == "Toxic" and "Poison" in battle.defending(actor)      # a Poison type's sure Toxic keeps its mark around it
    q = head + queue.encode(0xA7, (POSITION[target], 118)) + message(actor if guard else target, words, target)
    if move["category"] == "Status" and guard in ("Silk Trap", "Burning Bulwark"):
        raise Unsupported(f"a status move into {guard}")
    if guard and "contact" in move["flags"] and battle.b[actor].item != 880:
        if guard == "Spiky Shield":
            cost = max(1, battle.b[actor].stats[0] // 8)
            battle.hp[actor] = max(0, battle.hp[actor] - cost)
            q += queue.encode(0x01, (actor, target, cost, 6)) + queue.encode(0x9A, (actor, -cost & 0xFFFFFFFF))
            q += message(actor, 383, actor)
        elif guard in ("Baneful Bunker", "Burning Bulwark"):
            q += rounds.inflict(battle, target, actor, "psn" if guard == "Baneful Bunker" else "brn")
        elif guard == "Silk Trap":
            q += rounds.stat_drop(battle, target, actor, {"spe": -1})
    from raidbattle import attacks
    out = attacks.released(battle, actor, move)             # a charge it held is spent on the shield
    winding = b""                                           # Outrage and Rollout start all the same, then stop
    if move["name"] in attacks.FRENZIED or move["name"] == "Rollout":
        if move["name"] in attacks.FRENZIED and actor not in battle.locked:
            battle.frenzy = 2 + battle.rng.below(2)
        winding = attacks.start(battle, actor, target, number, move)
    broke, lock = attacks.rolled(battle, actor, move), battle.locked.get(actor)
    q = failed(battle, actor, number, position, move, winding + (queue.encode(0x13, (actor, 29, 0, 10, actor)) if sure else b"") + q +
               queue.encode(0x52, (actor, 4)) + (queue.encode(0x15, (actor, 29)) if sure else b"") + broke, 0, head=out)
    ended = attacks.spent(battle, actor, number, move, False)
    if ended:
        end = queue.encode(0x5B, (actor, number)) * 2 + queue.encode(0x1E, (actor, 0))
        q = q[:-len(end)]
        if actor == BOSS and move["name"] in attacks.FRENZIED and lock[2] == 1:      # stopped as it began: no 0x1d
            q = q[:-len(queue.encode(0x1D, (0,) * 7))]
        q += ended + end
    if out:
        end = queue.encode(0x5B, (actor, number)) * 2 + queue.encode(0x1E, (actor, 0))
        q = q[:-len(end)] + queue.encode(0x8C, (actor, 0)) + end
    if not battle.hp[actor]:                                # Spiky Shield took its last HP: it falls after the 0x08
        from raidbattle import traits
        spent = next(queue.encode(c, a) for c, a in queue.decode(q) if c == 0x08 and a[0] == actor)
        q = q.replace(spent, spent + traits.fell(battle, actor, target), 1)
    return q


# --- marks on a battler ------------------------------------------------------------------------


@on("Leech Seed", "Yawn", "Taunt", "Mean Look", "Block", "Lock-On", "Mind Reader", "Gastro Acid", "Disable")
def marking(battle, actor, number, position, move):
    """A condition put on a foe; it fails on one that has it."""
    name = move["name"]
    target = foe(battle, actor, position, name)
    stop = blocked(battle, actor, target, number, position, move)
    if stop:
        return stop
    if target in battle.subs:
        raise Unsupported(f"{name} into a Substitute")
    cond, words = {"Leech Seed": (LEECH_SEED, 202), "Yawn": (YAWN, 218), "Taunt": (TAUNT, 189), "Mean Look": (HELD, 280),
                   "Block": (HELD, 280), "Lock-On": (LOCK_ON, 214), "Mind Reader": (LOCK_ON, 214),
                   "Gastro Acid": (GASTRO_ACID, 188), "Disable": (DISABLE, 197)}[name]
    holder = actor if cond == LOCK_ON else target

    def no(why, landed=1):
        return failed(battle, actor, number, position, move, why, landed)
    x = battle.b[target]
    if name == "Leech Seed" and "Grass" in battle.defending(target):
        return no(message(actor, 72, target), 0)
    if name in ("Mean Look", "Block") and "Ghost" in battle.defending(target):
        raise Unsupported(f"{name} on a Ghost type")
    if name == "Disable" and actor != BOSS:                 # a raid refuses it from a player
        return denied(battle, actor, number, position, move)
    if name == "Yawn" and (YAWN in battle.marks[target] or battle.status.get(target)):
        return no(text(actor, 567), 0)
    if name == "Yawn":
        sweet = abilities.sweet_veil(battle, target)
        if sweet and not abilities.ignored(battle, actor):
            return no(abilities.activation(sweet, message(sweet, 373, target)), 0)
        veil = abilities.veiled(battle, target)
        if veil and not abilities.ignored(battle, actor):
            return no(abilities.activation(veil, message(veil, 371, target)), 0)
        whole = x.ability == 197 and x.form < 7 and not x.transformed          # Shields Down, which no Mold Breaker passes
        proof = rounds.SLP in abilities.STATUS_BLOCKS.get(x.ability, ()) and x.ability != 175 or x.ability == 102 and "sun" in battle.sky
        if whole or proof and not abilities.ignored(battle, actor, target):
            return no(abilities.activation(target, message(target, 72, target)), 0)
        if rounds.SAFEGUARD in battle.sides[side(target)] and side(target) != side(actor):
            return no(abilities.fields(battle, actor, target, rounds.SLP), 0)
    if name == "Yawn" and battle.terrain == "Electric" and YAWN not in battle.marks[target] and not battle.status.get(target) and battle.grounded(target):
        return no(abilities.fields(battle, actor, target, rounds.SLP), 0)
    calm = abilities.shielded(battle, target, actor, name) if name in ("Taunt", "Disable") else None
    if calm and x.ability == 12 and name == "Taunt":
        return no(calm, 0)
    if name not in ("Leech Seed", "Yawn"):
        missed = misses(battle, actor, target, number, position, move)
        if missed:
            return missed
    if calm:                                                # an Aroma Veil: after the accuracy draw
        return no(calm)
    if cond == GASTRO_ACID and x.item == 1881:
        return guarded(battle, actor, target, number, position, move)
    if cond in battle.marks[holder] or cond == GASTRO_ACID and (x.suppressed or x.own in rounds.CANT_SUPPRESS) or \
            cond == HELD and target in battle.trapped or cond == YAWN and battle.status.get(target):
        return no(text(actor, 567), 0 if name in ("Leech Seed", "Yawn") else 1)
    if name in ("Leech Seed", "Yawn"):
        missed = misses(battle, actor, target, number, position, move)
        if missed:
            return missed
    if cond == DISABLE:
        last = battle.last_move.get(target)
        if not last or last not in x.moves or last == 165:
            return no(text(actor, 567))
        turns = 5 if target in battle.moved else 4
        battle.marks[target][cond] = [turns, actor, last]
        q = condition(battle, target, cond, last << 9 | turns << 3 | 2, actor) + message(actor, words, target, last)
    elif cond == LOCK_ON:
        battle.marks[actor][cond] = [2, actor, target]
        q = condition(battle, actor, cond, target << 26 | 20, actor) + message(actor, words, actor, target)
    elif cond == HELD:
        battle.marks[target][cond] = [0, actor, 0]
        q = condition(battle, target, cond, POSITION_VALUE[actor], actor) + message(actor, words, target)
    elif cond == GASTRO_ACID:
        from raidbattle import traits
        x.suppressed, x.ability = x.own, 0
        battle.marks[target][cond] = [0, actor, 0]
        q = condition(battle, target, cond, 1, actor) + message(actor, words, target) + traits.gas_lost(battle, target)
    else:
        q = put(battle, target, cond, {LEECH_SEED: 0, YAWN: 2, TAUNT: 4 if target in battle.moved and (battle.scripted or not battle.bouncing) else 3}[cond], actor)
        if cond == LEECH_SEED and actor == BOSS:            # the seed keeps its owner's position
            q = condition(battle, target, cond, 2049, actor)
        elif cond == LEECH_SEED:
            q = condition(battle, target, cond, 1 | POSITION[actor] << 9, actor)
        q += message(actor, words, target)
        if cond == TAUNT:
            from raidbattle import items
            q += items.freed(battle, target, cond)
    return worked(battle, actor, number, position, move, q, position, 0)


POSITION_VALUE = {1: 11, 2: 19, 3: 27, 4: 35, 5: 43}        # a held battler's condition value, by its holder


@on("Ingrain", "Aqua Ring", "Magnet Rise")
def own_mark(battle, actor, number, position, move):
    cond, words, turns = {"Ingrain": (INGRAIN, 241, 0), "Aqua Ring": (AQUA_RING, 200, 0),
                          "Magnet Rise": (MAGNET_RISE, 215, 5)}[move["name"]]
    if cond in battle.marks[actor]:
        return failed(battle, actor, number, position, move, text(actor, 567), 0 if cond == INGRAIN else 1)
    if cond == MAGNET_RISE and (INGRAIN in battle.marks[actor] or GRAVITY in battle.rooms):
        raise Unsupported("Magnet Rise held down")
    q = put(battle, actor, cond, turns, actor) + message(actor, words, actor)
    return worked(battle, actor, number, position, move, q, POSITION[actor], 7)


@on("Rest")
def rest(battle, actor, number, position, move):
    if battle.hp[actor] >= battle.full[actor]:
        return denied(battle, actor, number, position, move, message(actor, 287, actor))
    x, old = battle.b[actor], battle.status.pop(actor, None)
    if x.ability in (15, 72):                               # Insomnia, Vital Spirit: refused before it runs
        battle.status.update({actor: old} if old else {})
        return denied(battle, actor, number, position, move, queue.encode(0xC7, (actor, 0)) + message(actor, 150, actor) +
                      queue.encode(0xC8, (actor,)))
    loud = next((b for b in sorted(battle.b) if 39 in battle.marks[b] and battle.hp[b]), None)
    why = message(loud, 232, actor) if loud else abilities.status_stop(battle, actor, actor, rounds.SLP)
    if why:                                                 # stopped once it runs: no zero groups, and it still counts
        battle.status.update({actor: old} if old else {})
        return failed(battle, actor, number, position, move, why)
    battle.status[actor] = [rounds.SLP, 26, actor, 0, 3, False]
    q = condition(battle, actor, 2, 26, actor) + queue.encode(0x90, (actor, 2)) + queue.encode(0xA7, (POSITION[actor], 42))
    lost = battle.full[actor] - battle.hp[actor]
    q += message(actor, 211, actor) + heal(battle, actor, lost, b"")
    return worked(battle, actor, number, position, move, q, POSITION[actor], 7)


@on("Wish")
def wish(battle, actor, number, position, move):
    """0x46 (0, position, 0), 0x63 (0, position, A, 1, 0, 0, 0, 0); the second turn end heals half the wisher's HP."""
    p = POSITION[actor]
    if p in battle.wishes:
        return failed(battle, actor, number, position, move, text(actor, 567))
    battle.wishes[p] = [2, actor, actor]
    q = queue.encode(0x46, (0, p, 0)) + queue.encode(0x63, (0, p, actor, 1, 0, 0, 0, 0))
    return worked(battle, actor, number, position, move, q, p, 7)


def wishes_end(battle):
    q = b""
    for p in sorted(battle.wishes):
        w = battle.wishes[p]
        w[0] -= 1
        if w[0]:
            continue
        del battle.wishes[p]
        b = w[2]
        if battle.hp[b]:
            if b in battle.healblock:
                raise Unsupported("a wish under Heal Block")
            if battle.hp[b] < battle.full[b]:
                q += heal(battle, b, max(1, battle.b[w[1]].stats[0] // 2), message(w[1], 229, w[1]))
        q += queue.encode(0x47, (0, p)) + queue.encode(0x64, (0, p))
    return q


def residual(battle, b, kind):
    """A mark at a turn's end, after its kind's 0x19."""
    m = battle.marks[b].get(kind)
    if not m:
        return b""
    full = battle.b[b].stats[0]
    if kind in (AQUA_RING, INGRAIN):
        if battle.hp[b] >= battle.full[b]:
            return b""
        if b in battle.healblock:
            raise Unsupported("a mark's heal under Heal Block")
        return heal(battle, b, max(1, full // 16), message(b, 201 if kind == AQUA_RING else 242, b))
    if kind == 20:                                          # Perish Body's count: message 276 with the turns left, then down
        m[0] -= 1
        q = message(b, 276, b, m[0])
        if m[0]:
            return q
        battle.hp[b] = 0
        return q + queue.encode(0x04, (b,)) + queue.encode(0x9D, (b, 0)) + rounds.residual_down(battle, b, m[1])
    if kind == 10:                                          # a Ghost's Curse: a quarter, message 342
        if battle.b[b].ability == rounds.MAGIC_GUARD:
            return b""
        dmg = max(1, full // 4)
        down = rounds.residual_knockout(battle, b, dmg)
        battle.hp[b] = max(0, battle.hp[b] - dmg)
        q = queue.encode(0xA7, (POSITION[b], 67)) + queue.encode(0x01, (b, m, dmg, 41))
        q += queue.encode(0x9A, (b, -dmg & 0xFFFFFFFF)) + message(b, 342, b)
        return q + (rounds.residual_down(battle, b, m) if down else b"")
    if kind == LEECH_SEED:
        src = next((i for i in POSITION if POSITION[i] == POSITION[m[1]]), m[1])
        if not battle.hp[src]:
            return b""
        if battle.b[b].ability == rounds.MAGIC_GUARD:
            return b""
        dmg = max(1, full // 8)
        down = rounds.residual_knockout(battle, b, dmg)
        dmg = min(dmg, battle.hp[b])
        battle.hp[b] -= dmg
        q = queue.encode(0xA8, (POSITION[src], POSITION[b], 69)) + queue.encode(0x01, (b, src, dmg, 36))
        q += queue.encode(0x9A, (b, -dmg & 0xFFFFFFFF)) + message(b, 203, b)
        if battle.b[b].ability == 64 or down:
            from raidbattle import traits
            q += traits.fell(battle, b, src)
            if battle.b[b].ability == 64:
                return q + traits.drained(battle, src, b, dmg)
        if src in battle.healblock:
            raise Unsupported("Leech Seed's heal under Heal Block")
        return q + (heal(battle, src, dmg, b"") if battle.hp[src] < battle.full[src] else b"")
    if kind == 8:                                           # Bind and its kin: an eighth, until their last turn end
        m[0] -= 1
        if not m[0] or not battle.hp[m[1]]:
            del battle.marks[b][kind]
            return message(b, 126, b, m[3])
        dmg = max(1, full // 8)
        if battle.b[b].ability == rounds.MAGIC_GUARD:
            return b""
        down = rounds.residual_knockout(battle, b, dmg)
        battle.hp[b] = max(0, battle.hp[b] - dmg)
        from raidbattle import attacks
        q = queue.encode(0xA7, (POSITION[b], attacks.TRAPS[m[2]][1])) + queue.encode(0x01, (b, m[1], dmg, 37))
        q += queue.encode(0x9A, (b, -dmg & 0xFFFFFFFF)) + message(b, 125, b, m[3])
        return q + (rounds.residual_down(battle, b, m[1]) if down else b"")
    if kind == 48:                                          # Syrup Bomb: -1 Speed at three turn ends, gone at the fourth
        m[0] -= 1
        if not m[0]:
            del battle.marks[b][kind]
            return b""
        if battle.stages[b][5] == -6:
            raise Unsupported("Syrup Bomb at -6 Speed")
        if battle.b[b].ability in rounds.CLEAR_BODIES or b == BOSS and battle.raid.state == 1:
            raise Unsupported("Syrup Bomb against a guarded stat")
        battle.stages[b][5] -= 1
        return queue.encode(0xA8, (POSITION[m[1]], POSITION[b], 149)) + queue.encode(0x0D, (b, 5, 1)) + message(m[1], 36, b, 5)
    if kind == 24:                                          # Throat Chop wears off without a word
        m[0] -= 1
        if not m[0]:
            del battle.marks[b][kind]
        return b""
    if kind == 39:                                          # Uproar
        m[0] -= 1
        if b not in battle.locked:
            m[0] = 0
        battle.uproars += message(b, 234 if m[0] else 235, b)       # shown past the field's conditions
        if not m[0]:
            del battle.marks[b][kind]
            if battle.locked.pop(b, None) and any(k == rounds.raid.SHIELD for k, _ in battle.raid.pending):
                battle.lapsed.add(b)
        return b""
    if kind == 23:                                          # Encore: it also ends with its move's last PP
        m[0] -= 1
        x = battle.b[b]
        if m[0] and (m[2] not in x.moves or x.pp[x.moves.index(m[2])]):
            return b""
        del battle.marks[b][kind]
        return (queue.encode(0x15, (b, kind)) if m[0] else b"") + message(b, 187, b)
    if kind in (YAWN, TAUNT, DISABLE, MAGNET_RISE, LOCK_ON):
        m[0] -= 1
        if m[0]:
            return b""
        del battle.marks[b][kind]
        if kind == YAWN:
            turns = 2 + battle.rng.duration(3)              # drawn even when it is statused already
            if battle.status.get(b):
                return b""
            held = abilities.fields(battle, b, b, rounds.SLP)       # its terrain keeps it awake: message 380
            side, battle.sides[int(b == BOSS)] = battle.sides[int(b == BOSS)], {}       # a Safeguard does not stop it
            q = held if held else rounds.inflict(battle, m[1], b, "slp", turns, by=b)
            battle.sides[int(b == BOSS)] = side
            return q
        return b"" if kind == LOCK_ON else message(b, {TAUNT: 191, DISABLE: 199, MAGNET_RISE: 216}[kind], b)
    return b""


# --- the field and the sides --------------------------------------------------------------------


@on("Gravity", "Wonder Room", "Magic Room", "Fairy Lock")
def room(battle, actor, number, position, move):
    """A field condition: 0x69 (c, 0), 0x30 (c, 0, turns << 3 | 2, A), its message; the two rooms used again end."""
    cond, turns, start, end = {"Gravity": (GRAVITY, 5, 616, 0), "Wonder Room": (WONDER_ROOM, 5, 681, 682),
                               "Magic Room": (MAGIC_ROOM, 5, 683, 684), "Fairy Lock": (FAIRY_LOCK, 2, 756, 0)}[move["name"]]
    if cond in battle.rooms:
        if not end:
            return failed(battle, actor, number, position, move, text(actor, 567))
        del battle.rooms[cond]
        if cond == MAGIC_ROOM:                              # the items come back in speed order
            rounds.speed_order(battle, rounds.standing(battle), battle.speed)
        q = queue.encode(0x34, (cond,)) + queue.encode(0x6A, (cond,)) + text(0, end)
    else:
        aloft = [b for b in sorted(rounds.standing(battle), key=POSITION.get) if not battle.grounded(b)] if cond == GRAVITY else []
        if any(MAGNET_RISE in battle.marks[b] or b in battle.charging for b in aloft):
            raise Unsupported("Gravity bringing a battler down")
        battle.rooms[cond] = [turns, actor]
        q = queue.encode(0x69, (cond, 0)) + queue.encode(0x30, (cond, 0, turns << 3 | 2, actor)) + text(actor, start)
        q += b"".join(message(actor, 346, b) for b in aloft)
    return worked(battle, actor, number, position, move, q, 10, 10)


def rooms_end(battle, k):
    """After 0x44 (k): the end of field condition k."""
    m = battle.rooms.get(k)
    if not m:
        return b""
    m[0] -= 1
    if m[0]:
        return b""
    del battle.rooms[k]
    if k == MAGIC_ROOM:                                     # the items are back: a sort of its own
        rounds.speed_order(battle, rounds.standing(battle), battle.speed)
    q = queue.encode(0x34, (k,)) + queue.encode(0x6A, (k,))
    return q + (text(0, {GRAVITY: 617, WONDER_ROOM: 682, MAGIC_ROOM: 684}[k]) if k != FAIRY_LOCK else b"")


@on("Spikes", "Toxic Spikes", "Stealth Rock", "Sticky Web")
def hazard(battle, actor, number, position, move):
    """A hazard on the foe's side, up to three layers of Spikes and two of Toxic Spikes. Nobody switches in a raid."""
    cond, most, shown, words = {"Spikes": (SPIKES, 3, 153, 651), "Toxic Spikes": (TOXIC_SPIKES, 2, 154, 655),
                                "Stealth Rock": (STEALTH_ROCK, 1, 155, 659), "Sticky Web": (STICKY_WEB, 1, 0, 713)}[move["name"]]
    there = 1 - side(actor)
    if battle.hazards[there, cond] >= most:
        return failed(battle, actor, number, position, move, text(actor, 567))
    battle.hazards[there, cond] += 1
    q = queue.encode(0x4A, (there, cond, 0, 1, actor)) + queue.encode(0x65, (there, cond, 0, 1, actor))
    if shown:
        q += queue.encode(0xA9, (POSITION[actor], 0 if actor == BOSS else 4, shown))
    return worked(battle, actor, number, position, move, q + text(actor, words, there), 10, 11)


@on("Mist")
def mist(battle, actor, number, position, move):
    s = side(actor)
    if MIST in battle.sides[s]:
        return failed(battle, actor, number, position, move, text(actor, 567))
    battle.sides[s][MIST] = [5, actor]
    q = queue.encode(0x4A, (s, MIST, 0, 42, actor)) + queue.encode(0x65, (s, MIST, 0, 42, actor)) + text(actor, 639, s)
    return worked(battle, actor, number, position, move, q, 10, 12)


# --- stats, stages and abilities ------------------------------------------------------------------


@on("Power Trick", "Power Shift")
def power_trick(battle, actor, number, position, move):
    born(battle, actor)
    x = battle.b[actor]
    s = list(x.stats)
    s[1], s[2] = s[2], s[1]
    x.stats = tuple(s)
    q = queue.encode(0x17, (actor, 8, s[1])) + queue.encode(0x17, (actor, 9, s[2])) + message(actor, 250, actor) + mark(actor, 10)
    return worked(battle, actor, number, position, move, q, POSITION[actor], 7)


@on("Speed Swap", "Guard Swap", "Power Swap", "Heart Swap", "Psych Up")
def swap(battle, actor, number, position, move):
    """The user's Speed, or stages, changed for its target's: 0x17 (b, 12, Speed), or 0x0e (b, each stage + 6)."""
    name = move["name"]
    target = aimed(battle, actor, position)
    if target is None or target == actor:
        raise Unsupported(f"{name} on that target")
    stop = blocked(battle, actor, target, number, position, move)
    if stop:
        return stop
    if target in battle.subs:
        raise Unsupported(f"{name} into a Substitute")

    def stages(b):
        n = battle.stages[b]
        return queue.encode(0x0E, (b, *(n[i] + 6 for i in (1, 2, 4, 5, 3)), n[6] + 6, n[7] + 6, 0)) if False else \
            queue.encode(0x0E, (b, *(n[i] + 6 for i in range(1, 8)), 0))
    if name == "Speed Swap":
        born(battle, actor), born(battle, target)
        a, t = battle.b[actor], battle.b[target]
        mine, its = a.stats[3], t.stats[3]
        a.stats, t.stats = (*a.stats[:3], its, *a.stats[4:]), (*t.stats[:3], mine, *t.stats[4:])
        q = queue.encode(0x17, (target, 12, mine)) + queue.encode(0x17, (actor, 12, its)) + message(actor, 434, actor)
    elif name == "Psych Up":
        battle.stages[actor] = list(battle.stages[target])
        q = stages(actor)
        if target in battle.focused:
            battle.focused.add(actor)
            q += mark(actor, 9)
        else:
            battle.focused.discard(actor)
            q += queue.encode(0x1F, (actor, 9))
        q += queue.encode(0x1F, (actor, 31)) + message(actor, 338, actor, target)
    else:
        for i in {"Guard Swap": (2, 4), "Power Swap": (1, 3), "Heart Swap": range(1, 8)}[name]:
            n, m = battle.stages[actor], battle.stages[target]
            n[i], m[i] = m[i], n[i]
        q = stages(actor) + stages(target) + message(actor, {"Guard Swap": 222, "Power Swap": 221, "Heart Swap": 220}[name], actor)
    return worked(battle, actor, number, position, move, q, position, 0)


@on("Acupressure")
def acupressure(battle, actor, number, position, move):
    """One stat of the user's, or of an ally's, raised by two stages, drawn among those under +6."""
    who = rounds.BATTLER_AT.get(position, actor)
    if not battle.hp[who]:
        return failed(battle, actor, number, position, move, text(actor, 567, actor), 0)
    quiet_boosts(battle, who)
    free = [i for i in (1, 2, 5, 3, 4, 6, 7) if battle.stages[who][i] < 6]
    if not free:
        raise Unsupported("Acupressure at +6 everywhere")
    stat = free[battle.rng.below(len(free))]
    n = min(2, 6 - battle.stages[who][stat])
    battle.stages[who][stat] += n
    q = queue.encode(0x0C, (who, stat, n)) + queue.encode(0x92, (who, stat, n, 0))
    return worked(battle, actor, number, position, move, q + message(actor, rounds.RAISE_TEXT[n] + stat, who), position, 1)


@on("Worry Seed", "Simple Beam")
def new_ability(battle, actor, number, position, move):
    """The target's ability made Insomnia or Simple: 0x89 (T, old, new), message 136, 0x5f, 0x24 and 0x5e of
    the new one, 0xc8."""
    target = foe(battle, actor, position, move["name"])
    stop = blocked(battle, actor, target, number, position, move)
    if stop:
        return stop
    new = 15 if move["name"] == "Worry Seed" else 86
    x = battle.b[target]
    if x.item == 1881:
        return guarded(battle, actor, target, number, position, move)
    has = x.suppressed or x.own                         # an ability a raid action holds back is replaced all the same
    kept = has in (new, 54) or has in rounds.CANT_SUPPRESS
    if has in (15, 54) and not x.suppressed and new == 15:
        return failed(battle, actor, number, position, move, message(target, 72, target), 0)
    if target in battle.subs:
        raise Unsupported(f"{move['name']} into a substitute")
    missed = misses(battle, actor, target, number, position, move)
    if missed:
        return missed
    if kept:
        return failed(battle, actor, number, position, move, text(actor, 567))
    born(battle, target)
    from raidbattle import traits
    q = traits.given(battle, target, new, message(actor, 136, target, new))
    return worked(battle, actor, number, position, move, q + traits.relieved(battle), position, 0)       # a sleeper wakes at once


def guarded(battle, actor, holder, number, position, move):
    """An Ability Shield keeps `holder`'s ability from the move."""
    from raidbattle import traits
    return failed(battle, actor, number, position, move, traits.shielded(holder))


# Showdown abilities.ts, the flags failskillswap, failroleplay and noentrain, checked on each ability
UNSWAPPED = rounds.CANT_SUPPRESS - {241} | {25, 149, 256, 258, 279, 281, 282, 301, 302, 303, 304, 308, 309, 310}
UNPLAYED = UNSWAPPED | {59, 122, 150, 222, 223}
UNLENT = UNPLAYED | {36}


@on("Skill Swap")
def skill_swap(battle, actor, number, position, move):
    target = rounds.BATTLER_AT.get(position)
    ally = target != actor and BOSS not in (actor, target) and target is not None and battle.hp[target]
    if not ally:
        target = foe(battle, actor, position, "Skill Swap")
    stop = blocked(battle, actor, target, number, position, move)
    if stop:
        return stop
    from raidbattle import traits
    a, t = battle.b[actor], battle.b[target]
    if a.suppressed or t.suppressed or target in battle.subs:
        raise Unsupported("Skill Swap over those abilities")
    for i in (actor, target):
        if battle.b[i].item == 1881:
            return guarded(battle, actor, i, number, position, move)
    if {a.own, t.own} & UNSWAPPED:
        return failed(battle, actor, number, position, move, text(actor, 567))
    born(battle, actor), born(battle, target)
    q = (b"" if ally else queue.encode(0x8A, (actor, target, a.own, t.own))) + message(actor, 169, actor)
    a.ability, t.ability = t.own, a.own
    q += queue.encode(0x58, (actor, target, a.own, t.own)) + queue.encode(0x60, (actor, target))
    q += b"".join(traits.entering(battle, i) for i in (actor, target))
    return worked(battle, actor, number, position, move, q, position, 0)


@on("Pain Split", "Strength Sap")
def sapping(battle, actor, number, position, move):
    name = move["name"]
    target = foe(battle, actor, position, name)
    stop = blocked(battle, actor, target, number, position, move)
    if stop:
        return stop
    if target in battle.subs:
        raise Unsupported(f"{name} into a Substitute")
    if name == "Strength Sap":
        if battle.stages[target][1] == -6 or actor in battle.healblock or battle.b[target].ability == 64:
            raise Unsupported("Strength Sap at a limit")
        amount = rounds.staged(battle.b[target].stats[1], battle.stages[target][1])
        missed = misses(battle, actor, target, number, position, move)
        if missed:
            return missed
        q = rounds.stat_drop(battle, actor, target, {"atk": -1}, secondary=False)
        if battle.hp[actor] < battle.full[actor]:
            q += heal(battle, actor, amount, message(actor, 130, actor))
        return worked(battle, actor, number, position, move, q, position, 0)
    raise Unsupported("Pain Split")


@on("Substitute")
def substitute(battle, actor, number, position, move):
    """A quarter of the HP given up for a substitute: 0x01 (A, A, cost, 14), 0x3b (A, cost), 0xad (position), message 254."""
    if actor in battle.subs:
        return failed(battle, actor, number, position, move, message(actor, 255, actor))
    cost = battle.full[actor] // 4
    if actor == BOSS:
        cost = battle.b[actor].stats[0] // 4
    if battle.hp[actor] <= cost:
        raise Unsupported("Substitute without the HP")
    battle.subs[actor] = cost
    q = pay(battle, actor, cost, 14) + queue.encode(0x3B, (actor, cost)) + queue.encode(0xAD, (POSITION[actor],))
    return worked(battle, actor, number, position, move, q + message(actor, 254, actor), POSITION[actor], 7)


@on("Helping Hand", "After You", "Quash", "Aromatic Mist", "Coaching")
def helping(battle, actor, number, position, move):
    """Moves for an ally or for the round's order: nobody else moves in a player's round, so they only show."""
    name = move["name"]
    target = rounds.BATTLER_AT.get(position)
    if name in ("After You", "Quash"):
        if target is None or not battle.hp[target]:
            raise Unsupported(f"{name} at nobody")
        miss = misses(battle, actor, target, number, position, move)
        if miss:
            return miss
        waits = any(e.actor == target and not e.done for e in battle.entries)
        if target not in battle.moved and waits:            # it moves next, as it would have
            if name == "After You":
                battle.hurried = target
            words = rounds.message(target, 359, target) if name == "After You" else rounds.message(actor, 358, target)
            return worked(battle, actor, number, position, move, words, position, 0)
        return failed(battle, actor, number, position, move, text(actor, 567))
    if actor == BOSS and name == "Coaching":
        return failed(battle, actor, number, position, move, text(actor, 567), 0)
    if name == "Helping Hand" and target == actor:          # an Encore's draw can land on its user
        return failed(battle, actor, number, position, move, text(actor, 567))
    if name != "Coaching" and target in (None, actor) or actor != BOSS and target == BOSS:
        raise Unsupported(f"{name} on that target")
    if name == "Helping Hand":
        if not battle.hp[target]:
            return failed(battle, actor, number, position, move, text(actor, 567), 0)
        battle.helped[target] = battle.rounds
        q = message(actor, 337, actor, target) + queue.encode(0x1E, (target, 27)) + queue.encode(0x7D, (27, target, 0, 0))
        return worked(battle, actor, number, position, move, q, position, 2)
    if name == "Aromatic Mist":
        if not battle.hp[target] or battle.stages[target][4] == 6:
            raise Unsupported("Aromatic Mist at a limit")
        quiet_boosts(battle, target)
        return worked(battle, actor, number, position, move, lift(battle, actor, target, {"spd": 1}), position, 2)
    allies, q = willing(battle, actor, [b for b in sorted(battle.b) if b not in (BOSS, actor) and battle.hp[b]
                                               and not rounds.away(battle, actor, b, move)])        # not a word about the hidden
    if not allies and q:                                   # each one's Good as Gold refused it
        return failed(battle, actor, number, position, move, q + text(actor, 567), 0)
    if not allies or any(battle.stages[b][s] == 6 for b in allies for s in (1, 2)):
        raise Unsupported("Coaching at a limit")
    for b in allies:
        quiet_boosts(battle, b)
        q += lift(battle, actor, b, {"atk": 1, "def": 1})
    return worked(battle, actor, number, position, move, q, 10, 6)


@on("Dark Void")
def dark_void(battle, actor, number, position, move):
    if battle.b[actor].species == 491:
        raise Unsupported("Darkrai's Dark Void")
    return denied(battle, actor, number, position, move, text(actor, 780, actor))


# --- moves that find nothing to do in a raid ---------------------------------------------------------


@on("Swallow", "Stuff Cheeks", "Teatime")
def refused(battle, actor, number, position, move):
    if move["name"] == "Swallow" and battle.stockpile[actor]:
        from raidbattle.attacks import unstocked
        layers = battle.stockpile[actor]
        if actor in battle.healblock:
            raise Unsupported("Swallow under Heal Block")
        if battle.hp[actor] >= battle.full[actor]:
            return failed(battle, actor, number, position, move, rounds.message(0, 287, actor) + unstocked(battle, actor))
        amount = (battle.b[actor].stats[0] * (1024, 2048, 4096)[layers - 1] + 2047) // 4096
        q = heal(battle, actor, amount, rounds.message(0, 130, actor)) + unstocked(battle, actor)
        return worked(battle, actor, number, position, move, q, POSITION[actor], 7)
    from raidbattle import items
    if move["name"] == "Stuff Cheeks" and items.can_eat(battle, actor):
        if battle.b[actor].item not in (*items.RESIST, 155, 158, 210, 211, 212) or battle.hp[actor] < battle.full[actor]:
            raise Unsupported("Stuff Cheeks eating a Berry that acts")
        q = lift(battle, actor, actor, {"def": 2})
        return worked(battle, actor, number, position, move, q, POSITION[actor], 7, items.gone(battle, actor) + queue.encode(0x22, (actor, 0)))
    return denied(battle, actor, number, position, move)


@on("Entrainment", "Role Play", "Doodle")
def lent(battle, actor, number, position, move):
    """An ability handed on: Entrainment gives its user's to the target, Role Play takes the target's, Doodle takes it for
    its user and its allies."""
    from raidbattle import start, traits
    name = move["name"]
    target = foe(battle, actor, position, name)
    stop = blocked(battle, actor, target, number, position, move)
    if stop:
        return stop
    a, t = battle.b[actor], battle.b[target]
    giver, takers = (a, [t]) if name == "Entrainment" else (t, [a])
    if takers[0].item == 1881 and name != "Doodle":
        return guarded(battle, actor, takers[0].id, number, position, move)
    if a.suppressed or t.suppressed or target in battle.subs:
        raise Unsupported(f"{name} over a suppressed ability")
    new, stays = giver.own, rounds.CANT_SUPPRESS | {54 if name == "Entrainment" else 36}
    if name == "Doodle" and actor != BOSS:
        near = start.NEXT[actor]
        while near != actor:
            if battle.hp[near]:
                takers.append(battle.b[near])
            near = start.NEXT[near]
        takers = [takers[0]] + sorted(takers[1:], key=lambda x: x.id)
    missed = misses(battle, actor, target, number, position, move)
    if missed:
        return missed
    if takers[0].item == 1881:
        return guarded(battle, actor, actor, number, position, move)
    held = [x for x in takers if x.own == new or x.own in stays]
    if new in (UNLENT if name == "Entrainment" else UNPLAYED | {36}) or takers[0].own in stays or len(held) == len(takers):
        return failed(battle, actor, number, position, move, text(actor, 567))
    q = b""
    for x in takers:
        if x.own != new and x.own not in stays and not (x.item == 1881 or x.suppressed):
            q += traits.given(battle, x.id, new, message(actor, 136, x.id, new) if name == "Entrainment" else message(actor, 206, actor, target, new))
    return worked(battle, actor, number, position, move, q + traits.relieved(battle), position, 3 if name == "Doodle" else 0)


@on("Topsy-Turvy", "Switcheroo", "Trick", "Recycle", "Hold Hands", "Court Change",
    "Revival Blessing", "Shed Tail", "Magnetic Flux")
def fruitless(battle, actor, number, position, move):
    """Moves with nothing to act on: message 567 after they ran."""
    name = move["name"]
    target = rounds.BATTLER_AT.get(position)
    a, t = battle.b[actor], battle.b.get(target)
    if name == "Magnetic Flux" or name == "Court Change" and (any(battle.sides.values()) or +battle.hazards) or \
            name in ("Revival Blessing", "Shed Tail", "Hold Hands"):
        raise Unsupported(name)
    if name == "Recycle" and not a.item and battle.eaten.get(actor):       # the item it used up is back: message 240
        a.item = battle.eaten.pop(actor)
        q = message(actor, 240, actor, a.item) + queue.encode(0x40, (actor,)) + queue.encode(0x26, (actor, a.item))
        q += queue.encode(0x4F, (actor, 1)) + queue.encode(0x62, (actor,)) + queue.encode(0x61, (actor,))
        return worked(battle, actor, number, position, move, q, POSITION[actor], 7)
    if t is not None and target != actor and name != "Court Change":
        stop = blocked(battle, actor, target, number, position, move)
        stop = stop or misses(battle, actor, target, number, position, move)
        if stop:
            return stop
        if name == "Topsy-Turvy" and any(battle.stages[target]):               # every stage turned over: message 370
            battle.stages[target] = [-n for n in battle.stages[target]]
            q = queue.encode(0x0E, (target, *(n + 6 for n in battle.stages[target][1:8]), 0)) + message(actor, 370, target)
            return worked(battle, actor, number, position, move, q, position, 0)
    return failed(battle, actor, number, position, move, text(actor, 567))
