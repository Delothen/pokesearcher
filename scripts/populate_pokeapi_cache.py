#!/usr/bin/env python3
"""Populate the committed PokeAPI disk cache (``data/pokeapi_cache``).

The production VM has no network, so the on-disk cache is the only data
source behind a Pokémon's detail page. The cache is normally filled on demand
as pages are viewed, but a fresh prod deploy starts empty and can never fill.
This script fetches, on the networked dev box, every record the app reads:

    * the master species list   (pokemon-species?limit=3000)
    * every Pokémon form        (pokemon/<form>          for pokemon_list.json)
    * every canonical species   (pokemon-species/<sp>)
    * every evolution chain     (evolution-chain/<id>)

It reads the existing cache first, so it only hits the network for what is
missing — re-runs are idempotent and cheap. It is throttled to ~7 req/s
(PokeAPI fair use) and takes a few minutes.

Run from the repo root:  python3 scripts/populate_pokeapi_cache.py
"""
import hashlib
import json
import sys
import time
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
DATA = REPO / "backend" / "pokedex" / "data"
CACHE = DATA / "pokeapi_cache"
POKEAPI = "https://pokeapi.co/api/v2"
SLEEP = 0.15

import requests  # noqa: E402

_session = requests.Session()
_session.headers["User-Agent"] = "PokedexProject-seed/1.0"


def _disk_path(url):
    return CACHE / (hashlib.md5(url.encode("utf-8")).hexdigest() + ".json")


def get(url):
    """Read the on-disk cache first; only touch the network for what's missing."""
    p = _disk_path(url)
    if p.exists():
        try:
            return json.loads(p.read_text(encoding="utf-8"))
        except (ValueError, OSError):
            pass
    for attempt in range(3):
        time.sleep(SLEEP)
        try:
            r = _session.get(url, timeout=20)
        except requests.RequestException:
            time.sleep(1 + attempt)
            continue
        if r.status_code == 200:
            data = r.json()
            try:
                p.parent.mkdir(parents=True, exist_ok=True)
                p.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
            except OSError:
                pass
            return data
        if r.status_code in (403, 429):
            time.sleep(2 + 3 * attempt)
            continue
        return None  # 404 etc: genuinely absent (a form-prefix that isn't a species)
    return None


def main():
    CACHE.mkdir(parents=True, exist_ok=True)

    # 1. Master species list (drives the home-page list + search index).
    print("Fetching master species list…", flush=True)
    get(POKEAPI + "/pokemon-species?limit=3000")

    # 2. Every Pokémon form in the project's list.
    plist = json.load(open(DATA / "pokemon_list.json", encoding="utf-8"))
    forms = [p["name"] for p in plist]
    print(f"Fetching {len(forms)} Pokémon form records…", flush=True)
    for i, n in enumerate(sorted(forms), 1):
        get(POKEAPI + "/pokemon/" + n)
        if i % 100 == 0:
            print(f"  forms {i}/{len(forms)}", flush=True)

    # 3. Every canonical species (longest-prefix candidate per form).
    cands, seen = [], set()
    for n in sorted(forms):
        parts = n.split("-")
        for i in range(len(parts), 0, -1):
            c = "-".join(parts[:i])
            if c not in seen:
                seen.add(c)
                cands.append(c)
            if i < len(parts):
                break
    print(f"Fetching {len(cands)} species records…", flush=True)
    for i, c in enumerate(cands, 1):
        get(POKEAPI + "/pokemon-species/" + c)
        if i % 100 == 0:
            print(f"  species {i}/{len(cands)}", flush=True)

    # 4. Every evolution chain referenced by a fetched species.
    chain_ids = set()
    for c in cands:
        p = _disk_path(POKEAPI + "/pokemon-species/" + c)
        if p.exists():
            try:
                s = json.loads(p.read_text(encoding="utf-8"))
                u = (s.get("evolution_chain") or {}).get("url")
                if u:
                    chain_ids.add(int(u.rstrip("/").split("/")[-1]))
            except (ValueError, OSError):
                pass
    print(f"Fetching {len(chain_ids)} evolution chains…", flush=True)
    for i, cid in enumerate(sorted(chain_ids), 1):
        get(POKEAPI + "/evolution-chain/" + str(cid))
        if i % 100 == 0:
            print(f"  chains {i}/{len(chain_ids)}", flush=True)

    total = len(list(CACHE.glob("*.json")))
    print(f"DONE: cache now has {total} records", flush=True)


if __name__ == "__main__":
    main()
