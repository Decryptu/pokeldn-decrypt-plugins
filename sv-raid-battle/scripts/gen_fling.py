"""raidbattle/data/fling.json from Pokemon Showdown's public data (MIT licence, data/items.ts): Fling's power by held
item, and what the item does to its target. Berries (10) and items with no entry are left out.
    gen_fling.py ITEMS.ts"""
import json, os, re, sys

out = {}
for body in re.split(r"\n\t[a-z0-9]+: \{(?=\n)", open(sys.argv[1]).read())[1:]:
    num, fling = re.search(r"\n\t\tnum: (\d+)", body), re.search(r"\n\t\tfling: \{(.*?)\n\t\t\}", body, re.S)
    if num and fling:
        power = int(re.search(r"basePower: (\d+)", fling[1])[1])
        effect = re.search(r"(?:status|volatileStatus): '(\w+)'", fling[1])
        out[num[1]] = [power, effect[1] if effect else ""]
path = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "raidbattle", "data", "fling.json")
json.dump(out, open(path, "w"), sort_keys=True, separators=(",", ":"))
print(len(out), "items")
