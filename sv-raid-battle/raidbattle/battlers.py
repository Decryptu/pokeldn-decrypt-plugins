"""The five battlers of a raid and what the battle needs of each, from their party records.

Battler ids: 1 our Pokemon (slot 0), 2 the boss (slot 1), 3 the console's (slot 2), 4 and 5 the
partners (slots 3 and 4). A battler sits at position id - 1."""
from dataclasses import dataclass

from pokeldn import gen9

PARTY_RECORD = 0x158
TYPE_NONE = 19                      # no Tera type override
SLOT = {1: 0, 2: 1, 3: 2, 4: 3, 5: 4}
BOSS = 2

# Abilities seen with no switch-in event in 233 battles: never announced by themselves at the start.
QUIET_ABILITIES = frozenset([52, 103, 128, 135, 143, 153, 277, 1, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 14, 15, 17, 18, 19, 24, 26, 27, 28, 29, 30, 31, 32, 33, 34, 35, 37, 38, 41, 42, 43, 44, 47, 48, 49, 50, 51, 53, 54, 55, 56, 57, 58, 60, 61, 62, 63, 65, 66, 67, 68, 69, 71, 72, 74, 75, 77, 78, 79, 80, 81, 82, 83, 84, 85, 86, 87, 89, 91, 92, 93, 94, 95, 97, 98, 100, 101, 102, 105, 106, 109, 110, 114, 115, 118, 120, 121, 124, 125, 126, 130, 131, 132, 133, 137, 139, 140, 141, 142, 144, 145, 146, 148, 149, 151, 154, 155, 156, 157, 158, 159, 165, 166, 167, 168, 170, 171, 172, 173, 175, 177, 178, 180, 181, 195, 196, 198, 199, 201, 202, 203, 206, 212, 216, 218, 220, 223, 232, 241, 243, 245, 246, 247, 252, 260, 262, 265, 270, 272, 273, 274, 279, 281, 282, 291, 292, 295, 298, 299, 305])


@dataclass
class Battler:
    id: int
    species: int
    form: int
    level: int
    ability: int
    item: int
    stats: tuple            # HP Atk Def Spe SpA SpD
    hp: int
    moves: tuple
    base_ability: int = 0   # the ability it was sent out with, when Trace or Imposter replaced it
    transformed: int = 0    # the battler Imposter copied
    gender: int = 2         # 0 male, 1 female, 2 none
    suppressed: int = 0     # the ability a raid action suppressed (ability is then 0)
    pp: list = None         # the PP each move has left
    nature: int = 0         # the nature its Berries go by
    tera: int = 0           # its Tera type's id, the override when it has one
    forms: tuple = ()       # Minior's stats in its Meteor form, then in its Core form
    born: int = 0           # the form it entered the raid in
    shapes: dict = None     # form -> its stats, for a species whose form changes them in battle
    first: int = 0          # the ability its Terastallization replaced

    gas = ()                # the standing Neutralizing Gases, one list the whole battle shares

    @property
    def speed(self):
        return self.stats[3]


NEUTRALIZING_GAS, ABILITY_SHIELD = 256, 1881
# Showdown abilities.ts, flag cantsuppress
CANT_SUPPRESS = frozenset((121, 161, 176, 197, 208, 209, 210, 211, 213, 225, 241, 248, 266, 267, 278, 307))


def _acting(b):
    """The ability that acts: 0 under a Neutralizing Gas. `own` is the one the battler has all the same."""
    return 0 if b.gas and b.own not in CANT_SUPPRESS and b.own != NEUTRALIZING_GAS and b.item != ABILITY_SHIELD else b.own


Battler.ability = property(_acting, lambda b, ability: setattr(b, "own", ability))


def from_records(bootstrap, partners):
    """-> {battler id: Battler} from the bootstrap and the two partners' records."""
    records = {0: bootstrap[:PARTY_RECORD], 2: bootstrap[PARTY_RECORD:2 * PARTY_RECORD],
               1: bootstrap[4 * PARTY_RECORD:5 * PARTY_RECORD], 3: partners[0], 4: partners[1]}
    out = {}
    for battler, slot in SLOT.items():
        f = gen9.read(gen9.decrypt(bytes(records[slot])))
        out[battler] = Battler(battler, f["species"], f["form"], f["level"], f["ability"], f["held_item"],
                               tuple(f["stats"]), f["current_hp"], tuple(f["moves"]), gender=f["gender"],
                               pp=list(f["move_pp"]), nature=f["nature"], tera=f["tera_type_original"] if
                               f["tera_type_override"] == TYPE_NONE else f["tera_type_override"])
        if f["species"] == MINIOR:
            out[battler].forms, out[battler].born = tuple(form_stats(f, form) for form in (0, 7)), f["form"]
        for form in SHAPES.get(f["species"], ()):
            out[battler].shapes = {**(out[battler].shapes or {}), form: form_stats(f, form)}
    return out


MINIOR, EISCUE, OGERPON, TERAPAGOS = 774, 875, 1017, 1024
SHAPES = {EISCUE: (0, 1), OGERPON: tuple(range(8)), TERAPAGOS: (0, 1, 2)}


def form_stats(f, form):
    """The six stats a record's Pokemon has in another of its forms (IVs trained in Hyper Training count as 31)."""
    from pokeldn.sv import raid_encounter
    trained = [f["hyper_train"] >> bit & 1 for bit in (0, 1, 2, 5, 3, 4)]
    ivs = [31 if t else f["ivs"][i] for i, t in enumerate(trained)]
    return raid_encounter.stats(raid_encounter.personal(f["species"], form)[0], ivs, f["level"], f["stat_nature"], f["evs"])


STELLAR = 99
DEFAULT_LIMIT = 300                 # seconds, with raidTimeData inactive (pokeldn docs/sv_raid.md, The battle bootstrap)
MULTITYPE, RKS_SYSTEM = 121, 225


def battle(bootstrap, partners, lenient=False):
    """-> a rounds.Battle at the start: the battlers, the generator seeded with the RaidPoint's randSeed
    (pokeldn docs/sv_raid.md, The battle's random numbers), each battler's types and the boss's Tera type."""
    import struct
    from pokeldn.sv import raid_encounter
    from raidbattle import rng, rounds
    from raidbattle import items
    b = from_records(bootstrap, partners)
    seed = struct.unpack_from("<Q", bootstrap, 5 * PARTY_RECORD + 0x3D8)[0]
    try:
        types = {i: [rounds.TYPES[t] for t in dict.fromkeys(raid_encounter.personal(x.species, x.form)[1])]
                 for i, x in b.items()}
    except KeyError as e:
        from raidbattle.server import Unsupported
        raise Unsupported(f"species {e} has no personal entry") from None
    for i, x in b.items():
        if (x.ability, x.species) in ((MULTITYPE, 493), (RKS_SYSTEM, 773)):    # Showdown: the type follows the plate or memory held
            types[i] = [items.plate(x.item) if x.species == 493 else "Normal"]
    from raidbattle import start
    battle = rounds.Battle(b, rng.Random(seed), types, "Stellar" if b[rounds.BOSS].tera == STELLAR else rounds.TYPES[b[rounds.BOSS].tera])
    battle.lenient = lenient
    battle.tera_types = {i: "Stellar" if x.tera == STELLAR else rounds.TYPES[x.tera] for i, x in b.items()
                         if i != rounds.BOSS and (x.tera == STELLAR or x.tera < len(rounds.TYPES))}
    profile = struct.unpack_from("<37I", bootstrap, 5 * PARTY_RECORD + 0x4C)
    battle.hp[rounds.BOSS] = battle.full[rounds.BOSS] = b[rounds.BOSS].stats[0] * profile[0] // 100
    active, game_limit = struct.unpack_from("<2I", bootstrap, 5 * PARTY_RECORD + 0x30)
    from raidbattle import raid
    battle.raid = raid.Raid(profile, game_limit if active else DEFAULT_LIMIT)
    start.body(b, battle.stages, battle)
    battle.lenient = False
    return battle
