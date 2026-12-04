#!/usr/bin/env python3
"""Find games PokeAPI has added since the site was built.

  python scripts/sync_games.py          # report only
  python scripts/sync_games.py --write  # write backend/pokedex/data/games_auto.json
then: python manage.py build_reference_db

A PokeAPI version group the site does not know becomes a game button on every
page (backend/pokedex/api.py reads games_auto.json at start-up and the front end
loads it from /api/games/), with moves, abilities, sprites and per-game Pokemon
lists following from PokeAPI's own data. Single-version groups named "the-*"
(DLC such as The Teal Mask) are skipped; list other non-games in IGNORE.
"""
import json, re, sys, urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "backend" / "pokedex" / "data"
sys.path.insert(0, str(ROOT / "backend"))
from pokedex import api, store  # noqa: E402

API = "https://pokeapi.co/api/v2/"
IGNORE = set()
ROMAN = {"i": 1, "ii": 2, "iii": 3, "iv": 4, "v": 5, "vi": 6, "vii": 7, "viii": 8,
         "ix": 9, "x": 10, "xi": 11, "xii": 12}


def get(path):
    req = urllib.request.Request(API + path, headers={"User-Agent": "pokesearcher-sync/1.0"})
    with urllib.request.urlopen(req, timeout=60) as r:
        return json.load(r)


def en(names, fallback):
    for n in names or []:
        if (n.get("language") or {}).get("name") == "en":
            return re.sub(r"^Pok[eé]mon ", "", n["name"])
    return fallback


def main(write):
    known = {k for k, _ in api.VERSION_GROUPS} | set(api._VG_ALIASES) | IGNORE
    current = store.seed_get("games_auto.json") or []
    keys = {g["key"] for g in current}
    listing = get("version-group?limit=500")["results"]
    found = []
    for vg in listing:
        name = vg["name"]
        if name in known or name in keys:
            continue
        d = get("version-group/" + name)
        versions = [v["name"] for v in d.get("versions") or []]
        if len(versions) < 2 and name.startswith("the-"):
            print(f"skipped (likely DLC): {name}")
            continue
        label = " / ".join(en(get("version/" + v).get("names"), v.title()) for v in versions)
        gen = ROMAN.get((d.get("generation") or {}).get("name", "").replace("generation-", ""), 0)
        found.append({"key": name, "label": label, "gen": gen, "versions": versions,
                      "order": d.get("order", 0)})
    print(f"Games on PokeAPI the site does not know: {[g['key'] for g in found]}")
    for g in found:
        print(f"  {g['key']}: {g['label']} (generation {g['gen']}, versions {g['versions']})")
    if write and found:
        merged = sorted(current + found, key=lambda g: g.get("order", 0), reverse=True)
        (DATA / "games_auto.json").write_text(json.dumps(merged, ensure_ascii=False, separators=(",", ":")))
        print("wrote games_auto.json")


if __name__ == "__main__":
    main("--write" in sys.argv)
