"""The raid cheers: a player's turn spent on "Go all out!" (1), "Hang tough!" (2) or "Heal up!" (3), in the queues
pokeldn docs/sv_raid.md gives (Cheers)."""
from raidbattle import queue, rounds
from raidbattle.battlers import SLOT

BOSS, POSITION, message = rounds.BOSS, rounds.POSITION, rounds.message
ATTACK, DEFENSE, HEAL = 1, 2, 3
USES, TURNS, MOST = 3, 3, 6                                 # cheers per player and battle; turn ends one lasts, and at most
HEALS = ((30, 20), (25, 30), (20, 40), (15, 50), (7, 75), (3, 100))     # (weight of 100, percent of the HP)
END = rounds.END


def players(battle):
    return [b for b in sorted(battle.b) if b != BOSS and battle.hp[b]]


def text(b, number):
    return queue.encode(0xCA, (b, number, END) + (0,) * 7)


def over(actor):
    """0x2e (1, the player's slot) closes the action, used up or not."""
    return queue.encode(0x2E, (1, SLOT[actor]))


def cheer(battle, actor, n):
    if battle.cheers.get(actor, 0) == USES or n not in (ATTACK, DEFENSE, HEAL):
        return over(actor)
    battle.cheers[actor] = battle.cheers.get(actor, 0) + 1
    q = queue.encode(0xC0, (actor, n)) + text(actor, 1046 + n)
    tail = text(actor, 861 + n)
    if n == HEAL:
        healed = heal(battle)
        return q + healed + (tail if healed else b"") + cured(battle) + over(actor)
    raised, up = b"", battle.spirit[n]
    for b in players(battle):
        if up.get(b) == MOST:
            continue
        new = b not in up
        up[b] = min(MOST, up.get(b, TURNS - 1) + 1)
        raised += queue.encode(0x35, (b, 5 + n, up[b]))
        if new:
            battle.heartened[b, n] = battle.heartened.get((b, n), 0) + 1
            raised += queue.encode(0x73, (b, n, 5)) + queue.encode(0x73, (b, n + 2, 5))
        raised += queue.encode(0xBF, (b, n, 1 if new else 2))
    return q + raised + (tail if raised else b"") + over(actor)


def lifted(battle, b, stat, value):
    """Battler b's Attack or Sp. Atk (stat 1), Defense or Sp. Def (2), half up under that cheer. A faint ends the
    count but not the effect, so the next cheer adds another half."""
    return value * (2 + battle.heartened.get((b, stat), 0)) // 2


def heal(battle):
    """One draw for the size, the same for everybody below their full HP."""
    roll, size = battle.rng.below(100), 0
    while roll >= HEALS[size][0]:
        roll -= HEALS[size][0]
        size += 1
    q = b""
    for b in players(battle):
        if battle.hp[b] < battle.full[b]:
            n = battle.full[b] * HEALS[size][1] // 100
            battle.hp[b] = min(battle.full[b], battle.hp[b] + n)
            q += queue.encode(0xA7, (POSITION[b], 51)) + queue.encode(0x03, (b, n)) + queue.encode(0x9A, (b, n))
            q += queue.encode(0xBF, (b, HEAL, size))
    return q


def cured(battle):
    q = b""
    for b in players(battle):
        if battle.status.pop(b, None):
            q += queue.encode(0x14, (b,)) + queue.encode(0x90, (b, 0))
        if battle.confused.pop(b, None):
            q += queue.encode(0x15, (b, 6))
    return q


def ended(battle):
    """A turn's end takes one from each cheer's count."""
    q = b""
    for b in players(battle):
        for n in (ATTACK, DEFENSE):
            if b in battle.spirit[n]:
                battle.spirit[n][b] -= 1
                q += queue.encode(0x35, (b, 5 + n, battle.spirit[n][b])) if battle.spirit[n][b] else gone(battle, b, n, 255)
    return q


def gone(battle, b, n, why):
    del battle.spirit[n][b]
    battle.heartened[b, n] -= 1
    q = queue.encode(0x35, (b, 5 + n, 0)) + queue.encode(0x74, (b, n, 5)) + queue.encode(0x74, (b, n + 2, 5))
    return q + queue.encode(0xBF, (b, n, why))


def silenced(battle):
    """The boss's reset of the players ends their cheers."""
    return b"".join(gone(battle, b, n, 254) for b in players(battle) for n in (ATTACK, DEFENSE) if b in battle.spirit[n])
