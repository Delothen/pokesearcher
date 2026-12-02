"""Builds backend/pokedex/data/showdown_item_games.json from Pokemon
Showdown's item data: which items exist in every game (Showdown's per-game
mods where it has them, its per-generation data otherwise). Showdown marks an item with isNonstandard ("Past" = left
out of the games, "Future" = not added yet) and the per-game mods override
it. Re-run it when Showdown adds games or items:

    python3 scripts/build_showdown_item_games.py
"""
import json
import os
import re
import sys
import urllib.error
import urllib.request

RAW = "https://raw.githubusercontent.com/smogon/pokemon-showdown/master/data/"

def _down(frm, to):
    """["gen8", "gen7", ...]: Showdown's mods inherit from the next newer
    generation, so an older game applies every mod from gen8 down to its own,
    the most specific one last."""
    return ["gen%d" % g for g in range(frm, to - 1, -1)]


# game key -> (generation, [mods applied in order, oldest first])
GAMES = {
    "champions": (9, ["champions"]),
    "legends-za": (9, ["gen9legends"]),
    "scarlet-violet": (9, []),
    "legends-arceus": (8, ["gen8", "gen8legends"]),
    "brilliant-diamond-shining-pearl": (8, ["gen8", "gen8bdsp"]),
    "sword-shield": (8, ["gen8"]),
    "lets-go-pikachu-lets-go-eevee": (7, _down(8, 7) + ["gen7letsgo"]),
    "ultra-sun-ultra-moon": (7, _down(8, 7)),
    "sun-moon": (7, _down(8, 7) + ["gen7sm"]),
    "omega-ruby-alpha-sapphire": (6, _down(8, 6)),
    "x-y": (6, _down(8, 6) + ["gen6xy"]),
    "black-2-white-2": (5, _down(8, 5)),
    "black-white": (5, _down(8, 5) + ["gen5bw1"]),
    "heartgold-soulsilver": (4, _down(8, 4)),
    "platinum": (4, _down(8, 4) + ["gen4pt"]),
    "diamond-pearl": (4, _down(8, 4)),
    "emerald": (3, _down(8, 3)),
    "firered-leafgreen": (3, _down(8, 3) + ["gen3frlg"]),
    "ruby-sapphire": (3, _down(8, 3) + ["gen3rs"]),
    "crystal": (2, _down(8, 2)),
    "gold-silver": (2, _down(8, 2)),
    "yellow": (1, _down(8, 1)),
    "red-blue": (1, _down(8, 1)),
}
# Items Showdown allows (Pokemon HOME) that Scarlet / Violet and Sword / Shield
# themselves do not have.
NOT_IN_SV = {
    "adamantorb", "adamantcrystal", "lustrousorb", "lustrousglobe",
    "griseousorb", "griseouscore",
}


sys.path.insert(0, os.path.dirname(__file__))
import champions_hold
HOLD_ITEMS = champions_hold.ids("items")


def fetch(path):
    try:
        with urllib.request.urlopen(RAW + path, timeout=30) as r:
            return r.read().decode("utf-8")
    except urllib.error.HTTPError as e:   # a mod without its own item file
        if e.code == 404:
            return ""
        raise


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
            if game in ("scarlet-violet", "sword-shield") and iid in NOT_IN_SV:
                present = False
            if game == "champions" and iid in HOLD_ITEMS:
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
