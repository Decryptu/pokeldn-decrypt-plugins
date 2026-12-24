"""Status moves with a rule of their own (Showdown moves.ts), in the queues pokeldn docs/sv_raid.md gives
(Status moves of their own): a move that works shows its hit record between its opening and its end; one
that cannot work shows its failure after five zero groups (`failed`) or before it ran (`denied`)."""
from raidbattle import queue, rounds
from raidbattle.battlers import SLOT
from raidbattle.server import Unsupported

BOSS, END, POSITION, STATS, TYPES = rounds.BOSS, rounds.END, rounds.POSITION, rounds.STATS, rounds.TYPES
HANDLED = {}


def on(*names):
    def keep(f):
        for n in names:
            HANDLED[n] = f
        return f
    return keep


def text(battler, number, *params):
    """Command 0xca: the field message `number`."""
    args = (battler, number, *params, END)
    return queue.encode(0xCA, args + (0,) * (10 - len(args)))


def side(b):
    return int(b == BOSS)


def opening(battle, actor, number, position, failing):
    q = b""
    if actor != BOSS:
        q += rounds.spend(battle, actor, number)
    return q + rounds.pp(battle, 0x07, actor, number) + queue.encode(0xC9, (actor, 0, number, position, failing))


def closing(actor, number, position, move, landed, hit=True):
    q = b"" if landed else queue.encode(0x52, (actor, 0))
    if hit:
        q += queue.encode(0x1D, (actor, position, TYPES.index(move["type"]), landed, 0, number, number))
    return q + queue.encode(0x5B, (actor, number)) * 2 + queue.encode(0x1E, (actor, 0))


def worked(battle, actor, number, position, move, effect, where, cls, after=b"", flag=0, head=b"", category=0):
    """A status move that works: the hit record at position `where` with target class `cls`, its effect;
    `after` what it puts on its user, past 0x7c; `flag` 0xc9's last argument, `head` what comes before the record."""
    q = opening(battle, actor, number, position, flag) + queue.encode(0x7B, (number, battle.rounds, actor)) + head
    q += queue.encode_group(0xCF, bytes(20))
    q += queue.encode(0x7E, (0, 0, 0, 0, 0, 0)) + queue.encode(0x7E, (1, 0, 0, 0, 0, 0))
    q += queue.encode(0x7E, (2, 7, 7, 7, 7, 7))
    q += queue.encode(0x8B, (POSITION[actor], where, number, TYPES.index(move["type"]), category, 0, 0, 0, cls, 0))
    from raidbattle import items
    q += effect + queue.encode(0x7C, ()) + after + items.sung(battle, actor, move)
    if move["name"] not in ("Transform", "Sketch", "Mimic"):                         # its slot holds another move by then
        q += rounds.pp(battle, 0x08, actor, number)
    return q + closing(actor, number, position, move, 1)


def failed(battle, actor, number, position, move, why, landed=1, head=b""):
    """A move that ran and did nothing: five zero groups, its message `why`; `landed` 0 when it shows as not
    having hit (0x52 (A, 0) and 0x1d's fourth argument 0); `head` what comes before the zero groups."""
    fired, battle.at_once = battle.at_once, b""             # a two-turn move a Power Herb or the weather fired at once
    q = opening(battle, actor, number, position, 1) + queue.encode(0x7B, (number, battle.rounds, actor))
    q += (rounds._traits.protean(battle, actor, move) if move["category"] != "Status" else b"") + fired + head
    for size in (20, 5, 5, 5, 19):
        q += queue.encode_group(0xCF, bytes(size))
    if move["name"] == "Transform" and number not in battle.b[actor].moves:     # its slot already holds another move
        return q + why + closing(actor, number, position, move, landed, hit=False)
    end = closing(actor, number, position, move, landed)
    if fired:
        end = end.replace(queue.encode(0x5B, (actor, number)) * 2, queue.encode(0x8C, (actor, 0)) + queue.encode(0x5B, (actor, number)) * 2, 1)
    return q + why + rounds.pp(battle, 0x08, actor, number) + end


def denied(battle, actor, number, position, move, why=None):
    """A move refused before it ran: message 567 about its user, or `why`."""
    q = opening(battle, actor, number, position, 1)
    return q + (text(actor, 567, actor) if why is None else why) + closing(actor, number, position, move, 0)


def heal(battle, b, amount, words):
    """HP restored: 0xa7 (position, 51), 0x03 and 0x9a (b, amount), the amount uncapped, then its message."""
    battle.hp[b] = min(battle.full[b], battle.hp[b] + amount)
    return queue.encode(0xA7, (POSITION[b], 51)) + queue.encode(0x03, (b, amount)) + queue.encode(0x9A, (b, amount)) + words


def pay(battle, b, amount, code):
    """HP the user gives up: 0x01 (b, b, amount, code), 0x9a."""
    battle.hp[b] -= amount
    return queue.encode(0x01, (b, b, amount, code)) + queue.encode(0x9A, (b, -amount & 0xFFFFFFFF))


def lift(battle, actor, b, boosts):
    """Raised stages and their messages from the move's user."""
    return rounds.raise_stats(battle, b, boosts, actor=actor)


def quiet_boosts(battle, b):
    rounds.quiet(battle, b)


def capped(battle, actor, b, boosts):
    """Messages 52 + stat: every stat already at +6."""
    return b"".join(rounds.message(actor, 52 + STATS[k], b) for k, _ in rounds.ordered(boosts))


def topped(battle, b, boosts):
    """Whether every stat a move raises is at +6."""
    return all(battle.stages[b][STATS[k]] == 6 for k in boosts)


def short(battle, b, boosts):
    """The raises that still have room."""
    return {k: n for k, n in boosts.items() if battle.stages[b][STATS[k]] < 6}


def condition(battle, b, cond, value, source):
    return queue.encode(0x13, (b, cond, 0, value, source))


def mark(b, cond):
    return queue.encode(0x1E, (b, cond)) + queue.encode(0x7D, (cond, b, 0, 0))


def aimed(battle, actor, position):
    """The one target of a move, standing and able to be aimed at."""
    target = rounds.BATTLER_AT[position]
    if not battle.hp[target]:
        return None
    return target


def blocked(battle, actor, target, number, position, move):
    """What stops a status move on a foe before its own rule: the shield, a target that fainted, an accuracy
    draw. -> its queue, or None."""
    if (actor == BOSS) == (target == BOSS):
        return None
    if target == BOSS and battle.raid.state == 1:
        return rounds.shielded(battle, actor, number, position, move)
    from raidbattle import abilities
    return abilities.answers(battle, actor, target, number, position, move)


def misses(battle, actor, target, number, position, move):
    if not rounds.lands(battle, actor, move, target):
        return rounds.immune(battle, actor, target, number, move, position, missed=True)
    return None


# --- healing ---------------------------------------------------------------------------------


def half_up(n, d):
    return (2 * n + d) // (2 * d)


@on("Recover", "Soft-Boiled", "Milk Drink", "Slack Off", "Roost", "Synthesis", "Morning Sun", "Moonlight", "Shore Up")
def recover(battle, actor, number, position, move):
    """Half the maximum HP, rounded half up; the sun moves half rounded down, two thirds in the sun and a
    quarter in other weather, Shore Up two thirds in a sandstorm; message 287 at full HP."""
    if battle.hp[actor] >= battle.full[actor]:
        return failed(battle, actor, number, position, move, rounds.message(0, 287, actor))
    if actor in battle.healblock:
        raise Unsupported("a healing move under Heal Block")
    full, name = battle.b[actor].stats[0], move["name"]
    if name in ("Synthesis", "Morning Sun", "Moonlight"):
        factor = 0.5 if not battle.sky else 2732 / 4096 if "sun" in battle.sky else 0.25
        amount = rounds.modify(full, factor)
    elif name == "Shore Up":
        amount = rounds.modify(full, 2732 / 4096 if "sand" in battle.sky else 0.5)
    else:
        amount = half_up(full, 2)
    q = heal(battle, actor, amount, rounds.message(0, 130, actor))
    after = b""
    if name == "Roost":
        if actor not in battle.roosting and battle.tera_of(actor) != "Stellar":      # one mark until the turn's end
            battle.roosting.add(actor)
            after = condition(battle, actor, 25, 33555466, actor)
    return worked(battle, actor, number, position, move, q, POSITION[actor], 7, after)


@on("Life Dew")
def life_dew(battle, actor, number, position, move):
    """A quarter of the maximum HP to each of the user's side."""
    from raidbattle import abilities
    any_ = False
    side_, q = reached(battle, actor, mates(battle, actor), move)
    for b in list(side_):                                   # an ally that absorbs Water first, by its ability
        a = battle.b[b].ability
        if b == actor or a != abilities.GOOD_AS_GOLD and abilities.HEALS.get(a) != "Water" and abilities.RAISES.get(a, ("",))[0] != "Water":
            continue
        side_.remove(b)
        body, top = rounds.message(b, 72, b), battle.b[b].stats[0]
        if a in abilities.RAISES and battle.stages[b][3] < 6:
            body = lift(battle, b, b, {"spa": 1})
        elif a in abilities.HEALS and battle.hp[b] < battle.full[b] and b not in battle.healblock:
            body = heal(battle, b, max(1, top // 4), rounds.message(b, 130, b))
        q += abilities.activation(b, body)
    for b in side_:
        if battle.hp[b] >= battle.full[b]:
            q += rounds.message(0, 287, b)
            continue
        if b in battle.healblock:
            raise Unsupported("Life Dew under Heal Block")
        any_ = True
        q += heal(battle, b, half_up(battle.b[b].stats[0], 4), rounds.message(0, 130, b))
    if not any_:
        return failed(battle, actor, number, position, move, q)
    alone = mates(battle, actor) == [actor]                 # with nobody else standing it aims at its user
    return worked(battle, actor, number, position, move, q, POSITION[actor] if actor == BOSS or alone else 10, 6)


@on("Jungle Healing", "Lunar Blessing")
def jungle_healing(battle, actor, number, position, move):
    """A quarter of the maximum HP to each of the user's side, and its status cured; nothing about those neither helps."""
    from raidbattle import traits
    group, gone = reached(battle, actor, mates(battle, actor), move)
    group, no = willing(battle, actor, group)
    no, q = gone + no, b""
    for b in group:
        if battle.hp[b] < battle.full[b] and b not in battle.healblock:
            q += heal(battle, b, battle.b[b].stats[0] // 4, rounds.message(actor, 130, b))
        if battle.status.get(b):
            q += traits.cured(battle, b, actor)
    if not q:
        return failed(battle, actor, number, position, move, no if no and not gone else no + text(actor, 567))
    return worked(battle, actor, number, position, move, no + q, POSITION[BOSS] if actor == BOSS else 10, 6)


def pollinate(battle, actor, number, position, move):
    """Pollen Puff on an ally: half its HP, in a Special move's record; message 72 when it is full."""
    target = aimed(battle, actor, position)
    if target is None:
        return failed(battle, actor, number, position, move, text(actor, 567), 0)
    if target in battle.healblock or target in battle.subs or battle.b[target].ability in (140, 171):
        raise Unsupported("Pollen Puff on that ally")
    battle.rng.chance(100)                                  # its accuracy, drawn all the same
    q = rounds.message(actor, 72, target)
    if battle.hp[target] < battle.full[target]:
        q = heal(battle, target, battle.full[target] // 2, rounds.message(actor, 130, target))
    return worked(battle, actor, number, position, move, q, position, 0, category=1)


def reached(battle, actor, group, move):
    """-> (`group` less the allies hidden by Fly, Dig and kin, message 73 about each)."""
    gone = [b for b in group if b != actor and rounds.away(battle, actor, b, move)]
    return [b for b in group if b not in gone], b"".join(rounds.message(actor, 73, b) for b in gone)


def willing(battle, actor, group):
    """-> (`group` less the allies whose Good as Gold refuses the move, their activations)."""
    from raidbattle import abilities
    out = [b for b in group if b != actor and abilities.held_off(battle, actor, b)]
    return [b for b in group if b not in out], b"".join(abilities.activation(b, rounds.message(b, 72, b)) for b in out)


def mates(battle, actor):
    """The standing battlers of `actor`'s side, in position order."""
    return [b for b in sorted(POSITION, key=POSITION.get) if side(b) == side(actor) and battle.hp[b]]


# --- stat stages -----------------------------------------------------------------------------


@on("Minimize", "Defense Curl", "Charge")
def marked_boost(battle, actor, number, position, move):
    """A raise beside a mark: 0x1e (A, c) and 0x7d (c, A, 0, 0), c 8 for Minimize, 7 for Defense Curl and 20
    for Charge, whose message 217 comes first."""
    quiet_boosts(battle, actor)
    name = move["name"]
    boosts = {"Minimize": {"evasion": 2}, "Defense Curl": {"def": 1}, "Charge": {"spd": 1}}[name]
    cond = {"Minimize": 8, "Defense Curl": 7, "Charge": 20}[name]
    head = rounds.message(actor, 217, actor) if name == "Charge" else b""
    {"Minimize": battle.small, "Defense Curl": battle.curled, "Charge": battle.charged}[name].add(actor)
    top = topped(battle, actor, boosts) and name != "Charge"
    q = lift(battle, actor, actor, boosts)
    if top:
        return failed(battle, actor, number, position, move, mark(actor, cond) + capped(battle, actor, actor, boosts), 0)
    return worked(battle, actor, number, position, move, head + mark(actor, cond) + q, POSITION[actor], 7)


@on("Swagger", "Flatter")
def swagger(battle, actor, number, position, move):
    """The target's Attack up two (Flatter: Special Attack up one) and confusion."""
    target = aimed(battle, actor, position)
    if target is None or side(target) == side(actor):
        raise Unsupported(f"{move['name']} on that target")
    stop = blocked(battle, actor, target, number, position, move)
    if stop:
        return stop
    quiet_boosts(battle, target)
    boosts = {"atk": 2} if move["name"] == "Swagger" else {"spa": 1}
    missed = misses(battle, actor, target, number, position, move)
    if missed:
        return missed
    turns = 2 + battle.rng.duration(4)
    top = topped(battle, target, boosts)
    q = lift(battle, actor, target, boosts)
    sure = rounds.confuse(battle, actor, target, turns)
    if battle.b[target].ability == 20 and not rounds.breaks(battle, actor, target):
        from raidbattle import abilities
        sure = abilities.activation(target, rounds.message(target, 120, target))
    elif not sure:                                          # Safeguard or Misty Terrain says so too
        from raidbattle import abilities
        sure = abilities.fields(battle, actor, target) or b""
    if top and not sure:
        return failed(battle, actor, number, position, move, capped(battle, actor, target, boosts))
    return worked(battle, actor, number, position, move, q + sure, position, 0)


@on("Supersonic", "Confuse Ray", "Sweet Kiss", "Teeter Dance")
def confusing(battle, actor, number, position, move):
    target = aimed(battle, actor, position)
    if target is None or side(target) == side(actor):
        raise Unsupported(f"{move['name']} on that target")
    stop = blocked(battle, actor, target, number, position, move)
    if stop:
        return stop
    if battle.b[target].ability == 20 and not rounds.breaks(battle, actor, target):      # Own Tempo
        from raidbattle import abilities
        if target not in battle.tried:
            battle.rng.duration(4)
        return failed(battle, actor, number, position, move, abilities.activation(target, rounds.message(target, 120, target)), 0)
    if target not in battle.tried:
        battle.rng.duration(4)                              # a trial of the confusion, before the accuracy
    from raidbattle import abilities
    stop = abilities.fields(battle, actor, target)
    if stop:
        return failed(battle, actor, number, position, move, stop, 0)
    if target in battle.confused:
        return failed(battle, actor, number, position, move, rounds.message(actor, 119, target), 0)
    missed = misses(battle, actor, target, number, position, move)
    if missed:
        return missed
    turns = 2 + battle.rng.duration(4)
    q = rounds.confuse(battle, actor, target, turns)
    return worked(battle, actor, number, position, move, q, position, 4 if move["name"] == "Teeter Dance" else 0)


@on("Decorate", "Howl")
def boost_others(battle, actor, number, position, move):
    if move["name"] == "Decorate":
        target = aimed(battle, actor, position)
        if target is None:
            raise Unsupported("Decorate on that target")
        stop = blocked(battle, actor, target, number, position, move)
        if stop:
            return stop
        quiet_boosts(battle, target)
        top = topped(battle, target, move["boosts"])
        q = lift(battle, actor, target, move["boosts"])
        if top:
            return failed(battle, actor, number, position, move, capped(battle, actor, target, move["boosts"]), 0)
        return worked(battle, actor, number, position, move, q, position, 0)
    if move["name"] == "Howl":
        if actor == BOSS and battle.stages[actor][1] == 6:
            return failed(battle, actor, number, position, move, capped(battle, actor, actor, {"atk": 1}), 0)
        group, gone = reached(battle, actor, mates(battle, actor), move)
        group, q = willing(battle, actor, group)
        q = gone + q
        for b in group:
            quiet_boosts(battle, b)
            q += lift(battle, actor, b, {"atk": 1})
        return worked(battle, actor, number, position, move, q, POSITION[actor] if actor == BOSS else 10, 6)
    raise Unsupported(f"{move['name']} on an ally")


def cursed(battle, actor, number, position, move):
    """A Ghost type's Curse: condition 10 on the target, message 341, half the user's HP."""
    from raidbattle import traits
    target = rounds.BATTLER_AT[position] if position in rounds.BATTLER_AT and position != POSITION[actor] else BOSS
    position = POSITION[target]
    if not battle.hp[target]:
        raise Unsupported("a Curse on a fallen battler")
    if 10 in battle.marks[target]:
        return failed(battle, actor, number, position, move, text(actor, 567))
    battle.marks[target][10] = actor
    cost = max(1, battle.b[actor].stats[0] // 2)
    effect = queue.encode(0x13, (target, 10, 0, 1, actor)) + rounds.message(actor, 341, actor, target)
    effect += pay(battle, actor, cost, 15)
    battle.hp[actor] = max(0, battle.hp[actor])
    q = queue.decode(worked(battle, actor, number, position, move, effect, position, 0))
    at = next(i for i, (c, _) in enumerate(q) if c == 0x1D)
    q = [(c, (*a[:4], 1, *a[5:]) if c == 0x8B else a) for c, a in q]
    return b"".join(queue.encode(c, a) for c, a in q[:at]) + traits.fell(battle, actor, actor) + \
        b"".join(queue.encode(c, a) for c, a in q[at:])


@on("Take Heart", "Curse", "No Retreat", "Tidy Up", "Belly Drum", "Clangorous Soul", "Fillet Away")
def own_boosts(battle, actor, number, position, move):
    """Raises on the user alone, some at a cost in HP."""
    after = b""
    name, hp = move["name"], battle.hp[actor]
    quiet_boosts(battle, actor)
    if name == "Curse" and "Ghost" in battle.defending(actor) and position != POSITION[actor]:       # aimed at itself it raises its stats
        return cursed(battle, actor, number, position, move)
    if name == "Take Heart" and battle.status.get(actor):   # cured past the raises
        from raidbattle import traits
        after = traits.cured(battle, actor, actor)
    if name == "Curse":
        if battle.stages[actor][5] == -6 and topped(battle, actor, ("atk", "def")):
            return failed(battle, actor, number, position, move, text(actor, 567))
        q = rounds.stat_drop(battle, actor, actor, {"spe": -1}, secondary=False, own=True) if battle.stages[actor][5] > -6 else b""
        q += lift(battle, actor, actor, short(battle, actor, {"atk": 1, "def": 1}))        # says nothing of a stat at its limit
    elif name == "Belly Drum":
        cost = battle.b[actor].stats[0] // 2
        if hp <= cost or battle.stages[actor][1] == 6:
            return failed(battle, actor, number, position, move, text(actor, 567))
        n = 6 - battle.stages[actor][1]
        battle.stages[actor][1] = 6
        q = pay(battle, actor, cost, 17) + queue.encode(0x0C, (actor, 1, n)) + queue.encode(0x92, (actor, 1, n, 0))
        q += rounds.message(actor, 204, actor)
    elif name in ("Clangorous Soul", "Fillet Away"):
        boosts = {k: 1 for k in ("atk", "def", "spa", "spd", "spe")} if name == "Clangorous Soul" else \
            {"atk": 2, "spa": 2, "spe": 2}
        cost = battle.b[actor].stats[0] // (3 if name == "Clangorous Soul" else 2)
        if hp <= cost or all(battle.stages[actor][STATS[k]] == 6 for k in boosts):
            return denied(battle, actor, number, position, move)
        q = lift(battle, actor, actor, boosts) + pay(battle, actor, cost, 0)
    elif name == "No Retreat":
        if actor in battle.trapped:
            return denied(battle, actor, number, position, move)
        battle.trapped.add(actor)
        q = lift(battle, actor, actor, {k: 1 for k in ("atk", "def", "spa", "spd", "spe")})
        if 22 not in battle.marks[actor]:                   # already held by a Mean Look: only the raises
            after = condition(battle, actor, 22, 1, actor) + rounds.message(actor, 462, actor) + mark(actor, 24)
    else:
        boosts = {"atk": 1, "spe": 1} if name == "Tidy Up" else {"spa": 1, "spd": 1}
        if topped(battle, actor, boosts) and not (name == "Tidy Up" and (battle.subs or +battle.hazards)):
            return failed(battle, actor, number, position, move, capped(battle, actor, actor, boosts), 0)
        q = tidied(battle, actor) if name == "Tidy Up" else b""
        q += lift(battle, actor, actor, short(battle, actor, boosts) if name == "Tidy Up" else boosts)
    return worked(battle, actor, number, position, move, q, POSITION[actor], 7, after)


def tidied(battle, actor):
    """Tidy Up: every substitute gone, then both sides' hazards; message 1029 when there was anything."""
    q = b""
    for b in [b for b in sorted(POSITION, key=POSITION.get) if b in battle.subs]:
        del battle.subs[b]
        q += rounds.message(b, 257, b) + queue.encode(0x3C, (b,)) + queue.encode(0xAE, (POSITION[b],))
    q += rounds.swept(battle, actor, 0) + rounds.swept(battle, actor, 1)
    return q + text(actor, 1029) if q else q


@on("Toxic Thread")
def toxic_thread(battle, actor, number, position, move):
    target = aimed(battle, actor, position)
    if target is None or side(target) == side(actor):
        raise Unsupported("Toxic Thread on that target")
    stop = blocked(battle, actor, target, number, position, move) or misses(battle, actor, target, number, position, move)
    if stop:
        return stop
    from raidbattle import abilities
    q = abilities.stuck(battle, actor, target, {"spe": -1}) or rounds.stat_drop(battle, actor, target, {"spe": -1})
    guarded = not battle.status.get(target) and abilities.guards(battle, target, rounds.PSN) and not abilities.ignored(battle, actor, target)
    if guarded and battle.b[target].ability in (17, 272):  # Immunity, Purifying Salt: the poison leaves at once, message 85
        q += abilities.activation(target, rounds.message(target, 85, target))
    elif guarded:
        q += abilities.status_stop(battle, actor, target, rounds.PSN)
    else:
        q += (not battle.status.get(target) and abilities.fields(battle, actor, target, rounds.PSN)) or \
            rounds.inflict(battle, actor, target, "psn")
    if not q:
        raise Unsupported("Toxic Thread doing nothing")
    return worked(battle, actor, number, position, move, q, position, 0)


@on("Haze")
def haze(battle, actor, number, position, move):
    """Every battler's stages back to 0: 0x11 (b) in the turn's speed order, 0xca (0, 598)."""
    q = b""
    for b in sorted(POSITION, key=POSITION.get):
        if battle.hp[b]:
            battle.stages[b] = [0] * 8
            q += queue.encode(0x11, (b,))
    return worked(battle, actor, number, position, move, q + text(0, 598), 10, 10)


# --- moves that do nothing in a raid -----------------------------------------------------------


@on("Baton Pass")
def nothing(battle, actor, number, position, move):
    return failed(battle, actor, number, position, move, text(actor, 567))


@on("Destiny Bond", "Imprison", "Lunar Dance", "Healing Wish", "Teleport",
    "Guard Split", "Power Split", "Perish Song", "Final Gambit", "Follow Me", "Rage Powder",
    "Self-Destruct", "Explosion", "Memento")
def barred(battle, actor, number, position, move):
    """Moves a raid refuses before they run (message 567)."""
    if actor == BOSS and move["name"] == "Teleport":        # it leaves, and the battle with it
        raise Unsupported("the boss's Teleport")
    return denied(battle, actor, number, position, move)


@on("Celebrate", "Happy Hour")
def words_only(battle, actor, number, position, move):
    if move["name"] == "Celebrate":
        return worked(battle, actor, number, position, move, text(actor, 765, 0 if actor == BOSS else SLOT[actor]), POSITION[actor], 7)
    return worked(battle, actor, number, position, move, text(actor, 753), 10, 12)


from raidbattle import lasting as _lasting  # noqa: E402,F401  registers its moves
