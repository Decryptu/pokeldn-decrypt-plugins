"""raidbattle/data/weights.json from Pokemon Showdown's public data (MIT licence, data/pokedex.ts): each
species' weight in tenths of a kilogram, keyed "species" or "species/form" for a form that differs from it.
    gen_weights.py POKEDEX.ts"""
import json, os, re, sys

text = open(sys.argv[1]).read()
species = {}
for body in re.split(r"\n\t[a-z0-9]+: \{(?=\n)", text)[1:]:
    field = lambda pat: (re.search(pat, body) or [None, None])[1]
    num, name, kg = field(r"\n\t\tnum: (-?\d+)"), field(r'\n\t\tname: "([^"]+)"'), field(r"\n\t\tweightkg: ([\d.]+)")
    order = re.findall(r'"([^"]+)"', field(r"\n\t\tformeOrder: \[([^\]]*)\]") or "")
    if num and int(num) > 0 and kg:
        species[name] = (int(num), round(float(kg) * 10), order, field(r'\n\t\tbaseSpecies: "([^"]+)"'))
out = {}
for name, (num, weight, order, base) in species.items():
    if base:
        continue
    out[str(num)] = weight
    for form, other in enumerate(order):
        if other in species and species[other][1] != weight:
            out[f"{num}/{form}"] = species[other][1]
path = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "raidbattle", "data", "weights.json")
json.dump(out, open(path, "w"), sort_keys=True, separators=(",", ":"))
print(len(out), "weights")
