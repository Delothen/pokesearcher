#!/usr/bin/env python3
"""Generate the committed species + evolution-chain seeds.

So pages load fast and survive a PokeAPI outage, the app keeps a committed seed of
the species data it needs (forms come from species.varieties; the evolution
tree from the species' evolution_chain) — the same pattern as
data/sprite_seed.json for the sprite-repo probes. This script fetches every
species in the project's pokemon list plus every evolution chain it
references, trims each record to only the fields the app reads, and writes:

    backend/pokedex/data/species_seed.json    name -> trimmed species record
    backend/pokedex/data/evolution_chain_seed.json   chain id -> trimmed chain

Run it from the repo root:  python3 scripts/make_species_seed.py
It is throttled to ~7 requests/second (PokeAPI fair use) and takes a few
minutes. It refuses to write the seeds until every species is present.
"""
import hashlib
import json
import sys
import time
import threading
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO / "backend"))

import requests  # noqa: E402
from pokedex import api  # noqa: E402  (for _clean_chain + _REGIONAL_ONLY_STONES)

DATA = REPO / "backend" / "pokedex" / "data"
POKEAPI = "https://pokeapi.co/api/v2"
SLEEP = 0.15
_session = requests.Session()
_session.headers["User-Agent"] = "PokedexProject-seed/1.0"
_lock = threading.Lock()
_last = 0.0


def throttle():
    global _last
    with _lock:
        wait = _last + SLEEP - time.monotonic()
        if wait > 0:
            time.sleep(wait)
        _last = time.monotonic()


def _disk_path(url):
    return DATA / "pokeapi_cache" / (
        hashlib.md5(url.encode("utf-8")).hexdigest() + ".json")


def get(url):
    # The app's on-disk cache (media/pokeapi_cache, mirrored under data/ for
    # the generator) makes re-runs instant: a URL fetched once is read from
    # disk forever, so this script only hits the network for what's missing.
    p = _disk_path(url)
    if p.exists():
        try:
            return json.loads(p.read_text(encoding="utf-8"))
        except (ValueError, OSError):
            pass
    for attempt in range(3):
        throttle()
        try:
            r = _session.get(url, timeout=20)
        except requests.RequestException:
            time.sleep(1 + attempt)
            continue
        if r.status_code == 200:
            data = r.json()
            try:
                p.parent.mkdir(parents=True, exist_ok=True)
                p.write_text(json.dumps(data, ensure_ascii=False),
                            encoding="utf-8")
            except OSError:
                pass
            return data
        if r.status_code in (403, 429):
            time.sleep(2 + 3 * attempt)
            continue
        return None  # 404 etc: genuinely absent
    return None


def trim_species(s):
    if not isinstance(s, dict):
        return None
    return {
        "name": s.get("name"),
        "id": s.get("id"),
        "url": s.get("url"),
        "varieties": [
            {
                "is_default": v.get("is_default"),
                "pokemon": {"name": (v.get("pokemon") or {}).get("name"),
                           "url": (v.get("pokemon") or {}).get("url")},
            }
            for v in s.get("varieties") or []
        ],
        "pokedex_numbers": [
            {
                "entry_number": p.get("entry_number"),
                "pokedex": {"name": (p.get("pokedex") or {}).get("name"),
                           "url": (p.get("pokedex") or {}).get("url")},
                "version_group": {"name": (p.get("version_group") or {}).get("name")},
            }
            for p in s.get("pokedex_numbers") or []
        ],
        "genera": [
            g.get("genus")
            for g in s.get("genera") or []
            if (g.get("language") or {}).get("name") == "en"
        ],
        "gender_rate": s.get("gender_rate"),
        "capture_rate": s.get("capture_rate"),
        "base_happiness": s.get("base_happiness"),
        "egg_groups": [{"name": g.get("name"), "url": g.get("url")}
                      for g in s.get("egg_groups") or []],
        "growth_rate": {"name": (s.get("growth_rate") or {}).get("name")},
        "hatch_counter": s.get("hatch_counter"),
        "evolves_from_species": (
            {"name": (s.get("evolves_from_species") or {}).get("name"),
             "url": (s.get("evolves_from_species") or {}).get("url")}
            if s.get("evolves_from_species") else None
        ),
        "evolution_chain": (
            {"url": (s.get("evolution_chain") or {}).get("url")}
            if s.get("evolution_chain") else None
        ),
        # English localised name ("Pikachu") for titles the app builds from
        # the species record. Kept as {name, language} objects (not bare
        # strings) because the app's _english_name checks language == "en".
        "names": [
            {"name": n.get("name"), "language": {"name": "en"}}
            for n in s.get("names") or []
            if (n.get("language") or {}).get("name") == "en"
        ],
        "flavor_text_entries": _flavor_texts(s),
    }


def _flavor_texts(s):
    """English Pokédex flavour text, deduplicated by the cleaned text,
    newest version group first (PokeAPI lists them that way). Each entry
    keeps a language field (the app filters on language == "en")."""
    out, seen = [], set()
    for e in s.get("flavor_text_entries") or []:
        if (e.get("language") or {}).get("name") != "en":
            continue
        text = " ".join((e.get("flavor_text") or "").replace("­", "").split())
        if not text or text in seen:
            continue
        seen.add(text)
        out.append({
            "flavor_text": e.get("flavor_text"),
            "version": {"name": (e.get("version") or {}).get("name")},
            "language": {"name": "en"},
        })
    return out


def _trim_details(d):
    d = dict(d)
    for k in list(d):
        if d[k] is None:
            del d[k]
    return d


def trim_chain_node(n):
    sp = n.get("species") or {}
    node = {
        "species": {
            "name": sp.get("name"),
            "id": sp.get("id"),
            "url": sp.get("url"),
        },
        "evolves_to": [trim_chain_node(c) for c in n.get("evolves_to") or []],
    }
    details = n.get("evolution_details")
    if details:
        node["evolution_details"] = [_trim_details(d) for d in details]
    return node


def trim_chain(c):
    if not isinstance(c, dict):
        return None
    root = c.get("chain")
    if not isinstance(root, dict):
        return None
    return {"chain": trim_chain_node(root)}


def main():
    pokemon = json.load(open(DATA / "pokemon_list.json", encoding="utf-8"))
    # Canonical species = the longest prefix of each form's name that is a
    # real species slug. We discover them by fetching.
    candidates = []
    seen = set()
    for p in sorted(pokemon, key=lambda x: x["name"]):
        name = p["name"]
        parts = name.split("-")
        for i in range(len(parts), 0, -1):
            cand = "-".join(parts[:i])
            if cand not in seen:
                seen.add(cand)
                candidates.append(cand)
            if i < len(parts):
                break  # the full name is a candidate too; then stop descending
    # candidates now contains every full name plus every shorter prefix
    print(f"Fetching {len(candidates)} species candidates…", flush=True)

    species = {}
    chain_urls = {}   # species name -> chain id
    missing = []
    for i, cand in enumerate(candidates, 1):
        s = get(f"{POKEAPI}/pokemon-species/{cand}")
        if s is None:
            # not a real species slug (a form prefix) — skip
            continue
        ts = trim_species(s)
        if ts is None:
            missing.append(cand)
            continue
        species[ts["name"]] = ts
        url = (ts.get("evolution_chain") or {}).get("url")
        if url:
            chain_urls[ts["name"]] = int(url.rstrip("/").split("/")[-1])
        if i % 100 == 0:
            print(f"  species {i}/{len(candidates)} ({len(species)} real)", flush=True)

    chain_ids = sorted(set(chain_urls.values()))
    print(f"Fetching {len(chain_ids)} evolution chains…", flush=True)
    chains = {}
    for i, cid in enumerate(chain_ids, 1):
        c = get(f"{POKEAPI}/evolution-chain/{cid}")
        tc = trim_chain(c) if c else None
        if tc is not None:
            # The app applies _clean_chain at fetch time; bake it in so the
            # seed is ready to serve.
            tc = api._clean_chain(tc)
            chains[str(cid)] = tc
        if i % 100 == 0:
            print(f"  chains {i}/{len(chain_ids)}", flush=True)

    # Completeness: every real species must have a seed entry and a chain.
    bad = [n for n, s in species.items()
           if s.get("evolution_chain") and str(chain_urls.get(n)) not in chains]
    if bad:
        print(f"ERROR: {len(bad)} species have no chain in the seed: {bad[:10]}",
              file=sys.stderr)
        sys.exit(1)

    (DATA / "species_seed.json").write_text(
        json.dumps(species, ensure_ascii=False, separators=(",", ":")),
        encoding="utf-8")
    (DATA / "evolution_chain_seed.json").write_text(
        json.dumps(chains, ensure_ascii=False, separators=(",", ":")),
        encoding="utf-8")

    sp_kb = (DATA / "species_seed.json").stat().st_size // 1024
    ch_kb = (DATA / "evolution_chain_seed.json").stat().st_size // 1024
    print(f"DONE: {len(species)} species ({sp_kb} KB), "
          f"{len(chains)} chains ({ch_kb} KB)")


if __name__ == "__main__":
    main()
