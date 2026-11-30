"""Builds backend/pokedex/data/showdown_item_games.json from Pokemon
Showdown's item data: which items exist in Scarlet / Violet, BDSP and
Pokemon Champions. Showdown marks an item with isNonstandard ("Past" = left
out of the games, "Future" = not added yet) and the per-game mods override
it. Re-run it when Showdown adds games or items:

    python3 scripts/build_showdown_item_games.py
"""
import json
import os
import re
import urllib.request

RAW = "https://raw.githubusercontent.com/smogon/pokemon-showdown/master/data/"

# game key -> (generation, [mods applied in order, oldest first])
GAMES = {
    "scarlet-violet": (9, []),
    "brilliant-diamond-shining-pearl": (8, ["gen8", "gen8bdsp"]),
    "champions": (9, ["champions"]),
}
# Items Showdown allows in Gen 9 (Pokemon HOME) that Scarlet / Violet itself
# does not have.
NOT_IN_SV = {
    "adamantorb", "adamantcrystal", "lustrousorb", "lustrousglobe",
    "griseousorb", "griseouscore",
}


def fetch(path):
    with urllib.request.urlopen(RAW + path, timeout=30) as r:
        return r.read().decode("utf-8")


def parse(text):
    """{item id: {"flag": isNonstandard or None, "gen": int or None,
    "has_flag": whether the entry sets isNonstandard at all}}"""
    out = {}
    parts = re.split(r"\n\t([a-z0-9]+): \{\n", text)
    for i in range(1, len(parts), 2):
        body = parts[i + 1].split("\n\t},")[0]
        m = re.search(r'isNonstandard: (null|"(\w+)")', body)
        g = re.search(r"\n\t\tgen: (\d+)", body)
        out[parts[i]] = {
            "has_flag": bool(m),
            "flag": (m.group(2) if m else None),
            "gen": int(g.group(1)) if g else None,
        }
    return out


def main():
    base = parse(fetch("items.ts"))
    mods = {}
    result = {}
    for game, (gen, chain) in GAMES.items():
        for mod in chain:
            if mod not in mods:
                mods[mod] = parse(fetch("mods/%s/items.ts" % mod))
        inn, out = [], []
        for iid, b in base.items():
            flag = b["flag"]
            for mod in chain:
                o = mods[mod].get(iid)
                if o and o["has_flag"]:
                    flag = o["flag"]
            present = not flag and (b["gen"] is None or b["gen"] <= gen)
            if game == "scarlet-violet" and iid in NOT_IN_SV:
                present = False
            (inn if present else out).append(iid)
        result[game] = {"in_game": sorted(inn), "not_in_game": sorted(out)}
    path = os.path.join(os.path.dirname(__file__), "..", "backend",
                        "pokedex", "data", "showdown_item_games.json")
    with open(path, "w", encoding="utf-8") as f:
        json.dump(result, f, separators=(",", ":"))
    for g, d in result.items():
        print(g, len(d["in_game"]), "in,", len(d["not_in_game"]), "out")


if __name__ == "__main__":
    main()
