"""raidbattle/data/unevolved.json from Pokemon Showdown's public data (MIT licence, data/pokedex.ts): the species that
still evolve, whose Eviolite works.
    gen_unevolved.py POKEDEX.ts"""
import json, os, re, sys

out = set()
for body in re.split(r"\n\t[a-z0-9]+: \{(?=\n)", open(sys.argv[1]).read())[1:]:
    num = re.search(r"\n\t\tnum: (\d+)", body)
    if num and "\n\t\tevos: " in body and "\n\t\tbaseSpecies: " not in body:
        out.add(int(num[1]))
path = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "raidbattle", "data", "unevolved.json")
json.dump(sorted(out - {0}), open(path, "w"), separators=(",", ":"))
print(len(out), "species")
