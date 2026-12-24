"""A round (message 0x15): the acting slot's action block, then the command queue its actions produce
(pokeldn docs/sv_raid.md, A move in the round queue; Damage and draws per move). Only plain moves are
built: a single-target damaging move with no effect that changes the battle beyond its damage. Anything
else raises Unsupported."""
import collections
import copy
import json
import math
import os
import struct

from raidbattle import lenient, queue, raid
from raidbattle.battlers import BOSS, CANT_SUPPRESS
from raidbattle.server import Unsupported

KNOWN_ATTACKS, CODED_SECONDARIES, RECAST_TYPE = frozenset(), frozenset(), frozenset()      # attacks.py fills them
MOVES = {int(k): v for k, v in json.load(open(os.path.join(os.path.dirname(__file__), "data", "moves.json"))).items()}
REACHES = {3: ("Gust", "Twister", "Thunder", "Hurricane", "Sky Uppercut", "Smack Down", "Thousand Arrows"), 4: ("Surf", "Whirlpool"),
           5: ("Earthquake", "Magnitude")}                  # in the air, under water, underground: what hits there


def away(battle, actor, target, move):
    """Whether the target is out of the move's reach, in its Fly, Dig, Dive or Phantom Force."""
    state = battle.charging.get(target, (0, 0))[1]
    return state and move["name"] not in REACHES.get(state, ()) and 99 not in (battle.b[actor].ability, battle.b[target].ability)


def floats(battle, actor, target):
    """Whether Levitate keeps the target off the ground: not under Gravity, Ingrain, Smack Down or an Iron Ball."""
    held = 2 in battle.rooms or {21, 32} & set(battle.marks[target]) or battle.b[target].item == 278
    return battle.b[target].ability == LEVITATE and not held and not breaks(battle, actor, target)


def breaks(battle, actor, target):
    """Whether the actor's Mold Breaker or kin goes through the target's ability, which an Ability Shield holds."""
    return (battle.b[actor].ability in MOLD_BREAKERS or battle.piercing == actor) and battle.b[target].item != 1881


class _Types(tuple):
    """The type names by id; Stellar shares Struggle's."""
    def index(self, name, *a):
        return 18 if name == "Stellar" else super().index(name, *a)


TYPES = _Types(("Normal", "Fighting", "Flying", "Poison", "Ground", "Rock", "Bug", "Ghost", "Steel", "Fire", "Water",
         "Grass", "Electric", "Psychic", "Ice", "Dragon", "Dark", "Fairy", "???"))      # the last is Struggle's
POSITION = {1: 0, 3: 1, 4: 2, 5: 3, BOSS: 4}
BATTLER_AT = {v: k for k, v in POSITION.items()}
BLOCK, ACTION, COUNTS, BODY = 0x70, 0x10, 0x230, 0x5060
END = 0xFFFF0000
CRIT_DRAW = {1: 24, 2: 8, 3: 2, 4: 1}
CRIT_GUARD = frozenset((4, 75))                 # Battle Armor, Shell Armor
_data = lambda name: json.load(open(os.path.join(os.path.dirname(__file__), "data", name)))
ABILITIES, ITEMS = _data("abilities.json"), _data("items.json")
# callbacks that cannot fire in a plain round: switching, statuses, boosts, weather, fainting
INERT = {"onStart", "onEnd", "onSwitchIn", "onSwitchOut", "onAnySwitchIn", "onDeductPP", "onSetStatus",
         "onAllySetStatus", "onTryAddVolatile", "onAllyTryAddVolatile", "onImmunity", "onTryBoost",
         "onChangeBoost", "onAfterBoost", "onAfterEachBoost", "onTryEatItem", "onFoeTryEatItem", "onEatItem",
         "onTakeItem", "onFoeTrapPokemon", "onFoeMaybeTrapPokemon", "onDragOut", "onModifyWeight",
         "onWeather", "onWeatherChange", "onAnySetWeather", "onTerrainChange", "onAllyFaint",
         "onSourceAfterFaint", "onFaint", "onUpdate", "condition"}
# abilities and items whose callbacks did not fire in any plain first round of the oracle corpus
IDLE_ABILITIES = frozenset((0, 3, 29, 33, 34, 44, 53, 77, 81, 84, 137, 141, 232, 246, 304))
IDLE_ITEMS = frozenset((234, 541))                       # items.APPLIED holds the rest
# move callbacks that cannot fire in a plain round (Facade: a status the round never sets)
# moves whose power callback Battle.move_power builds
IDLE_MOVE_CALLBACKS = {"Facade": {"onBasePower"}, "Venoshock": {"onBasePower"}, "Electro Drift": {"onBasePower"},
                       "Collision Course": {"onBasePower"}, "Expanding Force": {"onBasePower"},
                       "Payback": {"basePowerCallback"}, "Hex": {"basePowerCallback"},
                       "Rising Voltage": {"basePowerCallback"}, "Sunsteel Strike": {"ignoreAbility"},
                       "Moongeist Beam": {"ignoreAbility"}, "Salt Cure": {"condition"},
                       "False Swipe": {"onDamage", "onDamagePriority"}, "Secret Sword": {"overrideDefensiveStat"},
                       "Psyshock": {"overrideDefensiveStat"}, "Psystrike": {"overrideDefensiveStat"},
                       "Steel Beam": {"onMoveFail"}, "Reversal": {"basePowerCallback"}, "Flail": {"basePowerCallback"},
                       "Chip Away": {"ignoreDefensive", "ignoreEvasion"}, "Sacred Sword": {"ignoreDefensive", "ignoreEvasion"},
                       "Darkest Lariat": {"ignoreDefensive", "ignoreEvasion"}}
IDLE_MOVE_CALLBACKS.update({n: {"basePowerCallback"} for n in (
    "Eruption", "Water Spout", "Dragon Energy", "Stored Power", "Power Trip", "Acrobatics", "Assurance", "Avalanche",
    "Infernal Parade", "Gyro Ball", "Electro Ball", "Crush Grip", "Hard Press", "Water Shuriken")})
IDLE_MOVE_CALLBACKS.update({n: {"onBasePower"} for n in ("Brine", "Barb Barrage", "Psyblade", "Lash Out", "Fickle Beam")})
IDLE_MOVE_CALLBACKS.update({
    "Photon Geyser": {"ignoreAbility", "onModifyMove"}, "Hold Back": {"onDamage", "onDamagePriority"},
    "U-turn": {"selfSwitch"}, "Volt Switch": {"selfSwitch"}, "Flip Turn": {"selfSwitch"},      # nobody switches in a raid
    "Body Press": {"overrideOffensiveStat"}, "Foul Play": {"overrideOffensivePokemon"},
    "Freeze-Dry": {"onEffectiveness"}, "Flying Press": {"onEffectiveness"},
    "Tera Blast": {"basePowerCallback", "onModifyMove", "onModifyType", "onPrepareHit"},
    "Triple Kick": {"basePowerCallback", "multiaccuracy"}, "Triple Axel": {"basePowerCallback", "multiaccuracy"},
    "Population Bomb": {"multiaccuracy"}, "Order Up": {"onAfterMoveSecondarySelf"},
    "Clanging Scales": {"selfBoost"}, "Scale Shot": {"selfBoost"}, "Rapid Spin": {"onAfterHit", "onAfterSubDamage"},
    "Mortal Spin": {"onAfterHit", "onAfterSubDamage"}})
ZERO_POWER = frozenset({"Reversal", "Flail", "Gyro Ball", "Electro Ball", "Crush Grip", "Hard Press"})
SELF_DROPS = {"Clanging Scales": {"def": -1}, "Scale Shot": {"def": -1}}
# moves whose own callback does nothing in the round at hand (Showdown moves.ts): use() refuses the others
BALL = {"sun": "Fire", "rain": "Water", "snow": "Ice", "sand": "Rock"}      # Weather Ball's type
PULSE = {"Electric": "Electric", "Grassy": "Grass", "Misty": "Fairy", "Psychic": "Psychic"}     # and Terrain Pulse's
IDLE_WHEN = {
    "Thunder": lambda b, a, t: True, "Hurricane": lambda b, a, t: True,
    "Bleakwind Storm": lambda b, a, t: True, "Wildbolt Storm": lambda b, a, t: True,
    "Sandsear Storm": lambda b, a, t: True, "Blizzard": lambda b, a, t: True,
    "Weather Ball": lambda b, a, t: True,
    "Brick Break": lambda b, a, t: True, "Psychic Fangs": lambda b, a, t: True,
    "Knock Off": lambda b, a, t: True, "Grassy Glide": lambda b, a, t: True,
    "Scorching Sands": lambda b, a, t: True, "Fell Stinger": lambda b, a, t: True,
    "Scald": lambda b, a, t: True,
    "Covet": lambda b, a, t: True, "Thief": lambda b, a, t: True,      # they take nothing in a raid
    "Frost Breath": lambda b, a, t: True, "Wicked Blow": lambda b, a, t: True, "Flower Trick": lambda b, a, t: True,
    "Pluck": lambda b, a, t: True, "Bug Bite": lambda b, a, t: True,
    "Incinerate": lambda b, a, t: True, "Relic Song": lambda b, a, t: b.b[a].species != 648,
    "Terrain Pulse": lambda b, a, t: True, "Retaliate": lambda b, a, t: True,
    "Fusion Flare": lambda b, a, t: True, "Fusion Bolt": lambda b, a, t: True,
    "Water Pledge": lambda b, a, t: True, "Fire Pledge": lambda b, a, t: True, "Grass Pledge": lambda b, a, t: True,
    "Clear Smog": lambda b, a, t: True, "Steam Eruption": lambda b, a, t: True,
    "Hydro Steam": lambda b, a, t: True,
    "Surging Strikes": lambda b, a, t: True, "Grav Apple": lambda b, a, t: True,      # no Gravity here
}
PRESSURE = 46               # a move aimed at it spends 2 PP: 0x05 (b, 0, 2)
STURDY = 5
INNER_FOCUS = 39
# Showdown abilities.ts, flag cantsuppress: kept through the players' reset
AIR_BALLOON = 541
SHIELDS_DOWN = 197
LEVITATE = 26
ICE_SCALES = 246
PURIFYING_SALT = 272
FILTER, SOLID_ROCK, PRISM_ARMOR = 111, 116, 232
# abilities a mold breaker ignores that change a hit here (Showdown flag breakable): Sturdy, Battle and Shell
# Armor, Levitate, Thick Fat, Shield Dust, Inner Focus, Own Tempo, Filter, Solid Rock, Ice Scales, Clear Body
# and kin, Marvel Scale, Sand Veil, Snow Cloak, Tangled Feet, Keen Eye, Hyper Cutter, Big Pecks
TANGLED_FEET, TOXIC_BOOST = 77, 137
ROCK_HEAD, MAGIC_GUARD, UNAWARE = 69, 98, 109
PINCH = {65: "Grass", 66: "Fire", 67: "Water", 68: "Bug"}
HUGE_POWER, PURE_POWER, ADAPTABILITY = 37, 74, 91
FOCUS_SASH = 275
RIVALRY = 79
SAND_SPIT, SMOOTH_ROCK = 245, 283
# Showdown: moves whose power, effect or accuracy sandstorm changes
# Showdown abilities.ts: onModifySpe doubling in a weather; onModifyAccuracy lowering a move's accuracy
SPEED_WEATHER = {33: "rain", 34: "sun", 146: "sand", 202: "snow"}
EVADE_WEATHER = {8: "sand", 81: "snow"}
WEATHER_HANDLED = frozenset(SPEED_WEATHER) | frozenset(EVADE_WEATHER)
SAND_IMMUNE = frozenset({8, 142, 146, 159})                     # Sand Veil, Overcoat, Sand Rush, Sand Force
TYPE_BOOSTS = _data("type_boosts.json")
CONTACT_STATUS = frozenset((9, 38, 49, 56))     # Static, Poison Point, Flame Body, Cute Charm: the target's
CUTE_CHARM = 56                                 # draws only between a male and a female
MOLD_BREAKERS = frozenset((104, 163, 164))      # Mold Breaker, Turboblaze, Teravolt: Inner Focus ignored
POISON_TOUCH = 143                              # the attacker's
CONTACT_STATUSES = {9: "par", 38: "psn", 49: "brn"}
ROUGH_SKIN = frozenset({24, 160})                  # Rough Skin, Iron Barbs: an eighth of the attacker's maximum HP
GOOEY = frozenset({183, 221})                      # Gooey, Tangling Hair: the attacker's Speed down one
RATTLED = 155                                   # +1 Speed, hit by a Bug, Dark or Ghost move
STALL = 100                 # moves last in its bracket; 0x51 (b, 0) in the speed pass
PRANKSTER, MYCELIUM_MIGHT = 158, 298
ORB_CHARGE = 3              # a Tera Orb's charge in a raid, one per damaging move landed
TARGET_CLASS = {"allAdjacent": 4, "allAdjacentFoes": 5, "randomNormal": 9, "scripted": 13}
# major statuses: condition id, 0xa7 code and the infliction's message (pokeldn docs/sv_raid.md, Statuses)
PAR, SLP, FRZ, BRN, PSN = 1, 2, 3, 4, 5
STATUS = {"par": (PAR, 46, 92), "slp": (SLP, 42, 103), "frz": (FRZ, 45, 97), "brn": (BRN, 44, 86),
          "psn": (PSN, 43, 79), "tox": (PSN, 43, 80)}
TOXIC_VALUE = 7801
STATUS_IMMUNE_TYPES = {PAR: {"Electric"}, BRN: {"Fire"}, FRZ: {"Ice"}, PSN: {"Poison", "Steel"}, SLP: set()}
# Showdown abilities.ts: abilities that refuse a status (refused when one would land)
STATUS_GUARDS = frozenset((7, 15, 17, 40, 41, 72, 102, 166, 175, 197, 199, 213, 257, 270, 272))
GUTS = 62
MARVEL_SCALE, QUICK_FEET, ANGER_POINT, STEADFAST, SYNCHRONIZE = 63, 95, 83, 80, 28
HUSTLE, THICK_FAT, STRONG_JAW, RECKLESS, TINTED_LENS = 55, 47, 173, 120, 110
SERENE_GRACE, SHIELD_DUST, COMPOUND_EYES, SKILL_LINK, STENCH = 32, 19, 14, 92, 1
# abilities that act only through a held item (a berry, an item to steal or pass on)
ITEM_ABILITIES = frozenset((82, 124, 180, 247, 291))   # Gluttony, Pickpocket, Symbiosis, Ripen, Cud Chew     # 0x8b's ninth argument; 0 for one target
EFFECTIVENESS = {0.125: 4, 0.25: 5, 0.5: 6, 1: 7, 2: 8, 4: 9, 8: 10}


def action_block(slot, command):
    """The 0x238-byte block: the command's (word, actor) pairs in the slot's 0x70-byte block."""
    block = bytearray(0x238)
    n = command[0x20]
    for i in range(n):
        word, actor = struct.unpack_from("<QQ", command, 0x28 + 16 * i)
        struct.pack_into("<QI", block, slot * BLOCK + ACTION * i, word, actor & 0xFFFFFFFF)
    block[COUNTS + slot] = n
    return bytes(block)


CHEER, IDLE = 9, (4, 7)                                     # action kinds; an idle one passes the turn


def actions(command):
    """-> [(actor battler, move, target position)] of a command's move actions."""
    out = []
    for i in range(command[0x20]):
        word, actor = struct.unpack_from("<QQ", command, 0x28 + 16 * i)
        if word & 0xF in (CHEER, *IDLE):
            continue
        if word & 0xF != 1:
            raise Unsupported(f"action kind {word & 0xF}")
        out.append((actor & 0xFFFFFFFF, (word >> 8) & 0xFFFF, (word >> 4) & 0xF))
    return out


def others(command):
    """-> [(actor battler, the cheer or 0)] of a command's actions that are no move."""
    out = []
    for i in range(command[0x20]):
        word, actor = struct.unpack_from("<QQ", command, 0x28 + 16 * i)
        if word & 0xF in (CHEER, *IDLE):
            out.append((actor & 0xFFFFFFFF, word >> 4 & 0xFF if word & 0xF == CHEER else 0))
    return out


def terastallizing(command):
    """-> the battlers whose move action asks to Terastallize first (bit 25 of the action word)."""
    out = []
    for i in range(command[0x20]):
        word, actor = struct.unpack_from("<QQ", command, 0x28 + 16 * i)
        if word & 0xF == 1 and word >> 25 & 1:
            out.append(actor & 0xFFFFFFFF)
    return out


def staged(stat, stage):
    """A stat at a stage: times (2 + stage) / 2 raised, 2 / (2 - stage) lowered."""
    return stat * (2 + stage) // 2 if stage >= 0 else stat * 2 // (2 - stage)


def modify(value, factor):
    """Showdown's chained modifier: value times factor in 4096ths, rounded half down."""
    mod = int(factor * 4096)
    return (value * mod + 2047) // 4096


def chained(factors):
    """Showdown's chainModify: factors combined in 4096ths, each step rounded half up; zeros are left out."""
    n = 4096
    for f in factors:
        if f:
            n = (n * int(f * 4096) + 2048) >> 12
    return n / 4096


class Battle:
    """What rounds need to remember: the battlers' HP, the generator, the round count."""

    def __init__(self, battlers, rng, types, tera):
        self.b = battlers
        self.entered, self.once = False, set()          # the battle's start is over; the abilities that had their entry
        self.gas = []                                   # who holds a Neutralizing Gas up, in the order they came
        for x in battlers.values():
            x.gas = self.gas
        self.rng = rng
        self.types = types          # battler -> its type names
        self.tera = tera            # the boss's Tera type name
        self.tera_types = {}        # player -> its Tera type name
        self.terastal = {}          # player -> its Tera type name, once Terastallized
        self.rounds = 0
        self.hp = {i: b.hp for i, b in battlers.items()}
        self.full = {i: b.stats[0] for i, b in battlers.items()}
        self.triggers = frozenset()                     # boss HP shares its profile acts at
        self.double = None                              # the double action's HP share (it acts at 0 too)
        self.stages = {i: [0] * 8 for i in battlers}     # stat stages by stat index (1 Atk ... 5 Spe, 6 acc, 7 eva)
        self.field = set()                              # "sun", "rain", "snow", "sand"
        self.terrain = None                             # "Grassy", "Misty", "Electric", "Psychic"
        self.terrain_left = 0                           # turn ends until the terrain ends
        self.fed = []                                       # this action's raises from items: (battler, stat, stages)
        self.paces = {}                                     # battler under Encore -> the move it was asked for this round
        self.switching = set()                              # battlers whose last move was Ally Switch
        self.idle = set(battlers)                           # battlers that have not acted since they came in
        self.fresh = set()                              # battlers revived, through the first round they act in
        self.settling = set()                           # those that acted in the last one
        self.charged = set()
        self.closing = None                             # the turn end's residual order
        self.cud = {}                                   # Cud Chew: battler -> [the Berry it ate, turn ends left]
        self.musing = None                              # the battler whose status move is running
        self.raging = {}                                    # battler -> the round its frenzy began in
        self.frenzy = 2                                     # the turns of the frenzy about to start
        self.spent = {}
        self.focused = set()
        self.grown = set()                                  # battlers a Forest's Curse gave the Grass type
        self.marks = collections.defaultdict(dict)      # battler -> {condition: [turn ends left or 0, by, more]} (lasting.py)
        self.rooms, self.wishes, self.subs, self.born = {}, {}, {}, {}
        self.choked = False         # a Gulp Missile took the attacker's last HP
        self.catching = set()       # out of their Surf or Dive with a catch, not shown yet
        self.shells = set()         # whose Tera Shell takes the move under way
        self.hazards = collections.Counter()            # (side, condition) -> layers
        self.stall = collections.Counter()              # battler -> protections in a row
        self.scorching = set()                          # battlers that used Burning Bulwark (lasting.leftover)
        self.stalling, self.stalled = set(), set()      # battlers whose last move was one; the same, this round
        self.guarding = {}                              # battler -> the protection it is under this round
        self.worked = set()                                 # who used a move since it came in
        self.arriving = False                               # the start's first speed sort
        self.announced = None                               # the position a raid move with a random target shows
        self.keyless = set()                            # battlers whose move shows no 0x5a once run: a protection, a lock-in move
        self.latest = {}                                    # the same, stopped ones too
        self.last_move = {}                             # battler -> the move it used last
        self.roosting = set()                           # Roost used this turn: no Flying type until its end
        self.small, self.curled, self.trapped = set(), set(), set()     # Minimize, Defense Curl, No Retreat used
        self.healblock = {}                             # battler -> turn ends of Heal Block left
        self.salted = {}                                # battler -> the battler whose Salt Cure hit it
        self.trick_left = 0                             # turn ends until Trick Room ends
        self.stockpile = collections.Counter()          # battler -> Stockpile layers                            # battlers under Focus Energy
        self.scripted = False                           # the move running is one of the boss's extra actions
        self.tried = set()                              # targets whose confusion a move on everyone already tried
        self.settled = {}                               # target -> whether a status move on everyone lands on it
        self.drawn = {}                                 # target -> the critical hit and roll a spread move drew for it
        self.more = False                               # and more of its targets are left after this one
        self.spreading = False                          # a spread move's hits are being computed
        self.orb = collections.Counter()                # battler -> its Tera Orb's charge, 0 to ORB_CHARGE
        self.clawed = {}                                # Quick Claw holder -> its draw, kept until its round's end
        self.shone = set()                              # the players that have Terastallized
        self.sides = {0: {}, 1: {}}                     # side (0 players, 1 boss) -> {condition: [turns left, setter]}
        self.weather_left = 0                           # turn ends until the weather ends (0x79's 5)
        self.weather_by = 0                             # the battler that set it (0x01's second argument)
        self.sand_hurt = set()                          # battlers the sandstorm has damaged
        self.switch_order = None                        # the battle start's speed sort (start.body)
        self.fastest = []                                       # who was, as they came: by speed, then id
        self.turns = 0                                  # rounds a player acted in (0x75)
        self.hurt, self.hit, self.lowered = set(), set(), set()     # this round: battlers damaged, (victim, by), stats lowered
        self.nth, self.fickle = 0, False                # the hit of a multi-hit move under way; Fickle Beam's double
        self.passed = set()                             # players who spent this round on a cheer
        self.moved = set()                              # battlers whose move ran this round
        self.acted = set()                              # battlers that have had a round since they were sent out
        self.uproars = b""                              # Uproar's messages at a turn's end
        self.at_once = b""                              # a two-turn move firing in one turn: its first half
        self.old_types = {}                             # battler -> its types before a move changed them
        self.used = collections.defaultdict(set)        # battler -> the moves it used since it was sent out
        self.stocked = collections.defaultdict(lambda: [0, 0])      # battler -> the stages its stockpile gave
        self.helped = {}                                # battler Helping Hand marked -> the round it did
        self.hurried = None                             # the battler After You called up this round
        self.piercing = None                            # whose move goes through abilities now
        self.calling = None                             # (the move Metronome or Copycat calls, their own slot)
        self.changed, self.lent, self.sent = set(), {}, {}       # Protean used; an ability another took; turns since sent out
        self.dulled = set()                             # players whose ability a raid action suppressed, until the turn ends
        self.forewarned = {}                            # battler -> what its Forewarn named
        self.energy = {}                                # battler -> the stat Protosynthesis or Quark Drive raises
        self.loafing = set()                            # Truant: battlers that loaf at their next move
        self.scrappy = False                            # the move under way comes from Scrappy or Mind's Eye
        self.raw_power = 0                              # a hit's power before its onBasePower factors
        self.fired = set()                              # battlers whose Flash Fire was lit
        self.waiting = []                               # at the start, a Trace that found nothing to copy
        self.bouncing = False                           # inside a move Magic Bounce sends back
        self.newest = 0                                 # the last move used in the battle
        self.origin = {}                                # a transformed battler -> what it was
        self.cheers = {}                                # battler -> the cheers its player has used
        self.spirit = {1: {}, 2: {}}                    # attack and defense cheers: battler -> turn ends left
        self.heartened = {}                             # (battler, 1 or 2) -> the halves they add to its stats
        self.cheered = {}                               # battler -> Dragon Cheer's critical-hit stages
        self.called = 0                                 # the move the last one called
        self.sub_hit = 0                                # what a substitute took of the last hit
        self.said = []                                  # the names of the moves used this round
        self.moving = 0                                 # the move under way
        self.free = set()                               # battlers whose move this round costs no PP
        self.caller = 0                                 # the move whose call runs another
        self.start_body, self.boosted = None, set()     # the start's body, built once; who a Booster Energy raised
        self.lenient, self.notes = False, []            # lenient.py: a served battle goes on past a rule nothing here builds
        self.refused, self.running = set(), None        # the actions that fail plainly, the one under way
        self.banded = set()                             # who a Focus Band keeps standing under a spread move
        self.gem = 0                                    # the battler whose Normal Gem raises the move under way
        self.eased = False                              # a Berry softened a hit of the move under way
        self.flung = 0                                  # the item a Fling throws
        self.positions = {}                             # battler -> where its last move was aimed
        self.instructed = None                          # the entry an Instruct added, next to run
        self.learnt = {}                                # battler -> the moves and PP Mimic wrote over
        self.chosen = {}                                # battler -> the move its Choice item locks
        self.sharp, self.unburdened = set(), set()      # a Micle Berry eaten; an item lost
        self.eaten = {}                                 # battler -> the item it used up
        self.repeats = {}                               # battler -> (its last move, times in a row) (Metronome)
        self.softened = 0                               # the battler whose Berry halves the hit under way
        self.charging, self.releasing = {}, set()       # battler -> (the two-turn move it holds, its hidden state)
        self.recharging = set()                         # battlers whose last move was Hyper Beam or kin
        self.before = {i: [0] * 8 for i in self.b}      # the stat stages as the action under way began
        self.lapsed = set()                             # whose frenzy ran out at a turn's end a shield cut short: its mark stays
        self.locked = {}                                # battler -> [the move it is locked into, turns left, uses]
        self.chain = {}                                 # battler -> Fury Cutter's hits in a row
        self.echo = [0, False]                          # Echoed Voice: rounds in a row, used this round
        self.taken = {}                                 # battler -> (who hit it last this round, damage, class)
        self.struck = collections.Counter()             # battler -> hits taken (Rage Fist)
        self.flopped = set()                            # battlers whose last move failed
        self.raised = set()                             # battlers with a stat raised this round
        self.readied, self.interrupted = {}, set()      # Focus Punch and kin shown this round; those hit since
        self.present = 0                                # Present's drawn power
        self.future = {}                                # position -> [turn ends left, user, move] (Future Sight)
        self.raid = None                                # raid.Raid: the boss's actions
        self.faints = {i: 0 for i in battlers}          # times each battler fainted (the revive's wait)
        self.fallen = -2                                # the round a player last fainted in
        self.timer_offset = 0                           # seconds the faints took off the battle timer
        self.listed = []                                # battlers revived since the last round (0x23 first)
        self.status = {}                                # battler -> [condition, value, source, toxic count]
        self.confused = {}                              # battler -> [turns of confusion left, who confused it]
        self.flinched = set()                           # battlers a flinch stops this round
        self.paced = {}                                 # battler -> its 0x51 value this round (Stall's 0)

    @property
    def sky(self):
        """The weather that has an effect: none beside Cloud Nine or Air Lock."""
        locked = any(self.hp[i] and b.ability in _traits.AIR_LOCKS for i, b in self.b.items())
        return frozenset() if locked else self.field

    def slot(self, battler, number):
        """The move's slot in the battler's moveset (0x05, 0x07, 0x08); None for a move it does not know (a
        raid action's move: no 0x07 or 0x08)."""
        moves = self.b[battler].moves
        if self.calling and self.calling[0] == number:
            return self.calling[1]
        return moves.index(number) if number in moves else None

    def boost(self, battler):
        """The stat Protosynthesis or Quark Drive raises, nothing while a raid action keeps the ability down."""
        return None if battler in self.dulled else self.energy.get(battler)

    def speed(self, battler, raw=False, turned=True):
        """The Speed the turn order reads: the stat at its stage, doubled by a weather's speed ability (Swift
        Swim, Chlorophyll, Sand Rush, Slush Rush), halved while paralysed."""
        spe = staged(self.b[battler].speed, self.stages[battler][5])
        if raw:
            return spe                                      # a sort's handler key: no Tailwind, no paralysis
        from raidbattle import items
        ability = self.b[battler].ability
        quick = ability == QUICK_FEET and self.status.get(battler)
        rush = SPEED_WEATHER.get(ability) in self.sky or self.terrain and _traits.SPEED_TERRAIN.get(ability) == self.terrain
        tail = TAILWIND in self.sides[int(battler == BOSS)]
        paralysed = self.status.get(battler, (0,))[0] == PAR and not quick
        spe = modify(spe, chained([2 if rush else 0, 1.5 if quick or self.boost(battler) == 5 else 0, 2 if tail else 0, *items.speed(self, battler)]))
        spe = modify(spe, 0.5) if ability == 112 and self.sent.get(battler, 0) < 5 and not self.arriving else spe     # Slow Start
        spe = modify(spe, 0.5) if paralysed else spe
        return TRICK_ROOM_TOP - spe if self.trick_left and turned else spe     # Trick Room turns the order around

    def grounded(self, b):
        """Showdown isGrounded, for the effects a raid can reach: not Flying, Levitate or an Air Balloon."""
        if 2 in self.rooms or 21 in self.marks[b]:          # Gravity, Ingrain
            return True
        if 32 in self.marks[b] or self.b[b].item == 278:    # Smack Down, an Iron Ball
            return True
        return 31 not in self.marks[b] and "Flying" not in self.defending(b) and self.b[b].ability != LEVITATE and self.b[b].item != AIR_BALLOON

    def terrain_power(self, actor, target, move):
        """The terrain's onBasePower factor (Showdown conditions.ts): 1.3 for its type from a grounded user,
        a half for Dragon into a grounded target in Misty Terrain and Earthquake-likes in Grassy Terrain."""
        t = self.terrain
        if t and move["type"] == TERRAIN_TYPES[t] and t != "Misty" and self.grounded(actor):
            return 5325 / 4096
        if t == "Misty" and move["type"] == "Dragon" and self.grounded(target):
            return 0.5
        if t == "Grassy" and move["name"] in ("Earthquake", "Bulldoze") and self.grounded(target):
            return 0.5
        return 0

    def defending(self, target):
        tera = self.tera_of(target)
        if tera not in (None, "Stellar"):
            return [tera]
        if target in self.roosting:
            return [t for t in self.types[target] if t != "Flying"] or ["Normal"]
        return self.types[target]

    def tera_of(self, battler):
        """The Tera type a battler has now: the boss's always, a player's once Terastallized."""
        return self.tera if battler == BOSS else self.terastal.get(battler)

    def effectiveness(self, move_type, target):
        if move_type == "Stellar":                          # Showdown: super effective on a Terastallized target alone
            return 2.0 if self.tera_of(target) else 1.0
        from raidbattle.typechart import multiplier
        from raidbattle import items
        m, bare = 1.0, items.held(self, target) == items.RING_TARGET        # its holder's types refuse nothing
        for t in self.defending(target):
            down = move_type == "Ground" and t == "Flying" and self.grounded(target)
            one = multiplier(move_type, t)
            m *= 1 if down or self.scrappy and t == "Ghost" and move_type in ("Normal", "Fighting") or not one and bare else one
        return m

    def matchup(self, move, target):
        """The type multiplier of a move, with Freeze-Dry's (2 on Water) and Flying Press's (its Flying type too)."""
        if target in self.shells:
            return 0.5
        if move["name"] == "Freeze-Dry":
            from raidbattle.typechart import multiplier
            m = 1.0
            for t in self.defending(target):
                m *= 2 if t == "Water" else multiplier("Ice", t)
            return m
        e = self.effectiveness(move["type"], target)
        if move["type"] == "Fire" and 42 in self.marks[target] and not self.tera_of(target):    # Tar Shot
            e *= 2
        return e * self.effectiveness("Flying", target) if move["name"] == "Flying Press" else e

    def stab(self, actor, move_type):
        adapt = self.b[actor].ability == ADAPTABILITY
        tera, own = self.tera_of(actor), self.types[actor]
        if tera and actor in self.grown:                    # the type a Forest's Curse added is lost to a Terastallized user
            own = own[:-1]
        if tera == "Stellar":
            return 2.0 if move_type in own else 4915 / 4096
        if tera and move_type == tera:
            if adapt:                                       # Showdown: Adaptability on a Terastallized user
                return 2.25 if move_type in own else 2.0
            return 2.0 if move_type in own else 1.5
        if move_type not in own:
            return 1.0
        return 2.0 if adapt and not tera else 1.5           # a Terastallized user's old types: no Adaptability

    def tera_move(self, actor, move):
        """A Terastallized user's moves of its Tera type (0x8b's eighth argument)."""
        return move["category"] != "Status" and self.tera_of(actor) in (move["type"], "Stellar")

    def power(self, actor, move, power):
        """Gen 9: a Tera-type move of a Terastallized user hitting under 60 power after its base power
        modifiers hits at 60 (Showdown sim/battle-actions.ts, getDamage)."""
        if self.tera_move(actor, move) and power < 60 and (move["basePower"] or move["name"] == "Present") and move.get("priority", 0) <= 0 and "multihit" not in move:
            return 60
        return power

    def move_power(self, actor, target, move):
        """-> (base power, its onBasePower factor or 0) for a move whose power has its own rule (Showdown
        moves.ts): Payback doubled when the target has moved this round, Hex on a statused target,
        Rising Voltage on a grounded target in Electric Terrain; Facade times 2 under a status other than
        sleep, Venoshock on a poisoned target, Electro Drift and Collision Course 5461/4096 when super
        effective, Expanding Force 1.5 in Psychic Terrain from a grounded user."""
        name, power = move["name"], move["basePower"]
        if name in KNOWN_ATTACKS and name != "Expanding Force":
            from raidbattle import attacks
            own = attacks.power(self, actor, target, move)
            return power if own is None else own, attacks.factor(self, actor, target, move)
        st = self.status.get(target, (0,))[0]
        if name == "Payback" and target in self.moved or name == "Weather Ball" and self.sky & set(BALL) or \
                name == "Terrain Pulse" and self.terrain and self.grounded(actor) or \
                name == "Retaliate" and self.fallen in (self.rounds, self.rounds - 1):
            power *= 2
        elif name == "Hex" and st:
            power *= 2
        elif name == "Rising Voltage" and self.terrain == "Electric" and self.grounded(target):
            power *= 2
        elif name in ("Reversal", "Flail"):                 # by 48ths of HP left
            ratio = max(self.hp[actor] * 48 // self.full[actor], 1)
            power = 200 if ratio < 2 else 150 if ratio < 5 else 100 if ratio < 10 else 80 if ratio < 17 else 40 if ratio < 33 else 20
        elif name in ("Eruption", "Water Spout", "Dragon Energy"):
            power = max(1, power * self.hp[actor] // self.full[actor])
        elif name in ("Stored Power", "Power Trip"):
            power += 20 * sum(n for n in self.stages[actor] if n > 0)
        elif name == "Acrobatics" and not self.b[actor].item or name == "Assurance" and target in self.hurt or \
                name == "Avalanche" and (actor, target) in self.hit or name == "Infernal Parade" and st:
            power *= 2
        elif name in ("Gyro Ball", "Electro Ball"):
            mine, foe = max(1, self.speed(actor, turned=False)), max(1, self.speed(target, turned=False))
            power = min(150, 25 * foe // mine + 1) if name == "Gyro Ball" else (40, 60, 80, 120, 150)[min(4, mine // foe)]
        elif name in ("Crush Grip", "Hard Press"):
            top = 120 if name == "Crush Grip" else 100
            power = max(1, top * self.hp[target] // self.full[target])
        elif name in ("Triple Kick", "Triple Axel"):
            power *= self.nth + 1
        elif name == "Tera Blast" and self.tera_of(actor) == "Stellar":
            power = 100
        mine = self.status.get(actor, (0,))[0]
        factor = {"Brine": 2 if 2 * self.hp[target] <= self.full[target] else 0, "Barb Barrage": 2 if st == PSN else 0,
                  "Psyblade": 1.5 if self.terrain == "Electric" else 0, "Lash Out": 2 if actor in self.lowered else 0,
                  "Fickle Beam": 2 if self.fickle else 0,
                  "Knock Off": 1.5 if self.b[target].item and actor != BOSS else 0,
                  "Facade": 2 if mine and mine != SLP else 0, "Venoshock": 2 if st == PSN else 0,
                  "Electro Drift": 5461 / 4096 if self.matchup(move, target) > 1 else 0,
                  "Collision Course": 5461 / 4096 if self.matchup(move, target) > 1 else 0,
                  "Expanding Force": 1.5 if self.terrain == "Psychic" and self.grounded(actor) else 0}.get(name, 0)
        return power, factor

    def damage(self, actor, target, move, roll, crit):
        a, d = self.b[actor], self.b[target]
        from raidbattle import items
        physical = move["category"] == "Physical"
        # a critical hit ignores the user's lowered and the target's raised stages (Showdown getDamage)
        hits_def = physical or move["name"] in ("Secret Sword", "Psyshock", "Psystrike")
        ast, dst = self.stages[actor][1 if physical else 3], self.stages[target][2 if hits_def else 4]
        if d.ability == UNAWARE and not breaks(self, actor, target):
            ast = 0
        if a.ability == UNAWARE:
            dst = 0
        if crit:
            ast, dst = max(ast, 0), min(dst, 0)
        if "ignoreDefensive" in move["callbacks"]:
            dst = 0                                         # Chip Away and kin: the target's stages ignored
        from raidbattle.cheers import lifted
        att = staged(lifted(self, actor, 1, a.stats[1] if physical else a.stats[4]), ast)
        if move["name"] in ("Body Press", "Foul Play"):     # its user's Defense, or the target's Attack
            who, stat = (actor, 2) if move["name"] == "Body Press" else (target, 1)
            n = 0 if d.ability == UNAWARE and not breaks(self, actor, target) else self.stages[who][stat]
            att = staged(lifted(self, who, stat, self.b[who].stats[stat]), max(n, 0) if crit else n)
        dfn = staged(lifted(self, target, 2, d.stats[2] if hits_def != (4 in self.rooms) else d.stats[5]), dst)      # Wonder Room swaps the two
        if not hits_def and "sand" in self.sky and "Rock" in self.defending(target):
            dfn = modify(dfn, 1.5)                          # Showdown conditions.ts: sandstorm's onModifySpD
        if hits_def and "snow" in self.sky and "Ice" in self.defending(target):
            dfn = modify(dfn, 1.5)                          # Showdown conditions.ts: snow's onModifyDef
        if a.ability in PINCH and move["type"] == PINCH[a.ability] and self.hp[actor] * 3 <= self.full[actor]:
            att = modify(att, 1.5)                          # Showdown: Overgrow, Blaze, Torrent, Swarm
        if actor in self.fired and a.ability == 18 and move["type"] == "Fire":
            att = modify(att, 1.5)                          # Showdown abilities.ts: Flash Fire, once hit
        if a.ability in (HUGE_POWER, PURE_POWER) and physical:
            att = modify(att, 2)
        if a.ability == HUSTLE and physical:
            att = modify(att, 1.5)                          # Showdown abilities.ts: Hustle, on the stat
        if d.ability == THICK_FAT and move["type"] in ("Fire", "Ice") and not breaks(self, actor, target):
            att = modify(att, 0.5)
        if d.ability == PURIFYING_SALT and move["type"] == "Ghost" and not breaks(self, actor, target):
            att = modify(att, 0.5)                          # Showdown abilities.ts: Purifying Salt, on the stat
        att = modify(att, chained([*_traits.attack(self, actor, target, move), *items.attack(self, actor, move)]))
        dfn = modify(dfn, chained([*_traits.defense(self, actor, target, move, hits_def), *items.defense(self, target, hits_def)]))
        power, own = self.move_power(actor, target, move)
        self.raw_power = power
        late = move["name"] in ("Electro Drift", "Collision Course")      # on the damage, after the type
        chain = [1.5 if a.ability == STRONG_JAW and "bite" in move["flags"] else 0,       # Showdown's onBasePower callbacks
                 4915 / 4096 if a.ability == RECKLESS and "recoil" in move else 0,
                 4915 / 4096 if TYPE_BOOSTS.get(str(a.item)) == move["type"] else 0,      # Charcoal, Spell Tag and kin
                 (1.25 if a.gender == d.gender else 0.75) if a.ability == RIVALRY and a.gender < 2 and d.gender < 2 else 0,
                 self.terrain_power(actor, target, move), own if not late else 0, 1.5 if self.helped.get(actor) == self.rounds else 0,
                 2 if actor in self.charged and move["type"] == "Electric" else 0, *_traits.power(self, actor, target, move), *items.power(self, actor, move)]
        power = modify(power, chained(chain))
        power = self.power(actor, move, power)
        base = (2 * a.level // 5 + 2) * power * att // dfn // 50 + 2
        if self.spreading:
            base = modify(base, 0.75)                       # Showdown modifyDamage: a spread hit
        if move["name"] == "Hydro Steam" and "sun" in self.sky:
            base = modify(base, 1.5)                        # whatever its type is by then
        elif move["type"] in ("Fire", "Water") and self.sky & {"sun", "rain"}:
            strong = ("sun" in self.sky) == (move["type"] == "Fire")
            base = modify(base, 1.5 if strong else 0.5)     # Showdown conditions.ts: onWeatherModifyDamage
        if 45 in self.marks[target]:
            base *= 2                                       # Showdown moves.ts: Glaive Rush's drawback
        if crit:
            base = modify(base, 1.5)
        x = base * (100 - roll) // 100
        x = modify(x, self.stab(actor, move["type"]))
        e = self.matchup(move, target)
        x = int(x * e)
        sturdy = not breaks(self, actor, target)
        if physical and self.status.get(actor, (0,))[0] == BRN and a.ability != GUTS and move["name"] != "Facade":
            x = modify(x, 0.5)                              # Showdown getDamage: a burned user's physical move
        side = int(target == BOSS)
        screen = {REFLECT if physical else LIGHT_SCREEN, 17} & set(self.sides[side]) and not crit and a.ability != 151
        armor = e > 1 and (d.ability == PRISM_ARMOR or d.ability in (FILTER, SOLID_ROCK) and sturdy)
        x = modify(x, chained([own if late else 0,          # Showdown's onModifyDamage callbacks
                               SCREEN_FACTOR[side] if screen else 0, 2 if a.ability == TINTED_LENS and e < 1 else 0,
                               0.75 if armor else 0, 0.5 if d.ability == ICE_SCALES and not physical and sturdy else 0,
                               *_traits.final(self, actor, target, move, crit, e), *items.final(self, actor, e),
                               (0.25 if self.b[target].ability == 247 else 0.5) if self.softened == target else 0]))
        return max(1, x)


def message(battler, text, *params):
    """Command 0xcb: battle message `text` about `battler`, its parameters ended by END."""
    args = (battler, text, *params, END)
    return queue.encode(0xCB, args + (0,) * (10 - len(args)))


def spend(battle, actor, number):
    """0x05: the PP a player's move spends; none for one its user is locked into or was charging."""
    return b"" if actor in battle.free or battle.slot(actor, number) is None else queue.encode(0x05, (actor, battle.slot(actor, number), battle.spent.get(actor, 1)))


def pp(battle, command, actor, number):
    """0x07 (before the move) or 0x08 (after it): the actor and the move's slot; none for a move outside
    the boss's moveset."""
    slot = battle.slot(actor, number)
    return b"" if slot is None or command == 0x07 and actor in battle.free else queue.encode(command, (actor, slot))


def plain(move):
    if move is None or move["category"] == "Status" or \
            not move.get("basePower") and move["name"] not in ZERO_POWER | KNOWN_ATTACKS:
        raise Unsupported(f"not a damaging move: {move and move['name']}")
    if move.get("isNonstandard") in ("Past", "LGPE", "Gmax", "Future"):
        raise Unsupported(f"{move['name']} is not a Scarlet / Violet move")   # its game data differs
    if move["name"] in KNOWN_ATTACKS:                       # attacks.py has its rule
        return move
    for key in ("self", "volatileStatus", "status", "boosts"):
        if key == "self" and key in move and set(move["self"]) == {"boosts"} and \
                all(v < 0 for v in move["self"]["boosts"].values()):
            continue                                        # Close Combat and kin: strike() drops the user's stats
        if key in move:
            raise Unsupported(f"a move with {key}: {move['name']}")
    if set(move["callbacks"]) - IDLE_MOVE_CALLBACKS.get(move["name"], set()) and move["name"] not in IDLE_WHEN:
        raise Unsupported(f"{move['name']}'s {move['callbacks'][0]}")
    # "any": one target, any position; a spread move hits only the commanded position in a raid
    if move["target"] not in ("normal", "any", "allAdjacent", "allAdjacentFoes"):
        raise Unsupported(f"target {move['target']}")
    if move.get("critRatio", 1) not in CRIT_DRAW:
        raise Unsupported("crit stage")
    for sec in secondaries(move):
        if set(sec) - {"chance", "status", "volatileStatus", "boosts", "self"} or "chance" not in sec or len(sec) == 1 \
                or "self" in sec and set(sec["self"]) != {"boosts"}:
            raise Unsupported(f"secondary of {move['name']}: {sorted(sec)}")
    return move


def secondaries(move):
    """A move's secondary effects in the game's order: Showdown lists the Fangs' status before their flinch,
    the game draws the flinch first."""
    if move["name"] in CODED_SECONDARIES:
        return []                                           # attacks.landed runs it
    secs = move.get("secondaries") or ([move["secondary"]] if move.get("secondary") else [])
    return sorted(secs, key=lambda x: x.get("volatileStatus") != "flinch") if len(secs) > 1 else secs


def recast(battle, actor, move, target=0):
    """A move whose type or class follows its user: Tera Blast's Tera type once Terastallized, and the class
    of the higher of Attack and Special Attack, stages counted (Photon Geyser's class too)."""
    move = _traits.recast(battle, actor, move)
    name = move["name"]
    battle.scrappy = battle.b[actor].ability in (113, 300)
    if name == "Tera Blast" and battle.tera_of(actor) or name == "Photon Geyser":
        b, n = battle.b[actor], battle.stages[actor]
        higher = "Physical" if staged(b.stats[1], n[1]) > staged(b.stats[4], n[3]) else "Special"
        move = dict(move, category=higher)
        if name == "Tera Blast":
            move["type"] = battle.tera_of(actor)
    elif name == "Weather Ball" and battle.sky & set(BALL):
        move = dict(move, type=BALL[next(iter(battle.sky & set(BALL)))])
    elif name == "Terrain Pulse" and battle.terrain and battle.grounded(actor):
        move = dict(move, type=PULSE[battle.terrain])
    elif name in RECAST_TYPE:
        from raidbattle import attacks
        move = attacks.recast(battle, actor, target, move)
    return move


def stopped_by_target(battle, actor, number, position, move):
    """The queue of a move its target's protection stops, or None."""
    from raidbattle import lasting
    if not move or not (battle.guarding or battle.sides[0] or battle.sides[1]):
        return None
    if position == 10 and move["target"] not in ("allAdjacentFoes", "allAdjacent"):
        return None
    targets = [b for b in battle.b if b != BOSS and battle.hp[b]] if position == 10 else [BATTLER_AT.get(position)]
    if len(targets) > 1:
        if any(battle.guarding.get(b) not in (None, "Endure") for b in targets):
            raise Unsupported("a spread move into one protected target")
        return None
    return lasting.shielding(battle, actor, targets[0], number, position, move) if targets and targets[0] in battle.b else None


def shown_type(battle, actor, number, position):
    """The type 0x1d shows for a move that did not run: the one its user or its ability gives it."""
    move = MOVES.get(number)
    if not move or move["name"] == "Shell Side Arm":        # whose class is drawn once
        return TYPES.index((move or {"type": "Normal"})["type"])
    if move.get("category") == "Status":
        return TYPES.index(_traits.recast(battle, actor, {"flags": {}, **move})["type"])
    try:
        return TYPES.index(recast(battle, actor, plain(move), BATTLER_AT.get(position, 0))["type"])
    except (Unsupported, KeyError):
        return TYPES.index(move["type"])


def use(battle, actor, number, position):
    """`used`, a move that missed or was stopped shown with the type it would have had."""
    charged = actor in battle.charged
    q = used(battle, actor, number, position)
    battle.piercing = None
    if actor in battle.catching:                            # stopped after its Dive caught something: shown all the same
        end = queue.encode(0x08, (actor, battle.slot(actor, number) or 0))
        if end in q:                                        # not on Dive's first turn, which spends no PP yet
            battle.catching.discard(actor)
            q = q.replace(end, queue.encode(0xAC, (actor,)) + end, 1)
    move = MOVES.get(number) or {"category": "Status"}
    if charged and actor in battle.charged and move["category"] != "Status":      # refused by an ability, the move spends Charge too
        rows, spent = queue.decode(q), discharged(battle, actor, _traits.recast(battle, actor, move))
        at = max((i for i, (c, a) in enumerate(rows) if c == 0x1D and a[0] == actor), default=None)
        if spent and at is not None:
            q = b"".join(queue.encode(c, a) for c, a in rows[:at + 1]) + spent + b"".join(queue.encode(c, a) for c, a in rows[at + 1:])
    kind = TYPES.index((MOVES.get(number) or {"type": "Normal"})["type"])
    real = shown_type(battle, actor, number, position)
    if real != kind:
        q = b"".join(queue.encode(c, (*a[:2], real, *a[3:]) if c == 0x1D and a[0] == actor and a[2] == kind and not a[3] else a)
                     for c, a in queue.decode(q))
    return q


def used(battle, actor, number, position):
    """-> the queue for one move use. A move on every foe commanded at position 10 still only meets the other side of its
    round, one battler: it is aimed there and shows position 10; an extra action's meets every player."""
    if actor != BOSS and not battle.calling and battle.slot(actor, number) is None and number != 165:
        q = queue.decode(play(battle, actor, number, position))     # not a move it knows: no PP and no 0x1d
        return b"".join(queue.encode(c, a) for c, a in q if c != 0x1D)
    if position != 10 or battle.scripted or (MOVES.get(number) or {}).get("target") not in ("allAdjacent", "allAdjacentFoes"):
        return play(battle, actor, number, position)
    rival = BOSS if actor != BOSS else next((b for b in sorted(battle.b) if b != BOSS and any(e.actor == b for e in battle.entries)), None)
    if rival is None:
        return play(battle, actor, number, position)
    out = queue.decode(play(battle, actor, number, POSITION[rival]))
    return b"".join(queue.encode(c, (*a[:3], 10, a[4]) if c == 0xC9 and a[0] == actor else (a[0], 10, *a[2:]) if c == 0x1D and a[0] == actor
                                 else a) for c, a in out)


def play(battle, actor, number, position):
    stop = number in MOVES and _traits.dazzled(battle, actor, number, position, MOVES[number])
    if stop:
        return stop
    if (MOVES.get(number) or {}).get("category") == "Status":
        return status_use(battle, actor, number, position)
    from raidbattle import moves
    own_rule = moves.HANDLED.get((MOVES.get(number) or {}).get("name"))
    if own_rule:
        return own_rule(battle, actor, number, position, MOVES[number])
    if (MOVES.get(number) or {}).get("name") == "Pollen Puff" and BOSS not in (actor, BATTLER_AT.get(position, BOSS)):
        return moves.pollinate(battle, actor, number, position, MOVES[number])
    from raidbattle import attacks
    known = (MOVES.get(number) or {}).get("name") in KNOWN_ATTACKS
    if known:
        early = attacks.first(battle, actor, number, position, MOVES[number])
        if early:
            return early
        if MOVES[number]["name"] in attacks.COUNTERS:
            position = POSITION[battle.taken[actor][0]]
    battle.fickle = number == 907 and battle.rng.chance(30)     # drawn as it starts: double power, message 1068
    stop = stopped_by_target(battle, actor, number, position, MOVES.get(number))
    if stop:
        return stop
    move = plain(MOVES.get(number))
    if number in UNSEEN_MOVES:
        raise Unsupported(f"move {number} was never probed")
    from raidbattle import items
    if position == 10:
        return spread(battle, actor, number, move)
    target = BATTLER_AT[position]
    if move["name"] in IDLE_WHEN and not IDLE_WHEN[move["name"]](battle, actor, target):
        raise Unsupported(f"{move['name']}'s {move['callbacks'][0]}")
    battle.piercing = actor if "ignoreAbility" in move["callbacks"] else None      # Sunsteel Strike, Moongeist Beam, Photon Geyser
    r = battle.rng
    move = recast(battle, actor, move, target)
    if not battle.hp[target]:
        if move["name"] in attacks.FRENZIED and actor not in battle.locked and actor not in battle.lapsed:
            battle.frenzy = 2 + battle.rng.below(2)
        return immune(battle, actor, target, number, move, position, gone=True)
    if away(battle, actor, target, move):              # hidden by Fly, Dig and kin
        if move["name"] in attacks.FRENZIED and actor not in battle.locked and actor not in battle.lapsed:
            battle.frenzy = 2 + battle.rng.below(2)
        return immune(battle, actor, target, number, move, position, hidden=True)
    from raidbattle import abilities
    stop = abilities.answers(battle, actor, target, number, position, move)     # Showdown: the target's TryHit, then its types
    if stop:
        return stop
    if move["name"] in attacks.FRENZIED and actor not in battle.locked and actor not in battle.lapsed:
        battle.frenzy = 2 + battle.rng.below(2)             # how long it will last, before its types are looked at
    if battle.b[target].ability == 25 and battle.matchup(move, target) <= 1 and move["name"] != "Struggle" and \
            not breaks(battle, actor, target):   # Wonder Guard
        return abilities.refused(battle, actor, number, position, move, abilities.activation(target, message(target, 72, target)) +
                                 queue.encode(0x52, (actor, 2)))
    if battle.matchup(move, target) == 0:
        return immune(battle, actor, target, number, move, position)
    if move["type"] == "Ground" and 31 in battle.marks[target] and 2 not in battle.rooms and 32 not in battle.marks[target]:       # Magnet Rise
        return immune(battle, actor, target, number, move, position)
    if move["type"] == "Ground" and floats(battle, actor, target):
        return immune(battle, actor, target, number, move, position, levitate=True)
    if known:
        early = attacks.useless(battle, actor, target, number, position, move)
        if early:
            return early
    if move["type"] == "Ground" and battle.b[target].item == AIR_BALLOON and not battle.grounded(target):
        return immune(battle, actor, target, number, move, position)
    if not lands(battle, actor, move, target):
        if move["name"] in MIND_BLOWN:
            raise Unsupported("Chloroblast or Steel Beam missing")
        return immune(battle, actor, target, number, move, position, missed=True)
    if move["name"] == "Present":
        healed = attacks.gift(battle, actor, target, number, position, move)
        if healed:
            return healed
    hits = move.get("multihit", 1)
    if hits == [2, 5] and items.held(battle, actor) == 1886 and battle.b[actor].ability != SKILL_LINK:
        x = r.percent()                                     # Loaded Dice: a roll of 2 or 3 hits becomes 4 or 5
        hits = 4 if 70 <= x < 85 else 5 if x >= 85 else 5 - r.below(2)
    elif hits == [2, 5]:
        x = r.percent()                                     # 0x19d4f2c: one roll below 100, drawn under Skill Link too
        hits = 5 if battle.b[actor].ability == SKILL_LINK else 2 if x < 35 else 3 if x < 70 else 4 if x < 85 else 5
    if not isinstance(hits, int):
        raise Unsupported(f"multihit {hits}")
    shell = _traits.shelled(battle, actor, target, move)
    caught = _traits.caught(battle, actor, move)
    e = battle.matchup(move, target)
    if e not in EFFECTIVENESS:
        raise Unsupported(f"effectiveness {e}")
    code = 7 if move["name"] in attacks.FIXED else EFFECTIVENESS[e]
    mtype = TYPES.index(move["type"])
    tpos = POSITION[target]
    q = b""
    if actor != BOSS:
        q += spend(battle, actor, number)
    q += pp(battle, 0x07, actor, number)
    if move["name"] == "Struggle":
        q += message(0, 268, actor)
    changing = _traits.protean(battle, actor, move)
    shown = b""
    if move["name"] == "Fling":                             # it is out of its holder's hands before it hits
        battle.flung = battle.b[actor].item
        if battle.flung in (220, 287, 297):
            battle.chosen.setdefault(actor, number)
        shown = message(actor, 252, actor, battle.flung)
    elif move["name"] == "Poltergeist":
        shown = message(actor, 473, target, battle.b[target].item)
    gem = b""
    battle.gem = 0
    if items.held(battle, actor) == items.NORMAL_GEM and move["type"] == "Normal" and move["name"] != "Struggle":
        gem, battle.gem = items.shattered(battle, actor, number), actor
    flagged = int(bool(actor in battle.changed and changing or battle.fickle or shown or gem or shell or battle.at_once))
    q += queue.encode(0xC9, (actor, 0, number, tpos, flagged))
    battle.eased = False
    release, lapsed = attacks.released(battle, actor, move), actor in battle.lapsed
    q += queue.encode(0x7B, (number, battle.rounds, actor)) + changing + battle.at_once + release
    if battle.fickle:
        q += queue.encode(0xCA, (actor, 1068, END) + (0,) * 7)
    helped = actor in battle.helped
    release, battle.at_once = release or battle.at_once, b""
    for size in (20, 5, 5, 5, 19):
        q += queue.encode_group(0xCF, bytes(size))
    started = attacks.start(battle, actor, target, number, move) if known else b""
    if helped:                                              # Helping Hand: it waits for its battler's next attack
        started += queue.encode(0x1F, (actor, 27))
    q += _traits.unshielded(battle, actor, move)
    q += gem + shell + shown + caught + started
    last, times = battle.repeats.get(actor, (0, 0))
    battle.repeats[actor] = (number, times + 1 if last == number else 0)
    total, parts, mask = 0, [], masked(battle, actor, target, move)
    for i in range(hits):
        battle.nth = i
        if i and "multiaccuracy" in move["callbacks"] and not r.chance(accuracy(battle, actor, move, target)):
            break                                           # Triple Axel and kin: each hit draws its own
        part, dmg, knockout, faint = strike(battle, actor, target, number, move, code, i, hits)
        total += dmg
        if knockout or faint:
            parts.append(part)
            break
        parts.append((*part[:2], part[2] + items.update(battle, target)))      # its HP Berry, even between two hits
    battle.shells = set()
    done = len(parts)
    for head, record, tail in parts:                        # each record carries the hits that landed
        q += head
        q += queue.encode(0x8B, record[:9] + (done if hits > 1 or move["name"] == "Beat Up" else 0,)) + tail
    if battle.eased and not flagged:                        # a softened hit is announced with the move
        q = q.replace(queue.encode(0xC9, (actor, 0, number, tpos, 0)), queue.encode(0xC9, (actor, 0, number, tpos, 1)), 1)
    if hits > 1 or move["name"] == "Beat Up":               # Beat Up: one hit per Pokemon of its user's party, one in a raid
        if code != 7 and move["name"] != "Dragon Darts":
            q += queue.encode(0xCA, (actor, 574 if code > 7 else 575, END) + (0,) * 7)
        if move["name"] != "Dragon Darts":                  # Dragon Darts shows no hit count
            q += queue.encode(0xCA, (actor, 516, done, END) + (0,) * 6)
        if code > 7 and move["name"] != "Dragon Darts":
            q += queue.encode(0x20, (actor, 24)) * (done - mask)
        q += queue.encode(0xA6, (96,))
        if hits > 1 and target != BOSS and not battle.hp[target] and battle.b[actor].ability in AFTER_KNOCKOUT:
            q += after_knockout(battle, actor)              # told once the hits are counted
        if knockout:
            q += message(actor, 0, target) if move["name"] != "Dragon Darts" else b""     # the boss's fainted message, after the hit count
    if move["name"] == "Scale Shot" and battle.hp[BOSS]:       # once, after the last hit
        q += stat_drop(battle, actor, actor, SELF_DROPS[move["name"]], secondary=True, own=True)
        q += raise_stats(battle, actor, {"spe": 1}) if move["name"] == "Scale Shot" else b""
    if "recoil" in move and (total or not mask) and battle.b[actor].ability not in (ROCK_HEAD, MAGIC_GUARD):
        q += recoil(battle, actor, move, total, knockout or faint)
    if "recoil" in move:
        q += items.update(battle, actor)
    q += items.after(battle, actor, target, move, total)
    if move["name"] == "Chloroblast":                       # half the user's maximum HP, rounded, Rock Head or not
        q += recoil(battle, actor, dict(move, recoil=(1, 2)), battle.b[actor].stats[0], False)
    if move["name"] == "Struggle":                          # a quarter of its own HP
        q += recoil(battle, actor, dict(move, recoil=(1, 4)), battle.b[actor].stats[0], False)
    q += life_orb(battle, actor, total, move)
    if actor != BOSS and total > 0:
        battle.orb[actor] = min(battle.orb[actor] + 1, ORB_CHARGE)
    q += queue.encode(0x2E, (2, actor - 1)) if total else b""      # none for a hit that took nothing off
    if target == BOSS and total:
        q += queue.encode(0x85, (7, total))
    battle.helped.pop(actor, None)
    q += queue.encode(0x7C, ()) + (queue.encode(0xAC, (actor,)) if actor in battle.catching else b"") + (attacks.last(battle, actor, target, number, move) if known or move["type"] == "Stellar" else b"")
    battle.catching.discard(actor)
    q += items.sung(battle, actor, move) + pp(battle, 0x08, actor, number)
    raging = move["name"] in attacks.FRENZIED and not battle.hp[actor] and battle.raging.get(actor) != battle.rounds and not lapsed
    q += b"" if raging else queue.encode(0x1D, (actor, tpos, mtype, 1, 0, number, number))      # none for a fall later in a frenzy
    q += queue.encode(0x8C, (actor, 0)) if release else b""
    q += attacks.spent(battle, actor, number, move, True)
    q += discharged(battle, actor, move) + queue.encode(0x5B, (actor, number)) * 2
    q += queue.encode(0x1E, (actor, 0))
    return q


SPREAD_TEXT = {True: 1, False: 5}                            # super effective / resisted on n targets: message base + n


def excuse(q):
    """What a refused move's queue says between its opening and its 0x52: the message, or the ability's activation."""
    out = queue.decode(q)
    i = next(i for i, (c, a) in enumerate(out) if c == 0xC9) + 1
    said = []
    for c, a in out[i:]:
        if c in (0x52, 0x08, 0x1D):
            return b"".join(said), a[1] if c == 0x52 else 0
        if c not in (0x7B, 0xCF, 0x7E, 0x5A, 0x5B):
            said.append(queue.encode(c, a))
    return b"".join(said), 0


def spared(battle, actor, target, number, position, move):
    """Why a move aimed at everyone passes one of its targets by, but for its accuracy: that refusal's queue, or None."""
    from raidbattle import abilities
    if away(battle, actor, target, move):
        return immune(battle, actor, target, number, move, position, hidden=True)
    stop = abilities.answers(battle, actor, target, number, position, move)
    if stop:
        return stop
    if battle.matchup(move, target) == 0:
        return immune(battle, actor, target, number, move, position)
    if move["type"] == "Ground" and 2 not in battle.rooms:
        if floats(battle, actor, target):
            return immune(battle, actor, target, number, move, position, levitate=True)
        if 31 in battle.marks[target] and 32 not in battle.marks[target] or \
                battle.b[target].item == AIR_BALLOON and not battle.grounded(target):
            return immune(battle, actor, target, number, move, position)
    return None


def spread(battle, actor, number, move):
    """The boss's extra-action move on every standing player (position 10): what spares a target is said first, then an
    accuracy draw per target; per target its critical hit and roll (three quarters of the damage when it has more than one);
    then the single hits' commands interleaved: one record, the damage, the effectiveness, each hit's record, each hit's
    effects, the knockouts."""
    r = battle.rng
    everyone = [b for b in sorted(POSITION, key=POSITION.get) if b != BOSS and battle.hp[b]]
    if not everyone or "multihit" in move:
        raise Unsupported("a spread move of this kind")
    said, code, targets = b"", 0, []
    for t in everyone:
        stop = spared(battle, actor, t, number, POSITION[t], move)
        if stop is None:
            targets.append(t)
        else:
            words, code = excuse(stop)
            said += words
    for t in list(targets):
        if not lands(battle, actor, move, t):
            targets.remove(t)
            said, code = said + message(actor, 73, t), 1
    mtype = TYPES.index(move["type"])
    shells = b"".join(_traits.shelled(battle, actor, t, move) for t in targets)
    q = pp(battle, 0x07, actor, number) + queue.encode(0xC9, (actor, 0, number, 10, int(targets != everyone or bool(shells))))
    q += queue.encode(0x7B, (number, battle.rounds, actor))
    q += b"".join(queue.encode_group(0xCF, bytes(size)) for size in (20, 5, 5, 5, 19)) + said + shells
    close = queue.encode(0x5B, (actor, number)) * 2 + queue.encode(0x1E, (actor, 0))
    if not targets:
        q += queue.encode(0x52, (actor, code)) + pp(battle, 0x08, actor, number) + queue.encode(0x52, (actor, 0))
        return q + queue.encode(0x1D, (actor, 10, mtype, 0, 0, number, number)) + close
    from raidbattle import items
    battle.spreading, battle.drawn, battle.banded = len(everyone) > 1, {}, set()
    hits, total = [], 0
    try:
        for t in targets:
            battle.drawn[t] = crit_roll(battle, actor, t, move), 0 if masked(battle, actor, t, move) else r.below(16)
            if strike(copy.deepcopy(battle), actor, t, number, move, EFFECTIVENESS[battle.matchup(move, t)], 0, 1)[3]:
                if items.hangs_on(battle, t):               # its knockout's draw comes at once
                    battle.banded.add(t)
        for t in targets:
            e = battle.matchup(move, t)
            battle.more = t != targets[-1]                  # its user's own drop comes once, with the last
            if masked(battle, actor, t, move):
                e, battle.drawn[t] = 1, (0, 0)
            hit, dmg, _, _ = strike(battle, actor, t, number, {k: v for k, v in move.items() if k != "self"} if battle.more else move,
                                    EFFECTIVENESS[e], 0, 1)
            hits.append((t, EFFECTIVENESS[e], int(battle.drawn[t][0]), *parted(hit, t)))
            total += dmg
    finally:
        battle.spreading, battle.more, battle.drawn, battle.banded, battle.shells = False, False, {}, set(), set()
    flags = [[0] * 5, [0] * 5, [7] * 5]
    for t, good, crit, *_ in hits:
        for row, v in zip(flags, (1, crit, good)):
            row[POSITION[t]] = v
    record = hits[0][3]
    q += queue.encode_group(0xCF, bytes(20)) + b"".join(queue.encode(0x7E, (i, *row)) for i, row in enumerate(flags))
    q += queue.encode(0x8B, (record[0], 10, *record[2:]))
    q += b"".join(queue.encode(0x37, (actor, 0, 1)) for h in hits if h[2])
    q += b"".join(h[4] for h in hits) + b"".join(h[5] for h in hits)
    q += queue.encode(0xD0, bytes(x for t, good, *_ in hits for x in (t, good)))
    strong, weak = [h[0] for h in hits if h[1] > 7], [h[0] for h in hits if h[1] < 7]
    q += queue.encode(0x8E, (len(hits), 2 if strong else 3 if weak else 1, number))
    for good, ts in ((True, strong), (False, weak)):
        q += message(actor, SPREAD_TEXT[good] + len(ts), *ts) if ts else b""
    q += queue.encode(0x20, (actor, 24)) * len(strong)
    q += b"".join(queue.encode(0xA7, (POSITION[h[0]], 132)) + queue.encode(0x20, (actor, 26)) for h in hits if h[2])
    q += b"".join(b"".join(h[i] for h in hits) for i in (6, 7, 8))
    for h in hits:                                          # the knockouts, among those left standing by all the hits
        q += b"".join(queue.encode(c, a) for c, a in queue.decode(h[9])
                      if not (c == 0x41 and a[0] != BOSS and not battle.hp[a[0]] or c == 0x09 and battle.slot(actor, number) is None))
    q += queue.encode(0xD1, bytes([1, 0]))
    q += b"".join(h[10] for h in hits) + life_orb(battle, actor, total, move)
    q += queue.encode(0x2E, (2, actor - 1)) + queue.encode(0x7C, ()) + pp(battle, 0x08, actor, number)
    return q + queue.encode(0x1D, (actor, 10, mtype, 1, 0, number, number)) + close


def parted(hit, target):
    """A single hit's commands -> (its record, its 0x37s, 0x02, 0x42, secondary effects, answers, knockout, what follows 0xd1)."""
    _, record, q = hit
    out, parts = queue.decode(q), [b""] * 7
    at, where = 0, 0
    for c, a in out:
        word = queue.encode(c, a)
        if where == 0 and c in (0x37, 0x02):
            if c == 0x37 and a[0] != target:                # the critical hit, counted once for all
                pass
            else:
                parts[c == 0x02] += word
        elif where == 0 and c == 0x42:
            parts[2], where = word, 1
        elif where == 1 and c == 0x49 and a[0] == target:
            parts[5], where = word, 2
        elif where in (1, 2) and c == 0xD1:
            where = 3
        elif where == 1:
            parts[3 if at < hit_cut[0] else 4] += word
        elif where > 1:
            parts[5 if where == 2 else 6] += word
        at += len(word)
    return (record, *parts)


hit_cut = [0]                                               # where the last single hit's own effects end and the answers to it start


def life_orb(battle, actor, total, move):
    """A Life Orb after its holder's hits: 0x01 (A, A, cost, 29), 0x9a, message 328."""
    if battle.b[actor].item != LIFE_ORB or not total or not battle.hp[actor] or battle.b[actor].ability == MAGIC_GUARD or move.get("sheer"):
        return b""
    cost = max(1, (battle.b[actor].stats[0] if actor == BOSS else battle.full[actor]) // 10)
    battle.hp[actor] = max(0, battle.hp[actor] - cost)
    q = queue.encode(0x01, (actor, actor, cost, 29)) + queue.encode(0x9A, (actor, -cost & 0xFFFFFFFF))
    return q + message(actor, 328, actor) + _traits.fell(battle, actor, actor)


def accuracy(battle, actor, move, target):
    """The accuracy a move draws against: its user's accuracy stage less the target's evasion stage (times
    (3 + n) / 3 raised, 3 / (3 - n) lowered), then Hustle's 3277/4096 on a physical move, Compound Eyes' 5325/4096,
    Sand Veil's or Snow Cloak's 3277/4096 in their weather on the target."""
    acc = move["accuracy"]
    if move["name"] in ("Thunder", "Hurricane") and "sun" in battle.sky:
        acc = 50
    a = battle.b[actor].ability
    evasion = 0 if "ignoreEvasion" in move.get("callbacks", ()) or a in (51, 109, 300, 35) else battle.stages[target][7]
    own = 0 if battle.b[target].ability == 109 and not breaks(battle, actor, target) else battle.stages[actor][6]
    boost = max(-6, min(6, own - evasion))
    if boost > 0:
        acc = acc * (3 + boost) // 3                        # Showdown hitStepAccuracy: the stages first
    elif boost < 0:
        acc = acc * 3 // (3 - boost)
    evades = EVADE_WEATHER.get(battle.b[target].ability) in battle.sky and not breaks(battle, actor, target)
    if battle.b[target].ability == 147 and move["category"] == "Status" and not breaks(battle, actor, target):      # Wonder Skin
        acc = min(acc, 50)
    stars = [4506 / 4096 for i, b in battle.b.items() if b.ability == 162 and battle.hp[i] and (i == BOSS) == (actor == BOSS)]
    dizzy = battle.b[target].ability == TANGLED_FEET and target in battle.confused and not breaks(battle, actor, target)
    from raidbattle import items
    acc = modify(acc, chained([6840 / 4096 if 2 in battle.rooms else 0, 3277 / 4096 if a == HUSTLE and move["category"] == "Physical" else 0, 5325 / 4096 if a == COMPOUND_EYES else 0,
                               3277 / 4096 if evades else 0, 0.5 if dizzy else 0, *stars, *items.aim(battle, actor, target)]))
    return min(acc, 100)


def sure(battle, actor, move, target):
    """Whether the weather or No Guard makes a move land without a draw."""
    name = move["name"]
    locked = battle.marks[actor].get(30)                    # Lock-On and Mind Reader: at the target they were used on
    return bool(locked) and locked[2] == target or 99 in (battle.b[actor].ability, battle.b[target].ability) or "snow" in battle.sky and name == "Blizzard" or \
        "rain" in battle.sky and name in ("Thunder", "Hurricane", "Bleakwind Storm", "Wildbolt Storm", "Sandsear Storm")


def lands(battle, actor, move, target):
    return battle.settled.pop(target) if target in battle.settled else reaches(battle, actor, move, target)


def reaches(battle, actor, move, target):
    """The accuracy draw; none for a move that cannot miss, or into a battler Glaive Rush left open."""
    if battle.scripted and battle.last_move.get(BOSS) == 270 and BOSS in battle.moved:
        return True                                         # an extra action right after the boss's Helping Hand
    return type(move["accuracy"]) is not int or 45 in battle.marks[target] or sure(battle, actor, move, target) or battle.rng.chance(accuracy(battle, actor, move, target))


def crit_roll(battle, actor, target, move):
    """Whether the hit is critical: none into Battle or Shell Armor, always for a willCrit move (no draw),
    else a below(n) draw of 0."""
    if battle.b[target].ability in CRIT_GUARD and not breaks(battle, actor, target):
        return False
    if "willCrit" in move["callbacks"] or battle.b[actor].ability == 196 and battle.status.get(target, (0,))[0] == PSN:
        return True                                         # Merciless
    return battle.rng.below(crit_draw(battle, actor, move)) == 0


def crit_draw(battle, actor, move):
    """The critical hit's below(n): by the move's stage, raised 2 by Focus Energy (condition 9)."""
    stage = move.get("critRatio", 1) + 2 * (actor in battle.focused) + battle.cheered.get(actor, 0) + (battle.b[actor].ability == 105)
    from raidbattle import items
    stage += items.crits(battle, actor)
    stage = min(stage, 4)
    if stage not in CRIT_DRAW:
        raise Unsupported("a critical-hit stage of 4 or more")
    return CRIT_DRAW[stage]


AFTER_KNOCKOUT = frozenset({153, 264, 265, 224, 266, 267})   # Moxie, Chilling and Grim Neigh, Beast Boost, As One


def after_knockout(battle, actor):
    """Moxie (153) after its holder knocks a player out, after the hit's 0xd1: 0x25 (A), 0xc7 (A, 153), +1
    Attack (0x0c, 0x92, message 11) and 0xc8 (A); the others are refused."""
    if not any(battle.hp[b] for b in battle.b if (b == BOSS) != (actor == BOSS)):           # its last foe: nothing
        return b""
    if battle.b[actor].ability != 153:
        raise Unsupported(f"ability {battle.b[actor].ability} after a knockout")
    if battle.stages[actor][1] >= 6:
        return b""
    battle.stages[actor][1] += 1
    q = queue.encode(0x25, (actor,)) + queue.encode(0xC7, (actor, 153)) + queue.encode(0x0C, (actor, 1, 1))
    return q + queue.encode(0x92, (actor, 1, 1, 0)) + message(actor, 11, actor) + queue.encode(0xC8, (actor,))


def shield_of(battle, actor, target, move):
    """Whether the target's substitute takes the move: not one that goes through (Showdown's bypasssub), nor Infiltrator's."""
    return target in battle.subs and actor != target and battle.b[actor].ability != 151 and \
        not {"sound", "bypasssub"} & set(move["flags"])


def absorbed(battle, actor, target, number, move, code, i, crit, dmg):
    """A hit a substitute takes: 0xb0 (T, effectiveness, move), message 256 and no 0x02 or 0x42; broken: message 257,
    0x3c (T) and 0xae (position). No secondary effect, contact or drain; the user's own drop still comes."""
    if move["name"] in KNOWN_ATTACKS and not {move["name"]} <= _attacks.PLAIN_ON_SUBS:
        raise Unsupported(f"{move['name']} into a Substitute")
    tpos = POSITION[target]
    dmg = battle.sub_hit = min(dmg, battle.subs[target])
    hit, e5 = [0] * 5, [7] * 5
    hit[tpos], e5[tpos] = 1, code
    head = queue.encode_group(0xCF, bytes(20)) + queue.encode(0x7E, (0, *hit)) + queue.encode(0x7E, (1, *[int(crit) * h for h in hit])) + queue.encode(0x7E, (2, *e5))
    record = (POSITION[actor], tpos, number, TYPES.index(move["type"]), int(actor in battle.releasing), i, 1,
              int(battle.tera_move(actor, move)), TARGET_CLASS.get(move["target"], 0), 0)
    q = queue.encode(0xB0, (target, code, number)) + message(actor, 256, target)
    if code != 7:
        q += queue.encode(0xCA, (actor, 574 if code > 7 else 575, END) + (0,) * 7)
    if crit:
        q += queue.encode(0xA7, (tpos, 131)) + queue.encode(0x20, (actor, 26))
    battle.subs[target] -= dmg
    if not battle.subs[target]:
        del battle.subs[target]
        q += message(target, 257, target) + queue.encode(0x3C, (target,)) + queue.encode(0xAE, (tpos,))
    q += queue.encode(0x37, (actor, 0, 1)) if crit else b""
    q += queue.encode(0x37, (target, 2, dmg))
    if "self" in move and move["name"] not in KNOWN_ATTACKS:
        battle.rng.chance(100)
        q += stat_drop(battle, actor, actor, move["self"]["boosts"], secondary=True, own=True)
    return head, record, q + queue.encode(0xD1, bytes([1, 0]))


SCREEN_BREAKERS = frozenset(("Brick Break", "Psychic Fangs", "Raging Bull"))


def masked(battle, actor, target, move):
    """Whether Mimikyu's Disguise, or Eiscue's Ice Face against a physical move, is whole and takes the hit: no
    damage, no critical hit, no effectiveness."""
    b = battle.b[target]
    whole = (b.ability, b.species) == (209, 778) or (b.ability, b.species, move["category"]) == (248, 875, "Physical")
    return whole and not b.form and not b.transformed and not breaks(battle, actor, target) and \
        target not in battle.subs


def unmasked(battle, b, by, code):
    """Mimikyu's Disguise gone: an eighth of its HP, and its other form."""
    from raidbattle import abilities
    battle.b[b].form = 1
    cost = max(1, battle.b[b].stats[0] // 8)
    battle.hp[b] = max(0, battle.hp[b] - cost)
    return abilities.activation(b, queue.encode(0xCA, (b, 846, END) + (0,) * 7) + queue.encode(0x57, (b, 1, 1)) + queue.encode(0xAC, (b,)) +
                                message(b, 447, b) + queue.encode(0x01, (b, by, cost, code)) + queue.encode(0x9A, (b, -cost & 0xFFFFFFFF)))


def strike(battle, actor, target, number, move, code, i, hits):
    """-> ((the queue of hit i of `hits` before its 0x8b, the 0x8b's arguments, the queue after it), its
    damage, whether it knocked the boss out, a player out): the hit's flags (0x7e), record (0x8b, the hit
    index; the caller writes the hits that landed), damage, messages, record (0x42), its effects and 0xd1."""
    r = battle.rng
    multi = (hits > 1 or move["name"] == "Beat Up") and move["name"] != "Dragon Darts"     # its hits tell their own effect
    # Battle Armor and Shell Armor (Showdown onCriticalHit false): no critical-hit draw
    from raidbattle import abilities, attacks
    known = move["name"] in KNOWN_ATTACKS
    own = attacks.fixed(battle, actor, target, move) if known else None
    flat = own is not None
    from raidbattle import items
    crit, roll = battle.drawn.get(target, (None, None))    # a spread move drew them for all its targets
    crit = (crit_roll(battle, actor, target, move) if crit is None else crit) and own is None      # drawn for a fixed damage too
    broke = swept(battle, actor, int(target == BOSS), (REFLECT, LIGHT_SCREEN, 17)) if move["name"] in SCREEN_BREAKERS else b""
    e = battle.matchup(move, target)
    mask = masked(battle, actor, target, move)              # Mimikyu's Disguise takes the hit
    if mask:
        crit, code, e = False, 7, 1
    battle.softened = target if own is None and items.softens(battle, target, move, e) else 0
    if move["name"] == "Present" and not mask:
        n = r.below(80)
        battle.present = 40 if n < 40 else 80 if n < 70 else 120
    dmg = battle.damage(actor, target, move, r.below(16) if roll is None else roll, crit) if own is None and not mask else own or 0
    if actor in battle.helped:                              # Helping Hand: 150% of the damage, a half rounded up; in the
        dmg = (3 * dmg + 1) // 2                            # round it was used its usual power too; a multi-hit
        battle.helped.pop(actor)                            # move's first hit only
    if target == BOSS:
        dmg = battle.raid.damage(dmg, battle.tera_of(actor), move["type"])
    if mask:
        dmg = 0
    sturdy = dmg >= battle.hp[target] == battle.full[target] and battle.b[target].ability == STURDY and \
        not breaks(battle, actor, target) and target not in battle.subs
    if sturdy:                                              # left at 1 HP: message 171 after the hit's record
        dmg = battle.hp[target] - 1
    endured = dmg >= battle.hp[target] and battle.guarding.get(target) == "Endure" and target not in battle.subs
    if endured:                                             # Endure: 1 HP left, message 171 right after the hit's record
        dmg, sturdy = battle.hp[target] - 1, False
    sash = dmg >= battle.hp[target] == battle.full[target] and items.held(battle, target) == FOCUS_SASH and target not in battle.subs
    if sash:
        dmg = battle.hp[target] - 1
    if shield_of(battle, actor, target, move):
        return absorbed(battle, actor, target, number, move, code, i, crit, dmg), min(dmg, battle.sub_hit), False, False
    dmg = min(dmg, battle.hp[target])
    if move["name"] == "False Swipe" and dmg == battle.hp[target]:
        dmg -= 1                                            # it leaves 1 HP, silently
    knockout = target == BOSS and dmg == battle.hp[target]
    faint = target != BOSS and dmg == battle.hp[target]
    band = target in battle.banded
    if (knockout or faint) and target not in battle.drawn:
        band = items.hangs_on(battle, target)               # drawn by every hit that knocks a battler out
    if band:                                                # a Focus Band: 1 HP left, and it stays
        dmg, knockout, faint = battle.hp[target] - 1, False, False
    drops, busted = message(target, 171, target) if endured else b"", b""
    secs = secondaries(move)
    if battle.b[actor].ability == STENCH and not any(x.get("volatileStatus") == "flinch" for x in secs):
        secs = [{"chance": 10, "volatileStatus": "flinch"}] + secs     # drawn before the move's own
    dusty = battle.b[target].ability == SHIELD_DUST and not breaks(battle, actor, target) or items.held(battle, target) == 1885
    if dusty:
        secs = [x for x in secs if "self" in x]            # a Covert Cloak, as Shield Dust
    if items.held(battle, actor) in (221, 327) and not any(x.get("volatileStatus") == "flinch" for x in secs):
        secs = secs + [{"chance": 10, "volatileStatus": "flinch"}]      # King's Rock, Razor Fang
    if battle.b[actor].ability == SERENE_GRACE:
        secs = [dict(x, chance=x["chance"] * 2) for x in secs]
    if move["name"] == "Order Up" and not (faint or knockout):
        r.chance(100)                                       # its Tatsugiri's raise: drawn, and nothing in a raid
    down = faint or knockout                                # a battler going down still draws a status or a confusion
    chain = battle.b[actor].ability == 305
    chained = _traits.touch(battle, actor, target, move) if chain and not down else b""     # Toxic Chain: drawn ahead of the move's own
    for sec in secs:
        if "boosts" not in sec and "self" not in sec:       # secondaries, shown after their stat changes
            drops, chained = drops + chained, b""
        guarded = battle.b[target].ability == INNER_FOCUS and not breaks(battle, actor, target)
        if sec.get("volatileStatus") == "flinch" and (target == BOSS or guarded):
            continue                                        # the boss, or Inner Focus, cannot flinch: no draw
        if down and set(sec) == {"chance", "boosts"}:
            continue                                        # a stat drop on a fainted player: no draw
        if faint and "status" in sec and sec["status"] == "slp":
            raise Unsupported("a sleep secondary on a fainted player")
        turns = 0
        if sec.get("volatileStatus") == "confusion":
            turns = 3 + r.duration(3) if move["name"] == "Axe Kick" else 2 + r.duration(4)      # drawn before the chance
        elif sec.get("status") == "slp":
            turns = 2 + r.duration(3)
        if r.chance(sec["chance"]) and (not down or "self" in sec and not knockout):   # a fainted player draws a flinch or confusion
            if sec.get("volatileStatus") == "flinch":
                if target not in battle.moved:
                    battle.flinched.add(target)             # stops its move this round
                continue                                    # a target that already moved: nothing shows
            if "status" in sec and set(sec) == {"chance", "status"} and not knockout:
                drops += inflict(battle, actor, target, sec["status"], turns)
                continue
            if sec.get("volatileStatus") == "confusion" and set(sec) == {"chance", "volatileStatus"} and not knockout:
                drops += confuse(battle, actor, target, turns)
                continue
            if set(sec) == {"chance", "self"} and not knockout:
                drops += raise_stats(battle, actor, sec["self"]["boosts"], secondary=True)     # Flame Charge and kin
                continue
            if sec.get("volatileStatus") == "healblock" and not knockout:
                if target in battle.healblock:
                    raise Unsupported("Heal Block again")
                battle.healblock[target] = 2                    # condition 15 for two turn ends
                drops += queue.encode(0x13, (target, 15, 0, 2 << 3 | 2, actor)) + message(actor, 283, target)
                continue
            if sec.get("volatileStatus") == "saltcure" and not knockout:
                if target in battle.salted:
                    continue                                # already salted: nothing shows
                battle.salted[target] = actor                   # condition 46 until it faints
                drops += queue.encode(0x13, (target, 46, 0, 1, actor)) + message(actor, 1033, target, actor)
                continue
            if set(sec) != {"chance", "boosts"} or knockout:
                raise Unsupported(f"a secondary effect: {move['name']} {sec}")
            drops += stat_drop(battle, actor, target, sec["boosts"])
    drops += chained
    laid = late = b""                                       # Smack Down's fall comes after the hit's 0xd1
    if known and dusty and move["name"] in attacks.SAMPLED:                # Shield Dust stops these: which status is still drawn
        if move["name"] == "Dire Claw":
            r.duration(3)
        r.below(3)
    slab = known and move["name"] in ("Stone Axe", "Ceaseless Edge")      # laid after what the target answers
    if known and not slab and not (dusty and move["name"] in attacks.CODED):
        own = attacks.landed(battle, actor, target, number, move, down)
        if move["name"] == "Smack Down":
            late = own if not knockout else b""
        elif not knockout:                                  # nothing is laid around a boss that fell
            drops += own
    if "self" in move and not known and not secondaries(move) or move["name"] == "Clanging Scales" and not battle.more:
        r.chance(100)                                       # the user's own drop, drawn as a secondary's chance
    contact, rough = b"", 0
    poison = _traits.touch(battle, actor, target, move) if not (knockout or battle.bouncing or faint or chain) else b""     # ahead of the target's own
    if faint and battle.b[actor].ability == POISON_TOUCH and items.touching(battle, actor, move) and \
            battle.b[target].ability != SHIELD_DUST:
        r.chance(30)                                        # drawn on the fallen too
    attract = battle.b[target].ability != CUTE_CHARM or battle.b[actor].gender + battle.b[target].gender == 1
    touches = items.touching(battle, actor, move)
    if touches and not (knockout and battle.b[target].ability == CUTE_CHARM) and \
            battle.b[target].ability in CONTACT_STATUS and attract and \
            battle.b[actor].ability != 203:
        if r.chance(30):                                    # Showdown: randomChance(3, 10) on contact, after the secondaries
            if battle.b[target].ability == CUTE_CHARM:
                landed = b""
                if actor != BOSS and 7 not in battle.marks[actor] and battle.b[actor].ability not in (12, 165):      # never a raid boss
                    battle.marks[actor][7] = [0, target]
                    landed = queue.encode(0x13, (actor, 7, 0, 3 + 8 * target, target))
                    landed += queue.encode(0xA7, (POSITION[actor], 48)) + message(target, 110, actor)
            else:
                landed = inflict(battle, target, actor, CONTACT_STATUSES[battle.b[target].ability])
            if landed:                                      # inside the target's ability activation
                contact = queue.encode(0x25, (target,)) + queue.encode(0xC7, (target, 0)) + landed + queue.encode(0xC8, (target,))
    if touches and battle.b[target].ability in ROUGH_SKIN | GOOEY \
            and not (knockout and battle.b[target].ability in GOOEY) \
            and battle.b[actor].ability not in (203, *((MAGIC_GUARD,) if battle.b[target].ability in ROUGH_SKIN else CLEAR_BODIES)):
        if contact:
            raise Unsupported("a contact answer beside another")
        if battle.b[target].ability in ROUGH_SKIN:
            hurt = max(1, battle.b[actor].stats[0] // 8)
            rough = hurt                                    # taken after a drain heal reads the HP
            landed = queue.encode(0x01, (actor, target, hurt, 20 if battle.b[target].ability == 24 else 21)) + queue.encode(0x9A, (actor, -hurt & 0xFFFFFFFF))
            landed += message(actor, 143, actor)
        else:
            landed = stat_drop(battle, target, actor, {"spe": -1}, secondary=False)
        contact = queue.encode(0x25, (target,)) + queue.encode(0xC7, (target, 0)) + landed + queue.encode(0xC8, (target,))
    contact = poison + contact
    battle.hp[target] -= dmg
    battle.hurt.add(target)
    battle.hit.add((target, actor))
    battle.taken[target] = (actor, dmg, move["category"])
    battle.struck[target] += 1
    if battle.readied.get(target) == "Shell Trap" and move["category"] == "Physical" and dmg and (actor == BOSS) != (target == BOSS):
        battle.hurried = target                             # sprung, it goes ahead of the others
    if battle.readied.get(target) == "Focus Punch" and target != BOSS:      # a raid boss keeps its focus
        battle.interrupted.add(target)
    mtype, cat = TYPES.index(move["type"]), 1 if move["category"] == "Physical" else 2
    apos, tpos = POSITION[actor], POSITION[target]
    e5 = [7] * 5
    e5[tpos] = code
    hit = [0] * 5
    hit[tpos] = 1
    soft = battle.softened
    battle.softened = 0
    battle.eased |= bool(soft)
    head = queue.encode(0x9C, (1, target, 0, 0, 0, 0)) if soft else queue.encode_group(0xCF, bytes(20))
    head += queue.encode(0x7E, (0, *hit))
    head += queue.encode(0x7E, (1, *[int(crit) * h for h in hit]))
    head += queue.encode(0x7E, (2, *e5))
    doubled = int(move["name"] == "Rising Voltage" and battle.move_power(actor, target, move)[0] != move["basePower"] or
                  move["name"] == "Psyblade" and battle.terrain == "Electric")
    if move["name"] == "Expanding Force" and battle.terrain == "Psychic" and battle.grounded(actor):
        doubled = 1
    if actor in battle.releasing or battle.fickle or broke:
        doubled = 1                                         # the second turn of a charge
    if move["name"] == "Weather Ball" and battle.sky & set(BALL):       # which of its looks
        doubled = {"sun": 1, "snow": 2, "sand": 3, "rain": 4}[next(iter(battle.sky & set(BALL)))]
    if move["name"] == "Terrain Pulse" and battle.terrain and battle.grounded(actor):
        doubled = {"Grassy": 1, "Misty": 2, "Electric": 3, "Psychic": 4}[battle.terrain]
    if move["name"] == "Aura Wheel" and battle.b[actor].form == 1:
        doubled = 1
    if move["name"] == "Shell Side Arm" and move["category"] == "Physical":
        doubled = 2
    if move["name"] == "Tera Blast" and battle.tera_of(actor):
        doubled = mtype                                     # its Tera type once more
    if move["type"] == "Stellar":
        doubled = 99
    record = (apos, tpos, number, mtype, doubled, i, 1, int(battle.tera_move(actor, move)), TARGET_CLASS.get(move["target"], 0), 0)
    record = record[:4] + (_attacks.look(battle, actor, move, record[4]),) + record[5:]
    q = broke + _attacks.broken(battle, actor, target, move)       # the screens fall before the damage
    if move["name"] == "Steel Beam":                        # its half-HP cost before the damage: 0x01 (A, A, r, 0), 0x9a
        cost = int((battle.b[actor].stats[0] if actor == BOSS else battle.full[actor]) / 2 + 0.5)
        if battle.b[actor].ability != MAGIC_GUARD:
            battle.hp[actor] = max(0, battle.hp[actor] - cost)
            q += queue.encode(0x01, (actor, actor, cost, 0)) + queue.encode(0x9A, (actor, -cost & 0xFFFFFFFF))
            q += _traits.fell(battle, actor, actor)
    if move["name"] == "Uproar":
        q += attacks.uproar(battle, actor, number)
    if crit:
        q += queue.encode(0x37, (actor, 0, 1))
    q += queue.encode(0x37, (target, 2, dmg)) + queue.encode(0x37, (target, 5, 1))
    q += queue.encode(0x02, (target, actor, dmg, 3))
    q += queue.encode(0xD0, bytes([target, code]))
    if code == 7:
        q += queue.encode(0x8E, (1, 1, number))
    else:
        weak = code > 7
        q += queue.encode(0x8E, (1, 2 if weak else 3, number))
        if not multi:
            q += queue.encode(0xCA, (actor, 574 if weak else 575, END) + (0,) * 7)
    if code > 7 and not multi:
        q += queue.encode(0x20, (actor, 24))
    if crit:
        q += queue.encode(0xA7, (tpos, 145 if move["name"] == "Surging Strikes" else 131)) + queue.encode(0x20, (actor, 26))
    q += queue.encode(0x42, (target, actor, apos, mtype, cat, number, dmg))
    if mask and battle.b[target].species == 875:
        busted = _traits.iced(battle, target, 1) + busted
    elif mask:                                              # an eighth of its HP instead, and its other form
        busted += unmasked(battle, target, actor, 3)
    spit = b""
    if battle.b[target].ability == SAND_SPIT:
        if battle.b[target].item in (AIR_BALLOON, SMOOTH_ROCK) and "sand" not in battle.field:
            raise Unsupported("Sand Spit beside another effect")
        spit = sand_spit(battle, target)                    # after the secondaries' commands
    if battle.b[target].ability == RATTLED and move["type"] in ("Bug", "Dark", "Ghost") and not (knockout or faint):
        up = battle.stages[target][5] < 6
        battle.stages[target][5] += up
        if up:
            startled = _abilities.activation(target, queue.encode(0x0C, (target, 5, 1)) + queue.encode(0x92, (target, 5, 1, 0)) +
                                             message(target, 15, target))
            q, drops = (q, drops + startled) if drops else (q + startled, drops)       # after what the hit lowers
    if "self" in move and not known and not knockout:       # the user's own drop, before the secondaries
        if secondaries(move):
            raise Unsupported("a self drop beside secondaries")     # their draw order is unmeasured
        drops = stat_drop(battle, actor, actor, move["self"]["boosts"], secondary=True, own=True) + drops
    if move["name"] == "Clear Smog":                        # the target's stages go: 0x11 (T), message 67, alone on a knockout
        battle.stages[target] = [0] * 8
        contact += (b"" if knockout or faint else queue.encode(0x11, (target,))) + message(actor, 67, target)
    if sturdy:
        q += abilities.activation(target, message(target, 171, target))
    popped = b""
    if battle.b[target].item == AIR_BALLOON and not (target == BOSS and knockout):
        battle.unburdened.add(target)
        battle.b[target].item = 0                           # popped: message 138, then the item leaves
        popped = message(target, 138, target) + queue.encode(0x1E, (target, 15)) + queue.encode(0x26, (target, 0))
        popped += queue.encode(0x4F, (target, 0)) + queue.encode(0x62, (target,))
    if band:
        q += items.opened(target, False) + message(target, 326, target, items.FOCUS_BAND)
    if sash:                                                # a Focus Sash: message 326, then it leaves
        q += queue.encode(0x9B, (target, 0)) + message(target, 326, target, FOCUS_SASH) + items.gone(battle, target)
        q += items.label(target, FOCUS_SASH)
    if "drain" in move and endured:                         # Endure's message is ahead of the drain
        q, drops = q + drops, b""
    if "drain" in move and actor in battle.healblock:
        raise Unsupported("a drain under Heal Block")
    if "drain" in move:                                     # in the damage step: before the secondaries and contact
        n, d = move["drain"]
        heal = int(dmg * n / d + 0.5)                       # the commands carry it uncapped
        if items.held(battle, actor) == 296:                # Big Root
            heal = modify(heal, 5324 / 4096)
        if battle.b[target].ability == 64 and heal > 0:     # Liquid Ooze
            q += _traits.drained(battle, actor, target, heal)
        elif battle.hp[actor] < battle.full[actor] and heal > 0:
            battle.hp[actor] = min(battle.full[actor], battle.hp[actor] + heal)
            q += queue.encode(0xA7, (POSITION[actor], 51)) + queue.encode(0x03, (actor, heal))
            q += queue.encode(0x9A, (actor, heal)) + message(actor, 290, target)
    if move["name"] in ("Rapid Spin", "Mortal Spin") and not knockout:
        if mask:
            busted += spun(battle, actor)
        else:
            drops += spun(battle, actor)
    if move["name"] == "Clanging Scales" and not knockout and not battle.more:
        drops += stat_drop(battle, actor, actor, SELF_DROPS[move["name"]], secondary=True, own=True)
    if touches and battle.readied.get(target) == "Beak Blast" and target not in battle.moved:       # its beak burns whoever touches it
        burn = inflict(battle, target, actor, "brn")
        if not burn and cannot(battle, target, actor, BRN) and not battle.status.get(actor):
            burn = message(target, 72, actor)
        drops += burn or abilities.status_stop(battle, target, actor, BRN) or b""
    hit_cut[0] = len(q) + len(drops)
    q += drops + busted + (spit + items.halved(battle, target) if soft and not (knockout or faint) else b"") + contact + popped
    q += spit if not soft or knockout or faint else b""
    if not knockout or battle.b[target].ability in _traits.LAST_WORDS:
        q += _traits.answer(battle, actor, target, number, move, crit, dmg, faint)
    q += items.burnt(battle, actor, target, move)
    if move["name"] == "Fling":
        q += items.flung(battle, actor, target, battle.flung, faint or knockout)
    q += items.helmet(battle, actor, target, move)
    if not (knockout or faint):
        q += items.answer(battle, actor, target, move, 1 if flat else e)
    battle.hp[actor] = max(0, battle.hp[actor] - rough)
    if rough and not battle.hp[actor]:
        q += residual_down(battle, actor, target)
    if knockout:
        q += boss_down(battle, actor, number, quiet=multi)
    elif faint:
        q += player_down(battle, target, actor, number, quiet=multi)
    if battle.choked:
        battle.choked, q = False, q + _traits.fell(battle, actor, target)
    if slab and battle.hp[actor]:                           # not by a user its target's ability or item felled
        laid = attacks.landed(battle, actor, target, number, move, down)
    q += laid + queue.encode(0xD1, bytes([1, 0])) + late
    q += items.taken(battle, actor, target, move, faint or knockout)
    q += _traits.halved(battle, target, battle.hp[target] + dmg) if not multi or i == hits - 1 else b""
    if known and not knockout:
        q += attacks.later(battle, actor, target, number, move, faint)
    if faint and move["name"] == "Fell Stinger" and battle.stages[actor][1] < 6:      # +3 Attack; the boss's knockout shows nothing
        n = min(3, 6 - battle.stages[actor][1])
        battle.stages[actor][1] += n
        q += queue.encode(0x0C, (actor, 1, n)) + queue.encode(0x92, (actor, 1, n, 0)) + message(actor, RAISE_TEXT.get(n, 24) + 1, actor)
    if faint and battle.b[actor].ability in AFTER_KNOCKOUT and hits == 1:
        q += after_knockout(battle, actor)
    if (move["type"] == "Fire" or "thawsTarget" in move["callbacks"]) and battle.hp[target] and battle.status.get(target, (0,))[0] == FRZ:
        del battle.status[target]                           # a Fire hit thaws its target
        q += queue.encode(0x14, (target,)) + queue.encode(0x90, (target, 0)) + \
            message(target if move["type"] == "Fire" else actor, 99, target)
    return (head, record, q), dmg, knockout, faint


def sand_spit(battle, b):
    """Sand Spit (Showdown abilities.ts): hit by a damaging move, it starts a sandstorm for 5 turns, with
    the start weather's commands and no message."""
    if "sand" in battle.field:
        return b""                                          # Showdown setWeather: the same weather from an ability fails
    battle.field -= {"sun", "rain", "snow"}                 # replaced, as by a weather move
    battle.field.add("sand")
    battle.weather_left, battle.weather_by = WEATHER_TURNS, b
    q = queue.encode(0x6A, (0,)) + queue.encode(0x69, (0, 4)) + queue.encode(0x79, (4, 5, 0, b, 0))
    q += queue.encode(0x88, (4, b, 0)) + _traits.climate(battle)
    return queue.encode(0x25, (b,)) + queue.encode(0xC7, (b, 0)) + q + queue.encode(0xC8, (b,))


MIND_BLOWN = frozenset({"Chloroblast", "Steel Beam"})       # Showdown mindBlownRecoil


def recoil(battle, actor, move, dmg, knockout):
    """Recoil: damage times the move's fraction, rounded half up, at least 1; 0x01 (A, A, r, 4),
    0x9a (A, -r), message 127, 0x37 (A, 4, r)."""
    n, d = move["recoil"]
    r = max(1, int(dmg * n / d + 0.5))
    battle.hp[actor] = max(0, battle.hp[actor] - r)         # a knockout before it changes nothing
    q = queue.encode(0x01, (actor, actor, r, 4)) + queue.encode(0x9A, (actor, -r & 0xFFFFFFFF))
    battle.hurt.add(actor)
    return q + message(actor, 127, actor) + _traits.fell(battle, actor, actor) + queue.encode(0x37, (actor, 4, r))


def discharged(battle, actor, move):
    """The end of Charge, with its user's next Electric move, landed or not."""
    if move["type"] != "Electric" or move["name"] == "Charge" or actor not in battle.charged:
        return b""
    battle.charged.discard(actor)
    return queue.encode(0x1F, (actor, 20))


def immune(battle, actor, target, number, move, position, missed=False, levitate=False, gone=False, fail=0, hidden=False):
    """A damaging move the target's types are immune to (no draw), or one that missed: five zero groups,
    message 72 and 0x52 (A, 3), or message 73 and 0x52 (A, 1); a Ground move into Levitate (no draw): message 72 about the target
    inside its ability's activation, 0x25 (T), 0xc7 (T, 0) ... 0xc8 (T); a target fainted since the move was
    aimed (`gone`): 0xca (A, 567) and no 0x08."""
    mtype = TYPES.index(move["type"])
    q = b""
    if actor != BOSS:
        q += spend(battle, actor, number)
    from raidbattle import attacks
    q += pp(battle, 0x07, actor, number) + (message(0, 268, actor) if move["name"] == "Struggle" else b"")
    q += queue.encode(0xC9, (actor, 0, number, position, 1))
    release = attacks.released(battle, actor, move)
    q += queue.encode(0x7B, (number, battle.rounds, actor))
    q += (_traits.protean(battle, actor, move) if move["category"] != "Status" else b"") + battle.at_once + release
    release, battle.at_once = release or battle.at_once, b""
    if battle.fickle and not missed:
        q += queue.encode(0xCA, (actor, 1068, END) + (0,) * 7)
    for size in (20, 5, 5, 5, 19):
        q += queue.encode_group(0xCF, bytes(size))
    if move["name"] in attacks.FRENZIED | {"Rollout"} or move["name"] in attacks.BREAKING and not gone:
        q += attacks.start(battle, actor, target, number, move)
    if gone:
        q += queue.encode(0xCA, (actor, 567, END) + (0,) * 7)
    elif hidden:                                            # its target is away, Fly or Dig: message 73 alone
        q += message(actor, 73, target)
    elif fail:                                              # a status move that cannot land: its message alone
        q += message(actor, fail, target)
    elif levitate:
        q += queue.encode(0x25, (target,)) + queue.encode(0xC7, (target, 0)) + message(target, 72, target)
        q += queue.encode(0xC8, (target,)) + queue.encode(0x52, (actor, 3))
    else:
        from raidbattle import items
        q += message(actor, 73 if missed else 72, target) + queue.encode(0x52, (actor, 1 if missed else 3))
        q += items.missed(battle, actor) if missed else b""
    if move["name"] in attacks.CRASHING and not gone:
        q += attacks.crash(battle, actor)
    broke, lock = attacks.rolled(battle, actor, move), battle.locked.get(actor)
    done = pp(battle, 0x08, actor, number) + queue.encode(0x52, (actor, 0))
    q += done + broke if gone else broke + done             # Rollout stops after the move at a fallen target
    ended = attacks.spent(battle, actor, number, move, False)
    stopped_short = actor == BOSS and move["name"] in attacks.FRENZIED and ended and actor not in battle.locked and lock and lock[2] == 1
    if not (broke and (gone or actor in battle.free and actor != BOSS)) and not stopped_short:
        q += queue.encode(0x1D, (actor, position, mtype, 0, 0, number, number))
    q += (queue.encode(0x8C, (actor, 0)) if release else b"")
    q += ended + discharged(battle, actor, move)
    q += queue.encode(0x5B, (actor, number)) * 2 + queue.encode(0x1E, (actor, 0))
    return q


RAISE_TEXT, DROP_TEXT = {1: 10, 2: 17, 3: 24}, {1: 31, 2: 38}    # + stat: the stat change's message


WEATHER_MOVES = {"Sunny Day": ("sun", 1), "Rain Dance": ("rain", 2), "Snowscape": ("snow", 3), "Sandstorm": ("sand", 4)}


def status_move(battle, move):
    """A status move whose only effect is stat stages on its user or one target, a major status on one
    target, or a weather."""
    if move.get("isNonstandard") in ("Past", "LGPE", "Gmax", "Future"):
        raise Unsupported(f"{move['name']} is not a Scarlet / Violet move")
    if move["name"] in WEATHER_MOVES and move["callbacks"] == ["weather"]:
        return move
    if move["name"].split()[0] in TERRAINS and move["callbacks"] == ["condition", "terrain"]:
        return move
    if move["name"] in ("Focus Energy", "Stockpile", "Trick Room", "Splash") or move["name"] in SIDE_MOVES:
        return move
    if move.get("status") in STATUS and not any(k in move for k in ("self", "volatileStatus", "boosts",
                                                                      "secondary", "secondaries")):
        if set(move["callbacks"]) - {"ignoreImmunity"} or move["target"] != "normal":
            raise Unsupported(f"{move['name']}'s {(move['callbacks'] or [move['target']])[0]}")
        return move
    if not move.get("boosts") or any(k in move for k in ("self", "volatileStatus", "status", "secondary",
                                                          "secondaries", "multihit")):
        raise Unsupported(f"not a damaging move: {move['name']}")
    if set(move["callbacks"]) - ({"onModifyMove"} if move["name"] == "Growth" else set()):
        raise Unsupported(f"{move['name']}'s {move['callbacks'][0]}")
    if move["name"] == "Growth" and "sun" in battle.sky:
        move = dict(move, boosts={"atk": 2, "spa": 2})
    if move["target"] not in ("self", "normal", "any", "allAdjacentFoes"):
        raise Unsupported(f"target {move['target']}")
    return move


# Showdown conditions.ts: a terrain's boosted type; its 0x32 / 0xaa code and start and end messages
TERRAIN_TYPES = {"Grassy": "Grass", "Misty": "Fairy", "Electric": "Electric", "Psychic": "Psychic"}
TERRAINS = {"Grassy": (1, 704, 705), "Misty": (2, 706, 707), "Electric": (3, 708, 709), "Psychic": (4, 828, 829)}
TERRAIN_TURNS = 5
# abilities and items that read the terrain: Grass Pelt, Surge Surfer, Mimicry, Quark Drive, Hadron Engine;
# the four seeds and Terrain Extender
TERRAIN_READERS = frozenset({250})
TERRAIN_ITEMS = frozenset({896})


def terrain_start(battle, name, b, bare=False):
    """A terrain raised by battler b: 0x32 (t, 0, 42, b), 0x6a (8), 0xb2 (0), 0xaa (t), 0x69 (8, t), then
    its start message (0xca) about b, and unless `bare` what the abilities and seeds make of it."""
    from raidbattle import items
    if any(x.ability in TERRAIN_READERS for x in battle.b.values()):
        raise Unsupported("an ability reads the terrain")
    t, text, _ = TERRAINS[name]
    more = items.longer(battle, b, 879)                     # Terrain Extender
    battle.terrain, battle.terrain_left = name, TERRAIN_TURNS + more
    q = queue.encode(0x32, (t, 0, items.lasting_value(more), b)) + queue.encode(0x6A, (8,)) + queue.encode(0xB2, (0,))
    q += queue.encode(0xAA, (t,)) + queue.encode(0x69, (8, t))
    q += queue.encode(0xCA, (b, text, END) + (0,) * 7)
    return q if bare else q + _traits.climate(battle) + items.grown(battle)


def trick_end(battle):
    """Trick Room's fifth turn end, right after 0x44 (1): 0x34 (1), 0x6a (1), 0xca (0, 615)."""
    if not battle.trick_left:
        return b""
    battle.trick_left -= 1
    if battle.trick_left:
        return b""
    return queue.encode(0x34, (1,)) + queue.encode(0x6A, (1,)) + queue.encode(0xCA, (0, 615, END) + (0,) * 7)


def terrain_end(battle):
    """A terrain's fifth turn end, between 0x44 (8) and 0x44 (9): 0x34 (8), 0x6a (8), its end message
    about battler 0, 0x32 (0, 0, 1, 0), 0x6a (8), 0xb2 (0), 0xaa (0), 0x69 (8, 0)."""
    if not battle.terrain:
        return b""
    battle.terrain_left -= 1
    if battle.terrain_left:
        return b""
    text = TERRAINS[battle.terrain][2]
    battle.terrain = None
    q = queue.encode(0x34, (8,)) + queue.encode(0x6A, (8,)) + queue.encode(0xCA, (0, text, END) + (0,) * 7)
    q += queue.encode(0x32, (0, 0, 1, 0)) + queue.encode(0x6A, (8,)) + queue.encode(0xB2, (0,))
    return q + queue.encode(0xAA, (0,)) + queue.encode(0x69, (8, 0)) + _traits.climate(battle)


TRICK_ROOM_TOP = 10000      # Showdown getActionSpeed under Trick Room: 10000 - Speed
TAILWIND = 4                # a side condition's id in 0x4a, 0x4c, 0x4b, 0x66
REFLECT, LIGHT_SCREEN, SAFEGUARD = 0, 1, 2
SCREEN_FACTOR = {0: 2732 / 4096, 1: 2732 / 4096}           # by side: Showdown's factor beside several battlers
SIDE_TURNS = {TAILWIND: 4, REFLECT: 5, LIGHT_SCREEN: 5, SAFEGUARD: 5}
SIDE_TEXT = {3: (639, 641), TAILWIND: (643, 645), REFLECT: (623, 625), 17: (631, 633), LIGHT_SCREEN: (627, 629), SAFEGUARD: (635, 637)}  # start, end
SIDE_MOVES = {"Tailwind": TAILWIND, "Reflect": REFLECT, "Light Screen": LIGHT_SCREEN, "Safeguard": SAFEGUARD}


WIND_RIDER, WIND_POWER = 274, 277


def side_start(battle, b, cond):
    """A side condition raised by battler b on its side: 0x4a and 0x65 (side, cond, 0, turns << 3 | 2, b), 0xca
    (b, start text, side)."""
    side = int(b == BOSS)
    mine = [i for i in sorted(battle.b) if int(i == BOSS) == side and battle.hp[i]]
    if cond == TAILWIND and any(battle.b[i].ability == WIND_RIDER for i in mine):
        raise Unsupported("Tailwind beside Wind Rider")
    if cond in battle.sides[side]:
        raise Unsupported("a side condition already up")
    from raidbattle import items
    more = items.longer(battle, b, 269) if cond in (REFLECT, LIGHT_SCREEN) else 0         # Light Clay
    battle.sides[side][cond] = [SIDE_TURNS[cond] + more, b]
    turns = SIDE_TURNS[cond] + more << 3 | 2 | more << 9
    q = queue.encode(0x4A, (side, cond, 0, turns, b)) + queue.encode(0x65, (side, cond, 0, turns, b))
    q += queue.encode(0xCA, (b, SIDE_TEXT[cond][0], side, END) + (0,) * 6)
    for i in mine if cond == TAILWIND else ():
        if battle.b[i].ability == WIND_POWER:               # charged by its side's Tailwind: condition 20
            battle.charged.add(i)
            q += queue.encode(0x25, (i,)) + queue.encode(0xC7, (i, 0)) + message(i, 1024, i, 366)
            q += queue.encode(0xC8, (i,)) + queue.encode(0x1E, (i, 20)) + queue.encode(0x7D, (20, i, 0, 0))
    return q


HAZARD_TEXT = {6: 653, 7: 657, 8: 661, 14: 715}              # Spikes, Toxic Spikes, Stealth Rock, Sticky Web: gone


def swept(battle, actor, side, conds=(6, 7, 8, 14)):
    """Side conditions taken off `side`: 0x4b and 0x66 (side, cond) for each, then each one's end text."""
    up = [c for c in conds if battle.hazards.get((side, c)) or c in battle.sides[side]]
    q = b"".join(queue.encode(0x4B, (side, c)) + queue.encode(0x66, (side, c)) for c in up)
    for c in up:
        battle.hazards.pop((side, c), None)
        battle.sides[side].pop(c, None)
        q += queue.encode(0xCA, (actor, HAZARD_TEXT[c] if c in HAZARD_TEXT else SIDE_TEXT[c][1], side, END) + (0,) * 6)
    return q


def spun(battle, actor):
    """Rapid Spin and Mortal Spin: their user free of a Leech Seed and of a trapping move (0x15, message 126 naming the
    move), then its side of its hazards."""
    q = b""
    for cond, number in ((18, 73), (8, None)):
        held = battle.marks[actor].pop(cond, None)
        if held:
            q += queue.encode(0x15, (actor, cond)) + message(actor, 126, actor, number or held[3])
    return q + swept(battle, actor, int(actor == BOSS))


def side_end(battle):
    """At a turn's end, after the residual kinds: 0x4c (side, cond) for each side condition up; at its last
    turn 0x4b and 0x66 (side, cond) and 0xca (the battler that raised it, end text, side). The players'
    side first, each side's in the order of their ids."""
    up = [(side, cond) for side in (0, 1) for cond in sorted(battle.sides[side])]
    q = b""
    for side, cond in up:
        c = battle.sides[side][cond]
        q += queue.encode(0x4C, (side, cond))
        c[0] -= 1
        if not c[0]:
            del battle.sides[side][cond]
            q += queue.encode(0x4B, (side, cond)) + queue.encode(0x66, (side, cond))
            if cond in SIDE_TEXT:                           # Wide Guard and Quick Guard end unsaid
                q += queue.encode(0xCA, (c[1], SIDE_TEXT[cond][1], side, END) + (0,) * 6)
    return q


def weather_start(battle, name, w, b):
    """A weather raised by battler b: 0x6a (0), 0x69 (0, w), 0x79 (w, 5, 0, b, 0), 0x88 (w, b, 0)."""
    if name in battle.field:
        raise Unsupported("a weather over itself")
    battle.field -= {"sun", "rain", "snow", "sand"}         # another weather is replaced, with no end shown
    from raidbattle import items
    more = items.longer(battle, b, items.ROCKS[name])
    battle.field.add(name)
    battle.weather_left, battle.weather_by = WEATHER_TURNS + more, b
    q = queue.encode(0x6A, (0,)) + queue.encode(0x69, (0, w)) + queue.encode(0x79, (w, WEATHER_TURNS + more, more, b, 0))
    return q + queue.encode(0x88, (w, b, 0)) + (_traits.mended(battle, None, b) if name == "snow" else b"") + _traits.climate(battle)


def weather_use(battle, actor, number, position, move):
    """A weather, terrain or side move, or Splash: no draw, one zero group, the hit record with the field class (10), the
    weather or terrain."""
    apos = POSITION[actor]
    q = b""
    if actor != BOSS:
        q += spend(battle, actor, number)
    q += pp(battle, 0x07, actor, number)
    q += queue.encode(0xC9, (actor, 0, number, position, 0))
    q += queue.encode(0x7B, (number, battle.rounds, actor))
    q += queue.encode_group(0xCF, bytes(20))
    q += queue.encode(0x7E, (0, 0, 0, 0, 0, 0)) + queue.encode(0x7E, (1, 0, 0, 0, 0, 0))
    q += queue.encode(0x7E, (2, 7, 7, 7, 7, 7))
    side = move["name"] in SIDE_MOVES
    if side and SIDE_MOVES[move["name"]] in battle.sides[int(actor == BOSS)] or \
            WEATHER_MOVES.get(move["name"], ("",))[0] in battle.field or battle.terrain == move["name"].split()[0]:
        from raidbattle.moves import failed, text           # already up
        return failed(battle, actor, number, position, move, text(actor, 567))
    where, cls = (apos, 7) if move["name"] == "Splash" else (10, 12 if side else 10)
    q += queue.encode(0x8B, (apos, where, number, TYPES.index(move["type"]), 0, 0, 0, 0, cls, 0))
    if move["name"] == "Splash":
        from raidbattle import lasting
        if actor not in battle.stalling:
            battle.stall[actor] = 0
        q += lasting.leftover(battle, actor) + queue.encode(0xCA, (actor, 599, END) + (0,) * 7)
    elif side:
        q += side_start(battle, actor, SIDE_MOVES[move["name"]])
    elif move["name"] == "Trick Room":                      # field slot 1 for five turns: 0x69 (1, 0), 0x30 (1, 0, 42, A), message 275
        from raidbattle import items
        if battle.trick_left:                               # once more: it ends
            battle.trick_left = 1
            q += trick_end(battle)
        else:
            battle.trick_left = 5
            q += queue.encode(0x69, (1, 0)) + queue.encode(0x30, (1, 0, 42, actor)) + message(actor, 275, actor) + items.slowed(battle)
    elif move["name"] in WEATHER_MOVES:
        q += weather_start(battle, *WEATHER_MOVES[move["name"]], actor)
    else:
        q += terrain_start(battle, move["name"].split()[0], actor)
    q += queue.encode(0x7C, ())
    q += pp(battle, 0x08, actor, number)
    q += queue.encode(0x1D, (actor, position, TYPES.index(move["type"]), 1, 0, number, number))
    q += queue.encode(0x5B, (actor, number)) * 2
    q += queue.encode(0x1E, (actor, 0))
    return q


def _items():
    from raidbattle import items
    return items


def quiet(battle, b):
    """Refuses a stat change that an item, or an ability with no rule here, would answer."""
    from raidbattle import abilities
    x = battle.b[b]
    known = set() if x.ability in abilities.ANSWERS | INTIMIDATE_ONLY | _traits.APPLIED | {155} else set(ABILITIES.get(str(x.ability), ["unknown"]))
    if known & BOOST_ANSWERS or x.item not in (0, *IDLE_ITEMS, *_items().APPLIED) and set(ITEMS.get(str(x.item), ())) & (BOOST_ANSWERS | {"onUpdate"}):
        raise Unsupported(f"battler {b}'s ability {x.ability} or item {x.item} answers a stat change")


def raise_stats(battle, b, boosts, secondary=False, actor=None):
    """Raised stages: 0x0c, 0x92, then message RAISE_TEXT + stat per stat from the move's user; at +6 message 52 + stat,
    or nothing for a secondary's raise."""
    from raidbattle import abilities
    quiet(battle, b)
    by = b if actor is None else actor
    turned = abilities.shifted(battle, b, boosts)
    if battle.b[b].ability == 126:
        return lower(battle, by, b, [(k, turned[k]) for k, _ in ordered(boosts)], secondary)
    q = b""
    for key, _ in ordered(boosts):
        stat = STATS[key]
        n = min(turned[key], 6 - battle.stages[b][stat])
        if not n:
            q += b"" if secondary else message(by, 52 + stat, b)
            continue
        battle.stages[b][stat] += n
        q += queue.encode(0x0C, (b, stat, n)) + queue.encode(0x92, (b, stat, n, 0)) + message(by, RAISE_TEXT.get(n, 24) + stat, b)
    return q


def shielded(battle, actor, number, position, move):
    """A status move into the shielded boss fails before it runs (120 of 120 stat-drop and status moves in
    the corpora): 0xc9 (A, 0, M, P, 1), 0xca (A, 567, A), 0x52 (A, 0), 0x1d with no hit, 0x5b twice, 0x1e."""
    q = b""
    if actor != BOSS:
        q += spend(battle, actor, number)
    q += pp(battle, 0x07, actor, number) + queue.encode(0xC9, (actor, 0, number, position, 1))
    q += queue.encode(0xCA, (actor, 567, actor, END) + (0,) * 6) + queue.encode(0x52, (actor, 0))
    q += queue.encode(0x1D, (actor, position, TYPES.index(move["type"]), 0, 0, number, number))
    return q + queue.encode(0x5B, (actor, number)) * 2 + queue.encode(0x1E, (actor, 0))


def spread_status(battle, actor, number, move):
    """The boss's status move on every standing player: an accuracy draw per target in position order, then the move on
    each, their effects in one hit record at position 10; what stops it on a target is said before the record."""
    everyone = [b for b in sorted(POSITION, key=POSITION.get) if b != BOSS and battle.hp[b]]
    if not everyone:
        raise Unsupported("a spread status move with no target")
    if move["name"] == "Dark Void" and battle.b[actor].species != 491:       # refused once, before any target
        q = queue.encode(0xC9, (actor, 0, number, 10, 1)) + queue.encode(0xCA, (actor, 780, actor, END) + (0,) * 6) + queue.encode(0x52, (actor, 0))
        q += queue.encode(0x1D, (actor, 10, TYPES.index(move["type"]), 0, 0, number, number))
        return pp(battle, 0x07, actor, number) + q + queue.encode(0x5B, (actor, number)) * 2 + queue.encode(0x1E, (actor, 0))
    trial = copy.deepcopy(battle)                           # what spares a target acts once, in its turn
    met = [t for t in everyone if spared(trial, actor, t, number, POSITION[t], move) is None]
    if move["name"] == "Teeter Dance":                      # a trial of each confusion comes first
        for t in met:
            battle.rng.duration(4)
    battle.settled = {t: reaches(battle, actor, move, t) for t in met}
    said, done, code, record, shown, back = b"", b"", 0, None, 0, b""
    battle.tried = set(battle.settled) if move["name"] == "Teeter Dance" else set()
    try:
        for t in everyone:
            out = queue.decode(status_played(battle, actor, number, POSITION[t]))
            at = next((i for i, (c, _) in enumerate(out) if c == 0x8B), None)
            sent = next((i for i, (c, a) in enumerate(out) if c == 0xCB and a[:2] == (t, 247)), None)
            if sent is not None:                            # Magic Bounce: the move comes back once the others have had it
                end = next(i for i, (c, _) in enumerate(out) if c == 0x5C)
                back += b"".join(queue.encode(c, a) for c, a in out[sent - 2:end + 1])
            elif at is None:
                words, code = excuse(b"".join(queue.encode(c, a) for c, a in out))
                said += words
                shown |= next((a[3] for c, a in out if c == 0x1D), 0)
            else:
                record = out[at][1]
                end = next(i for i, (c, _) in enumerate(out) if c == 0x7C)
                done += b"".join(queue.encode(c, a) for c, a in out[at + 1:end])
    finally:
        battle.settled, battle.tried = {}, set()
    from raidbattle import items
    mtype, tail = TYPES.index(move["type"]), queue.encode(0x5B, (actor, number)) * 2 + queue.encode(0x1E, (actor, 0))
    q = pp(battle, 0x07, actor, number) + queue.encode(0xC9, (actor, 0, number, 10, int(bool(said))))
    q += queue.encode(0x7B, (number, battle.rounds, actor))
    if said:
        q += b"".join(queue.encode_group(0xCF, bytes(size)) for size in (20, 5, 5, 5, 19)) + said
    if record is None:
        q += queue.encode(0x52, (actor, code)) if code else b""
        q += pp(battle, 0x08, actor, number) + (b"" if shown else queue.encode(0x52, (actor, 0)))
        return q + queue.encode(0x1D, (actor, 10, mtype, shown, 0, number, number)) + tail
    q += queue.encode_group(0xCF, bytes(20))
    q += queue.encode(0x7E, (0, 0, 0, 0, 0, 0)) + queue.encode(0x7E, (1, 0, 0, 0, 0, 0)) + queue.encode(0x7E, (2, 7, 7, 7, 7, 7))
    q += queue.encode(0x8B, (record[0], 10, *record[2:])) + done
    q += queue.encode(0x7C, ()) + items.sung(battle, actor, move) + pp(battle, 0x08, actor, number)
    return q + queue.encode(0x1D, (actor, 10, mtype, 1, 0, number, number)) + tail[:-len(end := queue.encode(0x1E, (actor, 0)))] + back + end


def focus_energy(battle, actor, number, position, move):
    """Focus Energy or Stockpile, status moves on their user. Focus Energy's effect is condition 9, 0x1e (A,
    9), 0x7d (9, A, 0, 0) and message 336, its critical hits two stages up from then on; Stockpile's first
    layer is 0x35 (A, 0, 1), message 236 (A, 1), +1 Defense then 0x35 (A, 1, 1), +1 Special Defense then
    0x35 (A, 2, 1)."""
    if move["name"] == "Stockpile":
        if battle.stockpile[actor] == 3:
            from raidbattle.moves import denied
            return denied(battle, actor, number, position, move)
        battle.stockpile[actor] += 1
    elif actor in battle.focused or actor in battle.cheered:
        from raidbattle.moves import failed, text
        return failed(battle, actor, number, position, move, text(actor, 567))
    else:
        battle.focused.add(actor)
    mtype = TYPES.index(move["type"])
    q = b""
    if actor != BOSS:
        q += spend(battle, actor, number)
    q += pp(battle, 0x07, actor, number) + queue.encode(0xC9, (actor, 0, number, position, 0))
    q += queue.encode(0x7B, (number, battle.rounds, actor)) + queue.encode_group(0xCF, bytes(20))
    q += queue.encode(0x7E, (0, 0, 0, 0, 0, 0)) + queue.encode(0x7E, (1, 0, 0, 0, 0, 0)) + queue.encode(0x7E, (2, 7, 7, 7, 7, 7))
    q += queue.encode(0x8B, (POSITION[actor], POSITION[actor], number, mtype, 0, 0, 0, 0, 7, 0))
    if move["name"] == "Stockpile":
        layers = battle.stockpile[actor]
        q += queue.encode(0x35, (actor, 0, layers)) + message(0, 236, actor, layers)
        for i, stat in enumerate((2, 4), 1):
            if battle.stages[actor][stat] == 6:
                q += message(actor, 52 + stat, actor)
                continue
            battle.stages[actor][stat] += 1
            q += queue.encode(0x0C, (actor, stat, 1)) + queue.encode(0x92, (actor, stat, 1, 0))
            battle.stocked[actor][i - 1] += 1
            q += message(actor, RAISE_TEXT[1] + stat, actor) + queue.encode(0x35, (actor, i, battle.stocked[actor][i - 1]))
    else:
        q += queue.encode(0x1E, (actor, 9)) + queue.encode(0x7D, (9, actor, 0, 0)) + message(0, 336, actor)
    from raidbattle import items
    q += queue.encode(0x7C, ()) + items.sung(battle, actor, move) + pp(battle, 0x08, actor, number)
    q += queue.encode(0x1D, (actor, position, mtype, 1, 0, number, number))
    return q + queue.encode(0x5B, (actor, number)) * 2 + queue.encode(0x1E, (actor, 0))


def status_use(battle, actor, number, position):
    """-> the queue for a status move, a Protean's new type after its 0x7b."""
    kept = actor in battle.changed, battle.old_types.get(actor), battle.types.get(actor)
    changing = _traits.protean(battle, actor, _traits.recast(battle, actor, MOVES[number]))
    charged = actor in battle.charged and MOVES[number]["name"] != "Charge"
    battle.musing = actor
    try:
        q = status_played(battle, actor, number, position)
    finally:
        battle.musing = None
    if charged:                                             # an Electric status move spends Charge too
        spent = discharged(battle, actor, _traits.recast(battle, actor, MOVES[number]))
        if spent:
            rows = queue.decode(q)
            at = max((i for i, (c, a) in enumerate(rows) if c == 0x1D and a[0] == actor), default=None)
            if at is not None:
                q = b"".join(queue.encode(c, a) for c, a in rows[:at + 1]) + spent + b"".join(queue.encode(c, a) for c, a in rows[at + 1:])
    if not changing:
        return q
    out = queue.decode(q)
    at = next((i for i, (c, a) in enumerate(out) if c == 0x7B and a[2] == actor), None)
    if at is None:                                          # stopped before it ran: no change
        if not kept[0]:
            battle.changed.discard(actor)
            if kept[1] is None:
                battle.old_types.pop(actor, None)
        battle.types[actor] = kept[2]
        return q
    i = next((i for i in range(at) if out[i][0] == 0xC9), None)
    if i is not None and len(queue.decode(changing)) > 1:
        out[i] = (0xC9, (*out[i][1][:4], 1))
    return b"".join(queue.encode(c, a) for c, a in out[:at + 1]) + changing + b"".join(queue.encode(c, a) for c, a in out[at + 1:])


def status_played(battle, actor, number, position):
    """-> the queue for a stat-stage status move: one zero group, no hit, the hit record with the
    move's target class, the stat changes."""
    if MOVES[number]["name"] == "Transform" and battle.b[actor].transformed and number not in battle.b[actor].moves:
        if BATTLER_AT.get(position) not in (None, actor) and _abilities.held_off(battle, actor, BATTLER_AT[position]):
            q = _abilities.golden(battle, actor, BATTLER_AT[position], number, position, MOVES[number])
            end = queue.encode(0x5B, (actor, number)) * 2
            record = queue.encode(0x1D, (actor, position, TYPES.index("Normal"), 0, 0, number, number))
            return q.replace(end, record + end, 1) if actor == BOSS else q
        q = queue.encode(0xC9, (actor, 0, number, position, 1)) + queue.encode(0x7B, (number, battle.rounds, actor))
        for size in (20, 5, 5, 5, 19):
            q += queue.encode_group(0xCF, bytes(size))
        gone = away(battle, actor, BATTLER_AT.get(position), MOVES[number])
        q += message(actor, 73, BATTLER_AT[position]) + queue.encode(0x52, (actor, 0)) if gone else \
            queue.encode(0xCA, (actor, 567, END) + (0,) * 7)        # already transformed: it fails
        if actor == BOSS:
            q += queue.encode(0x1D, (actor, position, TYPES.index("Normal"), int(not gone), 0, number, number))
        return q + queue.encode(0x5B, (actor, number)) * 2 + queue.encode(0x1E, (actor, 0))
    if position == 10 and MOVES[number]["target"] in ("allAdjacentFoes", "allAdjacent") and \
            MOVES[number].get("isNonstandard") not in ("Past", "LGPE", "Gmax", "Future"):
        return spread_status(battle, actor, number, _traits.recast(battle, actor, MOVES[number]))
    from raidbattle import moves
    own_rule = moves.HANDLED.get(MOVES[number]["name"])
    aimed = BATTLER_AT.get(position)
    if BOSS not in (actor, aimed) and aimed not in (None, actor) and battle.hp[aimed] and \
            MOVES[number]["target"] in ("normal", "any", "adjacentAlly", "adjacentAllyOrSelf") and MOVES[number]["name"] != "Coaching" and _abilities.held_off(battle, actor, aimed):
        return _abilities.golden(battle, actor, aimed, number, position, MOVES[number])       # an ally's move
    if aimed and not battle.hp[aimed] and (actor == BOSS) != (aimed == BOSS) and \
            MOVES[number]["target"] in ("normal", "any", "randomNormal", "allAdjacentFoes", "allAdjacent") and \
            MOVES[number]["name"] not in ("Curse", "Memento", "Dark Void", "Guard Split", "Power Split") and \
            MOVES[number].get("isNonstandard") not in ("Past", "LGPE", "Gmax", "Future"):
        return immune(battle, actor, aimed, number, MOVES[number], position, gone=True)        # it fell before its foe acted
    if MOVES[number]["target"] in ("normal", "any", "allAdjacentFoes") and shield_of(battle, actor, aimed, MOVES[number]) \
            and (actor == BOSS) != (aimed == BOSS):
        if battle.raid.state == 1 and aimed == BOSS:
            raise Unsupported("a status move into a Substitute behind the shield")
        if MOVES[number].get("boosts") and not own_rule:
            return immune(battle, actor, aimed, number, MOVES[number], position, fail=72)
        if MOVES[number]["name"] in ("Supersonic", "Confuse Ray", "Sweet Kiss"):
            battle.rng.duration(4)                          # the confusion's trial, before the accuracy
        if not lands(battle, actor, MOVES[number], aimed):
            return immune(battle, actor, aimed, number, MOVES[number], position, missed=True)
        return immune(battle, actor, aimed, number, MOVES[number], position, gone=True)
    if not (MOVES[number]["target"] == "self" or MOVES[number]["name"] in SIDE_MOVES) and \
            MOVES[number].get("isNonstandard") not in ("Past", "LGPE", "Gmax", "Future"):
        stop = stopped_by_target(battle, actor, number, position, MOVES[number])
        if stop:
            return stop
    aim = BATTLER_AT.get(position)
    if aim and aim != actor and MOVES[number]["target"] in ("normal", "any", "allAdjacentFoes", "allAdjacent", "randomNormal") and \
            away(battle, actor, aim, MOVES[number]) and MOVES[number].get("isNonstandard") not in ("Past", "LGPE", "Gmax", "Future") and \
            MOVES[number]["name"] not in ("Guard Split", "Power Split", "Memento"):                # which a raid refuses first
        return immune(battle, actor, aim, number, MOVES[number], position, hidden=True)
    if aim and (aim == actor or MOVES[number]["target"] != "self") and \
            MOVES[number]["target"] in ("self", "adjacentAlly", "adjacentAllyOrSelf") and battle.charging.get(aim, (0, 0))[1] and \
            MOVES[number].get("isNonstandard") not in ("Past", "LGPE", "Gmax", "Future") and \
            MOVES[number]["name"] not in _lasting.SHIELDS and MOVES[number]["name"] not in ("Helping Hand", "Coaching"):
        return immune(battle, actor, aim, number, MOVES[number], position, hidden=True)        # hidden itself, by Fly or Dig
    if own_rule and MOVES[number].get("isNonstandard") not in ("Past", "LGPE", "Gmax", "Future"):
        return own_rule(battle, actor, number, position, _traits.recast(battle, actor, MOVES[number]))
    move = status_move(battle, _traits.recast(battle, actor, MOVES[number]))
    if number in UNSEEN_MOVES:
        raise Unsupported(f"move {number} was never probed")
    if move["name"] in WEATHER_MOVES or move["name"].split()[0] in TERRAINS or move["name"] in SIDE_MOVES or move["name"] in ("Trick Room", "Splash"):
        return weather_use(battle, actor, number, position, move)
    if move["name"] in ("Focus Energy", "Stockpile"):
        return focus_energy(battle, actor, number, position, move)
    own = move["target"] == "self"
    target = actor if own else BATTLER_AT[position]
    if not own and (actor == BOSS) == (target == BOSS):
        raise Unsupported("a stat move on an ally")
    from raidbattle import abilities
    from raidbattle.moves import failed
    r = battle.rng
    if not own:
        if target == BOSS and battle.raid.state == 1:
            return shielded(battle, actor, number, position, move)
        stop = abilities.answers(battle, actor, target, number, position, move)
        if stop:
            return stop
    if move.get("status"):
        cond = STATUS[move["status"]][0]
        if cond == SLP:
            r.duration(3)                                   # a trial of the sleep, before everything but an immunity
        if move["name"] == "Thunder Wave" and battle.matchup(move, target) == 0:
            return immune(battle, actor, target, number, move, position)
        if cannot(battle, actor, target, cond) and not battle.status.get(target):
            if move["name"] == "Toxic" and "Poison" in battle.defending(actor):
                return failed(battle, actor, number, position, move, queue.encode(0x13, (actor, 29, 0, 10, actor)) +
                              message(actor, 72, target) + queue.encode(0x15, (actor, 29)), 0)
            return immune(battle, actor, target, number, move, position, fail=72)
        why = abilities.status_stop(battle, actor, target, cond)
    else:
        why = None if own else abilities.stat_stop(battle, actor, target, move["boosts"])
        why = why or abilities.stuck(battle, actor, target, move["boosts"])
        if why:
            quiet(battle, target)
    sure_toxic = move["name"] == "Toxic" and "Poison" in battle.defending(actor)     # from a Poison type it cannot miss
    if why:
        if sure_toxic:
            why = queue.encode(0x13, (actor, 29, 0, 10, actor)) + why + queue.encode(0x15, (actor, 29))
        return failed(battle, actor, number, position, move, why, 0)
    if type(move["accuracy"]) is int and not sure_toxic:
        if not (r.chance(move["accuracy"]) if own else lands(battle, actor, move, target)):
            if own:
                raise Unsupported("a self-targeted status move missing")
            return immune(battle, actor, target, number, move, position, missed=True)   # as a damaging miss
    turns = 2 + r.duration(3) if move.get("status") == "slp" else 0
    apos, tpos = POSITION[actor], POSITION[target]
    q = b""
    if actor != BOSS:
        q += spend(battle, actor, number)
    q += pp(battle, 0x07, actor, number)
    q += queue.encode(0xC9, (actor, 0, number, position, 0))
    q += queue.encode(0x7B, (number, battle.rounds, actor))
    q += queue.encode_group(0xCF, bytes(20))
    q += queue.encode(0x7E, (0, 0, 0, 0, 0, 0)) + queue.encode(0x7E, (1, 0, 0, 0, 0, 0))
    q += queue.encode(0x7E, (2, 7, 7, 7, 7, 7))
    q += queue.encode(0x8B, (apos, tpos, number, TYPES.index(move["type"]), 0, 0, 0, 0,
                             7 if own else TARGET_CLASS.get(move["target"], 0), 0))
    if sure_toxic:                                          # a mark of its own, 29, while the move runs
        q += queue.encode(0x13, (actor, 29, 0, 10, actor))
    if move.get("status"):
        q += inflict(battle, actor, target, move["status"], turns)
    elif own:
        q += raise_stats(battle, actor, move["boosts"])
    else:
        q += stat_drop(battle, actor, target, move["boosts"], secondary=False)
    from raidbattle import items
    q += queue.encode(0x7C, ()) + (queue.encode(0x15, (actor, 29)) if sure_toxic else b"") + items.sung(battle, actor, move)
    q += pp(battle, 0x08, actor, number)
    q += queue.encode(0x1D, (actor, position, TYPES.index(move["type"]), 1, 0, number, number))
    q += queue.encode(0x5B, (actor, number)) * 2
    q += queue.encode(0x1E, (actor, 0))
    return q


STATS = {"atk": 1, "def": 2, "spa": 3, "spd": 4, "spe": 5, "accuracy": 6, "evasion": 7}
def ordered(boosts):
    """A move's stat changes in the order the game applies them: moves.json sorts them by name, the game keeps
    Showdown's source order, which is the stat order but for Shift Gear's and V-create's (Speed first)."""
    keys = tuple(sorted(boosts, key=STATS.get))
    if keys == ("atk", "spe") and boosts == {"atk": 1, "spe": 2}:
        keys = ("spe", "atk")                               # Shift Gear: Speed first (Showdown's order)
    elif boosts == {"def": -1, "spd": -1, "spe": -1}:
        keys = ("spe", "def", "spd")                        # V-create
    elif len(keys) == 5 and len(set(boosts.values())) > 1:
        keys = ("def", "spd", "atk", "spa", "spe")          # Shell Smash
    return [(k, boosts[k]) for k in keys]
BOOST_ANSWERS = {"onTryBoost", "onChangeBoost", "onAfterBoost", "onAfterEachBoost", "onFoeAfterBoost"}
# Showdown abilities.ts: onTryBoost that blocks only Intimidate, or guards one stat
INTIMIDATE_ONLY = frozenset({12, 20, 39, 113, 275})        # Oblivious, Own Tempo, Inner Focus, Scrappy, Guard Dog
STAT_GUARD = {51: 6, 35: 6, 300: 6, 52: 1, 145: 2}          # Keen Eye, Illuminate, Mind's Eye, Hyper Cutter, Big Pecks


CLEAR_BODIES = frozenset({29, 73, 230})                     # Clear Body, White Smoke, Full Metal Body
DEFIANT, COMPETITIVE = 128, 172                             # answer a foe's drop: +2 Attack, +2 Special Attack


def lower(battle, actor, target, boosts, secondary, own=True):
    """Lowered stages, each stat in turn: 0x0d, 0x93, message DROP_TEXT + stat; at -6 message 59 + stat, or nothing for a
    secondary's; Defiant and Competitive answer each with +2 inside their activation."""
    from raidbattle import abilities
    from raidbattle import items
    b, q = battle.b[target], b""
    kept = not own and not breaks(battle, actor, target)
    for key, delta in boosts:
        stat = STATS[key]
        if not own and items.held(battle, target) == 1882:  # Clear Amulet: a secondary's drop fails silently
            continue
        if kept and STAT_GUARD.get(b.ability) == stat:
            if not secondary:
                q += abilities.activation(target, message(target, abilities.GUARDED[stat], target))
            continue
        if kept and b.ability == 240:                       # Mirror Armor, whose own drop is not turned back again
            if battle.stages[target][stat] > -6:
                back = lower(battle, target, actor, [(key, delta)], secondary)
                q += abilities.activation(target, back) if battle.stages[actor][stat] > -6 or queue.decode(back)[:1] != \
                    queue.decode(message(target, 59 + stat, actor)) else back      # nothing left to lower: the message alone
            continue
        n = min(-delta, 6 + battle.stages[target][stat])
        if not n:
            q += b"" if secondary else message(actor, 59 + stat, target)
            continue
        battle.stages[target][stat] -= n
        battle.lowered.add(target)
        q += queue.encode(0x0D, (target, stat, n)) + queue.encode(0x93, (target, stat, n, 0))
        q += message(actor, DROP_TEXT.get(n, 45) + stat, target, stat)
        up = {DEFIANT: 1, COMPETITIVE: 3}.get(b.ability)
        if up and not own and (actor == BOSS) != (target == BOSS):
            n = min(2, 6 - battle.stages[target][up])
            if not n:                                       # already at the top: message 52 + stat alone
                q += message(target, 52 + up, target)
                continue
            battle.stages[target][up] += n
            q += abilities.activation(target, queue.encode(0x0C, (target, up, n)) + queue.encode(0x92, (target, up, n, 0)) +
                                      message(target, RAISE_TEXT[n] + up, target))
    return q


def stat_drop(battle, actor, target, boosts, secondary=True, own=False):
    """A stat drop on the target; Mist, Clear Body and its kin stop a foe's, a secondary's silently."""
    from raidbattle import abilities
    quiet(battle, target)
    if not boosts:
        return b""
    if not own and (actor == BOSS) != (target == BOSS):
        a = battle.b[target].ability
        if 3 in battle.sides[int(target == BOSS)] and battle.b[actor].ability != 151 or \
                a in CLEAR_BODIES and not breaks(battle, actor, target) or \
                abilities.veiled(battle, target) and not breaks(battle, actor, target):
            return b"" if secondary else abilities.stat_stop(battle, actor, target, boosts)
    turned = abilities.shifted(battle, target, boosts)
    if battle.b[target].ability == 126:
        return raise_plain(battle, actor, target, [(k, turned[k]) for k, _ in ordered(boosts)], secondary)
    return lower(battle, actor, target, [(k, turned[k]) for k, _ in ordered(boosts)], secondary, own)


def raise_plain(battle, actor, b, boosts, secondary):
    """A drop Contrary turned into a raise."""
    q = b""
    for key, n in boosts:
        stat = STATS[key]
        n = min(n, 6 - battle.stages[b][stat])
        if not n:
            q += b"" if secondary else message(actor, 52 + stat, b)
            continue
        battle.stages[b][stat] += n
        q += queue.encode(0x0C, (b, stat, n)) + queue.encode(0x92, (b, stat, n, 0)) + message(actor, RAISE_TEXT.get(n, 24) + stat, b)
    return q


def cannot(battle, actor, target, cond):
    """A status its target's types keep off; Corrosion poisons all of them."""
    return STATUS_IMMUNE_TYPES[cond] & set(battle.defending(target)) and not (cond == PSN and battle.b[actor].ability == 212)


def inflict(battle, actor, target, name, turns=0, by=0, chained=0):
    """A major status landing: 0x13 (T, condition, 0, value, A), 0x90 (T, condition), 0xa7 (T's position,
    code), the message from the user; nothing on a target already statused or immune by its types."""
    cond, code, text = STATUS[name]
    if battle.status.get(target) or cannot(battle, actor, target, cond):
        return b""
    from raidbattle import abilities
    if actor != target and not abilities.ignored(battle, actor, target) and abilities.guards(battle, target, cond):
        return b""                                          # a secondary's status fails silently; status_use refuses a move's
    if actor != target and abilities.fields(battle, actor, target, cond):
        return abilities.flash(battle, actor, target, cond)
    if actor == target and abilities.guards(battle, target, cond) or name == "frz" and "sun" in battle.sky:
        return b""
    value = chained or TOXIC_VALUE if name == "tox" else turns << 3 | 2 if name == "slp" else 1
    battle.status[target] = [cond, value, actor, 0, turns, name == "tox"]
    q = queue.encode(0x13, (target, cond, 0, value, actor)) + queue.encode(0x90, (target, cond))
    q += queue.encode(0xA7, (POSITION[target], code)) + message(by or actor, text, target)
    from raidbattle import items
    if battle.b[target].ability == SYNCHRONIZE and (actor == BOSS) != (target == BOSS) and name not in ("slp", "frz"):
        back = inflict(battle, target, actor, name)
        if not back and cannot(battle, target, actor, cond):
            q += message(target, 72, actor)                 # its user's own type keeps the status off
        elif not back:                                      # or what stops a status move
            q += abilities.status_stop(battle, target, actor, cond) or b""
        q += abilities.activation(target, back) if back else b""
    return q + items.cure(battle, target)


def confuse(battle, actor, target, turns, text=116):
    """Confusion landing: 0x13 (T, 6, 0, turns << 3 | 2, A), 0xa7 (T's position, 47), message 116."""
    if target in battle.confused:
        return b""
    from raidbattle import abilities
    if battle.b[target].ability == 20 and not abilities.ignored(battle, actor, target):
        return b""                                          # Own Tempo: a secondary's confusion fails silently
    if actor != target and abilities.fields(battle, actor, target):
        return abilities.flash(battle, actor, target)
    battle.confused[target] = [turns, actor]
    from raidbattle import items
    q = queue.encode(0x13, (target, 6, 0, turns << 3 | 2, actor))
    return q + queue.encode(0xA7, (POSITION[target], 47)) + message(actor, text, target) + items.cure(battle, target)


def stopped(battle, actor, number, text, code=None, handler_pair=True):
    """A move its user's status stops: the status's message (and 0xa7), 0x52 (A, 0), 0x1d with no hit, the
    two 0x5b and 0x1e."""
    q = message(actor, text, actor)
    if code is not None:
        q += queue.encode(0xA7, (POSITION[actor], code))
    q += queue.encode(0x52, (actor, 0))
    return q


def no_pp(battle, e):
    """Whether a player's move has no PP left (it fails with message 578); else its PP are spent: 2 against
    a target with Pressure."""
    b = battle.b[e.actor]
    battle.spent.pop(e.actor, None)
    if e.move not in b.moves:
        return False
    i = b.moves.index(e.move)
    if not b.pp[i]:
        return True
    target = BATTLER_AT.get(e.position)
    where = (MOVES.get(e.move) or {}).get("target")
    if where in ("all", "foeSide", "allAdjacent", "allAdjacentFoes") or MOVES.get(e.move, {}).get("name") == "Imprison":      # the whole field, or its foes
        target = BOSS
    own = where == "allySide" or where == "self" and MOVES[e.move]["name"] != "Imprison"
    cost = 2 if target == BOSS and not own and battle.b[target].ability == PRESSURE else 1
    battle.spent[e.actor] = min(cost, b.pp[i])             # 0x05 shows what was spent: 1 from a last PP
    b.pp[i] -= battle.spent[e.actor]
    return False


def before_move(battle, e, dead=False):
    """-> (the queue of what stops or precedes a move, whether the move goes on): a flinch, freeze (thawing
    on chance(20)), sleep, full paralysis (chance(25)). `dead`: a move with no PP left or not in the game, which
    fails right after the check for sleep and freeze."""
    actor = e.actor
    st = battle.status.get(actor)
    r = battle.rng
    if st and st[0] in (FRZ, SLP):
        if st[0] == FRZ and not dead and "defrost" in (MOVES.get(e.move) or {"flags": ()})["flags"]:
            del battle.status[actor]                        # its own move thaws it, no draw
            pre, goes, why = before_move(battle, e, dead)
            return queue.encode(0x14, (actor,)) + queue.encode(0x90, (actor, 0)) + message(actor, 102, actor, e.move) + pre, goes, why
        if st[0] == FRZ:
            woke, text = r.chance(20), 99                   # thawed
        else:
            st[4] -= 1
            woke, text = st[4] <= 0, 105                    # woke up
        if not woke and st[0] == SLP and (MOVES.get(e.move) or {}).get("name") in ("Snore", "Sleep Talk"):
            return message(actor, 104, actor) + queue.encode(0xA7, (POSITION[actor], 42)), True, None
        if not woke:
            return stopped(battle, actor, e.move, 98 if st[0] == FRZ else 104, 45 if st[0] == FRZ else 42), False, "status"
        del battle.status[actor]
        q = queue.encode(0x14, (actor,)) + queue.encode(0x90, (actor, 0)) + message(actor, text, actor)
        pre, goes, why = before_move(battle, e, dead)
        return q + pre, goes, why
    if dead:
        return b"", True, None
    if actor in battle.flinched:                            # after sleep and freeze
        if battle.b[actor].ability == STEADFAST:
            quick = _traits.activation(actor, raise_stats(battle, actor, {"spe": 1}))
            return message(actor, 122, actor) + quick + queue.encode(0x52, (actor, 0)), False, "flinch"
        return message(actor, 122, actor) + queue.encode(0x52, (actor, 0)), False, "flinch"
    pre = b""
    if battle.b[actor].ability == 54:                       # Truant
        if actor in battle.loafing:
            battle.loafing.discard(actor)
            return _traits.activation(actor, message(actor, 148, actor)) + queue.encode(0x52, (actor, 0)), False, "status"
        battle.loafing.add(actor)
    halted = held_back(battle, actor, e.move)
    if halted:
        return halted, False, "held back"
    if actor in battle.confused:
        pre, goes = confusion(battle, actor)
        if not goes:
            return pre, False, "confusion"
    if 7 in battle.marks[actor]:                            # Attract
        pre += queue.encode(0xA7, (POSITION[actor], 48)) + message(actor, 112, actor, battle.marks[actor][7][1])
        if r.chance(50):
            return pre + message(actor, 113, actor) + queue.encode(0x52, (actor, 0)), False, "attract"
    if st and st[0] == PAR and r.chance(25):
        return pre + stopped(battle, actor, e.move, 93, 46), False, "status"
    return pre, True, None


def confusion(battle, actor):
    """Confusion before a move (Showdown conditions.ts): its turns run down, at 0 it ends with 0x15 (A, 6)
    and message 118 and the move goes on; else 0xa7 (A's position, 47), message 117 and chance(33) to hit
    itself: a 40-power typeless physical hit at its stat stages, roll below(16), shown as 0x91 (A), 0x01 (A,
    the battler that confused it, damage, 2), 0x9a (A, -damage), 0xca (A, 576, A), 0x52 (A, 0)."""
    c, r = battle.confused[actor], battle.rng
    c[0] -= 1
    if c[0] <= 0:
        del battle.confused[actor]
        return queue.encode(0x15, (actor, 6)) + message(actor, 118, actor), True
    q = queue.encode(0xA7, (POSITION[actor], 47)) + message(actor, 117, actor)
    if not r.chance(33):
        return q, True
    if actor == BOSS and battle.raid.state == 1:
        raise Unsupported("the shielded boss hitting itself")
    b = battle.b[actor]
    from raidbattle.cheers import lifted
    att = staged(lifted(battle, actor, 1, b.stats[1]), battle.stages[actor][1])
    dfn = staged(lifted(battle, actor, 2, b.stats[2]), battle.stages[actor][2])
    base = ((2 * b.level // 5 + 2) * 40 * att // dfn // 50 + 2) & 0xFFFF
    dmg = max(1, base * (100 - r.below(16)) // 100)
    from raidbattle import items
    guise = (b.ability, b.species, b.form) if not b.transformed else ()
    if guise in ((209, 778, 0), (248, 875, 0)):             # its Disguise or Ice Face takes the hit
        dmg = 0
    band = dmg >= battle.hp[actor] and actor not in battle.drawn and items.hangs_on(battle, actor)
    if band:
        dmg = battle.hp[actor] - 1
    battle.hp[actor] = max(0, battle.hp[actor] - dmg)       # shown whole even past its last HP
    q += queue.encode(0x91, (actor,)) + (queue.encode(0x01, (actor, c[1], dmg, 2)) if dmg else b"")
    q += queue.encode(0x9A, (actor, -dmg & 0xFFFFFFFF)) + queue.encode(0xCA, (actor, 576, actor, END) + (0,) * 6)
    if guise == (248, 875, 0):
        q += _traits.iced(battle, actor, 1)
    if guise == (209, 778, 0):
        q += unmasked(battle, actor, actor, 2)
    if band:
        q += items.opened(actor, False) + message(actor, 326, actor, items.FOCUS_BAND)
    return q + _traits.fell(battle, actor, c[1]) + queue.encode(0x52, (actor, 0)), False


def boss_down(battle, actor, number, quiet=False, src=None):
    """The boss knocked out, after the hit's record: the battle is won. 0x09 carries the knocking move's
    slot in its user's moveset (382 of 383 oracle knockouts). `src`: knocked out by an effect of that battler,
    with 0x49 (BOSS, 0, 0) and no 0x09, and 0x38 only for a player's."""
    q = queue.encode(0x49, (BOSS, actor, number)) + queue.encode(0x09, (actor, battle.slot(actor, number) or 0)) if src is None else \
        queue.encode(0x49, (BOSS, 0, 0))
    actor = actor if src is None else src
    q += queue.encode(0x37, (BOSS, 1, 1)) + (b"" if quiet else message(BOSS, 0, BOSS)) + queue.encode(0x94, (BOSS, 0))
    q += queue.encode(0x37, (BOSS, 8, 1)) + ruined(battle, BOSS)
    q += b"".join(queue.encode(c, (BOSS,)) for c in (0x5F, 0x62, 0x6C, 0x5D))
    q += b"".join(queue.encode(0x41, (b, BOSS)) for b in sorted(battle.b) if b != BOSS and battle.hp[b])
    q += ends(battle, BOSS)
    return q + queue.encode(0x80, (BOSS,)) + queue.encode(0x29, (BOSS,)) + (queue.encode(0x38, (actor,)) if actor != BOSS else b"")


RUIN_FIELD = {284: 10, 285: 11, 286: 12, 287: 13}           # the field condition each of the four of Ruin keeps up


def ruined(battle, b):
    """A fallen Sword, Tablets or Beads of Ruin takes its field condition away first: 0x33 (b, n), 0x6a (n)."""
    n = lifted(battle, b)
    return queue.encode(0x33, (b, n)) + queue.encode(0x6A, (n,)) if n > 10 else b""


def lifted(battle, b):
    """The Ruin condition that goes with `b`, 0 when it has none or another holder keeps it up."""
    a = battle.b[b].ability
    return 0 if any(x.ability == a and i != b and battle.hp[i] for i, x in battle.b.items()) else RUIN_FIELD.get(a, 0)


def ends(battle, b):
    """The field conditions of a fallen battler: 0x33 (b, k) for each, Vessel of Ruin's taken away in its place."""
    return b"".join(queue.encode(0x33, (b, k)) + (queue.encode(0x6A, (10,)) if k == 10 == lifted(battle, b) else b"") +
                    (_traits.gas_out(battle, b) if k == 9 else b"")
                    for k in range(14) if k != 8 or battle.terrain)


PENALIZED = frozenset((1, 3))       # the host's and the console's Pokemon: a faint costs battle time


def player_down(battle, victim, actor, number, quiet=False, src=None):
    """A player's Pokemon knocked out, after the hit's record: as the boss's knockout with the victim's id
    (inside a multi-hit move without the fainted message), 0x41 (b, V) for each battler still standing,
    0x80 (V) when it was Terastallized, and for the host's or the console's Pokemon
    0x81 (-n), n seconds off the battle timer: the time limit times 0.125 times the players' mean level over
    the boss's (339 of 339 oracle battles; float32, truncated)."""
    battle.hp[victim] = 0
    battle.faints[victim] += 1
    battle.fallen = battle.rounds
    x = battle.b[victim]
    held = x.suppressed
    if held:                                                # an ability held back is its own again, too late to act
        x.ability, x.suppressed = held, 0
        battle.dulled.discard(victim)
    battle.status.pop(victim, None)                         # a faint clears its status
    battle.confused.pop(victim, None)
    battle.charged.discard(victim)
    battle.clawed.pop(victim, None)
    battle.helped.pop(victim, None)
    battle.lapsed.discard(victim)
    if battle.b[victim].species == 877:                     # Morpeko comes back full
        battle.b[victim].form = 0
    x = battle.b[victim]
    if x.forms and not x.transformed:                       # Minior falls back to the form it came in
        x.form, x.stats = x.born, x.stats[:1] + x.forms[x.born >= 7][1:]
    battle.focused.discard(victim)
    battle.healblock.pop(victim, None)
    fallen = 0 if held else battle.b[victim].ability
    battle.salted.pop(victim, None)
    battle.stockpile.pop(victim, None)
    battle.marks.pop(victim, None)
    _attacks.left(battle, victim)
    battle.subs.pop(victim, None)
    battle.last_move.pop(victim, None)
    battle.latest.pop(victim, None)
    for kept in (battle.charging, battle.locked, battle.chain, battle.taken, battle.used, battle.stocked):
        kept.pop(victim, None)
    for kept in (battle.acted, battle.recharging, battle.flopped, battle.releasing):
        kept.discard(victim)
    battle.stall.pop(victim, None)
    battle.cheered.pop(victim, None)
    for left in battle.spirit.values():                     # its cheers stay, no longer counted down
        left.pop(victim, None)
    battle.fired.discard(victim)
    from raidbattle import utility
    utility.restored(battle, victim)
    battle.stalling.discard(victim)
    for marks in (battle.small, battle.curled, battle.trapped, battle.roosting):
        marks.discard(victim)
    for e in battle.entries:
        if e.actor == victim:
            e.done = True                                   # its actions are marked run
    if src is not None:                                     # at a turn's end: no attacker, no 0x09
        q = queue.encode(0x49, (victim, 0, 0))
    else:
        q = queue.encode(0x49, (victim, actor, battle.calling[2] if battle.calling else battle.caller or number))
        if battle.slot(actor, number) is not None:          # no slot for an extra action's move
            q += queue.encode(0x09, (actor, battle.slot(actor, number)))
    q += queue.encode(0x37, (victim, 1, 1)) + (b"" if quiet else message(victim, 0, victim)) + queue.encode(0x94, (victim, 0))
    q += queue.encode(0x37, (victim, 8, 1)) + ruined(battle, victim)
    q += b"".join(queue.encode(c, (victim,)) for c in (0x5F, 0x62, 0x6C, 0x5D))
    q += b"".join(queue.encode(0x41, (b, victim)) for b in sorted(battle.b) if battle.hp[b])
    q += ends(battle, victim)
    q += _traits.inherited(battle, victim, fallen)
    if battle.terastal.pop(victim, None):                   # a faint ends its Terastallization
        q += queue.encode(0x80, (victim,)) + _traits.unshone(battle, victim)
    q += queue.encode(0x29, (victim,))
    if victim in PENALIZED:
        n = faint_penalty(battle)
        battle.timer_offset -= n
        q += queue.encode(0x81, (-n & 0xFFFF,))
    by = actor if src is None else src
    return q + (queue.encode(0x38, (by,)) if (by == BOSS) != (victim == BOSS) else b"")     # only from a foe


def f32(x):
    return struct.unpack("<f", struct.pack("<f", x))[0]


def faint_penalty(battle):
    """Seconds a player's faint takes off the battle timer."""
    players = [battle.b[b].level for b in battle.b if b != BOSS]
    ratio = f32(f32(f32(sum(players)) / f32(len(players))) / f32(battle.b[BOSS].level))
    return int(f32(ratio * f32(f32(battle.raid.limit) * f32(0.125))))


_never = lambda battle, b, out, inc, every: False
_aimed = lambda *types: lambda battle, b, out, inc, every: any(m["type"] in types for m in inc)
_aimed_any = lambda *types: lambda battle, b, out, inc, every: any(m["type"] in types for m in every)
_using = lambda *types: lambda battle, b, out, inc, every: any(m["type"] in types for m in out)
_contact = lambda battle, b, out, inc, every: any("contact" in m["flags"] for m in inc)
_pinch = lambda t: lambda battle, b, out, inc, every: battle.hp[b.id] * 3 <= battle.full[b.id] and \
    any(m["type"] == t for m in out)
# Showdown abilities.ts: what each ability's callbacks need before they act; with no status, weather,
# confusion, flinch or critical hit in a plain round, many never do. (battle, b, its moves, moves aimed
# at it, every move) -> whether they can act.
WHEN = {
    4: _never, 75: _never,                                          # Battle Armor, Shell Armor: no crit
    5: _never,                                                      # Sturdy: use() refuses its knockout
    8: _never, 94: _never,                                          # Sand Veil, Solar Power: weather
    12: _never, 20: _never,                                         # Oblivious, Own Tempo: attraction, confusion
    28: _never, 30: _never,                                         # Synchronize (inflict refuses), Natural Cure
    62: lambda battle, b, out, inc, every: bool(battle.status.get(b.id)),     # Guts, Marvel Scale, Quick Feet:
    63: lambda battle, b, out, inc, every: bool(battle.status.get(b.id)),     # statused (damage() and speed()
    95: lambda battle, b, out, inc, every: bool(battle.status.get(b.id)),     # refuse one statused mid-round)
    61: lambda battle, b, out, inc, every: not residual_idle(battle, b),      # Shed Skin, Hydration, Healer
    93: lambda battle, b, out, inc, every: not residual_idle(battle, b),
    131: lambda battle, b, out, inc, every: not residual_idle(battle, b),
    51: _never,                                                     # Keen Eye: use() refuses evasion stages
    80: _never, 83: _never,                                         # Steadfast, Anger Point: flinch, crit
    104: _never, 163: _never, 164: _never,                          # mold breakers: a target ability refuses
    9: _contact, 24: _contact, 27: _contact, 38: _contact, 49: _contact, 56: _contact, 124: _contact,
    160: _contact,
    10: _aimed("Electric"), 78: _aimed("Electric"), 11: _aimed("Water"), 18: _aimed("Fire"),
    85: _aimed("Fire"), 47: _aimed("Fire", "Ice"), 87: _aimed("Water", "Fire"), 157: _aimed("Grass"),
    155: _aimed("Bug", "Dark", "Ghost"), 31: _aimed_any("Electric"), 114: _aimed_any("Water"),
    277: lambda battle, b, out, inc, every: any("wind" in m["flags"] for m in inc),
    274: lambda battle, b, out, inc, every: any("wind" in m["flags"] for m in inc),
    19: lambda battle, b, out, inc, every: any(secondaries(m) for m in inc),
    125: lambda battle, b, out, inc, every: any(secondaries(m) for m in out),
    55: lambda battle, b, out, inc, every: any(m["category"] == "Physical" for m in out),
    91: lambda battle, b, out, inc, every: any(battle.stab(b.id, m["type"]) > 1 for m in out),
    101: lambda battle, b, out, inc, every: any(m["basePower"] <= 60 for m in out),
    143: lambda battle, b, out, inc, every: any("contact" in m["flags"] for m in out),
    177: _using("Flying"),
    142: lambda battle, b, out, inc, every: any("powder" in m["flags"] for m in inc),          # Overcoat
    43: lambda battle, b, out, inc, every: any("sound" in m["flags"] for m in every),         # Soundproof
    198: lambda battle, b, out, inc, every: bool(battle.fresh),                               # Stakeout
    57: lambda battle, b, out, inc, every: any(x.ability in (57, 58) for i, x in battle.b.items()
                                                if i != b.id and i != BOSS and b.id != BOSS),   # Plus, Minus: an ally's
    58: lambda battle, b, out, inc, every: any(x.ability in (57, 58) for i, x in battle.b.items()
                                                if i != b.id and i != BOSS and b.id != BOSS),
    109: None, 132: None, 140: None,                                # Unaware, Friend Guard, Telepathy: callbacks()
}


def callbacks(b, battle=None, acts=()):
    """The live callbacks of a battler's ability and held item, less those measured idle in plain rounds
    and those whose condition (WHEN) the round's moves do not meet."""
    live = set() if b.ability in IDLE_ABILITIES or b.ability == SHIELDS_DOWN or b.transformed and b.ability in (176, 248) else set(ABILITIES.get(str(b.ability), ["unknown"])) - INERT
    if b.ability in WHEN and battle is not None:
        move = lambda n: MOVES.get(n) or {"type": "", "flags": {}, "category": "", "basePower": 0}
        out = [move(n) for a, n, p in acts if a == b.id]
        inc = [move(n) for a, n, p in acts if BATTLER_AT.get(p) == b.id]
        allies = [a for a, n, p in acts if BATTLER_AT.get(p) == b.id != a and (a == BOSS) == (b.id == BOSS)]
        if b.ability == 140:                                        # Telepathy: an ally's move
            live = live if any(move(n)["category"] != "Status" for a, n, p in acts if a in allies) else set()
        elif b.ability == 109:                                      # Unaware: a stat stage in play
            ids = {a for a, n, p in acts} | {BATTLER_AT.get(p) for a, n, p in acts}
            live = live if any(any(battle.stages[i][1:5]) for i in ids if i in battle.stages) else set()
        elif b.ability == 132:                                      # Friend Guard: an ally is hit
            hit = {BATTLER_AT.get(p) for a, n, p in acts} - {b.id, None}
            live = live if any((i == BOSS) == (b.id == BOSS) for i in hit) else set()
        elif not WHEN[b.ability](battle, b, out, inc, [move(n) for a, n, p in acts]):
            live = set()
    if b.ability in (STALL, MYCELIUM_MIGHT):
        live.discard("onFractionalPriority")            # order_key and the 0x51 pass apply them
    if b.ability in (FILTER, SOLID_ROCK):
        live.discard("onSourceModifyDamage")            # Battle.damage applies them
    from raidbattle import abilities
    if b.ability in abilities.ANSWERS:                  # a raid draws no move to a Lightning Rod or a Storm Drain
        live = set()                                    # abilities.py answers a move, a status or a stat change
    if b.ability in ROUGH_SKIN | GOOEY:
        live -= {"onDamagingHit"}                       # strike() answers a contact
    if b.ability == PURIFYING_SALT:
        live -= {"onSourceModifyAtk", "onSourceModifySpA", "onSetStatus"}   # Battle.damage and inflict apply them
    if b.ability == TANGLED_FEET and b.id in getattr(battle, "confused", {}):
        live.add("onModifyAccuracy")                    # confused, it is harder to hit
    if b.ability == TOXIC_BOOST and battle is not None and battle.status.get(b.id, (0,))[0] == PSN:
        live.add("onBasePower")
    if b.ability == MYCELIUM_MIGHT and not any(a == b.id and (MOVES.get(n) or {}).get("category") == "Status"
                                               for a, n, p in acts):
        live.discard("onModifyMove")                    # it ignores abilities for its status moves only
    if b.ability == PRANKSTER:
        live.discard("onModifyPriority")
    if b.ability in PINCH or b.ability in (HUGE_POWER, PURE_POWER):
        live -= {"onModifyAtk", "onModifySpA"}             # Battle.damage applies them
    if b.ability == ADAPTABILITY:
        live.discard("onModifySTAB")                    # Battle.stab applies it
    if b.ability == RIVALRY:
        live.discard("onBasePower")                     # Battle.damage applies it
    if b.ability in (HUSTLE, COMPOUND_EYES):
        live -= {"onModifyAtk", "onSourceModifyAccuracy"}   # Battle.damage and accuracy() apply them
    if b.ability in (THICK_FAT,):
        live -= {"onSourceModifyAtk", "onSourceModifySpA"}
    if b.ability in (STRONG_JAW, RECKLESS):
        live.discard("onBasePower")
    if b.ability == TINTED_LENS:
        live.discard("onModifyDamage")
    if b.ability in (SERENE_GRACE, STENCH, SKILL_LINK):
        live.discard("onModifyMove")
    if b.ability == SHIELD_DUST:
        live.discard("onModifySecondaries")
    if b.ability == ROCK_HEAD:
        live.discard("onDamage")                        # use() leaves out the recoil
    if b.ability in ITEM_ABILITIES and battle is not None and not any(x.item for x in battle.b.values()):
        live = set()                                    # no item anywhere: nothing to eat, steal or pass
    if b.ability in CONTACT_STATUS or b.ability in (RATTLED, SAND_SPIT):
        live.discard("onDamagingHit")                   # use() draws it
    if b.ability == POISON_TOUCH:
        live.discard("onSourceDamagingHit")
    if b.ability in _traits.APPLIED:
        live = set()
    from raidbattle import items
    if b.item and b.item not in IDLE_ITEMS and b.item not in items.APPLIED:
        item = set(ITEMS.get(str(b.item), ())) - {"onEat", "onPlate"}   # the plate gives Arceus its type (battlers.py)
        if str(b.item) in TYPE_BOOSTS:
            item.discard("onBasePower")                     # Battle.damage applies it
        live |= item - INERT | item & {"onUpdate"}       # a berry eats on its update
    return live


class Entry:
    """A row of the round's action list: a commanded move, a raid action, the stat reset an extra action
    leaves, or the move an extra action uses (pokeldn docs/sv_raid.md, The boss's actions)."""
    MOVE, RAID, RESET, RAID_MOVE, TERA, CHEER = "move", "raid", "reset", "raid move", "tera", "cheer"

    def __init__(self, actor, kind, move=0, position=0, sub=0, value=0):
        self.actor, self.kind, self.move, self.position, self.sub, self.value = actor, kind, move, position, sub, value
        self.done = self.again = False

    def moving(self):
        return self.kind in (Entry.MOVE, Entry.RAID_MOVE)


def order_key(battle, e):
    """The action's order key: its class (4 a raid action or a cheer, 3 a reset or a Terastallization, 1 a move), the move's priority, the
    battler's 0x51 value this round (0 for Stall; 1 in the round's first sort, before the 0x51 pass sets it),
    then Speed in 13 bits, so 10000 - Speed wraps for a Speed under 1809 in Trick Room (pokeldn
    docs/sv_raid.md, Speed ties)."""
    if e.moving():
        if not battle.hp[e.actor]:                          # fallen: its own Speed, no stage nor status left
            return 1, priority(battle, e.actor, e.move), min(1, battle.paced.get(e.actor, 1)), (TRICK_ROOM_TOP - battle.b[e.actor].speed if battle.trick_left else battle.b[e.actor].speed) & 0x1FFF, True
        if e.again:                                         # Instruct's: ahead of every other
            return 1, 99, 1, 0, False
        return 1, priority(battle, e.actor, e.move), battle.paced.get(e.actor, 1), battle.speed(e.actor) & 0x1FFF, True
    return 4 if e.kind in (Entry.RAID, Entry.CHEER) else 3, 0, battle.paced.get(e.actor, 1), battle.speed(e.actor) & 0x1FFF, True


def priority(battle, actor, number):
    """A move's priority bracket: Prankster raises a status move's by 1."""
    move = MOVES.get(number) or {}
    prio = move.get("priority", 0)
    a = battle.b[actor].ability
    if a == 205 and (move.get("drain") or "heal" in (move.get("flags") or ())):
        return prio + 3                                     # Triage
    if a == 177 and move.get("type") == "Flying" and battle.hp[actor] == battle.full[actor]:
        return prio + 1                                     # Gale Wings
    if move.get("name") == "Grassy Glide" and battle.terrain == "Grassy" and battle.grounded(actor):
        return prio + 1
    return prio + 1 if a == PRANKSTER and move.get("category") == "Status" else prio


def paced(battle, actor, number):
    """The 0x51 value: 0 for Stall, and for Mycelium Might's status moves (last in their bracket)."""
    if battle.b[actor].ability == STALL or battle.b[actor].item in (279, 316) and 5 not in battle.rooms:       # Lagging Tail, Full Incense
        return 0
    return int(not (battle.b[actor].ability == MYCELIUM_MIGHT and (MOVES.get(number) or {}).get("category") == "Status"))


def sort(battle, entries):
    """One sort of the action list: each move's key computed in list order (a handler move's 0x5a and 0x5b),
    then the exchange sort with its tie draws."""
    q = b"".join(handler(battle, (e.actor, e.move), 0) for e in entries if e.moving())
    entries[:] = speed_order(battle, entries, lambda e: order_key(battle, e))
    return q


def run_actions(battle, entries):
    """The round's actions in order: the round start's 0x51 by battler id and three sorts (the first's
    order in the 0x51 pass), then the first action not yet run, again and again, re-sorted after each
    (pokeldn docs/sv_raid.md, Speed ties). After each, the boss's HP triggers (raid_turn)."""
    battle.moved, battle.passed = set(), set()
    battle.flinched = set()
    battle.hurried, battle.said = None, []
    battle.hurt, battle.hit, battle.lowered, battle.raised, battle.taken = set(), set(), set(), set(), {}
    battle.releasing, battle.free = set(), {b for b in battle.b if b in battle.locked or b in battle.charging}
    battle.guarding = {}
    battle.paces = {}
    battle.keyless = battle.scorching & {e.actor for e in entries if e.move == 908}       # Burning Bulwark once more: none
    battle.paced = {}                                       # each round's first sort: 1 for every move
    battle.entries = entries
    battle.raid.pending = []
    q = queue.encode(0xB5, (0,))
    q += b"".join(_attacks.recharged(battle, b) + queue.encode(0x51, (b, 1)) for b in sorted({e.actor for e in entries}))
    q += unanswered(battle, entries)
    q += sort(battle, entries)
    from raidbattle import abilities, items
    for e in entries:
        if e.kind == Entry.MOVE:
            battle.paced[e.actor] = paced(battle, e.actor, e.move)
            if battle.b[e.actor].ability == 259 and (MOVES.get(e.move) or {}).get("category") != "Status" and battle.rng.chance(30):
                battle.paced[e.actor] = 2                   # Quick Draw: first in its bracket, message 476 naming the ability
                q += abilities.activation(e.actor, message(e.actor, 476, e.actor, 259))
            shown, first = items.quick(battle, e.actor)
            if first:
                battle.paced[e.actor] = 2
            q += shown + queue.encode(0x51, (e.actor, battle.paced[e.actor]))
    q += sort(battle, entries) + sort(battle, entries)
    battle.interrupted, battle.readied = set(), {}
    while True:
        e = battle.instructed or next((e for e in entries if not e.done), None)
        battle.instructed = None
        if e is None:
            break
        e.done = True
        if not battle.hp[e.actor]:                          # a fainted battler's action does nothing, but the rest is sorted again
            if not all(x.done for x in entries):
                q += sort(battle, entries)
            continue
        battle.before = before = {i: list(n) for i, n in battle.stages.items()}
        battle.running = sum(x.done for x in entries)       # its rank: a second try meets the same one
        q += run(battle, e, entries) if battle.running not in battle.refused else lenient.unbuilt(battle, e)
        battle.running = None
        q += lenient.soft(battle, _traits.relieved)
        if battle.hp[BOSS]:
            q += lenient.soft(battle, _traits.opportunism, before) + lenient.soft(battle, items.settle, before, e.actor)
        if not battle.hp[BOSS]:
            break                                           # the boss is down: nobody else moves
        if battle.instructed:
            entries.append(battle.instructed)
        asked = {x.actor for x in entries if x.kind == Entry.TERA}
        if raid_turn(battle, entries):                      # beside raid actions, an unmet Terastallization is asked for again
            entries += [Entry(b, Entry.TERA) for b in sorted(asked)]
        if all(e.done for e in entries):
            break
        q += sort(battle, entries)
    battle.readied = {}
    battle.echo = [min(4, battle.echo[0] + 1) if battle.echo[1] else 0, False]
    return q


GRAVITY_BANS = frozenset({"Splash", "Magnet Rise", "Supercell Slam", "Fly", "Bounce", "High Jump Kick", "Flying Press"})


def held_back(battle, actor, number):
    """A move Taunt, Disable or Gravity stops as it starts: message 190, 198 or 347 with the move, 0x52 (A, 0), the
    boss's 0x1d, 0x5b twice, 0x1e."""
    move, marks = MOVES.get(number) or {}, battle.marks[actor]
    if move:
        move = _traits.recast(battle, actor, move)
    if 24 in marks and "sound" in move.get("flags", ()):    # Throat Chop, ahead of Taunt
        text = 436
    elif 11 in marks and move.get("category") == "Status":
        text = 190
    elif 13 in marks and marks[13][2] == number:
        text = 198
    elif 2 in battle.rooms and move.get("name") in GRAVITY_BANS:
        text = 347
    elif actor in battle.healblock and "heal" in move.get("flags", ()):
        text = 286
    else:
        return b""
    raise_ = message(actor, text, actor, *((number,) if text != 436 else ()))
    raise_ += queue.encode(0x52, (actor, 0))
    if actor == BOSS:
        position = next(e.position for e in battle.entries if e.actor == actor and e.move == number)
        raise_ += queue.encode(0x1D, (actor, position, TYPES.index(move["type"]), 0, 0, number, number))
    return raise_ + queue.encode(0x5B, (actor, number)) * 2 + queue.encode(0x1E, (actor, 0))


def let_down(battle, e, pre, why):
    """A stopped move ends its user's run of protections: 0x35 (A, 3, 0) before the 0x52 for a protection (after it, for a
    flinch), after it for a player's other move; a protection that would start a run opens it first."""
    name = (MOVES.get(e.move) or {}).get("name")
    if name == "Ally Switch":                               # its own count, first opened then closed
        mark, out = queue.encode(0x35, (e.actor, 5, 0)), queue.decode(pre)
        at = max((i for i, (c, a) in enumerate(out) if c == 0x52), default=len(out))
        parts = [queue.encode(c, a) for c, a in out]
        return mark * (e.actor not in battle.switching) + b"".join(parts[:at]) + mark + b"".join(parts[at:])
    guard = name in _lasting.SHIELDS
    if not battle.hp[e.actor]:                              # it knocked itself out
        return pre
    if e.actor == BOSS and name in ("Wide Guard", "Quick Guard"):       # nothing shown
        battle.stalling.add(BOSS)
        return pre
    if not guard and e.actor == BOSS:
        battle.stalling.discard(BOSS)
        return pre
    if not guard and not battle.stall[e.actor]:
        return pre
    mark, out = queue.encode(0x35, (e.actor, 3, 0)), queue.decode(pre)
    at = max((i for i, (c, a) in enumerate(out) if c == 0x52 and tuple(a) == (e.actor, 0)), default=len(out))
    at += (why == "flinch" or not guard) and at < len(out)
    parts = [queue.encode(c, a) for c, a in out]
    head = mark if guard and e.actor not in battle.stalling else b""
    battle.stall[e.actor] = 0
    if guard and e.actor == BOSS:                           # a stop leaves a player's mark as it was
        battle.stalling.add(e.actor)
    return head + b"".join(parts[:at]) + mark + b"".join(parts[at:])


def unanswered(battle, entries):
    """After the shield breaks, the boss's next move against each player's client slot is dropped: its
    actions are marked run and 0x85 (6, slot) shows it."""
    from raidbattle.battlers import SLOT
    q = b""
    for e in entries:
        if e.actor == BOSS and e.kind == Entry.MOVE and not e.done:
            cls = SLOT.get(BATTLER_AT.get(e.position), 0)
            if cls in battle.raid.stunned:
                battle.raid.stunned.discard(cls)
                for x in entries:
                    if x.actor == BOSS:
                        x.done = True
                q += queue.encode(0x85, (6, cls))
    return q


def _shown(used, command=0xC9):
    """Where a move's 0xc9 (or another command) starts in its queue."""
    at = 0
    for c, args in queue.decode(used):
        if c == command:
            return at
        at += len(queue.encode_group(c, args) if isinstance(args, bytes) else queue.encode(c, args))
    return 0


def run(battle, e, entries):
    """-> the queue for one action of the list; the round's first move first computes every move's key
    again (a handler move's 0x5a and 0x5b)."""
    from raidbattle import lasting
    if e.kind == Entry.CHEER:
        from raidbattle import cheers
        battle.passed.add(e.actor)
        return cheers.cheer(battle, e.actor, e.value) if e.value else b""
    q, sharp = b"", e.actor in battle.sharp
    if e.moving() and not battle.moved:
        for x in (x for x in entries if x.moving()):        # Focus Punch and kin show themselves inside their key's pair
            out = handler(battle, (x.actor, x.move), 0)
            shown = _attacks.readied(battle, x)
            pair = len(queue.encode(0x5B, (0, 0))) if shown and out else 0
            q += (out[:-pair] if pair else out) + shown + (out[-pair:] if pair else b"")
    held = battle.marks[e.actor].get(23) if e.kind == Entry.MOVE else None
    dry = False
    if held and held[2] != e.move and e.move != 165 and e.actor != BOSS and held[2] in battle.b[e.actor].moves and \
            not battle.b[e.actor].pp[battle.b[e.actor].moves.index(held[2])]:
        held, dry = None, 0 not in [p for m, p in zip(battle.b[e.actor].moves, battle.b[e.actor].pp) if m == e.move]    # Encore's
        # move is out of PP: the one asked for only fails
    if held and held[2] != e.move and e.move != 165:        # Encore: its move again, in place of the one asked for
        battle.paces[e.actor] = e.move                      # its key keeps the priority of the move asked for
        e.move = held[2]
        where = MOVES[e.move]["target"]
        if where in ("allAdjacent", "allAdjacentFoes"):
            e.position = 10
        elif where in ("self", "adjacentAllyOrSelf"):
            e.position = POSITION[e.actor]
        elif where in ("allySide", "foeSide", "all", "allyTeam", "allies"):
            e.position = 10
        elif where == "adjacentAlly" and e.actor != BOSS:   # drawn among those standing around the ring, itself last
            ring = [(POSITION[e.actor] + n) % 4 for n in (1, 2, 3, 4)]
            ring = [p for p in ring if battle.hp[BATTLER_AT[p]]]
            e.position = ring[battle.rng.below(len(ring))]
        elif where in ("normal", "any", "randomNormal") and e.actor != BOSS:
            e.position = POSITION[BOSS]
    if e.moving():
        battle.moved.add(e.actor)
        battle.stalled.discard(e.actor)
    if e.again:                                             # Instruct: message 444 before the move it asks for
        q += message(e.actor, 444, next((x.actor for x in entries if (MOVES.get(x.move) or {}).get("name") == "Instruct"), BOSS), e.actor)
    if e.kind == Entry.MOVE:
        battle.positions[e.actor] = e.position
        q += _attacks.freed(battle, e.actor) + handler(battle, (e.actor, e.move), 0x72000, last=False)
        battle.keyless.discard(e.actor)
        x = battle.b[e.actor]
        gap = e.actor != BOSS and e.move in x.moves and 0 in x.moves[:x.moves.index(e.move)]    # after an empty slot: no PP
        empty = gap or dry or e.actor != BOSS and e.actor not in battle.free and e.move in x.moves and not x.pp[x.moves.index(e.move)]
        past = e.actor != BOSS and (MOVES.get(e.move) or {}).get("isNonstandard") in ("Past", "LGPE")
        from raidbattle import attacks
        pre, goes, why = before_move(battle, e, dead=empty or past or attacks.bound(battle, e.actor, e.move))
        if goes and (MOVES.get(e.move) or {}).get("name") == "Focus Punch" and e.actor in battle.interrupted:
            q += pre + message(e.actor, 123, e.actor) + queue.encode(0x52, (e.actor, 0))    # it lost its focus
            if e.actor == BOSS:
                q += queue.encode(0x1D, (e.actor, e.position, TYPES.index("Fighting"), 0, 0, e.move, e.move))
            return q + queue.encode(0x5B, (e.actor, e.move)) * 2 + queue.encode(0x1E, (e.actor, 0))
        if goes and attacks.held(battle, e.actor, e.move):
            return q + pre + attacks.stuck(battle, e.actor, e.move, e.position)
        if goes and past and not empty:                                   # message 567, no 0x1d
            mark = queue.encode(0x35, (e.actor, 3, 0)) if e.move in PAST_SHIELDS else b""
            if mark:
                battle.stall[e.actor] = 0
                battle.stalled.add(e.actor)
            head = mark if e.actor not in battle.stalling else b""
            q += pre + head + queue.encode(0xCA, (e.actor, 567, e.actor, END) + (0,) * 6) + mark + queue.encode(0x52, (e.actor, 0))
            if battle.charging.pop(e.actor, None):          # it was in the first turn of another
                q += queue.encode(0x15, (e.actor, 27)) + queue.encode(0x1F, (e.actor, 4)) + queue.encode(0x8C, (e.actor, 0))
            return q + queue.encode(0x5B, (e.actor, e.move)) * 2 + queue.encode(0x1E, (e.actor, 0))
        if goes and e.actor != BOSS and e.actor not in battle.free and (gap or dry or no_pp(battle, e)):
            if (MOVES.get(e.move) or {}).get("name") == "Chilly Reception":
                pre += message(e.actor, 1030, e.actor)
            if (MOVES.get(e.move) or {}).get("name") in lasting.SHIELDS and e.actor not in battle.stalling:
                pre = queue.encode(0x35, (e.actor, 3, 0)) + pre             # it opens a run before it fails
            q += pre + queue.encode(0xC9, (e.actor, 0, e.move, 10, 1))
            q += queue.encode(0xCA, (e.actor, 567 if dry else 578, e.actor, END) + (0,) * 6)
            if (MOVES.get(e.move) or {}).get("name") in lasting.SHIELDS:
                battle.stall[e.actor] = 0
                q += queue.encode(0x35, (e.actor, 3, 0))
            q += queue.encode(0x52, (e.actor, 0))
            if battle.stall[e.actor]:                       # it ends a run of protections
                battle.stall[e.actor] = 0
                q += queue.encode(0x35, (e.actor, 3, 0))
            q += discharged(battle, e.actor, _traits.recast(battle, e.actor, MOVES[e.move]))
            if (MOVES.get(e.move) or {}).get("name") == "Struggle":
                q += queue.encode(0x1D, (e.actor, e.position, TYPES.index("???"), 0, 0, e.move, e.move))
            return q + queue.encode(0x5B, (e.actor, e.move)) * 2 + queue.encode(0x1E, (e.actor, 0))
        if not goes:
            battle.latest[e.actor] = e.move                 # Sketch sees a stopped move too
            battle.flopped.add(e.actor)                     # stopped is failed, for Stomping Tantrum
            pre = let_down(battle, e, pre, why)
        if not goes:
            battle.switching.discard(e.actor)
        if why == "held back":
            return q + pre
        if not goes:
            tail = queue.encode(0x5B, (e.actor, e.move)) * 2 + queue.encode(0x1E, (e.actor, 0))
            if e.move in MOVES:                             # stopped or not, an Electric move ends Charge
                tail = discharged(battle, e.actor, _traits.recast(battle, e.actor, MOVES[e.move])) + tail
            lock = battle.locked.get(e.actor)
            raging = lock and MOVES[lock[0]]["name"] in _attacks.FRENZIED and battle.status.get(e.actor, (0,))[0] == SLP
            wild = lock and MOVES[lock[0]]["name"] in (*_attacks.FRENZIED, "Uproar") and not raging
            if why in ("status", "confusion", "attract") and e.actor == BOSS and not raging or wild:       # else only the boss's shows 0x1d
                tail = queue.encode(0x1D, (e.actor, e.position, shown_type(battle, e.actor, e.move, e.position), 0, 0, e.move, e.move)) + \
                    _attacks.given_up(battle, e.actor) + tail
            return q + pre + tail
        charged, battle.moving = e.actor in battle.charging, e.move
        hit = next((x.actor for x in entries if x.actor != BOSS and x.kind == Entry.MOVE), None) if e.actor == BOSS and \
            (MOVES.get(e.move) or {}).get("target") == "randomNormal" else None
        used = use(battle, e.actor, e.move, POSITION[hit] if hit else e.position)
        if hit and POSITION[hit] != e.position:             # aimed at one player, it hits the one whose round it is
            used = announced(used, e, e.position)
        used = attacks.surfaced(battle, e.actor, charged, used)
        opens = queue.encode(0x35, (e.actor, 3, 0))
        if pre and used.startswith(opens):                  # a protection opens its run before the end of a confusion
            pre, used = opens + pre, used[len(opens):]
        rolled = (MOVES.get(e.move) or {}).get("name") == "Rollout" and e.actor in battle.free and e.actor not in battle.locked
        if (charged or rolled) and e.actor != BOSS:         # a player that was charging, or ended its Rollout, shows no 0x1d
            used = b"".join(queue.encode(c, args) for c, args in queue.decode(used) if (c, tuple(args[:1])) != (0x1D, (e.actor,)))
        attacks.done(battle, e.actor, e.move, used)
        from raidbattle import items
        if sharp:                                           # a Micle Berry's mark leaves as the move shows
            battle.sharp.discard(e.actor)
            at = 0
            for c, args in queue.decode(used):
                at += len(queue.encode(c, args) if not isinstance(args, (bytes, bytearray)) else queue.encode_group(c, args))
                if c == 0xC9:
                    used = used[:at] + queue.encode(0x15, (e.actor, 35)) + used[at:]
                    break
        lock = items.choice(battle, e.actor, e.move, battle.flung)
        battle.flung = 0
        at = _shown(used) if lock else 0
        if lock:                                            # a caller of another move pays its PP first
            rows = [c for c, _ in queue.decode(used)]
            if 0x07 in rows and 0x8B in rows and rows.index(0xC9) < rows.index(0x8B) < rows.index(0x07):
                at = _shown(used, 0x07) + len(queue.encode(0x07, (0, 0)))
        used = used[:at] + lock + used[at:] if lock else used
        berry = items.refilled(battle, e.actor, e.move)
        if berry:                                           # before the move's closing 0x5b pair
            end = b"".join(queue.encode(c, a) for c, a in queue.decode(used)[-3:])
            used = used[:-len(end)] + berry + end
        battle.last_move[e.actor] = battle.latest[e.actor] = e.move
        (battle.switching.add if e.move == 502 else battle.switching.discard)(e.actor)
        battle.newest, battle.called = battle.called or e.move, 0
        battle.said.append((MOVES.get(e.move) or {}).get("name"))
        (battle.stalling.add if e.actor in battle.stalled else battle.stalling.discard)(e.actor)
        return q + pre + used
    if e.kind == Entry.RAID:
        return raid_action(battle, e, entries)
    if e.kind == Entry.RESET:
        return reset(battle, e.value)
    if e.kind == Entry.TERA:
        return terastallize(battle, e.actor)
    pre, goes, why = before_move(battle, e)                 # its confusion and paralysis, as a commanded move's
    used = handler(battle, (e.actor, e.move), 0x72000, last=False) + pre
    if goes and (_attacks.choosy(battle, e.actor, e.move) or _attacks.bound(battle, e.actor, e.move)):
        used += _attacks.stuck(battle, e.actor, e.move, e.position)
    elif why == "held back":                                # Taunt and kin: `pre` holds all of it
        pass
    elif goes:
        battle.scripted = True
        try:
            shown = use(battle, e.actor, e.move, e.position)
        finally:
            battle.scripted = False
        if battle.announced is not None and (MOVES.get(e.move) or {}).get("target") == "randomNormal":
            shown = announced(shown, e, battle.announced)
        battle.announced = None
        used += shown
        _attacks.done(battle, e.actor, e.move, shown)       # it counts as the boss's last move
        battle.last_move[e.actor] = battle.newest = e.move
    else:                                                   # stopped: the move's end with no hit
        used += queue.encode(0x1D, (e.actor, e.position, shown_type(battle, e.actor, e.move, e.position), 0, 0, e.move, e.move))
        used += queue.encode(0x5B, (e.actor, e.move)) * 2 + queue.encode(0x1E, (e.actor, 0))
    end = queue.encode(0x1E, (e.actor, 0))
    return q + queue.encode(0xC1, (9, 0)) + used[:-len(end)] + queue.encode(0xC1, (9, 1)) + end


def announced(shown, e, position):
    """`shown` with the 0xc9 and the 0x1d of the raid move `e` at `position`: the player drawn, not the one it hits."""
    for c, args in queue.decode(shown):
        at = {0xC9: 3, 0x1D: 1}.get(c)
        if at and args[0] == e.actor and e.move in args[2:]:
            shown = shown.replace(queue.encode(c, args), queue.encode(c, (*args[:at], position, *args[at + 1:])), 1)
    return shown


def terastallize(battle, b):
    """A player's Terastallization, before every move: nothing unless its Tera Orb is full, once a battle, a
    faint or not. The orb stays full."""
    if battle.orb[b] < ORB_CHARGE or b in battle.shone:
        return b""
    battle.terastal[b] = battle.tera_types[b]
    battle.shone.add(b)
    shape, entry = _traits.shone(battle, b)
    return shape + queue.encode(0x20, (b, 23)) + queue.encode(0x7F, (b,)) + queue.encode(0xBC, (b,)) + entry


def raid_turn(battle, entries):
    """After an action, while the boss stands: an empty list of waiting raid actions is filled from the HP
    triggers; without a shield among them they join this round's actions."""
    r = battle.raid
    if r.pending or not battle.hp[BOSS]:
        return
    r.pending = r.triggers(battle)
    moves = [(k, v) for k, v in r.pending if k == raid.EXTRA and r.extras[v][0] == raid.MOVE]
    if moves and battle.status.get(BOSS, (0,))[0] in (FRZ, SLP):      # a frozen or sleeping boss holds its move actions back
        r.pending = [x for x in r.pending if x not in moves]
    if r.pending and all(k != raid.SHIELD for k, v in r.pending):
        entries += [Entry(BOSS, Entry.RAID, sub=k, value=v) for k, v in r.pending]
        return True


def raid_action(battle, e, entries):
    """A raid action: 0x85 (kind, x) and 0xc1 (kind, y), then its effect; an extra action that already ran
    shows nothing."""
    r = battle.raid
    if not r.run(battle, e.sub, e.value):
        return b""
    if e.sub == raid.EXTRA:
        action, _timing, _value, move = r.extras[e.value]
        q = queue.encode(0x85, (raid.EXTRA, e.value)) + queue.encode(0xC1, (raid.EXTRA, action))
        if action == raid.DRAIN_ORB:                        # each standing player with a charge: 0x76 (2, slot)
            from raidbattle.battlers import SLOT
            for b in sorted(SLOT, key=SLOT.get):
                if b != BOSS and battle.hp[b] and battle.orb[b] and b not in battle.terastal:
                    battle.orb[b] -= 1
                    q += queue.encode(0x76, (BOSS, SLOT[b]))
            return q
        if action in (raid.RESET_BOSS, raid.RESET_PLAYERS):
            entries.append(Entry(BOSS, Entry.RESET, value=action))
        elif action == raid.MOVE:
            entries.append(Entry(BOSS, Entry.RAID_MOVE, move=move, position=raid_target(battle, move, entries)))
        else:
            raise Unsupported(f"raid action {action}")
        return q
    x = 0 if e.sub == raid.LOW_TIME else e.value
    q = queue.encode(0x85, (e.sub, x)) + queue.encode(0xC1, (e.sub, x))
    if e.sub == raid.SHIELD and battle.status.get(BOSS):
        del battle.status[BOSS]                             # the shield cures the boss's status
        q += queue.encode(0x14, (BOSS,)) + queue.encode(0x90, (BOSS, 0))
    if e.sub == raid.SHIELD and battle.confused.pop(BOSS, None):
        q += queue.encode(0x15, (BOSS, 6))                  # and its confusion
    return q


def reset(battle, action):
    """An extra action's reset: the boss's stat changes (0x0f, then 0xc2 (3, 2, 2)), or the standing
    players' stat changes (0x10 each) and abilities (condition 16 by 0x13 (b, 16, 0, b << 26 | 12, 2) for each
    whose ability can be suppressed), then 0xc2 (60, 2, 0)."""
    if action == raid.RESET_BOSS:                           # its other effects (Leech Seed, Taunt, a trap) stay
        battle.stages[BOSS] = [max(0, n) for n in battle.stages[BOSS]]      # its lowered stats only
        battle.before[BOSS] = [max(0, n) for n in battle.before[BOSS]]      # not a raise an Opportunist would copy
        q = queue.encode(0x0F, (BOSS,))
        if battle.status.pop(BOSS, None):
            q += queue.encode(0x14, (BOSS,)) + queue.encode(0x90, (BOSS, 0))   # its status cured too
        if battle.confused.pop(BOSS, None):
            q += queue.encode(0x15, (BOSS, 6))
        return q + queue.encode(0xC2, (3, 2, 2))
    standing = [b for b in sorted(battle.b) if b != BOSS and battle.hp[b]]
    reached = [b for b in standing if battle.b[b].own not in CANT_SUPPRESS and not battle.b[b].suppressed]
    suppressed = [b for b in reached if battle.b[b].item != 1881]           # an Ability Shield holds
    for b in standing:
        battle.stages[b] = [min(0, n) for n in battle.stages[b]]            # the raised stats only
    battle.dulled |= set(suppressed)                        # until the turn's end
    for b in suppressed:
        battle.b[b].suppressed, battle.b[b].ability = battle.b[b].own, 0
    q = b"".join(queue.encode(0x10, (b,)) for b in standing)
    q += b"".join(queue.encode(0x13, (b, 16, 0, b << 26 | 12, 2)) if b in suppressed else message(b, 1015, b, 1881) for b in reached)
    from raidbattle import cheers
    return q + cheers.silenced(battle) + queue.encode(0xC2, (60, 2, 0))


def raid_target(battle, number, entries=()):
    """The position an extra action's move aims at: none (10) for a field move, the boss (4) for its own,
    else a standing player drawn by below(n) over them in position order. A move with a random target announces the
    one drawn (`battle.announced`) and hits the player whose round it is."""
    move = MOVES.get(number) or {}
    target = move.get("target")
    if target in ("all", "allySide", "foeSide", "allies"):
        return 10
    if target in ("self", "adjacentAllyOrSelf") or move.get("name") == "Curse" and "Ghost" not in battle.defending(BOSS):
        return POSITION[BOSS]
    if target in ("allAdjacentFoes", "allAdjacent"):
        return 10                                           # every standing player (spread)
    if target not in ("normal", "any", "randomNormal"):
        raise Unsupported(f"an extra action's move aimed at {target}")
    standing = [b for b in sorted(POSITION, key=POSITION.get) if b != BOSS and battle.hp[b]]
    if not standing:
        raise Unsupported("an extra action's move with no player standing")
    drawn = standing[battle.rng.below(len(standing))]
    if target == "randomNormal":
        battle.announced = POSITION[drawn]
        drawn = next((e.actor for e in entries if e.actor != BOSS), drawn)      # even fallen: "But it failed!"
    return POSITION[drawn]


def standing(battle):
    """The battlers still standing, in id order: what the round end's speed sorts take (0x1144704)."""
    return [b for b in sorted(battle.b) if battle.hp[b]]


def round_end(battle, entries, acted, won, counted):
    """The round's end: three battler sorts (eight at a turn's end), 0xb2, 0x37 per action, the turn
    counter 0x75 when a player acted, the turn's end every fourth such round, 0xc5, 0x43 in the second
    sort's order, 0x23 for each battler revived since the last round then each that acted, 0x2d."""
    n = (battle.turns + 1) % TURN if counted else None
    # a round ends with three battler sorts, the second the 0x43 order; a turn's end with eight, the
    # fourth its residual order, the fifth inside turn_end, the seventh, after the turn's end, the 0x43
    # order (a Speed Boost there already counts)
    if won:                                                 # the battle is over: two
        ends = [speed_order(battle, standing(battle), battle.speed) for _ in range(2)]
    else:
        ends = [speed_order(battle, standing(battle), battle.speed)]
        started = b""                                       # a Slow Start's end, a Shields Down change: before the 0x43 order's sort

        def shifts():
            q = _traits.slow(battle, {e.actor for e in entries})
            for b in sorted(battle.b):
                shown = _traits.shields(battle, b)
                if shown:                                   # its Speed changed: the ability's holders are sorted again
                    speed_order(battle, [x for x in standing(battle) if battle.b[x].ability == SHIELDS_DOWN], battle.speed)
                q += shown
            return q

        if n != 0:
            started = shifts()
            ends += [speed_order(battle, standing(battle), battle.speed) for _ in range(2)]
    q = b""
    battle.flopped &= {e.actor for e in entries}            # Stomping Tantrum remembers one round
    if not won:
        q += queue.encode(0xB2, (0,))
        if battle.hurried:                                  # After You: its target went ahead of the others
            entries = sorted(entries, key=lambda e: e.actor != battle.hurried)
        q += b"".join(queue.encode(0x37, (e.actor, 7, 1)) for e in entries)
        if counted:
            q += queue.encode(0x75, (3, n))
        if n == 0:
            battle.closing = None
            shown, early = turn_end(battle, ends)           # the second to fourth sorts are in there, each after its falls
            q += shown
            if not early:
                ends.append(battle.closing or speed_order(battle, standing(battle), battle.speed))
            if early:
                ends += [ends[2]] * 3
            elif not battle.hp[BOSS]:                       # its fall leaves out the next sort: the one after it is shown
                ends += [speed_order(battle, standing(battle), battle.speed)] * 2
            if not early:
                short = any(k == raid.SHIELD for k, _ in battle.raid.pending)
                ends += [None if short else speed_order(battle, standing(battle), battle.speed)]
                started = shifts()
                ends += [speed_order(battle, standing(battle), battle.speed) for _ in range(2)]
        cut = n == 0 and any(k == raid.SHIELD for k, _ in battle.raid.pending)        # a shield on its way: no Hunger Switch
        q += started + (b"" if cut else _traits.hungry(battle, sorted({e.actor for e in entries}))) + queue.encode(0xC5, (1,))
    q += b"".join(queue.encode(0x43, (b,)) for b in ends[0 if won else 1 if n != 0 else 5] if battle.hp[b])
    acted = battle.listed + [b for b in acted if b not in battle.listed]
    battle.listed = []
    if n:
        for e in entries:
            battle.clawed.pop(e.actor, None)
    elif n == 0 and not any(k == raid.SHIELD for k, _ in battle.raid.pending):
        battle.clawed.clear()                               # a turn's end a shield cuts short leaves them
    q += b"".join(queue.encode(0x23, (b,)) for b in acted)
    q += queue.encode(0x2D, (0,))
    if counted:
        battle.turns += 1
    battle.rounds += 1
    return q


COMMAND = 0xE8                                              # a type-6 message with its header


def build(battle, slot, command):
    """-> (the round body for `slot`'s command, whether it wins)."""
    if len(command) != COMMAND:                             # a menu closed by a shield answers with a header alone: no action
        command = bytes(command[:0x20]) + bytes(COMMAND - 0x20)
    acts = actions(command)
    if battle.terrain and not battle.lenient:
        terrain_check(battle, acts)
    rest = others(command)
    doing = {a[0] for a in (*acts, *rest)}
    battle.fresh -= battle.settling
    battle.settling = doing
    battle.worked |= {a[0] for a in acts}
    battle.idle = (battle.idle | {a[0] for a in rest}) - battle.worked      # its first move counts as a turn in, a cheer does not
    involved = {a[0] for a in acts} | {BATTLER_AT[a[2]] for a in acts if a[2] in BATTLER_AT}
    for b in battle.b.values() if not battle.lenient else ():
        live = callbacks(b, battle, acts)
        if b.id not in involved:
            live = {k for k in live if k == "onResidual" or k.startswith("onAny")}
        if live:
            raise Unsupported(f"battler {b.id}'s ability {b.ability} or item {b.item}: {sorted(live)[0]}")
    entries, asked = [], terastallizing(command)
    for a, n, p in acts:
        entries.append(Entry(a, Entry.MOVE, move=n, position=p))
    entries = [Entry(a, Entry.CHEER, value=n) for a, n in rest] + entries + [Entry(a, Entry.TERA) for a in asked]
    q = run_actions(battle, entries)
    won = not battle.hp[BOSS]
    acted = range(1, 6) if battle.rounds == 0 else sorted(doing)
    q += round_end(battle, entries, acted, won, bool(entries))
    body = action_block(slot, command) + struct.pack("<I", len(q)) + q
    return body + bytes(BODY - len(body)), won


def raid_round(battle, words):
    """-> (the body of a raid action round for the queued actions `words` [(kind, value)], whether it wins):
    the actions in slot 1's block (pokeldn docs/sv_raid.md, The boss's actions)."""
    entries = [Entry(BOSS, Entry.RAID, sub=k, value=v) for k, v in words]
    block = bytearray(0x238)
    for i, (k, v) in enumerate(words):
        struct.pack_into("<QI", block, BLOCK + ACTION * i, raid.word(k, v), BOSS)
    block[COUNTS + 1] = len(words)
    q = run_actions(battle, entries)
    won = not battle.hp[BOSS]
    q += round_end(battle, entries, [BOSS], won, False)
    body = bytes(block) + struct.pack("<I", len(q)) + q
    return body + bytes(BODY - len(body)), won


WEATHER_TURNS = 5


def terrain_check(battle, acts):
    """Refuses what a terrain changes and nothing here builds: Grassy Terrain's heal, Psychic Terrain
    stopping a priority move."""
    if any(x.ability in TERRAIN_READERS or x.item in TERRAIN_ITEMS for x in battle.b.values()):
        raise Unsupported("an ability or item reads the terrain")


TURN = 4                    # a turn ends every fourth command round
# the end-of-turn residual kinds, in the order 0x19 runs them
RESIDUALS = (36, 21, 18, 5, 4, 9, 10, 8, 46, 43, 48, 11, 12, 23, 13, 31, 33, 15, 19, 29, 30, 38, 37, 39, 40, 41,
             24, 45, 14, 20, 1, 2, 3, 7, 6, 16, 17, 22, 25, 26, 27, 28, 32, 34, 35)
LEFTOVERS = 234
LIFE_ORB = 270
UNNERVE_ID = 127
MOODY = 141                 # idle in a round, acts at a turn's end
SPEED_BOOST = 3


def turn_end(battle, ends):
    """-> (its queue, whether the boss fell to a Future Sight); `ends`, which holds the first sort, gets the second and
    the third. With nothing to resolve: 0xc5 (0), 0x50 (0), 0x19 (b, kind) for each residual kind
    over the battlers in speed order, 0x44 (1 to 13)."""
    for b in battle.b.values() if not battle.lenient else ():
        live = callbacks(b, battle) & {"onResidual"}
        if battle.hp[b.id] and battle.status.get(b.id) and battle.status[b.id][0] not in (BRN, PSN, PAR, FRZ, SLP):
            raise Unsupported(f"battler {b.id}'s status at the turn's end")
        if live:
            raise Unsupported(f"battler {b.id}'s residual at the turn's end: ability {b.ability} item {b.item}")
    soft = lenient.soft
    up = battle.field & set(WEATHER_CODES)
    q = queue.encode(0xC5, (0,)) + queue.encode(0x50, (0,)) + soft(battle, weather_end)
    weathered = ends[0]
    if "sand" in battle.sky:
        q += soft(battle, sandstorm, weathered)
    if battle.hp[BOSS]:                                     # the turn's end stops after the effect the boss falls to
        q += soft(battle, _traits.weather_end, weathered)
    fell = not battle.hp[BOSS]
    ends.append(ends[0] if up - battle.field else speed_order(battle, standing(battle), battle.speed))   # none when a weather ends
    q += b"" if fell else soft(battle, _attacks.foreseen)   # Future Sight comes down before the third sort
    ends.append(speed_order(battle, standing(battle), battle.speed))
    if fell:
        return q, False
    if not battle.hp[BOSS]:                                 # down to a Future Sight: only the last two sorts are left
        battle.closing = speed_order(battle, standing(battle), battle.speed)
        return q, True
    return q + residuals(battle, ends[-1]), False


def residuals(battle, healed):
    """The turn's end past the weather and Future Sight."""
    soft, q = lenient.soft, b""
    from raidbattle import items, lasting
    q += soft(battle, lasting.wishes_end)
    for b in healed:                                        # each battler's own two heals together
        q += soft(battle, grassy, [b]) + soft(battle, _traits.cures, b) + soft(battle, leftovers, [b]) + soft(battle, items.sludge, b)
    if not battle.hp[BOSS]:
        return q
    order = battle.closing = battle.closing or speed_order(battle, standing(battle), battle.speed)
    for k in RESIDUALS:
        if k == 17:                                         # 16 ran out: back silently, so Speed Boost acts at this very turn end
            for b in battle.dulled:
                x = battle.b[b]
                if x.suppressed:
                    x.ability, x.suppressed = x.suppressed, 0
            battle.dulled.clear()
        for b in order:
            if battle.hp[b]:
                q += queue.encode(0x19, (b, k)) + soft(battle, residual, b, k) + (soft(battle, lasting.residual, b, k) if battle.hp[b] else b"")
        if not battle.hp[BOSS]:
            return q
    q += soft(battle, side_end)
    # a shield about to go up cuts the turn's end short: no fifth and sixth sorts, no Speed Boost or its like
    short = any(k == raid.SHIELD for k, _ in battle.raid.pending)
    if not short:
        order = speed_order(battle, standing(battle), battle.speed)     # the fifth sort: Speed Boost and its like
    q += queue.encode(0x44, (1,)) + soft(battle, trick_end)
    q += b"".join(queue.encode(0x44, (k,)) + soft(battle, lasting.rooms_end, k) for k in range(2, 9)) + soft(battle, terrain_end)
    q += b"".join(queue.encode(0x44, (k,)) for k in range(9, 14))
    if not short:
        from raidbattle import cheers
        q += soft(battle, cheers.ended)
    q += b"" if short else battle.uproars                   # a turn's end a shield cuts short says nothing of an Uproar
    battle.uproars = b""
    battle.roosting.clear()
    for b in [b for b in battle.locked if MOVES[battle.locked[b][0]]["name"] in _attacks.FRENZIED]:
        battle.locked[b][1] -= 1                            # Outrage and kin wear off, silently when nobody uses them
        if not battle.locked[b][1]:
            del battle.locked[b]
            if short:
                battle.lapsed.add(b)
        elif battle.status.get(b, (0,))[0] == SLP:          # asleep, it is out of its frenzy, and that shows
            del battle.locked[b]
            q += queue.encode(0x15, (b, 26)) + queue.encode(0x15, (b, 40))
    if short:
        return q
    battle.lapsed.clear()
    fresh = battle.idle                                     # Speed Boost's activeTurns
    for b in order:
        if battle.hp[b]:
            q += soft(battle, items.regrown, b)
        if battle.hp[b] and battle.b[b].ability == MOODY:
            s = battle.stages[b]                            # one draw over the pairs (raised, lowered) that can move
            pairs = [(u, d) for u in (1, 2, 3, 4, 5) for d in (1, 2, 3, 4, 5) if u != d and s[u] < 6 and s[d] > -6]
            if not pairs:
                continue
            up, down = pairs[battle.rng.below(len(pairs))]
            n = min(2, 6 - battle.stages[b][up])            # +5 rises by 1
            battle.stages[b][up] += n
            battle.stages[b][down] -= 1
            q += queue.encode(0x25, (b,)) + queue.encode(0xC7, (b, 0)) + queue.encode(0x0C, (b, up, n))
            q += queue.encode(0x92, (b, up, n, 0)) + message(b, RAISE_TEXT[n] + up, b)
            q += queue.encode(0x0D, (b, down, 1)) + queue.encode(0x93, (b, down, 1, 0)) + message(b, 31 + down, b, down)
            q += queue.encode(0xC8, (b,))
        if battle.hp[b] and battle.b[b].ability == SPEED_BOOST and b not in fresh and battle.stages[b][5] < 6:      # Showdown: activeTurns
            battle.stages[b][5] += 1                        # Speed Boost: +1 Speed after the turn's end
            q += queue.encode(0x25, (b,)) + queue.encode(0xC7, (b, 0)) + queue.encode(0x0C, (b, 5, 1))
            q += queue.encode(0x92, (b, 5, 1, 0)) + message(b, 15, b) + queue.encode(0xC8, (b,))
    for b in order:
        q += soft(battle, items.barbed, b) + soft(battle, items.orbs, b)
    return q


def grassy(battle, order):
    """Grassy Terrain's heal at a turn's end, right after the weather's commands, in speed order: a
    sixteenth of the record HP to each grounded battler below its maximum: 0xa7 (b's position, 51), 0x03
    (b, heal), 0x9a (b, heal), 0xcb (b, 130, b)."""
    if battle.terrain != "Grassy":
        return b""
    q = b""
    for b in order:
        if not battle.hp[b] or battle.hp[b] >= battle.full[b] or not battle.grounded(b):
            continue
        if b in battle.healblock:
            raise Unsupported("Grassy Terrain under Heal Block")
        heal = max(1, battle.b[b].stats[0] // 16)
        battle.hp[b] = min(battle.full[b], battle.hp[b] + heal)
        q += queue.encode(0xA7, (POSITION[b], 51)) + queue.encode(0x03, (b, heal)) + queue.encode(0x9A, (b, heal))
        q += message(b, 130, b)
    return q


def leftovers(battle, order):
    """Leftovers at a turn's end, before the residual kinds, in speed order: a sixteenth of the record HP,
    at least 1, to a holder below its maximum: a 5-byte zero group, 0x9b (b, 0), a 3-byte zero group, 0xa7
    (b's position, 51), 0x03 (b, heal), 0x9a (b, heal), 0xcb (b, 295, b, 234)."""
    q = b""
    for b in order:
        if battle.b[b].item != LEFTOVERS or not battle.hp[b] or battle.hp[b] >= battle.full[b]:
            continue
        if b in battle.healblock:
            raise Unsupported("Leftovers under Heal Block")
        heal = max(1, battle.b[b].stats[0] // 16)           # shown whole, though the HP stops at the maximum
        battle.hp[b] = min(battle.full[b], battle.hp[b] + heal)
        q += queue.encode_group(0xCF, bytes(5)) + queue.encode(0x9B, (b, 0)) + queue.encode_group(0xCF, bytes(3))
        q += queue.encode(0xA7, (POSITION[b], 51)) + queue.encode(0x03, (b, heal)) + queue.encode(0x9A, (b, heal))
        q += message(b, 295, b, LEFTOVERS)
    return q


def residual_idle(battle, b):
    """Whether an ability's onResidual does nothing and draws nothing this turn end (Showdown abilities.ts):
    Shed Skin and Hydration (in rain) with no status, Healer with no statused ally (the boss has none)."""
    if b.ability == 61:                                     # Shed Skin: chance(33) only while statused
        return not battle.status.get(b.id)
    if b.ability == 93:                                     # Hydration
        return "rain" not in battle.field or not battle.status.get(b.id)
    if b.ability == 131:                                    # Healer: its allies' statuses
        return b.id == BOSS or not any(battle.status.get(i) for i in battle.b if i not in (b.id, BOSS))
    return False


def residual_knockout(battle, b, dmg):
    """Whether turn-end damage knocks battler b out."""
    return dmg >= battle.hp[b]


def residual_down(battle, victim, src):
    """A battler knocked out at a turn's end: the knockout commands with 0x49 (V, 0, 0), no 0x09, and 0x38 (the
    battler whose effect dealt the damage, the sandstorm's raiser) only when that battler is a foe."""
    return boss_down(battle, 0, 0, src=src) if victim == BOSS else player_down(battle, victim, 0, 0, src=src)


def salt(battle, b):
    """Salt Cure's damage at residual kind 46: an eighth of the record HP (a quarter for Water or Steel), at
    least 1: 0xa7 (b's position, 152), 0x01 (b, the salter, damage, 0), 0x9a, message 125 (b, 864)."""
    full = battle.b[b].stats[0]
    dmg = max(1, full // (4 if {"Water", "Steel"} & set(battle.defending(b)) else 8))
    if battle.b[b].ability == MAGIC_GUARD:
        return b""
    src, down = battle.salted[b], residual_knockout(battle, b, dmg)
    battle.hp[b] = max(0, battle.hp[b] - dmg)
    q = queue.encode(0xA7, (POSITION[b], 152)) + queue.encode(0x01, (b, src, dmg, 0))
    q += queue.encode(0x9A, (b, -dmg & 0xFFFFFFFF)) + message(b, 125, b, 864)
    return q + (residual_down(battle, b, src) if down else b"")


def residual(battle, b, kind):
    """A status's damage at a turn's end, after its kind's 0x19: a burn (kind 4) a sixteenth of the maximum
    HP, a poison (kind 5) an eighth, a bad poison n sixteenths on its n-th turn end: 0xa7 (position, code),
    0x01 (b, the battler that inflicted it, damage, 39 or 38), 0x9a (b, -damage), message 88 or 82."""
    if kind == 46 and b in battle.salted:
        return salt(battle, b)
    if kind == 15 and b in battle.healblock:                # Heal Block runs out: message 284
        battle.healblock[b] -= 1
        if battle.healblock[b]:
            return b""
        del battle.healblock[b]
        return message(b, 284, b)
    st = battle.status.get(b)
    if not st or (kind, st[0]) not in ((4, BRN), (5, PSN)):
        return b""
    full = battle.b[b].stats[0]                             # the boss's record HP, not its pool
    if st[0] == BRN:
        dmg, code, how, text = max(1, full // 16), 44, 39, 88
    elif st[5]:
        st[3] += 1
        dmg, code, how, text = max(1, full // 16) * st[3], 43, 38, 82
    else:
        dmg, code, how, text = max(1, full // 8), 43, 38, 82
    if battle.b[b].ability == 90 and st[0] == PSN:              # Poison Heal: an eighth back
        from raidbattle import moves
        if battle.hp[b] >= battle.full[b] or b in battle.healblock:
            return b""
        return _traits.activation(b, moves.heal(battle, b, max(1, full // 8), b""))
    if battle.b[b].ability == MAGIC_GUARD:
        return b""
    if battle.b[b].ability == 85 and st[0] == BRN:              # Heatproof
        dmg = max(1, dmg // 2)
    src, down = st[2], residual_knockout(battle, b, dmg)
    battle.hp[b] = max(0, battle.hp[b] - dmg)
    q = queue.encode(0xA7, (POSITION[b], code)) + queue.encode(0x01, (b, src, dmg, how))
    q += queue.encode(0x9A, (b, -dmg & 0xFFFFFFFF)) + message(b, text, b)
    return q + (residual_down(battle, b, src) if down else b"")


SAFETY_GOGGLES = 650
WEATHER_CODES = {name: w for name, w in WEATHER_MOVES.values()}


def weather_end(battle):
    """A weather's fifth turn end, counting the turn it rose in: 0x99 (w), 0x54, 0x6a (0), before any
    weather damage, which then does not come."""
    up = battle.field & set(WEATHER_CODES)
    if not up:
        return b""
    battle.weather_left -= 1
    if battle.weather_left:
        return b""
    battle.field -= up
    return queue.encode(0x99, (WEATHER_CODES[up.pop()],)) + queue.encode(0x54, ()) + queue.encode(0x6A, (0,)) + _traits.climate(battle)


UNDERGROUND = (5, 4)                                        # the hidden states of Dig and Dive


def sandstorm(battle, order):
    """Sandstorm's damage at a turn's end (Showdown conditions.ts): a sixteenth of the maximum HP, at
    least 1, to each battler in speed order that is not Rock, Ground or Steel; message 133, 0xa7, 0x01 (b, the
    battler that raised the sandstorm, damage, 1), 0x9a."""
    q = b""
    for i in order:
        b = battle.b[i]
        if not battle.hp[i] or set(battle.defending(i)) & {"Rock", "Ground", "Steel"} or b.item == SAFETY_GOGGLES:
            continue
        if b.ability in SAND_IMMUNE or battle.charging.get(i, (0, 0))[1] in UNDERGROUND:
            continue
        if b.ability == MAGIC_GUARD:
            continue
        dmg = max(1, b.stats[0] // 16)
        down = residual_knockout(battle, i, dmg)
        battle.hp[i] = max(0, battle.hp[i] - dmg)
        battle.sand_hurt.add(i)
        q += message(i, 133, i) + queue.encode(0xA7, (POSITION[i], 14)) + queue.encode(0x01, (i, battle.weather_by, dmg, 1))
        q += queue.encode(0x9A, (i, -dmg & 0xFFFFFFFF))
        if down:
            q += residual_down(battle, i, battle.weather_by)
    return q


def handler(battle, act, base, last=True):
    """0x5a (b, M, base + speed) and, after a pass, 0x5b (b, M), for a move that registers a handler."""
    actor, number = act[0], act[1]
    if battle.readied.get(actor) in ("Beak Blast", "Shell Trap"):
        return b""                                          # once shown, their keys are not shown again
    # a raid action's move, while the boss's own locks it in or was a protection
    other = battle.locked.get(actor, (number,))[0] != number or \
        battle.guarding.get(actor, MOVES[number]["name"]) != MOVES[number]["name"]
    if actor in battle.lapsed and battle.hp[actor] and MOVES[number]["name"] in (*_attacks.FRENZIED, "Uproar"):
        return b""
    if number not in HANDLER_MOVES or actor in battle.keyless and not other or number == 253 and 39 in battle.marks[actor] or battle.hp[actor] and battle.locked.get(actor, (0,))[0] == number:
        return b""
    if base:                                                # the run's key: priority + 7, then the 0x51 value
        base = (priority(battle, actor, battle.paces.get(actor) or battle.caller or number) + 7) << 16 | battle.paced.get(actor, 1) << 13
    # a sort's key reads the stat at its stage; the run's key the Speed with Tailwind and paralysis
    spe = battle.speed(actor, raw=not base) if battle.hp[actor] else battle.b[actor].speed
    q = queue.encode(0x5A, (actor, number, base | spe & 0x1FFF if base else spe))
    return q + queue.encode(0x5B, (actor, number)) if last else q


def speed_order(battle, items, key):
    """-> `items` as the game's speed sort leaves them: each against every later one, the later moved ahead
    when its key is greater; on equal keys below(2), 1 moves it ahead (pokeldn docs/sv_raid.md, Speed ties)."""
    out = list(items)
    for i in range(len(out) - 1):
        for j in range(i + 1, len(out)):
            a, b = key(out[j]), key(out[i])
            if a > b or a == b and battle.rng.below(2):
                out[i], out[j] = out[j], out[i]
    return out


_probe = _data("handler_moves.json")
HANDLER_MOVES, UNSEEN_MOVES = frozenset(_probe["handler"]), frozenset(_probe["unseen"])
# a move not in Scarlet / Violet (never probed) whose handler the corpus showed: with 0x5a, or used with none
HANDLER_MOVES |= frozenset(_probe["past_handler"])
PAST_SHIELDS = frozenset((561, 588, 596, 661, 792))      # Mat Block, King's Shield, Spiky Shield, Baneful Bunker, Obstruct


# Intrepid Sword, Dauntless Shield, Supersweet Syrup, the Embody Aspects: not on a revive, nor again as a gas goes
ONCE_A_BATTLE = frozenset((234, 235, 306, 301, 302, 303, 304))


def arrival(battle, x, there=None):
    """The switch-in ability of a player's Pokemon coming back, as at the battle's start."""
    from raidbattle import start
    there = battle.b if there is None else there
    if not battle.hp[x.id]:
        return b""
    if x.ability == 293:                                    # Supreme Overlord, once one has fallen
        return _traits.activation(x.id, message(x.id, 1019, x.id))
    if x.ability == start.TRACE and (x.id == BOSS or battle.b[BOSS].ability not in start.UNTRACEABLE):
        start.trace(there, battle, x)
    start.imposter(x, there, battle)
    if x.ability in ONCE_A_BATTLE and (x.id, x.ability) in battle.once:
        return start.transformed(x) if x.base_ability == start.IMPOSTER else b""
    q = start.switch_in(x, there, battle.stages, battle) if x.base_ability in (start.TRACE, start.IMPOSTER) else \
        start.ability_in(x, there, battle.stages, battle)
    if x.ability == start.COSTAR and x.base_ability != start.TRACE and x.id != BOSS:
        q += start.costar(x, there, battle.stages)
    q += _traits.shields(battle, x.id)
    q += _traits.shifted(battle, x.id)
    if x.ability == 248:
        q += _traits.mended(battle, [x.id])
    if x.ability in _traits.ENERGY:                         # the sun or the Electric Terrain is still there
        q += _traits.climate(battle, [x.id])
    return q + (_traits.climate(battle) if x.ability in start.TERRAIN and q else b"")


def unsigned(q):
    """The stat messages of `q` said by nobody (0) instead of the boss."""
    return b"".join(queue.encode(c, (0, *a[1:]) if c == 0xCB and a[0] == BOSS else a) for c, a in queue.decode(q))


def landed_on(battle, b):
    """The hazards of the players' side as one of them comes back: Stealth Rock an eighth of its maximum HP times the
    Rock matchup (0x01's 33, message 274), Spikes an eighth, a sixth or a quarter (34, 273), Toxic Spikes a poison
    from nobody, bad at two layers, taken away by a grounded Poison type, Sticky Web a Speed stage (message 385)."""
    from raidbattle import items
    from raidbattle.typechart import multiplier
    x, q = battle.b[b], b""
    if x.item == 1120 and 5 not in battle.rooms:            # Heavy-Duty Boots
        return q
    ground, full = battle.grounded(b), battle.full[b]
    for cond, n in [(c, n) for (s, c), n in battle.hazards.items() if s == 0 and n]:       # in the order they were laid
        if cond != 8 and not ground:
            continue
        if cond in (8, 6):
            if x.ability == MAGIC_GUARD:
                continue
            lost = max(1, int(full * math.prod(multiplier("Rock", t) for t in battle.defending(b)) / 8) if cond == 8 else full // (8, 6, 4)[n - 1])
            battle.hp[b] -= lost
            q += queue.encode(0x01, (b, 0, lost, 33 if cond == 8 else 34)) + queue.encode(0x9A, (b, -lost & 0xFFFFFFFF))
            q += message(b, 274 if cond == 8 else 273, b)
        elif cond == 7 and "Poison" in battle.defending(b):
            q += swept(battle, b, 0, (7,))
        elif cond == 7:
            ill = inflict(battle, b, b, "psn" if n == 1 else "tox") if battle.terrain != "Misty" and not {SAFEGUARD} & set(battle.sides[0]) else b""
            if ill:                                         # from nobody
                if b in battle.status:                      # its Berry has not cured it
                    battle.status[b][2] = 0
                old = queue.encode(0x13, (b, PSN, 0, 1 if n == 1 else TOXIC_VALUE, b))
                q += queue.encode(0x13, (b, PSN, 0, 1 if n == 1 else 121, 0)) + ill[len(old):]
        else:
            down = stat_drop(battle, BOSS, b, {"spe": -1}, secondary=True)
            q += message(0, 385, b) + unsigned(down) if down else b""
    return q + items.update(battle, b) + items.settle(battle, {i: list(n) for i, n in battle.stages.items()}, b)


def revive(battle, slot):
    """-> the body of message 0x23 for `slot`, whose Pokemon fainted: slot's block holds one action of kind 8;
    the queue restores its HP (0x03, message 1), sends it back in as at the battle's start with the round
    count in 0x16, then 0x98 (slot, 0, 0, 1), 0x20 (b, 18) and its switch-in ability."""
    from raidbattle import start
    from raidbattle.battlers import SLOT
    b = next(i for i, s_ in SLOT.items() if s_ == slot)
    x = battle.b[b]
    if battle.hp[b]:
        raise Unsupported(f"battler {b} revived standing")
    if x.suppressed:                                        # sent back in, its suppressed ability returns
        x.ability, x.suppressed = x.suppressed, 0
    battle.types[b] = battle.old_types.pop(b, battle.types[b])
    battle.changed.discard(b)
    battle.grown.discard(b)
    x.ability = battle.lent.pop(b, x.own)
    if b in battle.learnt:                                  # its own move again, where Mimic wrote another
        x.moves, x.pp = battle.learnt.pop(b)
    if b in battle.born:                                    # and what moves changed
        x.ability, x.stats = battle.born.pop(b)
    if x.base_ability == start.TRACE:
        x.ability, x.base_ability, x.traced_from = start.TRACE, 0, 0
    from raidbattle import items
    if not battle.lenient and items.unbuilt(x.item):
        raise Unsupported(f"battler {b}'s item {x.item} on its revive")
    battle.hp[b] = battle.full[b]
    battle.stages[b] = [0] * 8
    battle.fresh.add(b)
    battle.settling.discard(b)
    battle.worked.discard(b)
    battle.idle.add(b)
    battle.switching.discard(b)
    battle.chosen.pop(b, None)
    battle.repeats.pop(b, None)
    battle.unburdened.discard(b)
    battle.energy.pop(b, None)                              # Quark Drive's boost went with it
    battle.boosted.discard(b)
    if b not in battle.listed:
        battle.listed.append(b)
    pos = slot
    q = queue.encode(0x03, (b, battle.hp[b])) + message(0, 1, b)
    q += queue.encode(0x3E if battle.gas else 0x3D, (pos,)) + queue.encode(0x16, (pos, 0, 0, battle.rounds))
    q += queue.encode(0x5E, (b, x.own)) + start.halves(x) + queue.encode(0x61, (b,)) + queue.encode(0x6B, (b,)) + queue.encode(0x4E, (b,))
    q += queue.encode(0x98, (pos, 0, 0, 1)) + queue.encode(0x20, (b, 18))
    q += _traits.gas_in(battle, b)
    if battle.gas == [b]:
        q += _traits.gas_spread(battle)
    if x.ability == start.UNNERVE:
        q += start.unnerve(x)
    q += lenient.soft(battle, landed_on, b)
    q += lenient.soft(battle, arrival, x)
    if battle.gas and x.item == 1881:
        q += _traits.shield_mark(b)
    q += items.energised(battle, b)
    block = bytearray(0x238)
    struct.pack_into("<Q", block, slot * BLOCK, 8)
    block[COUNTS + slot] = 1
    body = bytes(block) + struct.pack("<I", len(q)) + q
    return body + bytes(BODY - len(body))


from raidbattle import abilities as _abilities  # noqa: E402
from raidbattle import attacks as _attacks  # noqa: E402,F401  it imports this module and fills KNOWN_ATTACKS and kin
from raidbattle import lasting as _lasting  # noqa: E402,F401
from raidbattle import traits as _traits  # noqa: E402,F401
from raidbattle import utility as _utility  # noqa: E402,F401  registers its moves
