"""Client for the external data sources: PokeAPI and Bulbapedia."""
import math
import hashlib
import json
import logging
import os
import re
import threading
import time
import unicodedata
from collections import OrderedDict
from django.conf import settings
from concurrent.futures import ThreadPoolExecutor, wait
from pathlib import Path
from urllib.parse import quote

import requests

from . import bulbapedia, store, supplements

POKEAPI_POKEMON = "https://pokeapi.co/api/v2/pokemon/{}"
POKEAPI_MOVE = "https://pokeapi.co/api/v2/move/{}"
POKEAPI_ABILITY = "https://pokeapi.co/api/v2/ability/{}"
POKEAPI_ITEM = "https://pokeapi.co/api/v2/item/{}"
POKEAPI_POKEDEX = "https://pokeapi.co/api/v2/pokedex/{}"
# Item sprites per game: the PokeAPI sprites repo keeps each generation's art
# in sprites/items/genN. Every game lists the folders to try in order (its own
# generation first, then the nearest ones), and the default sprite comes last.
ITEM_SPRITE_BASE = (
    "https://raw.githubusercontent.com/PokeAPI/sprites/master/sprites/items/"
)
# Games whose item list is much smaller than their generation's.
# For each game, the folders to try in order (own generation first), then the
# default sprite. Folders only hold the items that have art for that
# generation, so a missing file just moves on to the next candidate.
ITEM_SPRITE_FOLDERS = {
    "red-blue": ["gen1"],
    "yellow": ["gen1"],
    "gold-silver": ["gen2"],
    "crystal": ["gen2"],
    "ruby-sapphire": ["gen3"],
    "emerald": ["gen3"],
    "firered-leafgreen": ["gen3"],
    "diamond-pearl": ["gen4"],
    "platinum": ["gen4"],
    "heartgold-soulsilver": ["gen4"],
    "black-white": ["gen5"],
    "black-2-white-2": ["gen5"],
    "x-y": ["gen6"],
    "omega-ruby-alpha-sapphire": ["gen6"],
    "sun-moon": ["gen7"],
    "ultra-sun-ultra-moon": ["gen7"],
    "lets-go-pikachu-lets-go-eevee": ["gen7"],
    "sword-shield": ["gen8"],
    "brilliant-diamond-shining-pearl": ["gen8", "gen4"],
    "legends-arceus": ["gen8"],
    "scarlet-violet": ["gen9", "gen8"],
    "legends-za": ["gen9", "gen8"],
    "champions": ["gen9", "gen8"],
}
SPRITE_URL = (
    "https://raw.githubusercontent.com/PokeAPI/sprites/master/"
    "sprites/pokemon/{}.png"
)
HOME_SPRITE_URL = (
    "https://raw.githubusercontent.com/PokeAPI/sprites/master/"
    "sprites/pokemon/other/home/{}.png"
)
OFFICIAL_ART_URL = (
    "https://raw.githubusercontent.com/PokeAPI/sprites/master/"
    "sprites/pokemon/other/official-artwork/{}.png"
)
# Forms Pokémon HOME has no 3D render of (the ORAS-only Cosplay Pikachu): the
# lists show their official artwork rather than the 2D sprite.
_NO_HOME_FORMS = {
    "pikachu-" + _c for _c in (
        "cosplay", "rock-star", "belle", "pop-star", "phd", "libre")
}


# The Let's Go partner Pokémon look exactly like the normal ones, so their
# icons and list sprites are the normal Pokémon's.
_LOOKS_LIKE = {"pikachu-starter": 25, "eevee-starter": 133}


_FORM_FILES_CACHE = []


def _form_files():
    """data/form_sprite_files.json: which per-form files (\"493-fairy\") the
    sprite repo has, as sets. Committed because production cannot probe the
    repo. Keys: home, home_shiny, bw (Gen 5), bw_missing_ids."""
    if not _FORM_FILES_CACHE:
        raw = store.get("form_sprite_files.json") or {}
        _FORM_FILES_CACHE.append({k: set(raw.get(k) or [])
                                  for k in ("home", "home_shiny", "bw",
                                            "bw_missing_ids")})
    return _FORM_FILES_CACHE[0]


_BASE_BY_ID_CACHE = {}


def _base_name_by_id():
    """{id: the species' own name} for ids that several list entries share
    (Arceus' 18 plates, Vivillon's patterns, ...), from the committed list."""
    if not _BASE_BY_ID_CACHE:
        listed = store.get("pokemon_list.json") or []
        for e in listed if isinstance(listed, list) else []:
            pid, nm = str(e.get("id")), e.get("name") or ""
            if pid.isdigit() and int(pid) < 10000 and (
                    pid not in _BASE_BY_ID_CACHE
                    or len(nm) < len(_BASE_BY_ID_CACHE[pid])):
                _BASE_BY_ID_CACHE[pid] = nm
        _BASE_BY_ID_CACHE.setdefault("_", "")
    return _BASE_BY_ID_CACHE


def form_stem(name, pokemon_id, species_name=None):
    """Sprite-repo file stem of a form that shares its species' id: arceus-fairy
    -> \"493-fairy\" (the same naming as the Arceus Fairy form button).
    Anything else is just its id."""
    pid = str(pokemon_id)
    base = species_name or _base_name_by_id().get(pid) or ""
    if base and name and name != base and name.startswith(base + "-"):
        return "%s-%s" % (pid, name[len(base) + 1:])
    return pid


def form_home_url(stem, shiny=False):
    """The form's own HOME render, \"\" when the repo has none (ids and
    stems without a dash are always there)."""
    files = _form_files()
    if "-" in stem and stem not in files["home_shiny" if shiny else "home"]:
        return ""
    return (HOME_SPRITE_URL.format(stem) if not shiny else
            HOME_SPRITE_URL.format("shiny/" + stem))


def list_sprite(name, pokemon_id, two_d=""):
    """(sprite, fallbacks) a Pokémon has in the tables / team slots: its own
    3D HOME render (the form's own one — Fairy Arceus, not base Arceus), then
    the official artwork, and only then its 2D sprite. The fallbacks are
    space-separated; the page moves to the next one when an image does not
    load."""
    pokemon_id = _LOOKS_LIKE.get(name, pokemon_id)
    art = OFFICIAL_ART_URL.format(pokemon_id)
    if name in _NO_HOME_FORMS:   # HOME has no render of these at all
        return art, two_d or ""
    home = form_home_url(form_stem(name, pokemon_id)) \
        or HOME_SPRITE_URL.format(pokemon_id)
    return home, " ".join(u for u in (art, two_d) if u)


_BW_URL = ("https://raw.githubusercontent.com/PokeAPI/sprites/master/"
           "sprites/pokemon/versions/generation-v/black-white/{}.png")
# Gen 5-style sprites made by hand for forms the repo has none of
# (served from frontend/public/sprites/).
_PIXEL_OVERRIDES = {"zygarde-mega": "/sprites/zygarde-mega.png"}


def list_icon(name, pokemon_id):
    """(icon, fallbacks) for the search suggestions: a small Gen 5 pixel sprite
    (96x96, ~1 KB) instead of the 512x512 HOME render (~100 KB). PokeAPI has
    no smaller HOME render. Falls back to the plain 2D sprite, then HOME."""
    if name in _PIXEL_OVERRIDES:
        first, *rest = _PIXEL_OVERRIDES[name].split()
        return first, " ".join(rest + [HOME_SPRITE_URL.format(pokemon_id)])
    pokemon_id = str(_LOOKS_LIKE.get(name, pokemon_id))
    files = _form_files()
    stem = form_stem(name, pokemon_id)
    urls = []
    if stem != pokemon_id and stem in files["bw"]:
        urls.append(_BW_URL.format(stem))
    if pokemon_id not in files["bw_missing_ids"]:
        urls.append(_BW_URL.format(pokemon_id))
    urls.append(SPRITE_URL.format(pokemon_id))
    urls.append(HOME_SPRITE_URL.format(pokemon_id))
    return urls[0], " ".join(urls[1:])


POKEAPI_TYPE = "https://pokeapi.co/api/v2/type/{}"
POKEAPI_SPECIES = "https://pokeapi.co/api/v2/pokemon-species/{}"
POKEAPI_ENCOUNTERS = "https://pokeapi.co/api/v2/pokemon/{}/encounters"
TIMEOUT = 20

# Data scraped into JSON files by `manage.py load_extras` for the games
# PokeAPI has not filled in (Scarlet / Violet and Legends Z-A have many
# Pokemon with no Pokedex entry or no move list). Merged over PokeAPI's own
# data, never replacing it.
_DATA_DIR = Path(__file__).resolve().parent / "data"
_EXTRAS_CACHE = {}


_EXTRAS_TTL = 30    # seconds a worker keeps a document before re-reading the DB


def _load_extra(filename):
    """The stored document `filename` (store.py), {} when it does not exist.
    Re-read from the database every _EXTRAS_TTL seconds (and at once after
    this worker writes it), so a fresh scrape shows up quickly."""
    hit = _EXTRAS_CACHE.get(filename)
    if hit and time.monotonic() - hit[0] < _EXTRAS_TTL:
        return hit[1]
    data = store.get(filename)
    data = data if isinstance(data, dict) else {}
    _EXTRAS_CACHE[filename] = (time.monotonic(), data)
    return data

# Games shown as buttons on the Pokemon pages, newest first. Includes the
# spin-offs PokeAPI tracks (Colosseum, XD) and Pokemon Champions.
VERSION_GROUPS = [
    # Newest to oldest by original release date.
    ("champions", "Pokémon Champions"),
    ("legends-za", "Legends Z-A"),
    ("scarlet-violet", "Scarlet / Violet"),
    ("legends-arceus", "Legends Arceus"),
    ("brilliant-diamond-shining-pearl", "BDSP"),
    ("sword-shield", "Sword / Shield"),
    ("lets-go-pikachu-lets-go-eevee", "Let's Go"),
    ("ultra-sun-ultra-moon", "Ultra Sun / Ultra Moon"),
    ("sun-moon", "Sun / Moon"),
    ("omega-ruby-alpha-sapphire", "ORAS"),
    ("x-y", "X / Y"),
    ("black-2-white-2", "BW2"),
    ("black-white", "Black / White"),
    ("heartgold-soulsilver", "HGSS"),
    ("platinum", "Platinum"),
    ("diamond-pearl", "Diamond / Pearl"),
    ("emerald", "Emerald"),
    ("firered-leafgreen", "FireRed / LeafGreen"),
    ("ruby-sapphire", "Ruby / Sapphire"),
    ("crystal", "Crystal"),
    ("gold-silver", "Gold / Silver"),
    ("yellow", "Yellow"),
    ("red-blue", "Red / Blue"),
]

# PokeAPI spellings of the Champions entry under versions.generation-ix.
CHAMPIONS_SPRITE_KEYS = ("champions", "pokemon-champions")
ZA_SPRITE_KEY = "legends-za"
# PokeAPI has no sprites filed under these games, which reused the art of
# the game on the right (Black 2/White 2 use the Black/White sprites; Sun/
# Moon's renders are the ones PokeAPI files under Ultra Sun/Ultra Moon).
# Used only when the game has no sprite of its own.
SHARED_SPRITES = {
    "black-2-white-2": "black-white",
    "sun-moon": "ultra-sun-ultra-moon",
}
_SPRITE_REPO = (
    "https://raw.githubusercontent.com/PokeAPI/sprites/master/"
    "sprites/pokemon/versions/generation-ix/champions/"
)
# Gen IX art in the sprites repo is .webp (older generations are .png), so the
# real files are the .webp ones; the .png names are kept as a fallback in case
# the repo ever files a .png for a new Pokémon.
CHAMPIONS_SPRITE_URLS = (_SPRITE_REPO + "{}.webp", _SPRITE_REPO + "{}.png")
CHAMPIONS_SHINY_SPRITE_URLS = (
    _SPRITE_REPO + "shiny/{}.webp", _SPRITE_REPO + "shiny/{}.png")

def _roman(n):
    out = ""
    for v, s in ((10, "x"), (9, "ix"), (5, "v"), (4, "iv"), (1, "i")):
        while n >= v:
            out, n = out + s, n - v
    return out


GEN_KEYS = [
    "generation-i", "generation-ii", "generation-iii",
    "generation-iv", "generation-v", "generation-vi",
    "generation-vii", "generation-viii", "generation-ix",
]

GEN_SET_MAP = {
    "generation-ix": ["scarlet-violet"],
    "generation-viii": [
        "sword-shield", "legends-arceus",
        "brilliant-diamond-shining-pearl",
    ],
    "generation-vii": [
        "ultra-sun-ultra-moon", "sun-moon",
        "lets-go-pikachu-lets-go-eevee",
    ],
    "generation-vi": ["omega-ruby-alpha-sapphire", "x-y"],
    "generation-v": ["black-2-white-2", "black-white"],
    "generation-iv": [
        "diamond-pearl", "platinum", "heartgold-soulsilver",
    ],
    "generation-iii": [
        "emerald", "firered-leafgreen", "ruby-sapphire",
    ],
    "generation-ii": ["gold", "silver", "crystal"],
    "generation-i": ["red-blue", "yellow"],
}

# Games a move can appear in, newest first (used for the Moves page buttons).
MOVE_GAMES = [
    ("champions", "Pokémon Champions"),
    ("legends-za", "Legends Z-A"),
    ("scarlet-violet", "Scarlet / Violet"),
    ("legends-arceus", "Legends Arceus"),
    ("brilliant-diamond-shining-pearl", "BDSP"),
    ("sword-shield", "Sword / Shield"),
    ("lets-go-pikachu-lets-go-eevee", "Let's Go"),
    ("ultra-sun-ultra-moon", "Ultra Sun / Ultra Moon"),
    ("sun-moon", "Sun / Moon"),
    ("omega-ruby-alpha-sapphire", "ORAS"),
    ("x-y", "X / Y"),
    ("black-2-white-2", "BW2"),
    ("black-white", "Black / White"),
    ("heartgold-soulsilver", "HGSS"),
    ("platinum", "Platinum"),
    ("diamond-pearl", "Diamond / Pearl"),
    ("emerald", "Emerald"),
    ("firered-leafgreen", "FireRed / LeafGreen"),
    ("ruby-sapphire", "Ruby / Sapphire"),
    ("crystal", "Crystal"),
    ("gold-silver", "Gold / Silver"),
    ("yellow", "Yellow"),
    ("red-blue", "Red / Blue"),
]
# Games found by scripts/sync_games.py (new PokeAPI version groups), newest
# first: [{"key","label","gen","versions"}]. Read from the seed only, so it
# is safe at import. They are put in front of every game table here.
_AUTO_GAMES = store.seed_get("games_auto.json") or []
_AUTO_GAMES = [g for g in _AUTO_GAMES
               if g.get("key") and g["key"] not in dict(MOVE_GAMES)]
VERSION_GROUPS[:0] = [(g["key"], g["label"]) for g in _AUTO_GAMES]
MOVE_GAMES[:0] = [(g["key"], g["label"]) for g in _AUTO_GAMES]
for _g in _AUTO_GAMES:
    _gk = "generation-" + _roman(_g.get("gen") or 0) if _g.get("gen") else ""
    if _gk:
        if _gk not in GEN_KEYS:
            GEN_KEYS.append(_gk)
        GEN_SET_MAP.setdefault(_gk, []).append(_g["key"])
    _n = _g.get("gen") or 9
    ITEM_SPRITE_FOLDERS[_g["key"]] = ["gen%d" % _n, "gen%d" % max(_n - 1, 1)]
_GAME_LABELS = dict(MOVE_GAMES)
# oldest -> newest, so past_values can be applied in release order
_GAME_ORDER = [k for k, _ in reversed(MOVE_GAMES)]

# PokeAPI spellings that differ from the keys used in this project.
_VG_ALIASES = {
    "brilliant-diamond-and-shining-pearl":
        "brilliant-diamond-shining-pearl",
    "the-isle-of-armor": "sword-shield",
    "the-crown-tundra": "sword-shield",
    "gold": "gold-silver",
    "silver": "gold-silver",
    # DLC / alternate PokeAPI names folded into the game they belong to
    "the-teal-mask": "scarlet-violet",
    "the-indigo-disk": "scarlet-violet",
    "mega-dimension": "legends-za",
    "pokemon-champions": "champions",
}


def _norm_vg(name):
    return _VG_ALIASES.get(name, name)


def _en_text(entries, field):
    for entry in entries or []:
        lang = (entry.get("language") or {}).get("name")
        if lang == "en" and entry.get(field):
            return entry[field]
    return ""


def _latest_sprite(sprites, field="front_default"):
    versions = sprites.get("versions", {})
    for gen_key in reversed(GEN_KEYS):
        gen = versions.get(gen_key, {})
        for set_key in GEN_SET_MAP.get(gen_key, []):
            entry = gen.get(set_key, {})
            if isinstance(entry, dict) and entry.get(field):
                return entry[field]
    return sprites.get(field)


def _sprites_by_gen(sprites, field="front_default", merge_aliases=False):
    """Sprite URL per game. field="front_shiny" gives the shiny sprites.

    merge_aliases folds Gold and Silver into the single "gold-silver" key
    that the game buttons use (the Gold sprite wins).
    """
    versions = sprites.get("versions", {})
    result = {}
    for gen_key in GEN_KEYS:
        gen = versions.get(gen_key, {})
        for set_key in GEN_SET_MAP.get(gen_key, []):
            entry = gen.get(set_key, {})
            if isinstance(entry, dict) and entry.get(field):
                key = _norm_vg(set_key) if merge_aliases else set_key
                result.setdefault(key, entry[field])
    # Pokemon Champions sits in generation-ix but isn't in GEN_SET_MAP
    # (that map also drives the move pages, which don't list Champions).
    gen9 = versions.get("generation-ix", {})
    for champ_key in CHAMPIONS_SPRITE_KEYS:
        entry = gen9.get(champ_key, {})
        if isinstance(entry, dict) and entry.get(field):
            result.setdefault("champions", entry[field])
    # Legends Z-A is in generation-ix too (PokeAPI serves .webp renders).
    # Only a Pokemon that really has a Z-A sprite gets the entry.
    za = gen9.get(ZA_SPRITE_KEY, {})
    if isinstance(za, dict) and za.get(field):
        result.setdefault("legends-za", za[field])
    if merge_aliases:
        for game, source in SHARED_SPRITES.items():
            if game not in result and source in result:
                result[game] = result[source]
    return result


# Games newest first — the order "All games" checks a per-game sprite map in.
# Champions and Legends Z-A sit in generation ix; SV / the gen-iii-remakes
# follow. This mirrors the front end's GAME_ORDER.
_NEWEST_FIRST = [g["key"] for g in _AUTO_GAMES] + [
    "champions", "legends-za", "scarlet-violet",
    "legends-arceus", "brilliant-diamond-shining-pearl", "sword-shield",
    "lets-go-pikachu-lets-go-eevee", "ultra-sun-ultra-moon", "sun-moon",
    "omega-ruby-alpha-sapphire", "x-y", "black-2-white-2", "black-white",
    "heartgold-soulsilver", "platinum", "diamond-pearl",
    "emerald", "firered-leafgreen", "ruby-sapphire",
    "crystal", "gold-silver", "yellow", "red-blue",
]


def _latest_by_gen(sprites_by_gen):
    """The newest-generation sprite from a per-game map, walking
    `_NEWEST_FIRST` and returning the first one present.

    `_latest_sprite` only sees what PokeAPI's /pokemon/ JSON links, which
    omits Legends Z-A and Champions renders (those are added to the map by the
    fallbacks below). Walking the map itself newest-first is what lets
    "All games" pick the truly newest sprite — e.g. Mega Abomasnow's Z-A
    render over its old Sun / Moon one."""
    if not sprites_by_gen:
        return ""
    for game in _NEWEST_FIRST:
        url = sprites_by_gen.get(game)
        if url:
            return url
    return ""


# ---- probing raw sprite files, deterministically ---------------------------
# A sprite file either exists in the PokeAPI/sprites repo or it does not; that
# answer is stable, so it is cached on disk (the app's media dir, which
# survives redeploys) and reused. The result of one probe is one of:
#   True  -> the file exists (200)
#   False -> the file is absent (a definitive 404/403)
#   None  -> the check could not run (no network). Callers treat None as
#            "no answer yet" and simply omit the sprite for this request —
#            they never treat it as "the file is missing", so a Pokémon with a
#            real sprite cannot flicker to a greyed-out one on a bad request.
_URL_EXISTS_CACHE_FILE = "sprite_urls.json"
_URL_EXISTS_MEM = {}
_url_exists_mem_lock = threading.Lock()
_URL_EXISTS_LOADED_AT = 0.0
_URL_EXISTS_RELOAD = 3600   # seconds: pick up sprites refresh_data found


def _url_exists_read_all():
    table = {}
    # The seed: the sprite repo is probed for every Pokemon's Champions /
    # Z-A / HOME renders and shipped with the code, so pages load without
    # waiting on the sprite repo. It is the floor the runtime layer builds on.
    data = store.get("sprite_seed.json")
    if isinstance(data, dict):
        table = {str(k): bool(v) for k, v in data.items()}
    # Then whatever the runtime has learned (which wins over the seed).
    data = store.get(_URL_EXISTS_CACHE_FILE)
    if isinstance(data, dict):
        table.update({str(k): bool(v) for k, v in data.items()})
    return table


def _url_exists_write_all(table):
    store.put(_URL_EXISTS_CACHE_FILE, table)


def _url_exists(url):
    """True if the URL answers 200, False if it is a definitive 404/403,
    None when it could not be checked right now."""
    with _url_exists_mem_lock:
        if url in _URL_EXISTS_MEM:
            return _URL_EXISTS_MEM[url]
    # Seed the memory map once from the on-disk cache.
    if not _URL_EXISTS_MEM:
        with _url_exists_mem_lock:
            if not _URL_EXISTS_MEM:
                _URL_EXISTS_MEM.update(_url_exists_read_all())
                if _URL_EXISTS_MEM:
                    return _URL_EXISTS_MEM.get(url)
    try:
        r = requests.get(url, stream=True, timeout=2)
        r.close()
    except Exception:
        return None            # no network: unknown, try again next request
    if r.status_code == 200:
        result = True
    elif r.status_code in (403, 404):
        result = False         # the repo answers these definitively
    else:
        return None            # 5xx / 3xx ...: not a confident answer
    _persist_url_exists(url, result)
    return result


_SPRITE_SEED_FILE = "sprite_seed.json"
_sprite_seed_cache = None
_sprite_seed_lock = threading.Lock()


def _sprite_seed():
    """The committed sprite seed (data/sprite_seed.json): the probed
    existence of every Pokemon's Champions / Z-A / HOME render. Loaded once
    per worker and used as the floor of the sprite cache, so the site does
    not have to probe the sprite repo on every page load."""
    global _sprite_seed_cache
    if _sprite_seed_cache is not None:
        return _sprite_seed_cache
    with _sprite_seed_lock:
        if _sprite_seed_cache is None:
            data = store.get(_SPRITE_SEED_FILE)
            table = ({str(k): bool(v) for k, v in data.items()}
                     if isinstance(data, dict) else {})
            _sprite_seed_cache = table
    return _sprite_seed_cache


# The committed species + evolution-chain seeds. If PokeAPI cannot be reached,
# a fresh /pokemon-species/ or /evolution-chain/ request would fail and
# (because _get_json never caches failures) fail until it comes back — which
# would make the Form buttons and the evolution trees vanish on the live site. The on-VM runtime cache is the source of truth
# when it has a record (it wins, and it self-heals a bad seed); the committed
# seed is the floor, read once per worker, like the sprite seed.
_SPECIES_SEED_FILE = "species_seed.json"
_SPECIES_SEED_CACHE = None
_SPECIES_SEED_LOCK = threading.Lock()

_EVOLUTION_CHAIN_SEED_FILE = "evolution_chain_seed.json"
_EVOLUTION_CHAIN_SEED_CACHE = None
_EVOLUTION_CHAIN_SEED_LOCK = threading.Lock()


def _species_seed():
    """The committed species seed (data/species_seed.json): every species
    record trimmed to the fields the app reads, keyed by species name. The
    floor for _fetch_species when the runtime cache has no record."""
    global _SPECIES_SEED_CACHE
    if _SPECIES_SEED_CACHE is not None:
        return _SPECIES_SEED_CACHE
    with _SPECIES_SEED_LOCK:
        if _SPECIES_SEED_CACHE is None:
            data = store.get(_SPECIES_SEED_FILE)
            _SPECIES_SEED_CACHE = data if isinstance(data, dict) else {}
    return _SPECIES_SEED_CACHE


def _evolution_chain_seed():
    """The committed evolution-chain seed (data/evolution_chain_seed.json):
    every evolution chain the species reference, keyed by chain id (string),
    with the regional-only items already removed. The floor for _fetch_chain."""
    global _EVOLUTION_CHAIN_SEED_CACHE
    if _EVOLUTION_CHAIN_SEED_CACHE is not None:
        return _EVOLUTION_CHAIN_SEED_CACHE
    with _EVOLUTION_CHAIN_SEED_LOCK:
        if _EVOLUTION_CHAIN_SEED_CACHE is None:
            data = store.get(_EVOLUTION_CHAIN_SEED_FILE)
            _EVOLUTION_CHAIN_SEED_CACHE = (
                data if isinstance(data, dict) else {})
    return _EVOLUTION_CHAIN_SEED_CACHE


def _url_exists_cached(url):
    """Like _url_exists but never issues a new HTTP request: it reads the
    in-memory / on-disk cache only. For use on hot paths (the evolution tree
    probes every node) where a cold cache would turn one page load into
    dozens of slow probes. Falls back to the committed sprite seed, so the
    Champions / Z-A checks work from the first load even when the sprite
    repo cannot be reached. False when the URL is known to be absent
    or unknown."""
    global _URL_EXISTS_LOADED_AT
    if (_URL_EXISTS_MEM
            and time.monotonic() - _URL_EXISTS_LOADED_AT > _URL_EXISTS_RELOAD):
        with _url_exists_mem_lock:
            _URL_EXISTS_LOADED_AT = time.monotonic()
            _URL_EXISTS_MEM.update(_url_exists_read_all())
    with _url_exists_mem_lock:
        if url in _URL_EXISTS_MEM:
            return _URL_EXISTS_MEM[url]
    if not _URL_EXISTS_MEM:
        with _url_exists_mem_lock:
            if not _URL_EXISTS_MEM:
                _URL_EXISTS_MEM.update(_url_exists_read_all())
                _URL_EXISTS_LOADED_AT = time.monotonic()
                if url in _URL_EXISTS_MEM:
                    return _URL_EXISTS_MEM[url]
    return _sprite_seed().get(url, False)


def _persist_url_exists(url, result):
    with _url_exists_mem_lock:
        if _URL_EXISTS_MEM.get(url) == result:
            return             # unchanged; nothing to write
        _URL_EXISTS_MEM[url] = result
        table = dict(_URL_EXISTS_MEM)
    _url_exists_write_all(table)


def _sprite_probe_urls(pokemon_id):
    """Every sprite-repo URL the fallbacks and the evolution tree probe for a
    Pokémon: the Legends Z-A and Champions renders (normal and shiny), the
    Pokémon HOME render, and the official-artwork 2D render (the last-resort
    backup for forms with no HOME render, like the Pikachu cap / cosplay
    forms)."""
    pid = int(pokemon_id)
    urls = [
        "{}{}{}.{}".format(_ZA_SPRITE_REPO, folder, pid, ext)
        for folder in ("", "shiny/")
        for ext in ("png", "webp")
    ]
    urls += [tmpl.format(pid) for tmpl in CHAMPIONS_SPRITE_URLS]
    urls += [tmpl.format(pid) for tmpl in CHAMPIONS_SHINY_SPRITE_URLS]
    urls += [
        HOME_SPRITE_URL.format(pid),
        _OTHER_SPRITES.format("home", "shiny/", pid),
        OFFICIAL_ART_URL.format(pid),
        _OTHER_SPRITES.format("official-artwork", "shiny/", pid),
    ]
    return [u for u in urls if u]


def _prefetch_sprite_urls(pokemon_ids, max_workers=8, deadline=3.0):
    """Warm the sprite probe cache for a set of Pokémon in one round: the URLs
    are looked up in parallel so a cold cache costs a single network round-trip
    instead of dozens of sequential 5s-timeout probes (which is what made a
    detail page hang and, past the proxy timeout, 502 the whole request).
    Results persist to the on-disk cache, so the cache-only fallbacks and
    evolution-tree probes pick them up.

    URLs already in the cache (the committed seed covers every Pokemon's
    Champions / Z-A / HOME renders) are skipped entirely: with the seed,
    this function makes zero network calls at all. That matters because an
    abandoned probe thread cannot be killed in Python — it keeps its
    hanging connection open until it times out, and enough of them leak
    file descriptors to break every request in the worker. Fewer live
    probes, and a 2s probe timeout, keep the leak bounded even when a
    brand-new Pokemon needs probing. The round is capped at `deadline`
    seconds so a hanging connection can never hold the request."""
    urls = set()
    for pid in pokemon_ids:
        try:
            pid = int(pid)
        except (TypeError, ValueError):
            continue
        for u in _sprite_probe_urls(pid):
            if _url_exists_cached(u) is None:
                urls.add(u)
    if not urls:
        return
    pool = ThreadPoolExecutor(max_workers=max_workers)
    try:
        futures = [pool.submit(_url_exists, u) for u in urls]
        _, not_done = wait(futures, timeout=deadline)
        for f in not_done:
            f.cancel()
    finally:
        # Do NOT block on the stragglers: the point of the deadline is to
        # move on. The abandoned probes finish on their own (2s each) and
        # persist their result to the on-disk cache for the next load.
        pool.shutdown(wait=False, cancel_futures=True)


def _add_champions_fallback(pokemon_id, normal, shiny):
    """Fill in the Champions sprites when PokeAPI's JSON omits them.

    The files exist in the PokeAPI/sprites repo
    (versions/generation-ix/champions/<id>.{webp,png}) even when the
    /pokemon/ JSON doesn't link them. The probe is cache-only: the
    parallel prefetch in fetch_pokemon is the only thing that talks to
    the sprite repo, so this can never block a request on a hanging
    connection (which is what 502'd the page).
    """
    if not pokemon_id:
        return
    if "champions" not in normal:
        for tmpl in CHAMPIONS_SPRITE_URLS:
            url = tmpl.format(pokemon_id)
            if _url_exists_cached(url) is True:
                normal["champions"] = url
                break
    if "champions" in normal and "champions" not in shiny:
        for tmpl in CHAMPIONS_SHINY_SPRITE_URLS:
            url = tmpl.format(pokemon_id)
            if _url_exists_cached(url) is True:
                shiny["champions"] = url
                break


_ZA_SPRITE_REPO = (
    "https://raw.githubusercontent.com/PokeAPI/sprites/master/"
    "sprites/pokemon/versions/generation-ix/legends-za/"
)


def _add_za_fallback(pokemon_id, normal, shiny):
    """Fill in the Legends Z-A sprites when PokeAPI's JSON omits them.

    Newer forms (Mega Greninja...) have their Z-A render in the
    PokeAPI/sprites repo before the /pokemon/ JSON links it. The probe is
    cache-only (the prefetch is the only thing that talks to the sprite
    repo), so this can never block a request on a hanging connection.
    """
    if not pokemon_id:
        return
    for table, folder in ((normal, ""), (shiny, "shiny/")):
        if "legends-za" in table:
            continue
        if folder and "legends-za" not in normal:
            continue
        for ext in ("png", "webp"):
            url = "{}{}{}.{}".format(_ZA_SPRITE_REPO, folder, pokemon_id, ext)
            if _url_exists_cached(url):
                table["legends-za"] = url
                break


def _add_home_fallback(pokemon_id, normal, shiny, game="scarlet-violet"):
    """Give a game the Pokémon HOME render when PokeAPI has no sprite of the
    form for it (the Pikachu cap forms have none for Scarlet / Violet, though
    they are in it). The probe is cache-only: the prefetch is the only thing
    that talks to the sprite repo, so this never blocks a request."""
    if not pokemon_id or game in normal:
        return
    url = HOME_SPRITE_URL.format(pokemon_id)
    if _url_exists_cached(url):
        normal[game] = url
        if game not in shiny:
            shiny_url = _OTHER_SPRITES.format("home", "shiny/", pokemon_id)
            if _url_exists_cached(shiny_url):
                shiny[game] = shiny_url


def _add_champions_latest_fallback(present, normal, shiny):
    """Champions is in the roster (`present`) but PokeAPI has no Champions
    sprite yet: show the Pokémon's most recent sprite from another game
    until the Champions one is added."""
    if "champions" not in present or "champions" in normal:
        return
    for game in _NEWEST_FIRST:
        if game != "champions" and normal.get(game):
            normal["champions"] = normal[game]
            if shiny.get(game):
                shiny["champions"] = shiny[game]
            return


def _ability_slug(name):
    """"Power Construct" / "power_construct" / "Poké Ball" ->
    "power-construct" / "poke-ball" (PokeAPI's name format)."""
    slug = unicodedata.normalize("NFKD", name or "")
    slug = "".join(c for c in slug if not unicodedata.combining(c))
    slug = slug.strip().lower().replace("\u2019", "").replace("'", "")
    return "-".join(slug.replace("_", " ").split())


_MON_TYPE_CACHE = {}   # Pokemon id -> [type 1, type 2?], filled once from /type/


def _mon_type_map():
    """{Pokemon id: [type 1, type 2]} for every Pokemon and form, built from
    the 18 /type/ records (each lists its Pokemon with a slot of 1 or 2)."""
    if _MON_TYPE_CACHE:
        return _MON_TYPE_CACHE
    with ThreadPoolExecutor(max_workers=6) as pool:
        loaded = list(pool.map(
            lambda t: (t, _get_json(POKEAPI_TYPE.format(t))),
            MAX_MOVE_BY_TYPE,
        ))
    if not all(isinstance(d, dict) for _, d in loaded):
        return {}   # try again next time rather than cache a partial map
    slots = {}
    for type_name, d in loaded:
        for entry in d.get("pokemon") or []:
            pid = _mon_id((entry.get("pokemon") or {}).get("url"))
            if pid:
                slots.setdefault(pid, []).append(
                    (entry.get("slot") or 1, type_name)
                )
    for pid, found in slots.items():
        _MON_TYPE_CACHE[pid] = [t for _, t in sorted(found)]
    return _MON_TYPE_CACHE


_SPECIES_DEX_CACHE = {}   # species name -> National Dex number


def _species_dex_map():
    """{species name: National Dex number}, e.g. {"zygarde": 718}.

    Read once from PokeAPI's species list (a species id is its Dex number).
    If PokeAPI cannot be reached, it is guessed from data/pokemon_list.json
    ("deoxys-normal" -> "deoxys") and not cached, so a later call retries.
    """
    if _SPECIES_DEX_CACHE:
        return _SPECIES_DEX_CACHE
    found = {}
    # Through _get_json: cached on disk (the species list is immutable) and
    # throttled, so this never bursts the API.
    data = _get_json(POKEAPI_SPECIES.format("") + "?limit=3000")
    if data:
        for sp in data.get("results") or []:
            sid = _mon_id(sp.get("url"))
            if sid and sp.get("name"):
                found[sp["name"]] = sid
    if found:
        _SPECIES_DEX_CACHE.update(found)
        return _SPECIES_DEX_CACHE
    guess = {}
    listed = store.get("pokemon_list.json") or []
    for entry in listed if isinstance(listed, list) else []:
        try:
            pid = int(entry["id"])
        except (KeyError, TypeError, ValueError):
            continue
        if pid >= 10000:
            continue
        name = entry.get("name") or ""
        guess.setdefault(name, pid)
        if "-" in name:   # a default form: "deoxys-normal", "zygarde-50"
            guess.setdefault(name.rsplit("-", 1)[0], pid)
    return guess


def _dex_number(name, pid, species_dex):
    """National Dex number of a Pokemon / form: ids below 10000 already are
    the Dex number; a form (Mega, regional...) takes its species' number,
    found by dropping name parts until a species name matches. The id may
    arrive as a string (the cached pokemon list stores it that way), so
    coerce before the numeric compare — a str < int comparison raises."""
    if pid is not None and not isinstance(pid, int) and str(pid).isdigit():
        pid = int(pid)
    if pid and pid < 10000:
        return pid
    parts = (name or "").split("-")
    while parts:
        hit = species_dex.get("-".join(parts))
        if hit:
            return hit
        parts.pop()
    return pid


def _add_types(mons):
    """Give each {id, ...} Pokemon dict a type1 and type2 ("" when none),
    plus its National Dex number as "dex" (a Mega has its own id but shares
    its base Pokemon's Dex number)."""
    types = _mon_type_map()
    species_dex = _species_dex_map()
    for m in mons:
        # Every Pokémon shows its 3D render in the lists (its 2D sprite is
        # the fallback when HOME has no render of that form).
        if m.get("id"):
            m["sprite"], m["sprite_alt"] = list_sprite(
                m.get("name"), m["id"], m.get("sprite") or "")
            m["sprite_3d"] = True
            # small pixel icon for the search suggestions (§26)
            m["sprite_sm"], m["sprite_sm_alt"] = list_icon(
                m.get("name"), m["id"])
        t = types.get(m["id"], [])
        m["type1"] = t[0] if len(t) > 0 else ""
        m["type2"] = t[1] if len(t) > 1 else ""
        m["dex"] = _dex_number(m.get("name"), m["id"], species_dex)
    return mons


def _fetch_ability_pokeapi(name):
    # Through _get_json: cached + throttled (the ability record is immutable).
    data = _get_json(POKEAPI_ABILITY.format(quote(_ability_slug(name))))
    if not isinstance(data, dict):
        return None
    effect = ""
    for entry in data.get("effect_entries", []):
        if entry.get("language", {}).get("name") == "en":
            effect = entry.get("effect", "")
            break
    if not effect:
        # Newer abilities have no long effect text; use the in-game text.
        for entry in reversed(data.get("flavor_text_entries", [])):
            if entry.get("language", {}).get("name") == "en":
                effect = " ".join(
                    (entry.get("flavor_text") or "").split()
                )
                break
    generation = (data.get("generation") or {}).get("name") or ""
    mons = []
    for entry in data.get("pokemon") or []:
        mon = entry.get("pokemon") or {}
        url = (mon.get("url") or "").rstrip("/")
        mon_id = url.rsplit("/", 1)[-1]
        if not mon.get("name") or not mon_id.isdigit():
            continue
        mons.append({
            "id": int(mon_id),
            "name": mon["name"],
            "hidden": bool(entry.get("is_hidden")),
            "sprite": SPRITE_URL.format(mon_id),
        })
    _add_types(mons)
    mons.sort(key=lambda m: (m["dex"], m["id"], m["hidden"]))
    return {
        "id": data.get("id"),
        "name": data.get("name"),
        "effect": effect,
        "pokemon": mons,
        "generation": generation.replace("generation-", "").upper(),
        "pokemon_count": len(data.get("pokemon") or []) or None,
    }


def _ability_additions(slug):
    """Forms that get ability `slug` from the form additions (the static ones
    plus form_ability_additions_auto.json, written by the nightly sync):
    [(form, hidden, effect, extra_games)]. The auto ones are Champions-only."""
    rows = []
    auto = _load_extra("form_ability_additions_auto.json")
    for form in set(auto) | set(_FORM_ABILITY_ADDITIONS):
        for a in _form_additions(form):
            if a[0] == slug:
                rows.append((form, a[1], a[2],
                             ["champions"] if form in auto and a[3] is None else []))
    return rows


def extra_ability_names():
    """Ability slugs that only exist in the form additions (PokeAPI lacks
    them), so the Abilities tab can list them."""
    names = set(_load_extra("showdown_abilities_auto.json"))
    for form in set(_load_extra("form_ability_additions_auto.json")) | set(_FORM_ABILITY_ADDITIONS):
        names.update(a[0] for a in _form_additions(form))
    return names


def extra_moves():
    """Moves PokeAPI lacks: the ones the nightly sync takes from Showdown
    (showdown_moves_auto.json) plus the hand-kept supplements, which win."""
    return {**_load_extra("showdown_moves_auto.json"), **supplements.EXTRA_MOVES}


def showdown_items():
    """Items PokeAPI lacks (showdown_items_auto.json: slug -> {name, effect})."""
    return _load_extra("showdown_items_auto.json")


def _showdown_item(slug):
    """An item PokeAPI has no record of, built from Showdown's data."""
    info = showdown_items().get(slug)
    if info is None:
        return None
    effect = info.get("effect") or ""
    return {
        "id": 0, "name": slug,
        "english_name": info.get("name") or slug.replace("-", " ").title(),
        "tags": [], "target_info": None, "category": "held item",
        "cost": None, "fling_power": None, "sprite": "", "effect": effect,
        "attributes": [], "z_moves": [], "battle": True,
        "games": [{"key": "champions", "label": "Pokémon Champions",
                   "text": effect, "sprites": [], "effect": ""}],
    }


def _fetch_ability(name):
    """PokeAPI's ability record, plus the forms (and, for an ability PokeAPI
    does not have yet, the whole record) from the form additions."""
    detail = _fetch_ability_pokeapi(name)
    slug = _ability_slug(name)
    extra = _ability_additions(slug)
    sd_effect = _load_extra("showdown_abilities_auto.json").get(slug)
    if not extra and sd_effect is None:
        return detail
    if detail is None:
        detail = {"id": None, "name": slug, "effect": "", "pokemon": [],
                  "generation": "IX", "pokemon_count": None}
    else:
        detail = dict(detail)
        detail["pokemon"] = [dict(m) for m in detail.get("pokemon") or []]
    if not detail.get("effect"):
        detail["effect"] = sd_effect or next((e for _, _, e, _ in extra if e), "")
    have = {m["name"]: m for m in detail["pokemon"]}
    ids = {p["name"]: p["id"] for p in store.get("pokemon_list.json") or []}
    new = []
    for form, hidden, _, games in extra:
        if form in have:
            if games:
                have[form]["extra_games"] = games
            continue
        pid = str(ids.get(form) or "")
        if not pid.isdigit():
            continue
        new.append({"id": int(pid), "name": form, "hidden": bool(hidden),
                    "sprite": SPRITE_URL.format(pid), "extra_games": games})
    _add_types(new)
    detail["pokemon"] += new
    detail["pokemon"].sort(key=lambda m: (m.get("dex") or 0, m["id"], m["hidden"]))
    detail["pokemon_count"] = len(detail["pokemon"])
    return detail


# An item counts as a battle item when PokeAPI says it can be used in battle
# or does something while held. Tweak this tuple to widen or narrow the tab.
BATTLE_ITEM_ATTRIBUTES = (
    "usable-in-battle", "holdable-passive", "holdable-active",
)

# Mega Stones. PokeAPI only tags them "holdable" (not passive/active), so the
# attribute lookup misses every one of them. They are listed by name here and
# fetch_item() also recognises the "mega-stones" category.
MEGA_STONES = (
    "absolite", "absolite-z", "abomasite", "aerodactylite", "aggronite",
    "alakazite", "altarianite", "ampharosite", "audinite", "banettite",
    "barbaracite", "baxcalibrite", "beedrillite", "blastoisinite",
    "blazikenite", "cameruptite", "chandelurite", "charizardite-x",
    "charizardite-y", "chesnaughtite", "chimechite", "clefablite",
    "crabominite", "darkranite", "delphoxite", "diancite", "dragalgite",
    "dragoninite", "drampanite", "eelektrossite", "emboarite", "excadrite",
    "falinksite", "feraligite", "floettite", "froslassite", "galladite",
    "garchompite", "garchompite-z", "gardevoirite", "gengarite",
    "glalitite", "glimmoranite", "golisopite", "golurkite", "greninjite",
    "gyaradosite", "hawluchanite", "heatranite", "heracronite",
    "houndoominite", "kangaskhanite", "latiasite", "latiosite", "lopunnite",
    "lucarionite", "lucarionite-z", "magearnite", "malamarite", "manectite",
    "mawilite", "medichamite", "meganiumite", "meowsticite", "metagrossite",
    "mewtwonite-x", "mewtwonite-y", "pidgeotite", "pinsirite", "pyroarite",
    "raichunite-x", "raichunite-y", "sablenite", "salamencite",
    "sceptilite", "scizorite", "scolipite", "scovillainite", "scraftinite",
    "sharpedonite", "skarmorite", "slowbronite", "staraptite", "starminite",
    "steelixite", "swampertite", "tatsugirinite", "tyranitarite",
    "venusaurite", "victreebelite", "zeraorite", "zygardite",
)

# Newer battle items that PokeAPI has but has not tagged with any of the
# attributes above, so the attribute lookup misses them (Covert Cloak, Ability
# Shield...). Add a name here to make an item searchable in the Items tab.
BATTLE_ITEM_EXTRAS = (
    "ability-shield", "covert-cloak", "clear-amulet", "punching-glove",
    "loaded-dice", "booster-energy", "mirror-herb", "adrenaline-orb",
    "blunder-policy", "room-service", "throat-spray", "eject-pack",
    "utility-umbrella", "heavy-duty-boots", "protective-pads",
    "terrain-extender", "cornerstone-mask", "wellspring-mask",
    "hearthflame-mask", "fairy-feather",
    # Legends: Arceus items that transform a Pokémon (not true held items)
    "legend-plate", "griseous-core", "adamant-crystal", "lustrous-globe",
    # plain held items that boost Dialga's / Palkia's moves
    "adamant-orb", "lustrous-orb",
    # species-specific held items
    "soul-dew", "light-ball", "lucky-punch", "metal-powder", "thick-club",
    "stick", "quick-powder",
) + MEGA_STONES

# Z-Crystals (Sun / Moon, Ultra Sun / Ultra Moon). PokeAPI files each one as
# "<name>--held" (the in-battle item) and "<name>--bag" (the key-item copy),
# and only tags them "holdable", so they are listed here by their plain name.
# Ilima's Normalium Z has just the one entry.
Z_CRYSTALS = (
    "aloraichium-z", "buginium-z", "darkinium-z", "decidium-z",
    "dragonium-z", "eevium-z", "electrium-z", "fairium-z", "fightinium-z",
    "firium-z", "flyinium-z", "ghostium-z", "grassium-z", "groundium-z",
    "icium-z", "ilimas-normalium-z", "incinium-z", "kommonium-z",
    "lunalium-z", "lycanium-z", "marshadium-z", "mewnium-z", "mimikium-z",
    "normalium-z", "pikanium-z", "pikashunium-z", "poisonium-z",
    "primarium-z", "psychium-z", "rockium-z", "snorlium-z",
    "solganium-z", "steelium-z", "tapunium-z", "ultranecrozium-z",
    "waterium-z",
)
BATTLE_ITEM_EXTRAS = BATTLE_ITEM_EXTRAS + Z_CRYSTALS

# Items that make a Pokémon evolve (tagged "Evolution" in the Items tab). Every
# item an evolution line points at has to be in here, so the item above the
# arrow on the Details tab opens a real entry. PokeAPI's names, not the
# in-game ones ("up-grade" is the Upgrade).
EVOLUTION_ITEMS = (
    # evolution stones
    "fire-stone", "water-stone", "thunder-stone", "leaf-stone", "moon-stone",
    "sun-stone", "shiny-stone", "dusk-stone", "dawn-stone", "ice-stone",
    "oval-stone",
    # held while trading (or levelling up), or used on the Pokémon
    "kings-rock", "metal-coat", "dragon-scale", "up-grade", "protector",
    "electirizer", "magmarizer", "razor-claw", "razor-fang", "reaper-cloth",
    "deep-sea-tooth", "deep-sea-scale", "prism-scale", "dubious-disc",
    "sachet", "whipped-dream", "linking-cord",
    # newer games (Sword / Shield, Legends: Arceus, Scarlet / Violet)
    "sweet-apple", "tart-apple", "syrupy-apple", "cracked-pot",
    "chipped-pot", "galarica-cuff", "galarica-wreath", "black-augurite",
    "peat-block", "auspicious-armor", "malicious-armor",
    "scroll-of-darkness", "scroll-of-waters", "leaders-crest",
    "unremarkable-teacup", "masterpiece-teacup", "metal-alloy",
    # Milcery spins into Alcremie while holding one of these
    "strawberry-sweet", "love-sweet", "berry-sweet", "clover-sweet",
    "flower-sweet", "star-sweet", "ribbon-sweet",
)

# Items that change a Pokémon's form (tagged "Form changing"): Mega Stones,
# the Primal Reversion orbs, the Arceus plates, Silvally memories, Genesect
# drives, and the other items that swap a Pokémon's form or forme.
FORM_CHANGE_ITEMS = MEGA_STONES + (
    "red-orb", "blue-orb",
    # The Adamant / Lustrous Orbs only boost Dialga's / Palkia's moves; it is
    # the Adamant Crystal / Lustrous Globe that change their form.
    "griseous-orb",
    "griseous-core", "adamant-crystal", "lustrous-globe",
    "flame-plate", "splash-plate", "zap-plate", "meadow-plate",
    "icicle-plate", "fist-plate", "toxic-plate", "earth-plate", "sky-plate",
    "mind-plate", "insect-plate", "stone-plate", "spooky-plate",
    "draco-plate", "dread-plate", "iron-plate", "pixie-plate", "blank-plate",
    "legend-plate",
    "fighting-memory", "flying-memory", "poison-memory", "ground-memory",
    "rock-memory", "bug-memory", "ghost-memory", "steel-memory",
    "fire-memory", "water-memory", "grass-memory", "electric-memory",
    "psychic-memory", "ice-memory", "dragon-memory", "dark-memory",
    "fairy-memory",
    "burn-drive", "chill-drive", "douse-drive", "shock-drive",
    "rusted-sword", "rusted-shield",
    "wellspring-mask", "hearthflame-mask", "cornerstone-mask",
    "reveal-glass", "gracidea", "dna-splicers", "prison-bottle", "meteorite",
    "red-nectar", "yellow-nectar", "pink-nectar", "purple-nectar",
    "zygarde-cube", "rotom-catalog", "ultranecrozium-z",
    "n-solarizer", "n-lunarizer", "reins-of-unity",
    # the Origin-form orbs
    "adamant-orb", "lustrous-orb",
)
_EVOLUTION_ITEM_SET = frozenset(EVOLUTION_ITEMS)
# Mega Stones only carry the Evolution tag (Mega Evolution), not this one
_FORM_CHANGE_ITEM_SET = frozenset(FORM_CHANGE_ITEMS) - frozenset(MEGA_STONES)
# Key items (bag items that are not held) that change a Pokémon's form.
KEY_ITEMS = frozenset((
    "reveal-glass", "gracidea", "dna-splicers", "prison-bottle", "meteorite",
    "red-nectar", "yellow-nectar", "pink-nectar", "purple-nectar",
    "zygarde-cube", "rotom-catalog", "n-solarizer", "n-lunarizer",
    "reins-of-unity", "legend-plate",
))
ITEM_TAG_LABELS = {"evolution": "Evolution", "form": "Form changing",
                   "key": "Key item"}

# Both kinds are searchable in the Items tab, whatever PokeAPI tags them.
BATTLE_ITEM_EXTRAS = BATTLE_ITEM_EXTRAS + EVOLUTION_ITEMS + FORM_CHANGE_ITEMS


def item_tag_keys(name):
    """["evolution"], ["form"] or [] for an item's PokeAPI name."""
    plain = _plain_item_name(name)
    keys = []
    # Mega Stones count as evolution stones (Mega Evolution)
    if plain in _EVOLUTION_ITEM_SET or plain in MEGA_STONES:
        keys.append("evolution")
    if plain in _FORM_CHANGE_ITEM_SET and plain not in MEGA_STONES:
        keys.append("form")
    if plain in KEY_ITEMS:
        keys.append("key")
    return keys


HELD_BATTLE_CATEGORIES = frozenset({
    "held-items", "type-enhancement", "type-protection", "plates",
    "in-a-pinch", "picky-healing", "scarves", "choice", "bad-held-items",
    "medicine", "other",   # medicine/other = held berries
})


def is_battle_item(name, category, uses):
    """Curated evolution / form / Mega / Z items, or a held-only item that
    helps in battle (no X items, potions, balls, vitamins, EV gear)."""
    if name in BATTLE_ITEM_EXTRAS:
        return True
    return category in HELD_BATTLE_CATEGORIES and "battle" not in uses


def _plain_item_name(name):
    """"firium-z--held" -> "firium-z" (the --bag copies are not shown)."""
    return ((name or "").replace("--held", "").replace("--merge", "")
            .replace("--split", ""))


# ---- which Pokémon an item acts on, game by game ----------------------------
# Form-changing and evolution items list the Pokémon they work on. Each
# Pokémon carries the games the item does its job for it in, so the item page
# can show "In <game>, this item changes the form of ..." for the game picked.
#
# A target is a PokeAPI Pokémon name, or (name, games) when the item only works
# on that Pokémon in some games. "games" of the spec is the default for every
# target; None means every game the item itself is in. Whatever the list says,
# a Pokémon is only listed for games it is actually in.
_G_ORB_DP = (
    "diamond-pearl", "platinum", "heartgold-soulsilver",
    "brilliant-diamond-shining-pearl",
)
_G_PLATES = (
    "diamond-pearl", "platinum", "heartgold-soulsilver", "black-white",
    "black-2-white-2", "x-y", "omega-ruby-alpha-sapphire", "sun-moon",
    "ultra-sun-ultra-moon",
)
_G_MEGA = (
    "x-y", "omega-ruby-alpha-sapphire", "sun-moon", "ultra-sun-ultra-moon",
    "lets-go-pikachu-lets-go-eevee", "legends-za",
)
_G_NEW_MEGA = ("legends-za",)
_G_GEN8_PLUS = ("sword-shield", "legends-arceus", "scarlet-violet",
                "legends-za")


def _target_spec(kind, pokemon, games=None):
    return {"kind": kind, "pokemon": list(pokemon),
            "games": tuple(games) if games else None}


_ITEM_TARGETS = {
    # -- items that change a Pokémon's form --
    "red-orb": _target_spec("form", ["groudon"], (
        "omega-ruby-alpha-sapphire", "ultra-sun-ultra-moon")),
    "blue-orb": _target_spec("form", ["kyogre"], (
        "omega-ruby-alpha-sapphire", "ultra-sun-ultra-moon")),
    "griseous-orb": _target_spec("form", ["giratina"], (
        "platinum", "heartgold-soulsilver", "black-white", "black-2-white-2",
        "brilliant-diamond-shining-pearl")),
    "griseous-core": _target_spec("form", ["giratina"], (
        "legends-arceus", "scarlet-violet")),
    "adamant-crystal": _target_spec("form", ["dialga"], (
        "legends-arceus", "scarlet-violet")),
    "lustrous-globe": _target_spec("form", ["palkia"], (
        "legends-arceus", "scarlet-violet")),
    "legend-plate": _target_spec("form", ["arceus"], ("legends-arceus",)),
    "rusted-sword": _target_spec("form", ["zacian"], ("sword-shield",)),
    "rusted-shield": _target_spec("form", ["zamazenta"], ("sword-shield",)),
    "prison-bottle": _target_spec("form", ["hoopa"], (
        "omega-ruby-alpha-sapphire", "sun-moon", "ultra-sun-ultra-moon")),
    "gracidea": _target_spec("form", ["shaymin"], (
        "platinum", "heartgold-soulsilver", "black-white", "black-2-white-2",
        "x-y", "omega-ruby-alpha-sapphire", "sun-moon", "sword-shield",
        "legends-arceus")),
    "reveal-glass": _target_spec(
        "form", ["tornadus", "thundurus", "landorus", "enamorus"], (
            "black-white", "black-2-white-2", "omega-ruby-alpha-sapphire",
            "sun-moon", "ultra-sun-ultra-moon", "sword-shield",
            "legends-arceus", "scarlet-violet")),
    "dna-splicers": _target_spec("form", [
        "kyurem", "kyurem-black", "kyurem-white"], (
        "black-2-white-2", "x-y", "omega-ruby-alpha-sapphire",
        "sun-moon", "ultra-sun-ultra-moon", "sword-shield")),
    "meteorite": _target_spec("form", ["deoxys"], (
        "firered-leafgreen", "omega-ruby-alpha-sapphire",
        "ultra-sun-ultra-moon")),
    "zygarde-cube": _target_spec("form", ["zygarde"], (
        "sun-moon", "ultra-sun-ultra-moon")),
    "rotom-catalog": _target_spec("form", ["rotom"], (
        "sun-moon", "ultra-sun-ultra-moon", "sword-shield",
        "scarlet-violet")),
    "ultranecrozium-z": _target_spec(
        "form", ["necrozma-dusk", "necrozma-dawn"], ("ultra-sun-ultra-moon",)),
    "wellspring-mask": _target_spec("form", ["ogerpon"], ("scarlet-violet",)),
    "hearthflame-mask": _target_spec("form", ["ogerpon"], ("scarlet-violet",)),
    "cornerstone-mask": _target_spec("form", ["ogerpon"], ("scarlet-violet",)),
    "red-nectar": _target_spec("form", ["oricorio"], (
        "sun-moon", "ultra-sun-ultra-moon")),
    "yellow-nectar": _target_spec("form", ["oricorio"], (
        "sun-moon", "ultra-sun-ultra-moon")),
    "pink-nectar": _target_spec("form", ["oricorio"], (
        "sun-moon", "ultra-sun-ultra-moon")),
    "purple-nectar": _target_spec("form", ["oricorio"], (
        "sun-moon", "ultra-sun-ultra-moon")),
    # -- items that make a Pokémon evolve (games = where the Pokémon is) --
    "fire-stone": _target_spec("evolution", [
        "vulpix", "growlithe", "eevee", "pansear", "capsakid"]),
    "water-stone": _target_spec("evolution", [
        "poliwhirl", "shellder", "staryu", "eevee", "lombre", "panpour"]),
    "thunder-stone": _target_spec("evolution", ["pikachu", "eevee", "eelektrik"]),
    "leaf-stone": _target_spec("evolution", [
        "gloom", "weepinbell", "exeggcute", "nuzleaf", "pansage",
        ("eevee", _G_GEN8_PLUS), "voltorb"]),
    "moon-stone": _target_spec("evolution", [
        "nidorina", "nidorino", "clefairy", "jigglypuff", "skitty", "munna"]),
    "sun-stone": _target_spec("evolution", [
        "gloom", "sunkern", "cottonee", "petilil", "helioptile"]),
    "shiny-stone": _target_spec("evolution", [
        "togetic", "roselia", "minccino", "floette"]),
    "dusk-stone": _target_spec("evolution", [
        "murkrow", "misdreavus", "lampent", "doublade"]),
    "dawn-stone": _target_spec("evolution", ["kirlia", "snorunt"]),
    "ice-stone": _target_spec("evolution", [
        "vulpix-alola", "sandshrew-alola", "darumaka-galar",
        ("eevee", _G_GEN8_PLUS)]),
    "oval-stone": _target_spec("evolution", ["happiny"]),
    "kings-rock": _target_spec("evolution", ["poliwhirl", "slowpoke"]),
    "metal-coat": _target_spec("evolution", ["onix", "scyther"]),
    "dragon-scale": _target_spec("evolution", ["seadra"]),
    "up-grade": _target_spec("evolution", ["porygon"]),
    "dubious-disc": _target_spec("evolution", ["porygon2"]),
    "protector": _target_spec("evolution", ["rhydon"]),
    "electirizer": _target_spec("evolution", ["electabuzz"]),
    "magmarizer": _target_spec("evolution", ["magmar"]),
    "razor-claw": _target_spec("evolution", ["sneasel", "sneasel-hisui"]),
    "razor-fang": _target_spec("evolution", ["gligar"]),
    "reaper-cloth": _target_spec("evolution", ["dusclops"]),
    "deep-sea-tooth": _target_spec("evolution", ["clamperl"]),
    "deep-sea-scale": _target_spec("evolution", ["clamperl"]),
    "prism-scale": _target_spec("evolution", ["feebas"]),
    "sachet": _target_spec("evolution", ["spritzee"]),
    "whipped-dream": _target_spec("evolution", ["swirlix"]),
    "linking-cord": _target_spec("evolution", [
        "kadabra", "machoke", "graveler", "haunter", "boldore", "gurdurr",
        "phantump", "pumpkaboo"], ("legends-arceus", "scarlet-violet")),
    "sweet-apple": _target_spec("evolution", ["applin"], (
        "sword-shield", "scarlet-violet")),
    "tart-apple": _target_spec("evolution", ["applin"], (
        "sword-shield", "scarlet-violet")),
    "syrupy-apple": _target_spec("evolution", ["applin"], ("scarlet-violet",)),
    "cracked-pot": _target_spec("evolution", ["sinistea"], (
        "sword-shield", "scarlet-violet")),
    "chipped-pot": _target_spec("evolution", ["sinistea"], (
        "sword-shield", "scarlet-violet")),
    "galarica-cuff": _target_spec("evolution", ["slowpoke-galar"], (
        "sword-shield",)),
    "galarica-wreath": _target_spec("evolution", ["slowpoke-galar"], (
        "sword-shield",)),
    "black-augurite": _target_spec("evolution", ["scyther"], (
        "legends-arceus", "scarlet-violet")),
    "peat-block": _target_spec("evolution", ["ursaring"], (
        "legends-arceus", "scarlet-violet")),
    "auspicious-armor": _target_spec("evolution", ["charcadet"], (
        "scarlet-violet",)),
    "malicious-armor": _target_spec("evolution", ["charcadet"], (
        "scarlet-violet",)),
    "scroll-of-darkness": _target_spec("evolution", ["kubfu"], ("sword-shield",)),
    "scroll-of-waters": _target_spec("evolution", ["kubfu"], ("sword-shield",)),
    "leaders-crest": _target_spec("evolution", ["bisharp"], ("scarlet-violet",)),
    "unremarkable-teacup": _target_spec("evolution", ["poltchageist"], (
        "scarlet-violet",)),
    "masterpiece-teacup": _target_spec("evolution", ["poltchageist"], (
        "scarlet-violet",)),
    "metal-alloy": _target_spec("evolution", ["duraludon"], ("scarlet-violet",)),
}
for _sweet in ("strawberry-sweet", "love-sweet", "berry-sweet",
               "clover-sweet", "flower-sweet", "star-sweet", "ribbon-sweet"):
    _ITEM_TARGETS[_sweet] = _target_spec("evolution", ["milcery"], (
        "sword-shield", "scarlet-violet"))

# Mega Stone -> the Pokémon that holds it, where the stone's name does not
# simply end in "ite" ("charizardite-x" and the like are handled below).
_MEGA_STONE_HOLDER = {
    "absolite": "absol", "abomasite": "abomasnow", "aerodactylite":
    "aerodactyl", "aggronite": "aggron", "alakazite": "alakazam",
    "altarianite": "altaria", "ampharosite": "ampharos",
    "audinite": "audino", "banettite": "banette",
    "barbaracite": "barbaracle", "beedrillite": "beedrill",
    "blastoisinite": "blastoise", "blazikenite": "blaziken",
    "cameruptite": "camerupt", "chandelurite": "chandelure",
    "chesnaughtite": "chesnaught", "chimechite": "chimecho",
    "clefablite": "clefable", "crabominite": "crabominable",
    "darkranite": "darkrai", "delphoxite": "delphox", "diancite": "diancie",
    "dragalgite": "dragalge", "dragoninite": "dragonite",
    "drampanite": "drampa", "eelektrossite": "eelektross",
    "emboarite": "emboar", "excadrite": "excadrill", "falinksite": "falinks",
    "feraligite": "feraligatr", "floettite": "floette",
    "froslassite": "froslass", "galladite": "gallade",
    "garchompite": "garchomp", "glalitite": "glalie",
    "glimmoranite": "glimmora", "golisopite": "golisopod",
    "golurkite": "golurk", "greninjite": "greninja",
    "gyaradosite": "gyarados", "hawluchanite": "hawlucha",
    "heatranite": "heatran", "heracronite": "heracross",
    "houndoominite": "houndoom", "kangaskhanite": "kangaskhan",
    "latiasite": "latias", "latiosite": "latios", "lopunnite": "lopunny",
    "lucarionite": "lucario", "magearnite": "magearna",
    "malamarite": "malamar", "manectite": "manectric", "mawilite": "mawile",
    "medichamite": "medicham", "meganiumite": "meganium",
    "meowsticite": "meowstic", "metagrossite": "metagross",
    "pidgeotite": "pidgeot", "pinsirite": "pinsir", "pyroarite": "pyroar",
    "sablenite": "sableye", "salamencite": "salamence",
    "sceptilite": "sceptile", "scizorite": "scizor",
    "scolipite": "scolipede", "scovillainite": "scovillain",
    "scraftinite": "scrafty", "sharpedonite": "sharpedo",
    "skarmorite": "skarmory", "slowbronite": "slowbro",
    "staraptite": "staraptor", "starminite": "starmie",
    "steelixite": "steelix", "swampertite": "swampert",
    "tatsugirinite": "tatsugiri", "tyranitarite": "tyranitar",
    "venusaurite": "venusaur", "victreebelite": "victreebel",
    "zeraorite": "zeraora", "zygardite": "zygarde-complete",
    "charizardite-x": "charizard", "charizardite-y": "charizard",
    "mewtwonite-x": "mewtwo", "mewtwonite-y": "mewtwo",
    "raichunite-x": "raichu", "raichunite-y": "raichu",
    "absolite-z": "absol", "garchompite-z": "garchomp",
    "lucarionite-z": "lucario", "baxcalibrite": "baxcalibur",
    "gardevoirite": "gardevoir", "gengarite": "gengar",
}
# The Mega Evolutions that only exist in Legends Z-A (and Champions)
_NEW_MEGA_STONES = {
    "clefablite", "victreebelite", "starminite", "dragoninite",
    "meganiumite", "feraligite", "skarmorite", "froslassite", "emboarite",
    "excadrite", "scolipite", "scraftinite", "eelektrossite", "chandelurite",
    "chesnaughtite", "delphoxite", "greninjite", "pyroarite", "floettite",
    "malamarite", "barbaracite", "dragalgite", "hawluchanite", "zygardite",
    "drampanite", "falinksite", "raichunite-x", "raichunite-y",
    "chimechite", "absolite-z", "staraptite", "garchompite-z",
    "lucarionite-z", "heatranite", "darkranite", "golurkite", "meowsticite",
    "crabominite", "golisopite", "magearnite", "scovillainite",
    "glimmoranite", "tatsugirinite", "baxcalibrite",
}
# Arceus' Plates (Judgment / Multitype): same Pokémon, one type per plate
for _plate in (
        "flame-plate", "splash-plate", "zap-plate", "meadow-plate",
        "icicle-plate", "fist-plate", "toxic-plate", "earth-plate",
        "sky-plate", "mind-plate", "insect-plate", "stone-plate",
        "spooky-plate", "draco-plate", "dread-plate", "iron-plate",
        "blank-plate"):
    _ITEM_TARGETS[_plate] = _target_spec("form", ["arceus"], _G_PLATES)
_ITEM_TARGETS["pixie-plate"] = _target_spec("form", ["arceus"], _G_PLATES[5:])
for _mem in ("fighting", "flying", "poison", "ground", "rock", "bug", "ghost",
             "steel", "fire", "water", "grass", "electric", "psychic", "ice",
             "dragon", "dark", "fairy"):
    _ITEM_TARGETS[_mem + "-memory"] = _target_spec("form", ["silvally"], (
        "sun-moon", "ultra-sun-ultra-moon"))
for _drive in ("burn-drive", "chill-drive", "douse-drive", "shock-drive"):
    _ITEM_TARGETS[_drive] = _target_spec("form", ["genesect"], (
        "black-2-white-2", "x-y", "omega-ruby-alpha-sapphire", "sun-moon",
        "ultra-sun-ultra-moon"))


# ---- Porto Marinada auction (Scarlet / Violet, The Indigo Disk) --------------
# The fourth auction venue only sells items made for one Pokémon, and only
# once that Pokémon is in the player's party or Boxes. Every one of them starts
# at a bid of 500, with a base price of 4,000 that sets the rival bidders'
# budgets (4,000 x each bidder's rate of 1 to 1.8). Source: Bulbapedia,
# "Porto Marinada Market".
AUCTION_START_BID = 500
AUCTION_NPC_BUDGETS = (4000, 7200)
AUCTION_ITEMS = {
    "soul-dew": "Latios or Latias", "meteorite": "Deoxys",
    "rotom-catalog": "Rotom",
    "adamant-orb": "Dialga", "adamant-crystal": "Dialga",
    "lustrous-orb": "Palkia", "lustrous-globe": "Palkia",
    "griseous-orb": "Giratina", "griseous-core": "Giratina",
    "gracidea": "Shaymin",
    "reveal-glass": "Tornadus, Thundurus, Landorus or Enamorus",
    "dna-splicers": "Kyurem", "prison-bottle": "Hoopa",
    "n-solarizer": "Necrozma", "n-lunarizer": "Necrozma",
    "rusted-sword": "Zacian", "rusted-shield": "Zamazenta",
    "scroll-of-darkness": "Kubfu", "scroll-of-waters": "Kubfu",
    "reins-of-unity": "Calyrex",
}
for _plate in (
        "flame-plate", "splash-plate", "zap-plate", "meadow-plate",
        "icicle-plate", "fist-plate", "toxic-plate", "earth-plate",
        "sky-plate", "mind-plate", "insect-plate", "stone-plate",
        "spooky-plate", "draco-plate", "dread-plate", "iron-plate",
        "pixie-plate"):
    AUCTION_ITEMS[_plate] = "Arceus"
_ITEM_TARGETS.setdefault("n-solarizer", _target_spec(
    "form", ["necrozma", "necrozma-dusk"], ("ultra-sun-ultra-moon",)))
_ITEM_TARGETS.setdefault("n-lunarizer", _target_spec(
    "form", ["necrozma", "necrozma-dawn"], ("ultra-sun-ultra-moon",)))
_ITEM_TARGETS.setdefault("reins-of-unity", _target_spec(
    "form", ["calyrex", "calyrex-ice", "calyrex-shadow"], ("sword-shield",)))
# An auctioned item works in Scarlet / Violet too
for _name in AUCTION_ITEMS:
    _spec = _ITEM_TARGETS.get(_name)
    if _spec and _spec["games"] and "scarlet-violet" not in _spec["games"]:
        _spec["games"] = tuple(_spec["games"]) + ("scarlet-violet",)


def _auction_money(n):
    return "₽{:,}".format(n)


def _with_auction_info(where, name):
    """`where` (game -> price / location info, or None) with the Porto
    Marinada auction added to Scarlet / Violet for an auctioned item. The
    cached page data is copied, never changed."""
    needs = AUCTION_ITEMS.get(name)
    if not needs:
        return where
    where = dict(where or {})
    entry = dict(where.get("scarlet-violet") or {})
    entry.setdefault("cost", "")
    entry.setdefault("sell", "")
    entry.setdefault("bp", "")
    entry["finite"] = list(entry.get("finite") or [])
    entry["repeatable"] = list(entry.get("repeatable") or [])
    if not entry["cost"] or re.match(r"^n/a$", entry["cost"].strip(), re.I):
        entry["cost"] = "%s starting bid (auction)" % _auction_money(
            AUCTION_START_BID)
    line = (
        "Porto Marinada auction (The Indigo Disk): only up for sale once "
        "you have %s in your party or Boxes. Starting bid %s; the final "
        "price is whatever you outbid the rival bidders at, who drop out "
        "at budgets of %s to %s."
    ) % (needs, _auction_money(AUCTION_START_BID),
         _auction_money(AUCTION_NPC_BUDGETS[0]),
         _auction_money(AUCTION_NPC_BUDGETS[1]))
    # replace Bulbapedia's own one-line auction mention with this fuller one
    entry["finite"] = [l for l in entry["finite"] if "auction" not in l.lower()]
    entry["repeatable"] = [
        l for l in entry["repeatable"] if "auction" not in l.lower()]
    entry["finite"].append(line)
    where["scarlet-violet"] = entry
    return where


def _item_target_spec(name):
    """The kind ("form" / "evolution" / "mega"), Pokémon and games of an
    item's effect, or None when the item does not act on named Pokémon."""
    plain = _plain_item_name(name)
    spec = _ITEM_TARGETS.get(plain)
    if spec:
        return spec
    # All Mega Stones are species-specific
    holder = _MEGA_STONE_HOLDER.get(plain)
    if holder:
        return _target_spec("mega", [holder],
                     _G_NEW_MEGA if plain in _NEW_MEGA_STONES else _G_MEGA)
    return None


# Forms PokeAPI names "<species>-<word>" that read better another way.
_TARGET_LABELS = {
    "necrozma-dusk": "Necrozma (Dusk Mane)",
    "necrozma-dawn": "Necrozma (Dawn Wings)",
    "necrozma-ultra": "Ultra Necrozma",
    "calyrex-ice": "Calyrex (Ice Rider)",
    "calyrex-shadow": "Calyrex (Shadow Rider)",
}
_TARGET_TITLES = {
    "form": "Pokémon whose form it changes",
    "evolution": "Pokémon it evolves",
    "mega": "Pokémon that Mega Evolve with it",
}
# Evolution items that work in Legends Z-A even though PokeAPI has no text
# for them there (they get a Z-A game button and their Pokémon are listed).
_ZA_EVOLUTION_ITEMS = frozenset({
    "fire-stone", "water-stone", "thunder-stone", "leaf-stone", "moon-stone",
    "sun-stone", "shiny-stone", "dusk-stone", "dawn-stone", "ice-stone",
    "oval-stone",
})
# Pokémon that are in a game without a number in any of its Pokédexes
# (Dialga, Palkia and Giratina are only in Scarlet / Violet's Indigo Disk as
# raid / Terarium legendaries), so the Pokédex lookup leaves the game out.
_TARGET_EXTRA_GAMES = {
    # every Pokémon an auction item is made for (they come in through HOME)
    _sp: {"scarlet-violet"} for _sp in (
        "dialga", "palkia", "giratina", "deoxys", "arceus", "shaymin",
        "tornadus", "thundurus", "landorus", "enamorus", "kyurem", "hoopa",
        "necrozma", "zacian", "zamazenta", "kubfu", "calyrex", "rotom")
}
_item_target_cache = {}


def _item_target_info(name, item_games=()):
    """What the item page's "Pokémon affected" table shows:

        {"kind": "form" | "evolution" | "mega",
         "pokemon": [names], "games": [every game it does it in],
         "mons": [{"id", "name", "sprite", "type1", "type2", "dex",
                   "games": [the games it does it for that Pokémon in]}]}

    Each Pokémon only lists the games the item works in for it AND that it is
    in, so picking a game on the item page shows exactly which Pokémon the
    item changes (or evolves) there. None for an item without targets."""
    plain = _plain_item_name(name)
    spec = _item_target_spec(plain)
    if not spec:
        return None
    key = (plain, tuple(sorted(item_games)))
    hit = _item_target_cache.get(key)
    if hit and time.time() - hit[0] < _SPECIES_CACHE_SECONDS:
        return hit[1]
    valid = {k for k, _ in MOVE_GAMES}
    item_set = set(item_games) & valid
    # Legends Z-A is a "partial" game (no PokeAPI text for most items), but
    # the Evolution Stones all work there, so count it for them.
    if spec["kind"] == "evolution" and plain in _ZA_EVOLUTION_ITEMS:
        item_set.add("legends-za")

    def load(entry):
        slug, only = entry if isinstance(entry, tuple) else (entry, None)
        wanted = set(only or spec["games"] or item_set or valid) & valid
        data = _get_pokemon_json(slug)
        if not data:
            return None
        species_name = (data.get("species") or {}).get("name") or slug
        species = _fetch_species_cached(species_name) or {}
        sid = species.get("id") or data.get("id")
        in_games = set(_species_games(species, sid)) if species else set()
        if in_games:
            in_games |= _TARGET_EXTRA_GAMES.get(species_name, set())
        # the games a form item names itself are trusted as listed
        explicit = bool(spec["games"]) and spec["kind"] == "form"
        games = (wanted & in_games) if (in_games and not explicit) else wanted
        # Champions comes only from the data: the Pokémon is in its roster
        # (PokeAPI dexes) and Showdown lists the item for it
        games = set(games) - {"champions"}
        if (in_games and "champions" in in_games
                and showdown_item_verdict("champions", plain) is True):
            games.add("champions")
        # a regional form (Alolan Vulpix...) only exists in its region's games
        region = slug.rsplit("-", 1)[-1]
        if slug != species_name and region in _REGION_GAMES:
            games &= _REGION_GAMES[region]
        if not games:
            return None
        pid = data.get("id")
        return {
            "id": pid, "name": data.get("name") or slug,
            # "Zygarde Complete", "Vulpix Alola"... for display
            "label": _TARGET_LABELS.get(slug) or _pretty_name(
                data.get("name") or slug, species_name),
            "sprite": SPRITE_URL.format(pid),
            "games": [g for g, _ in MOVE_GAMES if g in games],
        }

    with ThreadPoolExecutor(max_workers=6) as pool:
        mons = [m for m in pool.map(load, spec["pokemon"]) if m]
    if not mons:
        return None
    _add_types(mons)
    mons.sort(key=lambda m: (m["dex"], m["id"]))
    games = [g for g, _ in MOVE_GAMES
             if any(g in m["games"] for m in mons)]
    info = {"kind": spec["kind"], "title": _TARGET_TITLES[spec["kind"]],
            "pokemon": [m["name"] for m in mons],
            "games": games, "mons": mons}
    _item_target_cache[key] = (time.time(), info)
    return info



def _games_of_targets(item):
    """Game buttons of a Mega Stone / form-changing item: only the games the
    Pokémon it acts on does it in (Abomasite is not in Scarlet / Violet or
    Sword / Shield; Ultranecrozium Z is only in Ultra Sun / Ultra Moon). A
    Mega Stone also gets a button for every game its Mega is in, even where
    PokeAPI has no text for the stone. Other items are left alone."""
    info = item.get("target_info")
    if info and info.get("kind") == "evolution":
        # Z-A has no PokeAPI text for the stones: still give it a button
        if ("legends-za" in (info.get("games") or [])
                and not any(g["key"] == "legends-za"
                            for g in item.get("games") or [])):
            fallback = [item["sprite"]] if item.get("sprite") else []
            games = list(item.get("games") or [])
            games.append({"key": "legends-za", "label": "Legends Z-A",
                          "text": "", "sprites": fallback})
            order = {k: i for i, (k, _) in enumerate(MOVE_GAMES)}
            games.sort(key=lambda g: order.get(g["key"], len(order)))
            item["games"] = games
        return item
    if not info or info.get("kind") not in ("mega", "form"):
        return item
    allowed = set(info.get("games") or [])
    if not allowed:
        return item
    if info["kind"] == "form":
        # a form item keeps a button for every game it exists in, not only
        # the games its Pokémon is in (DNA Splicers in X / Y, ORAS...)
        games = list(item.get("games") or [])
    else:
        games = [g for g in item.get("games") or [] if g["key"] in allowed]
    if info["kind"] in ("mega", "form"):
        # a button for every game the item works in, even where PokeAPI has
        # no text for it (DNA Splicers in Sword / Shield...)
        have = {g["key"] for g in games}
        fallback = [item["sprite"]] if item.get("sprite") else []
        for key, label in MOVE_GAMES:
            if key in allowed and key not in have:
                games.append({"key": key, "label": label, "text": "",
                              "sprites": fallback})
        order = {k: i for i, (k, _) in enumerate(MOVE_GAMES)}
        games.sort(key=lambda g: order.get(g["key"], len(order)))
    item["games"] = games
    return item


def _z_crystal_games(name):
    """The games a Z-Crystal is in: Sun / Moon (unless it is one of the
    crystals added in Ultra Sun / Ultra Moon) and Ultra Sun / Ultra Moon."""
    games = ["ultra-sun-ultra-moon"]
    if name not in supplements.ULTRA_ONLY_Z_CRYSTALS:
        games.insert(0, "sun-moon")
    return games


def _z_moves_of(name):
    """{"from", "pokemon", "moves": [{"name", "label"}]} for a Z-Crystal,
    None for any other item."""
    info = supplements.Z_CRYSTAL_MOVES.get(name)
    if not info:
        return None
    return {
        "from": info["from"], "pokemon": info["pokemon"],
        "moves": [{"name": m, "label": label} for m, label in info["moves"]],
    }


def _z_crystal_effect(name):
    """What a Z-Crystal does, in words. PokeAPI only has the placeholder
    "XXX new effect for <name>--held" for them, so the effect is written from
    the Z-Move data. None for any other item."""
    info = supplements.Z_CRYSTAL_MOVES.get(name)
    if not info:
        return None
    moves = " / ".join(label for _, label in info["moves"])
    if info["from"].startswith("Any "):
        return (
            "A Z-Crystal. A Pokémon holding it can use a Z-Ring to turn any "
            "%s move it knows into the Z-Move %s, which can be used once per "
            "battle." % (info["from"][4:].replace("-type move", "-type"),
                         moves))
    return (
        "A Z-Crystal made for %s. Held with a Z-Ring, it turns %s into the "
        "exclusive Z-Move %s, which can be used once per battle."
        % (info["pokemon"], info["from"], moves))


def _is_placeholder_effect(text):
    """PokeAPI's "XXX new effect for ..." filler is not a real effect."""
    return (text or "").lstrip().upper().startswith("XXX")


def fetch_item(name):
    """A battle item (X Attack, Leftovers, Focus Sash...) as a dict, or
    None when PokeAPI does not know the name. Items that exist but are not
    battle items come back with "battle": False."""
    slug = _ability_slug(name)
    data = None
    # Z-Crystals only exist as "<name>--held" / "<name>--bag" on PokeAPI.
    # Through _get_json: cached + throttled.
    for candidate in (slug, slug + "--held", slug + "--merge",
                      slug + "--split"):
        data = _get_json(POKEAPI_ITEM.format(quote(candidate)))
        if data is not None:
            break
    if data is None:
        return _showdown_item(slug)
    effect = ""
    for entry in data.get("effect_entries", []):
        if entry.get("language", {}).get("name") == "en":
            effect = entry.get("effect", "")
            break

    # In-game description per game (newest game wins when PokeAPI repeats).
    texts = {}
    for f in data.get("flavor_text_entries") or []:
        if (f.get("language") or {}).get("name") != "en":
            continue
        vg = _norm_vg((f.get("version_group") or {}).get("name", ""))
        if vg in _GAME_LABELS:
            texts[vg] = " ".join((f.get("text") or "").split())
    # Newer items PokeAPI has no text for: use our own description.
    extra = supplements.EXTRA_ITEM_INFO.get(data.get("name")) or {}
    if extra:
        effect = effect or extra["effect"]
        for k in extra["games"]:
            if not texts.get(k):
                texts[k] = extra["effect"]
    is_mega_stone = (
        ((data.get("category") or {}).get("name") == "mega-stones")
        or data.get("name") in MEGA_STONES
    )
    plain_name = _plain_item_name(data.get("name"))
    if _is_placeholder_effect(effect):
        effect = ""
    for k in [k for k, t in texts.items() if _is_placeholder_effect(t)]:
        del texts[k]
    z_effect = _z_crystal_effect(plain_name)
    if z_effect:
        # PokeAPI has no real effect for the Z-Crystals
        effect = z_effect
        for k in _z_crystal_games(plain_name):
            texts.setdefault(k, z_effect)
    if not effect and not texts and is_mega_stone:
        # Newer stones (Legends: Z-A...) have no text on PokeAPI yet
        effect = ("One of a species' Mega Stones. Lets the matching "
                  "Pokémon Mega Evolve in battle when it holds this stone.")
    if not effect and texts:
        effect = next(
            (texts[k] for k, _ in MOVE_GAMES if texts.get(k)), ""
        )
    # Games with an in-game description, plus every main-series game in the
    # generations PokeAPI says the item exists in (its flavor text is often
    # missing for some games). The smaller games (Let's Go, BDSP, Legends
    # Arceus, Legends Z-A, Champions) have much smaller item sets than their
    # generation, so they only appear when PokeAPI has text for them.
    keys = set(texts) | _known_item_games(plain_name)
    # Showdown's item data decides SV / BDSP / Champions where it lists the item
    for g in SHOWDOWN_ITEM_GAMES:
        verdict = showdown_item_verdict(g, plain_name)
        if verdict:
            keys.add(g)
        elif verdict is False:
            keys.discard(g)
    # never in a game that predates the item or lacks its gimmick
    keys = {g for g in keys if item_can_exist_in(plain_name, g)}
    keys = apply_verified_games(plain_name, keys)
    sprite = (data.get("sprites") or {}).get("default") or ""
    filename = sprite.rsplit("/", 1)[-1] if sprite else ""

    def game_sprites(key):
        """Sprite URLs to try for a game, best first, default last."""
        urls = []
        if filename:
            urls = [
                ITEM_SPRITE_BASE + folder + "/" + filename
                for folder in ITEM_SPRITE_FOLDERS.get(key, [])
            ]
        if sprite:
            urls.append(sprite)
        return urls

    if plain_name in Z_CRYSTALS:
        # Z-Crystals only exist in the Alola games (never Sword / Shield or
        # Scarlet / Violet), and the ones added in Ultra Sun / Ultra Moon are
        # not in Sun / Moon.
        keys = set(_z_crystal_games(plain_name))
    ov = supplements.ITEM_GAME_EFFECTS.get(data.get("name")) or {}
    games = [
        {
            "key": k, "label": label, "text": texts.get(k, ""),
            "sprites": game_sprites(k),
            # a changed effect for this game (shown instead of the generic one)
            "effect": ov["effect"] if k in ov.get("games", ()) else "",
        }
        for k, label in MOVE_GAMES if k in keys
    ]

    raw_attrs = [
        a["name"] for a in data.get("attributes", []) if a.get("name")
    ]
    tag_keys = item_tag_keys(plain_name)
    holdable = any(a.startswith("holdable") for a in raw_attrs)
    return _drop_unverified(_games_of_targets({
        "id": data.get("id"),
        "name": plain_name,
        "english_name": _en_text(data.get("names"), "name"),
        # Evolution / Form changing badges shown next to the category
        "tags": [{"key": k, "label": ITEM_TAG_LABELS[k]} for k in tag_keys],
        "target_info": _item_target_info(
            plain_name, [g["key"] for g in games]),
        # the items in this tab share one tag; one that is not held (an
        # Evolution Stone, a key item) has just its Evolution / Form changing
        # badge
        "category": "held item" if (holdable or not tag_keys) else "",
        "cost": data.get("cost"),
        "fling_power": data.get("fling_power"),
        "sprite": sprite,
        "effect": effect,
        "attributes": [
            a.replace("-", " ") for a in raw_attrs
            if a not in BATTLE_ITEM_ATTRIBUTES
        ],
        # the Z-Moves a Z-Crystal creates (shown under the item, like the
        # Pokémon of a form-changing item)
        "z_moves": _z_moves_of(plain_name),
        "battle": (
            is_battle_item(
                plain_name,
                (data.get("category") or {}).get("name", ""),
                ["battle"] if "usable-in-battle" in raw_attrs else [],
            )
            or plain_name in BATTLE_ITEM_EXTRAS
            or data.get("name") in BATTLE_ITEM_EXTRAS
            or is_mega_stone
        ),
        "games": games,
    }))


# One-liners for form-changing / fusion items PokeAPI has no effect text for.
_FORM_ITEM_FALLBACK = {
    "reveal-glass": "Changes Tornadus, Thundurus, Landorus and Enamorus between Incarnate and Therian Forme.",
    "gracidea": "Changes Shaymin between Land Forme and Sky Forme.",
    "dna-splicers": "Fuses Kyurem with Reshiram or Zekrom, or splits them apart again.",
    "prison-bottle": "Unleashes Hoopa into its Unbound Forme.",
    "meteorite": "Lets Deoxys change between its Formes.",
    "red-nectar": "Changes Oricorio to its Baile Style.",
    "yellow-nectar": "Changes Oricorio to its Pom-Pom Style.",
    "pink-nectar": "Changes Oricorio to its Pa'u Style.",
    "purple-nectar": "Changes Oricorio to its Sensu Style.",
    "zygarde-cube": "Lets Zygarde change Formes using Zygarde Cells and Cores.",
    "rotom-catalog": "Lets Rotom take on an appliance Forme.",
    "n-solarizer": "Fuses Necrozma with Solgaleo to become Dusk Mane Necrozma.",
    "n-lunarizer": "Fuses Necrozma with Lunala to become Dawn Wings Necrozma.",
    "reins-of-unity": "Fuses Calyrex with Glastrier or Spectrier, or splits them apart.",
    "legend-plate": "Lets Arceus take its Origin-style Legend Plate form.",
    "adamant-crystal": "Held by Dialga to take its Origin Forme.",
    "lustrous-globe": "Held by Palkia to take its Origin Forme.",
    "griseous-core": "Held by Giratina to take its Origin Forme.",
    "griseous-orb": "Held by Giratina to take its Origin Forme; boosts its Dragon and Ghost moves.",
    "red-orb": "Held by Groudon to undergo Primal Reversion.",
    "blue-orb": "Held by Kyogre to undergo Primal Reversion.",
    "rusted-sword": "Held by Zacian to become its Crowned Sword form.",
    "rusted-shield": "Held by Zamazenta to become its Crowned Shield form.",
    "wellspring-mask": "Held by Ogerpon to take its Wellspring Mask form.",
    "hearthflame-mask": "Held by Ogerpon to take its Hearthflame Mask form.",
    "cornerstone-mask": "Held by Ogerpon to take its Cornerstone Mask form.",
    "burn-drive": "Held by Genesect to change Techno Blast to Fire type.",
    "chill-drive": "Held by Genesect to change Techno Blast to Ice type.",
    "douse-drive": "Held by Genesect to change Techno Blast to Water type.",
    "shock-drive": "Held by Genesect to change Techno Blast to Electric type.",
    "ultranecrozium-z": "Lets Ultra Necrozma use Light That Burns the Sky.",
}


def item_short_effect(name):
    """One short sentence on what an item does (for the team builder's item
    suggestions), or "" when there is no text."""
    try:
        item = fetch_item(name)
    except Exception:
        return ""
    text = " ".join(((item or {}).get("effect") or "").split())
    if not text:
        text = _FORM_ITEM_FALLBACK.get(_plain_item_name(name), "")
    if not text:
        return ""
    # first sentence, kept short
    end = text.find(". ")
    if 0 < end < 200:
        text = text[:end + 1]
    if len(text) > 160:
        text = text[:157].rstrip() + "..."
    return text


# ---- item art of each game ---------------------------------------------------
# PokeAPI has one picture per item (and only documents that one set), so the
# art of each generation comes from Bulbapedia's bag sprites, which are named
# Bag_<Item>_<GAME>_Sprite.png (or Bag_<Item>_Sprite.png for the common one)
# and stored under a folder made from the file name's MD5. Not every item has
# art for every game, so each candidate is checked once and only the files
# that exist are offered; the default picture stays as the last resort.
BULBA_ARCHIVE = "https://archives.bulbagarden.net/media/upload/{}/{}/{}"
ITEM_SPRITE_TAGS = {
    "gold-silver": ["GS", "GSC"], "crystal": ["C", "GSC"],
    "ruby-sapphire": ["RS", "RSE"], "emerald": ["E", "RSE"],
    "firered-leafgreen": ["FRLG"],
    "diamond-pearl": ["DP", "DPPt"], "platinum": ["Pt", "DPPt"],
    "heartgold-soulsilver": ["HGSS"],
    "black-white": ["BW"], "black-2-white-2": ["B2W2", "BW"],
    "x-y": ["XY"], "omega-ruby-alpha-sapphire": ["ORAS", "XY"],
    "sun-moon": ["SM"], "ultra-sun-ultra-moon": ["USUM", "SM"],
    "lets-go-pikachu-lets-go-eevee": ["LGPE", ""],
    "sword-shield": ["SwSh", ""],
    "brilliant-diamond-shining-pearl": ["BDSP", ""],
    "legends-arceus": ["LA", ""],
    "scarlet-violet": ["SV", ""],
    "legends-za": ["ZA", "SV", ""],
    "champions": ["ZA", "SV", ""],
}
_ITEM_SPRITE_CACHE = {}
_ITEM_SPRITE_LOCK = threading.Lock()
_item_sprite_backoff_until = 0.0


def _bag_sprite_url(english_name, tag):
    """The archive URL of an item's bag sprite for a game tag (\"SV\", or
    \"\" for the common one)."""
    base = "Bag_" + "_".join(english_name.split())
    filename = "%s_%s_Sprite.png" % (base, tag) if tag else base + "_Sprite.png"
    digest = hashlib.md5(filename.encode("utf-8")).hexdigest()
    return BULBA_ARCHIVE.format(digest[0], digest[:2], quote(filename))


def _probe_url(url):
    """True / False when the URL does / does not exist, None when the check
    itself failed (no network)."""
    try:
        r = requests.get(url, stream=True, timeout=5)
        ok = r.status_code == 200
        r.close()
        return ok
    except Exception:
        return None


def _item_sprites_by_game(english_name, filename, games):
    """{game key: [URLs that exist, newest art first]} for an item, or None
    when the files could not be checked right now."""
    global _item_sprite_backoff_until
    wanted = {}
    for key in games:
        urls = [_bag_sprite_url(english_name, t)
                for t in ITEM_SPRITE_TAGS.get(key, [])]
        if filename:
            urls += [ITEM_SPRITE_BASE + folder + "/" + filename
                     for folder in ITEM_SPRITE_FOLDERS.get(key, [])]
        wanted[key] = urls
    unique = sorted({u for urls in wanted.values() for u in urls})
    with _ITEM_SPRITE_LOCK:
        if time.time() < _item_sprite_backoff_until:
            return None
        todo = [u for u in unique if u not in _ITEM_SPRITE_CACHE]
        if todo:
            with ThreadPoolExecutor(max_workers=12) as pool:
                results = list(pool.map(_probe_url, todo))
            if results and all(r is None for r in results):
                _item_sprite_backoff_until = time.time() + 60
                return None
            for url, ok in zip(todo, results):
                if ok is not None:        # a failed check is tried again
                    _ITEM_SPRITE_CACHE[url] = ok
    return {
        key: [u for u in urls if _ITEM_SPRITE_CACHE.get(u)]
        for key, urls in wanted.items()
    }


_ITEM_HQ_CACHE = {}
_item_hq_backoff_until = 0.0


def _item_hq_image(english_name):
    """URL of the largest image Bulbapedia has for an item, or ''."""
    global _item_hq_backoff_until
    name = " ".join((english_name or "").split())
    if not name:
        return ""
    if name in _ITEM_HQ_CACHE:
        return _ITEM_HQ_CACHE[name]
    if time.time() < _item_hq_backoff_until:
        return ""
    titles = [name] + [
        "File:%s.png" % p.format(n=name) for p in (
            "Dream {n} Sprite", "Bag {n} HOME Sprite",
            "Bag {n} ZA Sprite", "Bag {n} SV Sprite", "Bag {n} Sprite",
        )
    ]
    try:
        r = requests.get(
            bulbapedia.BULBA_API,
            params={
                "action": "query", "format": "json", "redirects": 1,
                "prop": "imageinfo|pageimages", "iiprop": "url|size",
                "piprop": "original", "titles": "|".join(titles),
            },
            headers={"User-Agent": bulbapedia.USER_AGENT},
            timeout=8,
        )
        r.raise_for_status()
        pages = (r.json().get("query") or {}).get("pages") or {}
    except Exception:
        _item_hq_backoff_until = time.time() + 60
        return ""
    best, best_w = "", 0
    for p in pages.values():
        for url, w in (
            [(ii.get("url"), ii.get("width") or 0)
             for ii in p.get("imageinfo") or []]
            + [((p.get("original") or {}).get("source"),
                (p.get("original") or {}).get("width") or 0)]
        ):
            if url and w > best_w:
                best, best_w = url, w
    _ITEM_HQ_CACHE[name] = best
    return best


def add_item_sprites(item):
    """Adds "hq_sprite" (best Bulbapedia image) and puts it first in every
    game's sprite list; per-game art and the PokeAPI default stay as fallbacks."""
    name = item.get("english_name")
    if not name:
        return item
    item = dict(item)
    hq = _item_hq_image(name)
    if hq:
        item["hq_sprite"] = hq
    games = item.get("games") or []
    if not games:
        return item
    filename = (item.get("sprite") or "").rsplit("/", 1)[-1]
    found = _item_sprites_by_game(name, filename, [g["key"] for g in games])
    out = []
    for g in games:
        urls = ([hq] if hq else []) + list((found or {}).get(g["key"]) or [])
        if item.get("sprite"):
            urls.append(item["sprite"])
        out.append(dict(g, sprites=urls))
    item["games"] = out
    return item


# ---- where to find an item, and what it costs ------------------------------
# PokeAPI only has one shop price per item and no locations at all, so the
# Items tab reads both from the item's Bulbapedia page (its "Price" and
# "Acquisition" tables). Pages are cached on disk in item_pages/.cache, so
# each item is only downloaded once.
ITEM_PAGES_DIR = Path(__file__).resolve().parent.parent / "item_pages" / ".cache"
_ITEM_WHERE_CACHE = {}
_ITEM_WHERE_LOCK = threading.Lock()
_item_where_backoff_until = 0.0


# Battle Point prices live in the acquisition text ("Battle Frontier (48 BP)"),
# sometimes tagged with the games they apply to ("(E only)"). The tags are
# Bulbapedia's short game names.
_BP_AMOUNT = re.compile(r"(\d[\d,]*)\s*BP\b")
_ONLY_TAG = re.compile(r"\(([^()]*?)\s+only\)", re.I)
_TAG_GAMES = {
    "rby": ["red-blue", "yellow"], "rb": ["red-blue"], "y": ["yellow"],
    "gs": ["gold-silver"], "gsc": ["gold-silver", "crystal"],
    "c": ["crystal"],
    "rs": ["ruby-sapphire"], "r": ["ruby-sapphire"],
    "s": ["ruby-sapphire"], "e": ["emerald"],
    "frlg": ["firered-leafgreen"], "fr": ["firered-leafgreen"],
    "lg": ["firered-leafgreen"],
    "dp": ["diamond-pearl"], "d": ["diamond-pearl"],
    "p": ["diamond-pearl"], "dppt": ["diamond-pearl", "platinum"],
    "pt": ["platinum"], "hgss": ["heartgold-soulsilver"],
    "bw": ["black-white"], "b2w2": ["black-2-white-2"],
    "xy": ["x-y"], "oras": ["omega-ruby-alpha-sapphire"],
    "sm": ["sun-moon"], "usum": ["ultra-sun-ultra-moon"],
    "lgpe": ["lets-go-pikachu-lets-go-eevee"],
    "swsh": ["sword-shield"], "bdsp": ["brilliant-diamond-shining-pearl"],
    "pla": ["legends-arceus"], "la": ["legends-arceus"],
    "sv": ["scarlet-violet"], "za": ["legends-za"],
}


def _bp_prices(line, games):
    """[(game key, "48 BP")] for the Battle Point prices in one acquisition
    line. A line can hold several places, separated by commas outside the
    brackets ("Battle Tower (RS only), Battle Frontier (48 BP) (E only)"); a
    "(E only)" style tag limits the price in its own part to those games. A tag
    this cannot read gives no price at all rather than a wrong one."""
    out = []
    for part in re.split(r",\s*(?![^()]*\))", line):
        amounts = [m.group(1) for m in _BP_AMOUNT.finditer(part)]
        if not amounts:
            continue
        targets = list(games)
        tags = _ONLY_TAG.findall(part)
        if tags:
            only = set()
            for tag in tags:
                for name in re.split(r"[\s,/&]+|\band\b", tag):
                    only.update(_TAG_GAMES.get(name.strip().lower(), []))
            targets = [g for g in targets if g in only]
        out.extend((g, "%s BP" % a) for g in targets for a in amounts)
    return out


def _merge_item_page(page):
    """parse_item_page() output -> {game key: {"cost", "sell", "finite",
    "repeatable"}}. A game can have several rows (e.g. the Item Printer in
    its own row); their lists are joined without repeats."""
    where = {}

    def entry(game):
        return where.setdefault(game, {
            "cost": "", "sell": "", "bp": "", "finite": [], "repeatable": [],
        })

    for row in page.get("prices") or []:
        for game in row["games"]:
            e = entry(game)
            e["cost"] = e["cost"] or row["cost"]
            e["sell"] = e["sell"] or row["sell"]
    for row in page.get("acquisition") or []:
        for game in row["games"]:
            e = entry(game)
            for field in ("finite", "repeatable"):
                for line in row[field]:
                    if line not in e[field]:
                        e[field].append(line)
            # Battle Point price (shown as the cost when there is no ₽ price)
            for field in ("finite", "repeatable"):
                for line in row[field]:
                    for g, bp in _bp_prices(line, row["games"]):
                        have = where[g]["bp"].split(", ") if where[g]["bp"] else []
                        if bp not in have:
                            where[g]["bp"] = ", ".join(have + [bp])
    return where


def fetch_item_where(item):
    """fetch_item_where_live(), falling back to the Bulbapedia snapshot in
    the item_locations_snapshot doc (built by ``manage.py
    build_item_locations``) when the page cannot be read, e.g. when
    Bulbapedia is slow or down."""
    where = _fetch_item_where_live(item)
    if where is None:
        name = (item.get("english_name") or _pretty(item.get("name"))).strip()
        where = (store.get("item_locations_snapshot.json") or {}).get(name)
    return where


def _fetch_item_where_live(item):
    """{game key: {"cost", "sell", "finite", "repeatable"}} for an item
    from its Bulbapedia page, or None when the page could not be read."""
    global _item_where_backoff_until
    name = (item.get("english_name") or _pretty(item.get("name"))).strip()
    if not name:
        return None
    if name in _ITEM_WHERE_CACHE:
        return _ITEM_WHERE_CACHE[name]
    if time.time() < _item_where_backoff_until:
        return None
    try:
        with _ITEM_WHERE_LOCK:
            fetcher = bulbapedia.Fetcher(ITEM_PAGES_DIR, delay=0.5, timeout=8)
            page = bulbapedia.scrape_item(fetcher, name)
            if page is None:
                if fetcher.failed:           # network trouble: retry later
                    _item_where_backoff_until = time.time() + 60
                    return None
                where = {}                   # Bulbapedia has no such page
            else:
                where = _merge_item_page(page)
    except Exception as exc:
        # e.g. beautifulsoup4 not installed: show it in the server console
        logging.getLogger(__name__).warning(
            "Could not read item locations for %s from Bulbapedia: %s",
            name, exc,
        )
        _item_where_backoff_until = time.time() + 60
        return None
    _ITEM_WHERE_CACHE[name] = where
    return where


def _with_extra_locations(where, name):
    """`where` plus the hand-researched locations in the item_locations_extra
    doc ({item: {game: {"finite": [...], "repeatable": [...], "cost": ""}}}).
    They only fill games Bulbapedia gave no location or price for, so they
    work without any network access and never override a real row."""
    extra = (store.get("item_locations_extra.json") or {}).get(
        _plain_item_name(name))
    if not extra:
        return where
    where = dict(where or {})
    for game, e in extra.items():
        have = where.get(game) or {}
        if (have.get("finite") or have.get("repeatable")
                or have.get("cost") or have.get("bp")):
            continue
        where[game] = {"cost": e.get("cost", ""), "sell": e.get("sell", ""),
                       "bp": "", "finite": list(e.get("finite") or []),
                       "repeatable": list(e.get("repeatable") or [])}
    return where


def add_item_locations(item):
    """A copy of a fetch_item() result with "where" added: the locations
    and prices per game. Games Bulbapedia lists the item in but PokeAPI
    missed get a button too. The item is returned as it was when nothing
    could be read."""
    where = _with_extra_locations(fetch_item_where(item), item.get("name"))
    # the auction (Scarlet / Violet) is added even when Bulbapedia could not
    # be read or has no locations for the item
    auction = _plain_item_name(item.get("name")) in AUCTION_ITEMS
    if auction:
        where = _with_auction_info(where, _plain_item_name(item.get("name")))
    if where is None:
        return item
    item = dict(item)
    item["where_loaded"] = True
    if not where:
        return item
    games = list(item.get("games") or [])
    have = {g["key"] for g in games}
    fallback = [item["sprite"]] if item.get("sprite") else []
    for key, label in MOVE_GAMES:
        if item_in_game(item.get("name"), key) is False:
            continue
        if key in where and key not in have:
            games.append({"key": key, "label": label, "text": "",
                          "sprites": fallback})
    order = {k: i for i, (k, _) in enumerate(MOVE_GAMES)}
    games.sort(key=lambda g: order.get(g["key"], len(order)))
    item["games"] = games
    item["where"] = where
    return _games_of_targets(item)


# In-memory cache of decoded PokeAPI JSON, one entry per URL, so a warm worker
# serves a hot Pokémon from RAM instead of re-parsing its (sometimes large)
# JSON file on every request. It is a **bounded LRU**: each worker keeps at
# most _GET_JSON_MEM_MAX entries, evicting the least-recently-used once over
# the cap. Unbounded, this dict grows for the life of a worker and, on a small
# production VM, eventually starves the workers of memory — which is what made
# heavy pages (e.g. Gengar) slow down and 502 after the site had been busy for
# a while. The cap bounds memory; the disk cache (one file per URL) is still
# the source of truth, so an evicted entry is simply re-read from disk.
_GET_JSON_MEM = OrderedDict()
_get_json_mem_lock = threading.Lock()
_GET_JSON_MEM_MAX = 2000
_GET_JSON_MEM_TTL = 6 * 3600   # then re-read the database (refresh_data may have updated it)


def _get_json_mem_set(url, data):
    """Store `data` for `url`, keeping the cache to _GET_JSON_MEM_MAX entries
    (least-recently-used first) and promoting a hit to most-recent."""
    with _get_json_mem_lock:
        if url in _GET_JSON_MEM:
            _GET_JSON_MEM.move_to_end(url)
        _GET_JSON_MEM[url] = (time.monotonic(), data)
        while len(_GET_JSON_MEM) > _GET_JSON_MEM_MAX:
            _GET_JSON_MEM.popitem(last=False)


def _get_json_disk(url):
    """The stored response for `url` (store.py: the database first, then the
    read-only seed that ships with the code), or None."""
    return store.cache_get(url)


def _get_json_disk_write(url, data):
    store.cache_put(url, data)


# PokeAPI has no hard rate limit, but its Fair Use Policy permanently bans
# IPs that hammer it, so outbound requests are drip-fed: at most one new
# request per _POKEAPI_MIN_INTERVAL seconds, site-wide (a per-worker token
# bucket shared through the GIL-friendly lock). Cached reads never touch the
# limiter, so a warm site makes essentially zero requests.
_POKEAPI_MIN_INTERVAL = 0.15
_pokeapi_last_request = 0.0
_pokeapi_rate_lock = threading.Lock()


def _pokeapi_throttle():
    """Block until a new outbound request may be made (keeps the site's
    request rate far below anything that could flag the IP)."""
    global _pokeapi_last_request
    while True:
        with _pokeapi_rate_lock:
            now = time.monotonic()
            wait_for = _pokeapi_last_request + _POKEAPI_MIN_INTERVAL - now
            if wait_for <= 0:
                _pokeapi_last_request = now
                return
        time.sleep(min(wait_for, 1.0))


# ---- Network-availability fail-fast -------------------------------------
# If PokeAPI is down or unreachable, `requests` does not fail fast on a dead
# network: a connection attempt hangs until its timeout (20s here, 30s in
# views._fetch_pokemon_list). A page load that chains a few uncached
# PokeAPI calls therefore stalls for tens of seconds — the "the site gets
# stuck, shows 'Filters are unavailable', then finally loads" symptom. So we
# probe the network once (and re-probe periodically); while it is down, every
# fetch returns None immediately and the committed seeds serve the page in
# milliseconds.
_NETWORK_DOWN = False
_NETWORK_CHECK_AT = 0.0
_NETWORK_RECHECK = 90.0        # seconds between re-probes while "down"
_NETWORK_PROBE_URL = "https://pokeapi.co/api/v2/pokemon/1"
_NETWORK_PROBE_TIMEOUT = 3.0


def _network_available():
    """True while PokeAPI is reachable. Caches the result for
    _NETWORK_RECHECK seconds (after a "down" reading) so we don't pay a probe
    per request; recovers automatically when the network returns."""
    global _NETWORK_DOWN, _NETWORK_CHECK_AT
    now = time.monotonic()
    # Serve the last probe's verdict for the whole recheck window (up or
    # down) — that is what keeps a dead network from costing 3s per request.
    # Only re-probe once the window lapses, so a recovered network is picked
    # up within _NETWORK_RECHECK seconds.
    if (now - _NETWORK_CHECK_AT) < _NETWORK_RECHECK:
        return not _NETWORK_DOWN
    try:
        r = requests.head(
            _NETWORK_PROBE_URL, timeout=_NETWORK_PROBE_TIMEOUT,
            headers={"User-Agent": "PokedexProject/1.0"},
        )
        _NETWORK_DOWN = r.status_code >= 400
    except requests.RequestException:
        _NETWORK_DOWN = True
    _NETWORK_CHECK_AT = now
    return not _NETWORK_DOWN


def _get_json(url):
    """GET JSON from PokeAPI, served from an on-disk cache so each URL is
    fetched once (the data is immutable) and the site stops hammering the
    API. The cache is the source of truth behind a per-worker memory map.
    New outbound requests are throttled (see _pokeapi_throttle) so even a
    cold cache can never burst the API. Failures are never cached, so a
    429 rate limit self-heals on the next request and a genuine 404 keeps
    returning None."""
    with _get_json_mem_lock:
        hit = _GET_JSON_MEM.get(url)
        if hit is not None:
            if time.monotonic() - hit[0] < _GET_JSON_MEM_TTL:
                _GET_JSON_MEM.move_to_end(url)
                return hit[1]
            del _GET_JSON_MEM[url]
    data = _get_json_disk(url)
    if data is not None:
        _get_json_mem_set(url, data)
        return data
    # Not cached and the network is down: fail fast (no 20s hang) so the
    # caller falls back to the committed seed immediately.
    if not _network_available():
        return None
    _pokeapi_throttle()
    try:
        r = requests.get(
            url,
            timeout=TIMEOUT,
            headers={"User-Agent": "PokedexProject/1.0"},
        )
    except requests.RequestException:
        return None            # no network: unknown, retry next request
    if r.status_code in (403, 429):
        # Rate limited (or blocked): return None without retrying — a tight
        # retry loop is exactly what keeps the ban in place.
        return None
    try:
        r.raise_for_status()
        data = r.json()
    except (requests.RequestException, ValueError):
        return None            # 5xx / 404 / bad JSON: retry next request
    _get_json_disk_write(url, data)
    _get_json_mem_set(url, data)
    return data


def _get_pokemon_json(name):
    """The /pokemon/ record for a Pokemon name or a species name.

    "mimikyu", "aegislash", "minior"... are species names: PokeAPI only has a
    /pokemon/ entry per form (mimikyu-disguised), so those fall back to the
    species' default form. None when nothing matches.
    """
    raw_name = (name or "").strip().lower().replace(" ", "-")
    if raw_name == "arceus-unknown":
        return None
    aliases = {
        "battle-bond-greninja": "greninja-battle-bond",
        "battlebond-greninja": "greninja-battle-bond",
        "ash-greninja": "greninja-ash",
        # the name shown on the form button: "Eternal Flower Floette"
        "eternal-flower-floette": "floette-eternal",
        "floette-eternal-flower": "floette-eternal",
        "eternal-floette": "floette-eternal",
    }
    raw_name = aliases.get(raw_name, raw_name)
    # "vivillon-polar" is a pattern of Vivillon, not a Pokémon of its own
    requested = raw_name
    for cosmetic in _COSMETIC_FORM_SPECIES:
        if raw_name.startswith(cosmetic + "-"):
            raw_name = cosmetic
    key = quote(raw_name)
    if not key:
        return None
    # Arceus / Silvally type forms: the page opens on that form of the base
    # record, whose `forms` list carries all 18 (a per-form /pokemon/ record
    # has an empty list, which left only two Form buttons).
    for tf in _TYPE_FORM_SPECIES:
        if raw_name.startswith(tf + "-"):
            base = _get_json(POKEAPI_POKEMON.format(tf))
            if isinstance(base, dict) and raw_name in [
                    (f or {}).get("name") for f in base.get("forms") or []]:
                return dict(base, name=raw_name)
            break
    data = _get_json(POKEAPI_POKEMON.format(key))
    if isinstance(data, dict):
        # a look of the Pokémon (Polar Vivillon): the page opens on that form
        if requested != raw_name and requested in [
                (f or {}).get("name") for f in data.get("forms") or []]:
            return dict(data, name=requested)
        return data
    # "mega charizard x" -> PokeAPI's "charizard-mega-x"
    if raw_name.startswith("mega-") and len(raw_name) > 5:
        rest = raw_name[5:]
        if rest[-2:] in ("-x", "-y", "-z"):
            guess = rest[:-2] + "-mega" + rest[-2:]
        else:
            guess = rest + "-mega"
        data = _get_json(POKEAPI_POKEMON.format(quote(guess)))
        if isinstance(data, dict):
            return data
    sp = _get_json(POKEAPI_SPECIES.format(key))
    default = None
    if isinstance(sp, dict):
        default = next(
            (v for v in sp.get("varieties") or [] if v.get("is_default")),
            None,
        )
    default_name = ((default or {}).get("pokemon") or {}).get("name")
    if not default_name:
        # "unown-b": a look of a Pokémon, not a Pokémon of its own
        parts = raw_name.split("-")
        for i in range(len(parts) - 1, 0, -1):
            base = _get_json(POKEAPI_POKEMON.format(
                quote("-".join(parts[:i]))))
            if isinstance(base, dict):
                if raw_name in [(f or {}).get("name")
                                for f in base.get("forms") or []]:
                    return dict(base, name=raw_name)
                break
        return None
    data = _get_json(POKEAPI_POKEMON.format(quote(default_name)))
    return data if isinstance(data, dict) else None


def _fetch_species(species_name):
    """The PokeAPI species record ({} when unavailable).

    Served from the runtime cache when it has the record; otherwise from the
    committed species seed, so pages load fast and still work when PokeAPI is
    slow or down (and _get_json never caches a failure). The
    runtime cache wins, so a record fetched on a machine that can reach the
    API always overrides the seed."""
    if not species_name:
        return {}
    data = _get_json(POKEAPI_SPECIES.format(quote(species_name)))
    if not isinstance(data, dict):
        data = _species_seed().get(species_name)
    if not isinstance(data, dict):
        return {}
    if species_name == "arceus":
        # the "unknown" (???) Arceus form is not part of the site
        data = dict(data)
        data["varieties"] = [
            v for v in data.get("varieties") or []
            if (v.get("pokemon") or {}).get("name") != "arceus-unknown"]
    return data


# Every legendary and mythical in Legends Z-A (base game, post-game, Mega
# Dimension DLC and gifts). PokeAPI's Lumiose / Hyperspace Pokédexes can lag
# behind the game, so these are always counted as in Z-A.
_ZA_LEGENDARY_SPECIES = {
    "mewtwo", "latias", "latios", "kyogre", "groudon", "rayquaza", "heatran",
    "cobalion", "terrakion", "virizion", "xerneas", "yveltal", "zygarde",
    "darkrai", "keldeo", "meloetta", "genesect", "diancie", "hoopa",
    "volcanion", "magearna", "marshadow", "zeraora", "meltan", "melmetal",
}


def _extra_games(species):
    """Games PokeAPI only records through the species' Pokedex list.

    Pokemon Champions has no per-Pokemon move data in PokeAPI yet, so
    membership is read from the Pokedexes the species appears in.
    """
    dexes = [
        (d.get("pokedex") or {}).get("name", "")
        for d in species.get("pokedex_numbers") or []
    ]
    games = set()
    if (species or {}).get("name") in _ZA_LEGENDARY_SPECIES:
        games.add("legends-za")
    if any("champions" in d for d in dexes):
        games.add("champions")
    # Z-A's Lumiose dex and the Mega Dimension (Hyperspace) dex
    if any("lumiose" in d or "hyperspace" in d for d in dexes):
        games.add("legends-za")
    # Pokédex entries read from Bulbapedia (data/extra_dex_entries.json) show
    # the Pokémon is in Z-A even where PokeAPI's Pokédex list does not
    if _extra_dex_entries((species or {}).get("name"), "legends-za"):
        games.add("legends-za")
    return games


# Cosmetic variants that are not battle forms.
# Megas, G-Max, Primal, Totem and Eternamax are kept.
# Ash-Greninja ("greninja-ash") is NOT skipped: PokeAPI keeps it separate
# from Battle Bond Greninja ("greninja-battle-bond"), and it is a real Gen 7
# battle form.
_SKIP_FORM_TOKENS = {
    "cap", "starter", "cosplay", "phd", "libre", "belle",
    "rock", "pop",
}
# Only their normal form is usable in battle: no Form buttons, no list entries.
BATTLE_BASE_ONLY = {"koraidon", "miraidon"}
MAX_FORMS = 10
_MAX_FORMS_OF = {"pikachu": 20}     # Pikachu has 17 forms
# Button text / page title of forms whose PokeAPI name reads badly.
_FORM_LABEL_OVERRIDES = {
    "pikachu-starter": "Pikachu (Let's Go Partner)",
    "eevee-starter": "Eevee (Let's Go Partner)",
    "pikachu-phd": "PhD",
    "qwilfish": "Johtoian",
    "qwilfish-hisui": "Hisuian",
    "farfetchd": "Kantonian",
    "farfetchd-galar": "Galarian",
    "unown-exclamation": "!",
    "unown-question": "?",
    # Ogerpon is named by the mask it wears (the base form is the Teal Mask).
    "ogerpon": "Teal Mask",
    "ogerpon-wellspring-mask": "Wellspring Mask",
    "ogerpon-hearthflame-mask": "Hearthflame Mask",
    "ogerpon-cornerstone-mask": "Cornerstone Mask",
}
_FORM_TITLE_OVERRIDES = {
    "pikachu-starter": "Pikachu (Let's Go Partner)",
    "eevee-starter": "Eevee (Let's Go Partner)",
    "pikachu-phd": "PhD Pikachu",
    "qwilfish-hisui": "Hisuian Qwilfish",
    "farfetchd-galar": "Galarian Farfetch'd",
    "unown-exclamation": "Unown (!)",
    "unown-question": "Unown (?)",
    # Ogerpon is named by the mask it wears; the base form is the Teal Mask.
    "magearna-original": "Magearna (Original Color)",
    "magearna-original-mega": "Mega Magearna (Original Color)",
    "necrozma-dusk": "Necrozma (Dusk Mane)",
    "necrozma-dawn": "Necrozma (Dawn Wings)",
    "necrozma-ultra": "Ultra Necrozma",
    "cherrim": "Cherrim (Overcast)",
    "cherrim-overcast": "Cherrim (Overcast)",
    "cherrim-sunshine": "Cherrim (Sunshine)",
    "ogerpon": "Ogerpon (Teal Mask)",
    "ogerpon-wellspring-mask": "Ogerpon (Wellspring Mask)",
    "ogerpon-hearthflame-mask": "Ogerpon (Hearthflame Mask)",
    "ogerpon-cornerstone-mask": "Ogerpon (Cornerstone Mask)",
}

# Extra abilities appended *below* a form's normal abilities, keyed on the
# form name and applied in _abilities_for. Each entry is
# (name, is_hidden, effect, tera): a non-None fourth element flags the row
# with a "Tera" tag in the UI. Used for Ogerpon, whose four mask forms each
# keep the normal ability PokeAPI records (Defiant / Water Absorb / Mold
# Breaker / Sturdy) *and* carry the Tera ability **Embody Aspect** with a
# mask-specific effect — shown under the normal ability, tagged "Tera".
#   Teal Mask (base)       → Embody Aspect (Speed)
#   Wellspring Mask        → Embody Aspect (Sp. Def)
#   Hearthflame Mask       → Embody Aspect (Attack)
#   Cornerstone Mask       → Embody Aspect (Defense)
_FORM_ABILITY_ADDITIONS = {
    "ogerpon": [
        ("embody-aspect", False,
         "The Pokémon's heart fills with memories, causing Teal Mask to "
         "shine and the Pokémon's Speed stat to be boosted.", True),
    ],
    "ogerpon-wellspring-mask": [
        ("embody-aspect", False,
         "The Pokémon's heart fills with memories, causing the Wellspring "
         "Mask to shine and the Pokémon's Sp. Def stat to be boosted.", True),
    ],
    "ogerpon-hearthflame-mask": [
        ("embody-aspect", False,
         "The Pokémon's heart fills with memories, causing the Hearthflame "
         "Mask to shine and the Pokémon's Attack stat to be boosted.", True),
    ],
    "ogerpon-cornerstone-mask": [
        ("embody-aspect", False,
         "The Pokémon's heart fills with memories, causing the Cornerstone "
         "Mask to shine and the Pokémon's Defense stat to be boosted.", True),
    ],
}


def _form_additions(name):
    """Static additions plus the ones scripts/sync_champions.py derives from
    Showdown for abilities PokeAPI does not have yet
    (form_ability_additions_auto.json: form -> [[ability, hidden, effect]])."""
    rows = list(_FORM_ABILITY_ADDITIONS.get(name or "") or [])
    for ab, hidden, effect in (_load_extra(
            "form_ability_additions_auto.json").get(name or "") or []):
        rows.append((ab, bool(hidden), effect, None))
    return rows


# Short stat names shown in the Stats lists.
_STAT_SHORT = {
    "hp": "HP", "attack": "Attack", "defense": "Defense",
    "special-attack": "Sp.Atk", "special-defense": "Sp.Def",
    "speed": "Speed",
}


def _stat_label(name):
    return _STAT_SHORT.get(name) or (name or "").replace("-", " ").title()


# Base stats PokeAPI records wrong for a form, corrected to the canonical
# values. The only one with this today is Toxtricity: PokeAPI reports the
# same 98 Atk / 114 Sp. Atk for both the Amped and Low Key records (and their
# Gigantamax forms), when the two forms differ — Amped is 98 / 97, Low Key
# 90 / 114. The correction is keyed by the form name and applied wherever a
# form's stats are read (the detail page and the compare page's form entries).
_FORM_STAT_CORRECTIONS = {
    "toxtricity-amped": {"attack": 98, "special-attack": 97},
    "toxtricity-amped-gmax": {"attack": 98, "special-attack": 97},
    "toxtricity-low-key": {"attack": 90, "special-attack": 114},
    "toxtricity-low-key-gmax": {"attack": 90, "special-attack": 114},
}


def _form_stats(name, data):
    """A form's stats list, with any of the corrections above applied. The
    correction is keyed on the record's own form name (`data["name"]`, e.g.
    "toxtricity-amped") so it fires even when a bare species name was
    requested ("toxtricity" resolves to its default form)."""
    stats = [
        {"name": s["stat"]["name"], "label": _stat_label(s["stat"]["name"]),
         "value": s["base_stat"]}
        for s in data.get("stats", [])
    ]
    corr = _FORM_STAT_CORRECTIONS.get(data.get("name") or name)
    if corr:
        for st in stats:
            if st["name"] in corr:
                st["value"] = corr[st["name"]]
    return stats


def _form_label(variety, species_name):
    if variety in _FORM_LABEL_OVERRIDES:
        return _FORM_LABEL_OVERRIDES[variety]
    if variety == species_name:
        return "Normal"
    if variety.startswith(species_name + "-"):
        variety = variety[len(species_name) + 1:]
    label = variety.replace("-", " ").title()
    if label == "Gmax":
        label = "G-Max"
    return label

def _pretty_name(name, species_name):
    if name in _FORM_TITLE_OVERRIDES:
        return _FORM_TITLE_OVERRIDES[name]
    sp = (species_name or name).replace("-", " ").title()
    if not species_name or name == species_name:
        return sp
    if not name.startswith(species_name + "-"):
        return sp
    s = name[len(species_name) + 1:].replace("-", " ").title()
    if s.startswith("Mega X"):
        return "Mega " + sp + " X"
    if s.startswith("Mega Y"):
        return "Mega " + sp + " Y"
    if s == "Mega":
        return "Mega " + sp
    if s in ("Gmax", "G-Max"):
        return "Gigantamax " + sp
    if s.startswith("Gmax ") or s.startswith("G-Max "):
        return "Gigantamax " + sp
    if name == "greninja-ash":
        return "Ash-Greninja"
    if species_name == "zygarde":
        # zygarde-10 -> "Zygarde 10%", zygarde-complete -> "Zygarde Complete"
        s = " ".join(w + "%" if w in ("10", "50") else w for w in s.split())
    return sp + " " + s


def _title_for(name, species_name, default_name):
    """Heading for a form. The species' default form is just its species
    name, except Zygarde, whose default is shown as "Zygarde 50%" to go
    with "Zygarde 10%"."""
    if default_name and name == default_name and species_name != "zygarde":
        return _pretty_name(species_name, species_name)
    return _pretty_name(name, species_name)


def _default_variety(species):
    for v in (species or {}).get("varieties") or []:
        if v.get("is_default"):
            return (v.get("pokemon") or {}).get("name")
    return None

def _form_names(species_name, species):
    names = []
    # Pikachu's forms differ in stats, abilities and moves (Partner Pikachu,
    # Cosplay Pikachu), or are worth a button of their own (the eight caps),
    # so none of them is skipped.
    if species_name == "pikachu":
        skip = set()
    elif species_name == "eevee":
        skip = _SKIP_FORM_TOKENS - {"starter"}   # Eevee (Let's Go)
    else:
        skip = _SKIP_FORM_TOKENS
    for v in species.get("varieties") or []:
        n = (v.get("pokemon") or {}).get("name")
        if n and not (set(n.split("-")) & skip):
            names.append(n)
    if species_name == "minior":
        # 14 variants: the Meteor Form looks the same in every colour, so
        # keep one, plus a Core Form for each of the seven colours.
        names = [
            n for n in names
            if n == "minior-red-meteor" or not n.endswith("-meteor")
        ]
    return names[:_MAX_FORMS_OF.get(species_name, MAX_FORMS)]


def _item_forms(species):
    """Every form of the species that needs a held item, as
    {"name", "item"}: kept whole (Megas, Primals, ... included) so the team
    builder can swap forms with the held item from any of the species'
    pages, a Mega's page included."""
    out = []
    for v in (species or {}).get("varieties") or []:
        n = (v.get("pokemon") or {}).get("name")
        item = form_required_item(n) if n else None
        if item:
            out.append({"name": n, "item": item})
    return out


def _display_label(name, species_name):
    """Button text for a form: "Busted", "Meteor", "Blue Core"..."""
    label = _form_label(name, species_name)
    if species_name == "minior":
        label = "Meteor" if name.endswith("-meteor") else label + " Core"
    return label


# Games a battle form can exist in, whatever PokeAPI's move lists say. A form
# only gets buttons for the games in its set (Mega Evolution is not in
# Sword / Shield, Gigantamax is only in Sword / Shield...).
_FORM_GAME_LIMITS = {
    "mega": {
        "x-y", "omega-ruby-alpha-sapphire", "sun-moon",
        "ultra-sun-ultra-moon", "lets-go-pikachu-lets-go-eevee",
        "legends-za", "champions",
    },
    "primal": {
        "omega-ruby-alpha-sapphire", "sun-moon", "ultra-sun-ultra-moon",
        "legends-za",
    },
    "gmax": {"sword-shield"},
    "eternamax": {"sword-shield"},
}


# Mega Evolutions that are new in Legends Z-A (and its Mega Dimension DLC)
# only exist there (and in Champions where it has them), not in X / Y.
_NEW_MEGA_FORMS = {
    "clefable-mega", "victreebel-mega", "starmie-mega", "dragonite-mega",
    "meganium-mega", "feraligatr-mega", "skarmory-mega", "froslass-mega",
    "emboar-mega", "excadrill-mega", "scolipede-mega", "scrafty-mega",
    "eelektross-mega", "chandelure-mega", "chesnaught-mega",
    "delphox-mega", "greninja-mega", "pyroar-mega", "floette-mega",
    "malamar-mega", "barbaracle-mega", "dragalge-mega", "hawlucha-mega",
    "zygarde-mega", "drampa-mega", "falinks-mega",
    "raichu-mega-x", "raichu-mega-y", "chimecho-mega", "absol-mega-z",
    "staraptor-mega", "garchomp-mega-z", "lucario-mega-z", "heatran-mega",
    "darkrai-mega", "golurk-mega", "meowstic-male-mega",
    "meowstic-female-mega", "crabominable-mega",
    "golisopod-mega", "magearna-mega", "magearna-original-mega",
    "scovillain-mega",
    "glimmora-mega", "tatsugiri-curly-mega", "tatsugiri-droopy-mega",
    "tatsugiri-stretchy-mega", "zeraora-mega", "baxcalibur-mega",
}
_NEW_MEGA_GAMES = {"legends-za", "champions"}
# Forms that exist in exactly these games.
_FORM_ONLY_GAMES = {
    "zygarde-mega": {"legends-za"},
    # Cosplay Pikachu is exclusive to Omega Ruby / Alpha Sapphire, and the
    # partner Pikachu to Let's Go.
    **{"pikachu-" + _c: {"omega-ruby-alpha-sapphire"} for _c in (
        "cosplay", "rock-star", "belle", "pop-star", "phd", "libre")},
    "pikachu-starter": {"lets-go-pikachu-lets-go-eevee"},
    "eevee-starter": {"lets-go-pikachu-lets-go-eevee"},
    # Battle Bond's transformation only exists in the Gen 7 games.
    "greninja-ash": {"sun-moon", "ultra-sun-ultra-moon"},
    # Unown's ! and ? arrived in Gen 3; the 26 letters are Gen 2.
    **{"unown-" + _s: {g for g, _ in VERSION_GROUPS
                       if g not in ("red-blue", "yellow", "gold-silver",
                                    "crystal")}
       for _s in ("exclamation", "question")},
}
# Games PokeAPI's record for a form leaves out, added on top of whatever its
# moves and sprites say. Battle Bond Greninja is obtainable in Scarlet /
# Violet, but its PokeAPI record only has older games.
_FORM_EXTRA_GAMES = {
    "greninja-battle-bond": {"scarlet-violet"},
    "greninja-ash": {"sun-moon", "ultra-sun-ultra-moon"},
}


# Regional forms whose region's games include Champions but which are not
# themselves in it (Hisuian Qwilfish).
_NOT_IN_CHAMPIONS = {"qwilfish-hisui", "farfetchd-galar", "slowpoke-galar"}


def _limit_form_games(name, present):
    """`present` trimmed to the games this form really exists in."""
    present = set(present) | _FORM_EXTRA_GAMES.get(name, set())
    if name in _NOT_IN_CHAMPIONS:
        present.discard("champions")
    only = _FORM_ONLY_GAMES.get(name) or (
        _NEW_MEGA_GAMES if name in _NEW_MEGA_FORMS else None
    )
    if only:
        return (set(present) & only) or set(only)
    for token in (name or "").split("-"):
        limit = _FORM_GAME_LIMITS.get(token)
        if limit:
            limited = set(present) & limit
            if limited:
                return limited
    return present


def _both_genders(species):
    """False for a species that is genderless, male-only or female-only
    (Floette, Salazzle, Tauros...): it has nothing to toggle between, so it
    gets no Male / Female buttons. PokeAPI's gender_rate is the chance of
    female in eighths: -1 genderless, 0 male only, 8 female only. True when
    the species record is missing, so nothing is hidden by mistake."""
    rate = (species or {}).get("gender_rate")
    return rate is None or 0 < rate < 8


def _female_sprites(raw, both_genders=True):
    """Female sprites (for Pokemon with visible gender differences). Empty
    for a species that only has one gender."""
    if not both_genders:
        return {
            "female_sprite": "", "shiny_female_sprite": "",
            "female_sprites_by_gen": {}, "shiny_female_sprites_by_gen": {},
        }
    return {
        "female_sprite": _latest_sprite(raw, "front_female") or "",
        "shiny_female_sprite":
            _latest_sprite(raw, "front_shiny_female") or "",
        "female_sprites_by_gen": _sprites_by_gen(
            raw, "front_female", merge_aliases=True
        ),
        "shiny_female_sprites_by_gen": _sprites_by_gen(
            raw, "front_shiny_female", merge_aliases=True
        ),
    }


_OTHER_SPRITES = (
    "https://raw.githubusercontent.com/PokeAPI/sprites/master/"
    "sprites/pokemon/other/{}/{}{}.png"
)


def _flat_art_urls(pokemon_id, shiny=False):
    """Pokémon HOME and official-artwork images of a Pokemon or form, best
    first. PokeAPI often has these for forms that are too new to have a
    default sprite (Mega Zygarde)."""
    if not pokemon_id:
        return []
    folder = "shiny/" if shiny else ""
    return [
        _OTHER_SPRITES.format("home", folder, pokemon_id),
        _OTHER_SPRITES.format("official-artwork", folder, pokemon_id),
    ]


def _detail_latest_sprite(sprites_by_gen, raw, pokemon_id, field="front_default"):
    """The newest sprite of a detail record: the newest entry of the per-game
    map (Champions, Z-A, SV, …), else the usual newest-raw / flat-art
    fallback. `_latest_sprite` alone only sees what PokeAPI's JSON links, which
    omits the Z-A / Champions renders the fallbacks add to the map — so this is
    what lets "All games" show the truly newest sprite (e.g. Mega Abomasnow's
    Legends Z-A render, not its old Sun / Moon one)."""
    return _latest_by_gen(sprites_by_gen) or _sprite_or_flat_art(
        raw, pokemon_id, field)


def _sprite_or_flat_art(raw, pokemon_id, field="front_default"):
    """The newest sprite of a record; when it has none, the first HOME /
    official-artwork image that exists. The probe is cache-only: the
    prefetch is the only thing that talks to the sprite repo, so this
    (called for every form) can never block a request on a hanging
    connection."""
    sprite = _latest_sprite(raw, field)
    if sprite or not pokemon_id:
        return sprite or ""
    for url in _flat_art_urls(pokemon_id, shiny=field == "front_shiny"):
        if _url_exists_cached(url):
            return url
    return ""


def _sprite_candidates(pokemon_id, front_default=None):
    """URLs to try, best first, for a Pokemon or form's icon in the evolution
    lines and form buttons: the 3D Pokémon HOME render (like the search
    suggestions), then its 2D default sprite, then (for forms that are new in
    Legends Z-A or Champions) their render in those games. The page moves to
    the next one when an image does not load."""
    if not pokemon_id:
        return []
    urls = []
    for url in (
        *_flat_art_urls(pokemon_id),     # HOME render, then official artwork
        front_default,
        SPRITE_URL.format(pokemon_id),
        "{}{}.png".format(_ZA_SPRITE_REPO, pokemon_id),
        "{}{}.webp".format(_ZA_SPRITE_REPO, pokemon_id),
        CHAMPIONS_SPRITE_URLS[0].format(pokemon_id),
        CHAMPIONS_SPRITE_URLS[1].format(pokemon_id),
    ):
        if url and url not in urls:
            urls.append(url)
    return urls


def with_default_game(p, game=None):
    """Copy of a Pokemon record already set up for the game it opens on.

    The page script used to pick the newest game after the page had been
    drawn, so for a moment the oldest-looking state showed: the generic
    sprite, the abilities of a game that has none, every game's moves. This
    picks that game on the server instead, so the first paint is already
    right. `game` forces one (the game two compared Pokemon share);
    otherwise it is the newest game the Pokemon has a sprite in.
    """
    games = [g for g, _ in p.get("games") or []]
    sprites = p.get("sprites_by_gen") or {}
    shinies = p.get("shiny_sprites_by_gen") or {}
    if game not in games:
        game = next((g for g in games if g in sprites),
                    games[0] if games else "")
    out = dict(p)
    out["default_game"] = game
    if game and sprites.get(game):
        out["sprite"] = sprites[game]
    if game and shinies.get(game):
        out["shiny_sprite"] = shinies[game]
    # Legends Z-A has no abilities; Legends Arceus has none except for
    # Arceus, Cherrim and Regigigas (same rule as pksNoAbilities).
    out["start_no_abilities"] = bool(
        game == "legends-za"
        or (game == "legends-arceus"
            and not re.match(r"(arceus|cherrim|regigigas)(?![a-z])",
                             p.get("name") or "", re.I))
    )
    return out


def _form_entry(name, species_name, data, current, extra_games=(),
                default_name=None, both_genders=True):
    raw = data.get("sprites") or {}
    if name in _LOOKS_LIKE:
        # partner Pikachu / Eevee: the same icon as the normal one
        icons = _sprite_candidates(_LOOKS_LIKE[name])
    else:
        icons = _sprite_candidates(data.get("id"), raw.get("front_default"))
    label = _display_label(name, species_name)
    sprites_by_gen = _sprites_by_gen(raw, merge_aliases=True)
    shiny_sprites_by_gen = _sprites_by_gen(
        raw, "front_shiny", merge_aliases=True
    )
    stats = _form_stats(name, data)
    types = _unique_types(data.get("types"))
    moves_vgs = set()
    for m in data.get("moves", []):
        for vgd in m.get("version_group_details", []):
            vg = _norm_vg(vgd["version_group"]["name"])
            if vg:
                moves_vgs.add(vg)
    # PokeAPI's JSON often omits Z-A / Champions sprites (Darkrai, Mega
    # Greninja, Mega Abomasnow...), so look for them in the sprite repo.
    _add_za_fallback(data.get("id"), sprites_by_gen, shiny_sprites_by_gen)
    _add_champions_fallback(data.get("id"), sprites_by_gen, shiny_sprites_by_gen)
    _fix_sprites(name, sprites_by_gen, shiny_sprites_by_gen)
    if _is_gmax(name):
        moves_vgs = {"sword-shield"}   # Gigantamax only exists there
    present = moves_vgs or set(sprites_by_gen)
    # A game with a sprite is always selectable, even without move data.
    present |= {"legends-za", "champions"} & set(sprites_by_gen)
    present |= set(extra_games)  # e.g. Z-A via the species' Pokedex list
    present = _limit_form_games(name, present)
    # in Scarlet / Violet but with no sprite of its own there: the HOME render
    if "scarlet-violet" in present:
        _add_home_fallback(
            data.get("id"), sprites_by_gen, shiny_sprites_by_gen)
    _add_champions_latest_fallback(
        present, sprites_by_gen, shiny_sprites_by_gen)
    games = [(vg, lbl) for vg, lbl in VERSION_GROUPS if vg in present]
    return {
        **_female_sprites(raw, both_genders),
        # small sprite shown above the form's button
        "icon": icons[0] if icons else "",
        "icon_alt": " ".join(icons[1:]),
        "name": name,
        "label": label,
        "display_name": _title_for(name, species_name, default_name),
        # The held item that produces this form (Mega Stone / Primal / Origin
        # orb, a Key Item for a fusion, an Arceus plate). The team builder
        # uses it to swap a member's sprite to the form it is holding.
        "form_item": form_required_item(name),
        "current": name == current,
        "sprite": _detail_latest_sprite(
            sprites_by_gen, raw, data.get("id")),
        "shiny_sprite": _detail_latest_sprite(
            shiny_sprites_by_gen, raw, data.get("id"), "front_shiny"),
        "sprites_by_gen": sprites_by_gen,
        "shiny_sprites_by_gen": shiny_sprites_by_gen,
        "stats": stats,
        "stat_total": sum(st["value"] or 0 for st in stats),
        "types": types,
        "types_history": _types_history(data),
        "stats_history": _stats_history(data),
        "games": games,
        "abilities": _abilities_for(data),
        "abilities_history": _abilities_history(data),
        **_form_facts(data),
    }


def _unique_types(slots):
    """Type names from PokeAPI's [{"slot", "type": {"name"}}] list, each one
    once and in slot order (a repeated type would double the damage the type
    chart shows)."""
    out = []
    for t in slots or []:
        name = (t.get("type") or {}).get("name")
        if name and name not in out:
            out.append(name)
    return out


# ---- type chart, abilities and facts ----------------------------------------
# Attacking type -> {defending type: multiplier} for every pairing that is
# not 1x (the Gen 6+ chart, with Fairy).
_SE, _NVE, _NO = 2, 0.5, 0
_CHART_RULES = {
    "normal": ({}, ["rock", "steel"], ["ghost"]),
    "fire": (["grass", "ice", "bug", "steel"],
             ["fire", "water", "rock", "dragon"], []),
    "water": (["fire", "ground", "rock"], ["water", "grass", "dragon"], []),
    "electric": (["water", "flying"], ["electric", "grass", "dragon"],
                 ["ground"]),
    "grass": (["water", "ground", "rock"],
              ["fire", "grass", "poison", "flying", "bug", "dragon",
               "steel"], []),
    "ice": (["grass", "ground", "flying", "dragon"],
            ["fire", "water", "ice", "steel"], []),
    "fighting": (["normal", "ice", "rock", "dark", "steel"],
                 ["poison", "flying", "psychic", "bug", "fairy"],
                 ["ghost"]),
    "poison": (["grass", "fairy"], ["poison", "ground", "rock", "ghost"],
               ["steel"]),
    "ground": (["fire", "electric", "poison", "rock", "steel"],
               ["grass", "bug"], ["flying"]),
    "flying": (["grass", "fighting", "bug"], ["electric", "rock", "steel"],
               []),
    "psychic": (["fighting", "poison"], ["psychic", "steel"], ["dark"]),
    "bug": (["grass", "psychic", "dark"],
            ["fire", "fighting", "poison", "flying", "ghost", "steel",
             "fairy"], []),
    "rock": (["fire", "ice", "flying", "bug"],
             ["fighting", "ground", "steel"], []),
    "ghost": (["psychic", "ghost"], ["dark"], ["normal"]),
    "dragon": (["dragon"], ["steel"], ["fairy"]),
    "dark": (["psychic", "ghost"], ["fighting", "dark", "fairy"], []),
    "steel": (["ice", "rock", "fairy"],
              ["fire", "water", "electric", "steel"], []),
    "fairy": (["fighting", "dragon", "dark"],
              ["fire", "poison", "steel"], []),
}
TYPE_CHART = {
    atk: {
        **{t: _SE for t in se},
        **{t: _NVE for t in nve},
        **{t: _NO for t in no},
    }
    for atk, (se, nve, no) in _CHART_RULES.items()
}


def _member_multiplier(attack, types):
    """Damage multiplier of one Pokémon (a list of 1-2 type names) when hit by
    `attack`. A type the attacker is not super-effective against contributes
    1, so a single-type Pokémon and the second slot of a dual-type one are
    handled uniformly."""
    total = 1
    for t in types or []:
        total *= TYPE_CHART.get(attack, {}).get(t, 1)
    return total


def team_type_coverage(member_types):
    """Overall type coverage of a team, from a list of member type lists.

    `member_types` is a list (up to six) of lists of 1-2 type names, one per
    slot (an empty slot is an empty list). For each attacking type we look at
    the team's *best* (lowest) multiplier across all its members — the type it
    resists the most. That single number tells the whole story:

      * 0    the team is immune to the type (at least one member is), so the
             attacker can never damage the team with it.
      * 0.5  the team resists the type (its best member takes half damage).
      * 1    the team is neutral to it (its best member takes normal damage).
      * 2    the team is weak to it: even its most resistant member is hit
             super-effectively, so there is no safe member to switch into it.

    Returns a list, one entry per attacking type with a non-neutral best
    multiplier, as `{type, best, label}` where `label` is one of
    "immune" / "resistant" / "weak", sorted worst-first (the types the team is
    most exposed to come first).
    """
    members = [t for t in (member_types or []) if t]
    out = []
    for attack in _CHART_RULES:
        if not members:
            break
        best = min(_member_multiplier(attack, t) for t in members)
        if best == 0:
            label = "immune"
        elif best <= 0.5:
            label = "resistant"
        elif best >= 2:
            label = "weak"
        else:
            continue   # 1: neutral, not worth listing
        out.append({"type": attack, "best": best, "label": label})
    # Worst first: the types the team is weakest to, then immunities, then
    # resistances, so a player sees the coverage holes at the top.
    order = {"weak": 0, "immune": 1, "resistant": 2}
    out.sort(key=lambda e: (order[e["label"]], e["best"], e["type"]))
    return out


def pokemon_types_by_name(names):
    """{name: [type1, type2?]} for the given PokeAPI name slugs.

    Resolved from the locally-cached Pokémon list (name -> id) and the
    type map (id -> types), so it needs no live PokeAPI access. A name that is
    not in the cache maps to an empty list, so the caller can treat it as an
    unknown Pokémon. Both the base name ("pikachu") and its default-form
    spelling ("pikachu-normal") resolve to the same types."""
    wanted = [n for n in (names or []) if n]
    if not wanted:
        return {}
    listed = store.get("pokemon_list.json")
    if listed is None:
        return {n: [] for n in wanted}
    name_to_id = {}
    for entry in listed if isinstance(listed, list) else []:
        name = entry.get("name") or ""
        try:
            pid = int(entry["id"])
        except (KeyError, TypeError, ValueError):
            continue
        if name:
            name_to_id.setdefault(name, pid)
            if "-" in name:   # also index the base name of a default form
                name_to_id.setdefault(name.rsplit("-", 1)[0], pid)
    by_id = _mon_type_map()
    out = {}
    for n in wanted:
        pid = name_to_id.get(n)
        out[n] = by_id.get(pid, []) if pid else []
    return out


def team_coverage_for_members(members):
    """A team's overall type coverage, from its members.

    `members` is a list of up to six entries in any of the shapes the front
    end sends: a member dict (with a `name` slug), a bare name string, or
    None for an empty slot. Each name is resolved to its types from the local
    cache (no live PokeAPI call), and the coverage is the team's best (lowest)
    multiplier per attacking type, worst first.

    Returns `{"coverage": [...], "types": {name: [types]}}` — the coverage
    list for display, plus each member's types so the front end can draw a
    type badge on every slot without a second request."""
    names = []
    for m in (members or [])[:6]:
        if isinstance(m, dict):
            names.append(str(m.get("name") or ""))
        elif isinstance(m, str):
            names.append(m)
        else:
            names.append("")
    types_by_name = pokemon_types_by_name(names)
    member_types = [types_by_name.get(n, []) for n in names]
    # The team's best (lowest) multiplier for EVERY attacking type, so the
    # front end can draw the full 18-type grid the way the Pokemon page does.
    # `{attack: {defence_type: multiplier}}` — a single "team" defence entry.
    present = [t for t in member_types if t]
    chart = {}
    for attack in _CHART_RULES:
        if not present:
            break
        chart[attack] = {"team": min(
            _member_multiplier(attack, t) for t in present)}
    # Per-slot grids (slot order kept, None for an empty slot):
    #   taken[attack][slot] - damage that member takes from that attacking
    #       type (a chosen Tera type replaces its own types);
    #   dealt[defence][slot] - the best damage that member deals into that
    #       defending type: its chosen damaging moves' types, or its own types
    #       (STAB) while it has none picked.
    meta = _load_move_meta()
    taken = {a: [] for a in _CHART_RULES}
    dealt = {d: [] for d in _CHART_RULES}
    for i, n in enumerate(names):
        m = (members or [])[i] if i < len(members or []) else None
        types = types_by_name.get(n, [])
        if not n or not types:
            for a in _CHART_RULES:
                taken[a].append(None)
                dealt[a].append(None)
            continue
        tera = str((m or {}).get("tera_type") or "").lower() \
            if isinstance(m, dict) else ""
        def_types = [tera] if tera in _CHART_RULES else types
        atk_types = []
        if isinstance(m, dict):
            for mv in m.get("moves") or []:
                info = meta.get(str(mv).lower().replace(" ", "-")) or {}
                if info.get("category") in ("physical", "special") \
                        and info.get("type") in _CHART_RULES:
                    atk_types.append(info["type"])
        atk_types = atk_types or list(types)
        for a in _CHART_RULES:
            taken[a].append(_member_multiplier(a, def_types))
            dealt[a].append(max(
                TYPE_CHART.get(t, {}).get(a, 1) for t in atk_types))
    if not present:
        taken = dealt = {}
    return {
        "coverage": team_type_coverage(member_types),
        "types": types_by_name,
        "chart": chart,
        "taken": taken,
        "dealt": dealt,
    }


_ability_cache = {}


def _ability_with_effect(name):
    if name not in _ability_cache:
        detail = _fetch_ability(name)
        if detail is None:
            return ""      # try again next time rather than cache a failure
        _ability_cache[name] = detail["effect"]
    return _ability_cache[name]


def _abilities_for(data):
    """[{"name", "is_hidden", "effect"}] for one /pokemon/ record.

    The form's normal abilities (from PokeAPI) plus any form-specific
    additions from `_FORM_ABILITY_ADDITIONS`, each (name, is_hidden, effect,
    tera): the effect text is used verbatim (not the generic PokeAPI one) and
    a true `tera` tags the row "Tera" in the UI. Used for Ogerpon, whose four
    mask forms each keep their normal ability *and* carry the Tera ability
    Embody Aspect with a mask-specific effect, shown under the normal one.
    """
    slots = [
        (a["ability"]["name"], a.get("is_hidden", False))
        for a in data.get("abilities", [])
    ]
    # Zygarde's Power Construct forms always have Power Construct, never
    # Aura Break.
    if (data.get("name") or "").endswith("-power-construct"):
        slots = [("power-construct", False)]
    additions = _form_additions(data.get("name"))
    if additions:
        have = {s[0] for s in slots}
        slots = list(slots) + [a for a in additions if a[0] not in have]
    out = []
    for s in slots:
        n, hidden = s[0], s[1]
        eff = s[2] if len(s) > 2 else None
        tera = s[3] if len(s) > 3 else False
        out.append({
            "name": n, "is_hidden": hidden,
            "effect": eff if eff is not None else _ability_with_effect(n),
            "tera": bool(tera),
        })
    return out


def _form_ability_addition_rows(name):
    """The form-specific ability additions for a form as API-ready rows
    (name / is_hidden / effect / tera) — shared by _abilities_for and
    _abilities_history so the additions (e.g. Ogerpon's Tera Embody Aspect)
    show in both the current and the per-generation lists."""
    return [
        {"name": a[0], "is_hidden": a[1],
         "effect": a[2] if a[2] is not None else _ability_with_effect(a[0]),
         "tera": bool(a[3])}
        for a in _form_additions(name)
    ]


def _gen_of(generation):
    """1..9 for a PokeAPI generation reference ("generation-vi" -> 6)."""
    return _ROMAN_GEN.get((generation or {}).get("name"))


# ---- the games a Pokémon is in, as the home page shows them ----------------
# The team builder used to take a base form's games from its generation, which
# disagreed with the home page's game buttons (sprites + move learnsets). Now
# it uses the same rule as fetch_pokemon(): the version groups it has moves in
# (sprites when it has none), plus the Pokedex-only games (Champions / Z-A) and
# their sprite renders, trimmed by _limit_form_games. Working a list entry out
# reads a /pokemon/ record and its learnsets, so it is done once per name by a
# background thread and kept in data/pokemon_games.json; until a name is done
# the old generation rule answers.
_HOME_GAMES_FILE = "pokemon_games.json"
_HOME_GAMES_VERSION = 2   # bumped: discards games worked out under the old rules
_home_games = None            # {name: [game keys]}, loaded lazily
_home_games_lock = threading.Lock()
_home_games_queue = []
_home_games_worker = None


def _home_games_load():
    global _home_games
    if _home_games is None:
        blob = store.get(_HOME_GAMES_FILE)
        ok = (isinstance(blob, dict)
              and blob.get("version") == _HOME_GAMES_VERSION)
        _home_games = dict(blob.get("games") or {}) if ok else {}
    return _home_games


def _home_games_save():
    store.put(_HOME_GAMES_FILE, {"version": _HOME_GAMES_VERSION,
                                 "games": _home_games})


def _compute_home_games(name):
    """The game keys the home page offers for this Pokémon / form (None when
    its record is unavailable)."""
    data = _get_pokemon_json(name)
    if not isinstance(data, dict):
        return None
    species = _fetch_species((data.get("species") or {}).get("name")) or {}
    present = {m["version_group"] for m in _moves_to_show(data, species)}
    sprites = _sprites_by_gen(data.get("sprites") or {}, merge_aliases=True)
    present = present or set(sprites)
    present |= _extra_games(species)
    pid = data.get("id")
    if "legends-za" in sprites or (pid and any(
            _url_exists_cached("{}{}.{}".format(_ZA_SPRITE_REPO, pid, ext))
            is True for ext in ("png", "webp"))):
        present.add("legends-za")
    if "champions" in sprites or (pid and any(
            _url_exists_cached(t.format(pid)) is True
            for t in CHAMPIONS_SPRITE_URLS)):
        present.add("champions")
    # Games that hold it only through transfer or a regional Pokédex it is
    # not listed in (same rule as the fallback below), so both always agree.
    present |= set(_pokemon_in_games_by_generation(data.get("name"), pid))
    present = _limit_form_games(data.get("name"), present)
    return [k for k, _ in VERSION_GROUPS if k in present]


def _home_games_run():
    global _home_games_worker
    done = 0
    while True:
        with _home_games_lock:
            if not _home_games_queue:
                _home_games_worker = None
                break
            name = _home_games_queue.pop(0)
        try:
            games = _compute_home_games(name)
        except Exception:
            logging.getLogger(__name__).exception(
                "Could not work out the games of %s", name)
            games = None
        if games:
            with _home_games_lock:
                _home_games_load()[name] = games
            done += 1
            if done % 25 == 0:
                _home_games_save()
    with _home_games_lock:
        _home_games_save()


def _home_games_request(name):
    with _home_games_lock:
        if name in _home_games_queue:
            return
        _home_games_queue.append(name)
        global _home_games_worker
        if _home_games_worker is None:
            _home_games_worker = threading.Thread(
                target=_home_games_run, daemon=True)
            _home_games_worker.start()


def pokemon_in_games(name, pid):
    """The main-series games a Pokémon / form is in (for the team builder's
    game filter), the same games the home page offers for it. Until that is
    worked out (in the background) the generation rule below answers."""
    with _home_games_lock:
        known = _home_games_load().get(name)
    if known:
        return known
    _home_games_request(name)
    return _pokemon_in_games_by_generation(name, pid)


# Games that hold every Pokémon up to a National Dex number (earlier
# generations move forward through Pal Park / Poké Transporter / Bank / HOME),
# so a Pokémon that is not in the game's regional Pokédex is still in the game.
# Every other game (Let's Go, Sword / Shield, Legends, Scarlet / Violet,
# Champions) only holds what its own Pokédexes list.
_NATDEX_GAME_CAP = {
    "red-blue": 151, "yellow": 151,
    "gold-silver": 251, "crystal": 251,
    "ruby-sapphire": 386, "emerald": 386, "firered-leafgreen": 386,
    "diamond-pearl": 493, "platinum": 493, "heartgold-soulsilver": 493,
    "brilliant-diamond-shining-pearl": 493,
    "black-white": 649, "black-2-white-2": 649,
    "x-y": 721, "omega-ruby-alpha-sapphire": 721,
    "sun-moon": 807, "ultra-sun-ultra-moon": 807,
}


def _base_games_by_dex(sid, generation):
    """The games the species with this National Dex number is in: the games
    that hold every Pokémon up to its number, plus the games whose own
    Pokédexes list it. A game whose Pokédexes cannot be loaded falls back to
    the generation rule (every game of the generation it appeared in)."""
    species_dex = _species_dex_map()
    sname = next((n for n, i in species_dex.items() if i == sid), None)
    games = set()
    for k in GAME_GENERATION:
        cap = _NATDEX_GAME_CAP.get(k)
        if cap is not None:
            if sid <= cap:
                games.add(k)
            continue
        listed = _game_species(k)
        if k == "legends-za" and sname in _ZA_LEGENDARY_SPECIES:
            games.add(k)
        elif listed:
            if sname in listed:
                games.add(k)
        elif generation and GAME_GENERATION[k] == generation:
            games.add(k)
    return games


def _pokemon_in_games_by_generation(name, pid):
    """The main-series games a Pokémon / form is in (for the team builder's
    game filter): the games that hold it through their own Pokédex or through
    transfer (see _base_games_by_dex). A form (Mega, G-Max, regional...) is
    also trimmed to the games _limit_form_games / _form_in_game allow it in.
    [] when the species is unknown."""
    species_dex = _species_dex_map()
    sid = _dex_number(name, pid, species_dex)
    if not sid or sid >= 10000:
        return []
    gen_of = {}
    for g in _generation_data():
        for sp in g["species"]:
            gen_of[sp] = g["n"]
    base = _base_games_by_dex(sid, gen_of.get(sid))
    if _form_kind(name, pid) == "base":
        games = base
    else:
        limited = {g for g in _limit_form_games(name, set(GAME_GENERATION))
                   if _form_in_game(name, g)}
        games = (limited & base) or limited
    return [k for k, _ in VERSION_GROUPS if k in games]


# Games PokeAPI has little or unreliable item data for (its text lists every
# item in the game's data, obtainable or not): their items come from
# Bulbapedia only.
FLAVOR_UNRELIABLE_GAMES = {
    "scarlet-violet", "legends-za", "champions", "legends-arceus",
    "brilliant-diamond-shining-pearl", "lets-go-pikachu-lets-go-eevee",
}


# Games whose item lists come from Pokemon Showdown's item data
# (data/showdown_item_games.json, built by scripts/build_showdown_item_games.py).
SHOWDOWN_ITEM_GAMES = tuple(k for k, _ in VERSION_GROUPS)
_SHOWDOWN_ITEMS = None


def showdown_item_verdict(game, name):
    """True / False: the item is / is not in `game`, per Showdown's item
    data. None when Showdown does not list the item (bag items, ...)."""
    global _SHOWDOWN_ITEMS
    if _SHOWDOWN_ITEMS is None:
        raw = store.get("showdown_item_games.json") or {}
        _SHOWDOWN_ITEMS = {
            g: (set(d.get("in_game") or ()),
                set(d.get("not_in_game") or ()))
            for g, d in raw.items()
        }
    lists = _SHOWDOWN_ITEMS.get(game)
    if not lists:
        return None
    # Showdown's Legends: Z-A data leaves out the Mega Stones the game has
    if game == "legends-za" and _plain_item_name(name) in MEGA_STONES:
        return True
    key = re.sub(r"[^a-z0-9]", "", (name or "").lower())
    # BDSP items Showdown leaves out or wrongly marks as absent
    # (data/bdsp_items.json, from a per-item obtainability list)
    if game == "brilliant-diamond-shining-pearl":
        if key in _BDSP_EXCLUDE:
            return False
        if key in _bdsp_extra():
            return True
    if key in lists[1]:
        return False
    if key in lists[0]:
        return True
    return None


# ---- which games an item can exist in, by when it was introduced ------------
# PokeAPI's flavor text lists items in games they were never in (Ability
# Shield and Absolite Z in Ultra Sun / Moon...), so every game is checked
# against the generation the item was introduced in (data/item_intro_gen.json,
# taken from Pokemon Showdown's item data) and a few rules for the gimmicks.
_ITEM_INTRO_GEN = None
# Mega Evolution exists in these games (Gen 6 / 7 plus Let's Go, Z-A, Champions)
_MEGA_GAMES = frozenset((
    "x-y", "omega-ruby-alpha-sapphire", "sun-moon", "ultra-sun-ultra-moon",
    "lets-go-pikachu-lets-go-eevee", "legends-za", "champions",
))
_Z_MOVE_GAMES = frozenset(("sun-moon", "ultra-sun-ultra-moon"))
# Mega Stones introduced in Gen 6 / 7 (the rest came with Legends: Z-A)
_CLASSIC_MEGA_STONES = frozenset(
    n for n in MEGA_STONES
    if n not in ("absolite-z", "garchompite-z", "lucarionite-z"))


def _item_intro_gen(name):
    global _ITEM_INTRO_GEN
    if _ITEM_INTRO_GEN is None:
        _ITEM_INTRO_GEN = store.get("item_intro_gen.json") or {}
    key = re.sub(r"[^a-z0-9]", "", _plain_item_name(name).lower())
    return _ITEM_INTRO_GEN.get(key)


def item_can_exist_in(name, game):
    """False when the item cannot be in `game` (it came later, or its gimmick
    is not in that game). True when unknown, so nothing is hidden by guess."""
    plain = _plain_item_name(name)
    gen = GAME_GENERATION.get(game)
    if plain in Z_CRYSTALS or plain == "ultranecrozium-z":
        return game in _Z_MOVE_GAMES
    if plain in MEGA_STONES:
        if game not in _MEGA_GAMES:
            return False
        if plain not in _CLASSIC_MEGA_STONES:
            return game in ("legends-za", "champions")
        return True
    intro = _item_intro_gen(plain)
    if intro and gen and intro > gen:
        return False
    return True


_VERIFIED_ITEM_GAMES = None


def _verified_item_games():
    """({game: set of item keys}, set of every key) from
    the item_games_verified.json document (store.py): each game's real item list (PKHeX's
    per-game bag tables, cross-checked against PokeAPI's in-game text and
    Pokemon Showdown's item data; Champions from its 166-item list, which
    ChampsMeta and TheChampionspedia confirm)."""
    global _VERIFIED_ITEM_GAMES
    if _VERIFIED_ITEM_GAMES is None:
        raw = store.get("item_games_verified.json") or {}
        table = {g: set(v) for g, v in raw.items()}
        universe = set().union(*table.values()) if table else set()
        _VERIFIED_ITEM_GAMES = (table, universe)
    return _VERIFIED_ITEM_GAMES


def item_in_game(name, game):
    """True / False: the item is / is not in `game` per the verified lists.
    None when the game has no list or the item is not on any list."""
    table, universe = _verified_item_games()
    key = re.sub(r"[^a-z0-9]", "", _plain_item_name(name or "").lower())
    if game not in table or key not in universe:
        return None
    return key in table[game]


def apply_verified_games(name, games):
    """`games` (a set of game keys) with every game the item is in added
    and every game it is not in removed. Unknown items are left alone."""
    games = set(games)
    for g in _verified_item_games()[0]:
        verdict = item_in_game(name, g)
        if verdict is True:
            games.add(g)
        elif verdict is False:
            games.discard(g)
    return games


def _drop_unverified(item):
    """Remove the game buttons an item is not in."""
    if item:
        item["games"] = [
            g for g in item.get("games") or []
            if item_in_game(item.get("name"), g.get("key")) is not False]
    return item


# in Showdown's data but not obtainable in BDSP (and not battle items)
_BDSP_EXCLUDE = frozenset(("prismscale", "sportball", "strangeball"))
_BDSP_EXTRA = None


def _bdsp_extra():
    global _BDSP_EXTRA
    if _BDSP_EXTRA is None:
        _BDSP_EXTRA = set(store.get("bdsp_items.json") or [])
    return _BDSP_EXTRA


def item_games_of(name):
    """The main-series games an item exists in, from PokeAPI's flavor text
    (per-version-group) and game_indices (mapped to the generation's games,
    skipping the pocket games, which only carry a fraction of a generation's
    item set). [] when the item is unknown."""
    data = None
    slug = _ability_slug(name)
    for candidate in (slug, slug + "--held", slug + "--merge",
                      slug + "--split"):
        data = _get_json(POKEAPI_ITEM.format(quote(candidate)))
        if data is not None:
            break
    if data is None:
        return []
    games = set()
    sv_text = False
    for f in data.get("flavor_text_entries") or []:
        if (f.get("language") or {}).get("name") != "en":
            continue
        vg = _norm_vg((f.get("version_group") or {}).get("name", ""))
        if vg == "scarlet-violet":
            sv_text = True
        if vg in _GAME_LABELS and vg not in FLAVOR_UNRELIABLE_GAMES:
            games.add(vg)
    plain = _plain_item_name(data.get("name") or "")
    # Z-Crystals have no flavor text on PokeAPI; use their known games.
    if plain in Z_CRYSTALS:
        for vg in _z_crystal_games(plain):
            games.add(vg)
    # Scarlet / Violet, BDSP and Champions: PokeAPI is unreliable for them,
    # so Pokemon Showdown's item data decides. Scarlet / Violet falls back to
    # PokeAPI's text for an item Showdown does not list; the others fall
    # back to Bulbapedia (see views._with_where_games).
    for game in SHOWDOWN_ITEM_GAMES:
        verdict = showdown_item_verdict(game, plain)
        if verdict or (
                verdict is None and game == "scarlet-violet" and sv_text):
            games.add(game)
    games |= _known_item_games(plain)
    games = apply_verified_games(plain, games)
    return [k for k, _ in VERSION_GROUPS if k in games]


# Items that exist in Legends: Arceus but are not form / evolution items.
_PLA_EXTRA_ITEMS = frozenset(("adamant-orb", "lustrous-orb"))
_BUNDLED_ITEM_GAMES = None


def _known_item_games(plain):
    """Games an item exists in that PokeAPI's flavor text leaves out: the
    older games from the bundled item_games.json (key items like DNA
    Splicers have no text for most games), the games its target info lists
    and the few extra Legends: Arceus items."""
    global _BUNDLED_ITEM_GAMES
    if _BUNDLED_ITEM_GAMES is None:
        _BUNDLED_ITEM_GAMES = store.get("item_games.json") or {}
    out = {g for g in _BUNDLED_ITEM_GAMES.get(plain, [])
           if g not in FLAVOR_UNRELIABLE_GAMES}
    out |= set((_item_target_spec(plain) or {}).get("games") or ())
    if plain in _PLA_EXTRA_ITEMS:
        out.add("legends-arceus")
    return out


def _types_history(data):
    """What the Pokémon's types were in older games, from PokeAPI's
    past_types: [{"gen": last generation they applied in, "types": [...]}],
    oldest first. A game uses the first entry whose gen is not before its
    own; no such entry means the Pokémon's current types."""
    out = []
    for p in data.get("past_types") or []:
        gen = _gen_of(p.get("generation"))
        types = _unique_types(p.get("types"))
        if gen and types:
            out.append({"gen": gen, "types": types})
    out.sort(key=lambda e: e["gen"])
    return out


def _stats_history(data):
    """The base stats the Pokémon had in older games, from PokeAPI's
    past_stats: [{"gen": last generation they applied in, "stats": [...]}],
    oldest first, each one the complete stat list for games up to that gen.
    An entry may list only the stats that were different, so each one is
    laid over the newer stats, newest entry first."""
    past = data.get("past_stats") or []
    if not past:
        return []
    cur = {}
    order = []
    for s in data.get("stats") or []:
        name = (s.get("stat") or {}).get("name")
        if name:
            cur[name] = s.get("base_stat")
            order.append(name)
    entries = sorted(
        ((_gen_of(p.get("generation")), p.get("stats") or [])
         for p in past if _gen_of(p.get("generation"))),
        key=lambda e: e[0], reverse=True,
    )
    out = []
    for gen, changed in entries:      # newest first, each one undoes more
        for s in changed:
            name = (s.get("stat") or {}).get("name")
            if name and s.get("base_stat") is not None:
                if name not in cur:
                    order.append(name)
                cur[name] = s["base_stat"]
        out.append({
            "gen": gen,
            "stats": [
                {"name": n, "label": _stat_label(n), "value": cur[n]}
                for n in order
            ],
        })
    out.sort(key=lambda e: e["gen"])
    return out


def _abilities_history(data):
    """The same for abilities (PokeAPI's past_abilities, which only lists
    the slots that were different): [{"gen", "abilities": [...]}], oldest
    first, each one the complete ability list for games up to that gen."""
    past = data.get("past_abilities") or []
    if not past or (data.get("name") or "").endswith("-power-construct"):
        return []
    slots = {
        a.get("slot"): (a["ability"]["name"], a.get("is_hidden", False))
        for a in data.get("abilities", [])
    }
    entries = sorted(
        ((_gen_of(p.get("generation")), p.get("abilities") or [])
         for p in past if _gen_of(p.get("generation"))),
        key=lambda e: e[0], reverse=True,
    )
    out = []
    for gen, changed in entries:      # newest first, each one undoes more
        for a in changed:
            if a.get("ability"):
                slots[a.get("slot")] = (
                    a["ability"]["name"], a.get("is_hidden", False))
            else:
                slots.pop(a.get("slot"), None)     # no such slot back then
        out.append({
            "gen": gen,
            "abilities": [
                {"name": n, "is_hidden": hidden,
                 "effect": _ability_with_effect(n), "tera": False}
                for _, (n, hidden) in sorted(
                    slots.items(), key=lambda kv: (kv[0] is None, kv[0]))
            ] + _form_ability_addition_rows(data.get("name")),
        })
    out.sort(key=lambda e: e["gen"])
    return out


_STAT_LABELS = {
    "hp": "HP", "attack": "Attack", "defense": "Defense",
    "special-attack": "Sp. Atk", "special-defense": "Sp. Def",
    "speed": "Speed",
}
_VERSION_LABELS = {
    "legends-za": "Legends Z-A", "legends-arceus": "Legends Arceus",
    "legends-z-a": "Legends Z-A", "mega-dimension": "Mega Dimension",
    "lets-go-pikachu": "Let's Go, Pikachu!",
    "lets-go-eevee": "Let's Go, Eevee!",
    "black-2": "Black 2", "white-2": "White 2",
    "brilliant-diamond": "Brilliant Diamond",
    "shining-pearl": "Shining Pearl",
    "x": "X", "y": "Y",
}


def _form_facts(data):
    """Facts that belong to one form: size, base experience, EV yield."""
    ev = [
        "%d %s" % (
            s["effort"],
            _STAT_LABELS.get(s["stat"]["name"], _pretty(s["stat"]["name"])),
        )
        for s in data.get("stats", []) if s.get("effort")
    ]
    height = data.get("height")
    weight = data.get("weight")
    return {
        "height": round(height / 10, 1) if height else None,
        "weight": round(weight / 10, 1) if weight else None,
        "base_exp": data.get("base_experience"),
        "ev_yield": ", ".join(ev) or "None",
    }


_GROWTH_NAMES = {
    "slow-then-very-fast": "Erratic",
    "fast-then-very-slow": "Fluctuating",
}
_EGG_GROUP_NAMES = {
    "ground": "Field", "humanshape": "Human-Like",
    "indeterminate": "Amorphous", "plant": "Grass",
    "no-eggs": "Undiscovered", "water1": "Water 1",
    "water2": "Water 2", "water3": "Water 3",
}


def _species_facts(species):
    """Facts shared by every form of a species."""
    genus = ""
    for g in species.get("genera") or []:
        if (g.get("language") or {}).get("name") == "en":
            genus = g.get("genus", "")
            break
    growth = (species.get("growth_rate") or {}).get("name", "")
    eggs = [
        _EGG_GROUP_NAMES.get(g["name"], _pretty(g["name"]))
        for g in species.get("egg_groups") or []
    ]
    return {
        "genus": genus,
        "catch_rate": species.get("capture_rate"),
        "friendship": species.get("base_happiness"),
        "growth_rate": _GROWTH_NAMES.get(growth, _pretty(growth)),
        "egg_groups": ", ".join(eggs),
        "gender": _gender_text(species.get("gender_rate")),
        "egg_cycles": species.get("hatch_counter"),
    }


def _version_in_game(game, version):
    """Does a PokeAPI version name belong to this game button? Newer games
    are matched loosely, since PokeAPI spells them in several ways
    (legends-za, legends-z-a, mega-dimension...)."""
    if version in GAME_VERSIONS.get(game, ()):
        return True
    compact = "".join(c for c in (version or "") if c.isalnum())
    if game == "legends-za":
        return (compact.startswith("legendsz")
                or compact in ("za", "megadimension"))
    if game == "champions":
        return compact in ("champions", "pokemonchampions")
    return _norm_vg(version) == game


# ---- filling the gaps on demand -------------------------------------------
# The first time a Scarlet / Violet or Legends Z-A Pokemon with missing
# Pokedex entries or moves is opened, its Bulbapedia page is read (through
# Bulbapedia's API) and the result saved in the two data/extra_*.json files,
# so every later visit is instant and offline. Set LAZY_SCRAPE = False to
# turn this off.
LAZY_SCRAPE = True
_SCRAPE_GAMES = ("legends-za", "scarlet-violet")
SCRAPE_RECHECK_SECONDS = 7 * 24 * 3600
SCRAPE_BACKOFF_SECONDS = 300
# Bump the number when the Bulbapedia parsers improve: Pokemon marked as
# checked by an older parser are then read again.
CHECKED_FILE = "extra_checked_v3.json"
_SCRAPE_LOCK = threading.Lock()
_scrape_backoff_until = 0.0


def _write_extra(filename, data):
    """Save a document to the database (one atomic row update)."""
    store.put(filename, data)
    _EXTRAS_CACHE.pop(filename, None)


def _in_game(species, game):
    return any(
        _dex_matches(game, (p.get("pokedex") or {}).get("name"))
        for p in species.get("pokedex_numbers") or []
    )


def _pokeapi_has_dex(species, game):
    return any(
        (e.get("language") or {}).get("name") == "en"
        and _version_in_game(game, (e.get("version") or {}).get("name"))
        for e in species.get("flavor_text_entries") or []
    )


def _pokeapi_has_moves(data, game):
    return any(m["version_group"] == game for m in _moves_from_data(data))


def _english_name(species, fallback):
    for n in species.get("names") or []:
        if (n.get("language") or {}).get("name") == "en" and n.get("name"):
            return n["name"]
    return (fallback or "").replace("-", " ").title()


def _fill_gaps(species, data):
    """Read missing Z-A / Scarlet-Violet Pokedex entries and moves of this
    Pokemon from Bulbapedia, once. Never raises: on any problem the page
    simply shows what PokeAPI has."""
    global _scrape_backoff_until
    name = (species or {}).get("name")
    if not (LAZY_SCRAPE and name and isinstance(data, dict)):
        return
    if time.time() < _scrape_backoff_until:
        return
    default_name = _default_variety(species) or name
    base_data = data
    if data.get("name") != default_name:
        base_data = _get_pokemon_json(default_name) or data
    needs = {
        g: (not _pokeapi_has_dex(species, g),
            not _pokeapi_has_moves(base_data, g))
        for g in _SCRAPE_GAMES if g == "legends-za" or _in_game(species, g)
    }
    needs = {g: n for g, n in needs.items() if any(n)}
    if not needs:
        return
    try:
        with _SCRAPE_LOCK:
            checked = _load_extra(CHECKED_FILE)
            if time.time() - checked.get(name, 0) < SCRAPE_RECHECK_SECONDS:
                return
            fetcher = bulbapedia.Fetcher(
                _DATA_DIR / ".bulbapedia_cache", delay=0.5, timeout=8
            )
            title = bulbapedia.pokemon_title(_english_name(species, name))
            default = _default_variety(species) or name
            dex_all = dict(_load_extra("extra_dex_entries.json"))
            moves_all = dict(_load_extra("extra_learnsets.json"))
            for game, (want_dex, want_moves) in needs.items():
                result = bulbapedia.scrape_page(
                    fetcher, title, game, dex=want_dex, moves=want_moves
                )
                if result is None:
                    if fetcher.failed:
                        _scrape_backoff_until = (
                            time.time() + SCRAPE_BACKOFF_SECONDS
                        )
                        return           # try again later, not marked done
                    continue             # no such page: marked done below
                if want_dex and result["dex"]:
                    dex_all.setdefault(game, {})[name] = result["dex"]
                if want_moves and result["moves"]:
                    moves_all[default] = [
                        r for r in moves_all.get(default, []) if r[1] != game
                    ] + result["moves"]
                # A page with a learnset per form (Qwilfish / Hisuian
                # Qwilfish): the regional form's moves are filed under it.
                for label, rows in (result.get("forms") or {}).items():
                    form_name = _form_for_label(species, label)
                    if want_moves and form_name and rows:
                        moves_all[form_name] = [
                            r for r in moves_all.get(form_name, [])
                            if r[1] != game
                        ] + rows
            _write_extra("extra_dex_entries.json", dex_all)
            _write_extra("extra_learnsets.json", moves_all)
            checked = dict(checked)
            checked[name] = time.time()
            _write_extra(CHECKED_FILE, checked)
    except Exception as exc:
        # e.g. beautifulsoup4 not installed: show it in the server console
        logging.getLogger(__name__).warning(
            "Could not fill in missing data for %s from Bulbapedia: %s",
            name, exc,
        )
        _scrape_backoff_until = time.time() + SCRAPE_BACKOFF_SECONDS


_REGION_ADJECTIVES = {
    "alolan": "alola", "galarian": "galar", "hisuian": "hisui",
    "paldean": "paldea",
}


def _form_for_label(species, label):
    """PokeAPI name of the regional form a Bulbapedia learnset heading
    ("Hisuian Qwilfish") is about, or None (the default form's own heading
    and anything that is not a regional form)."""
    region = _REGION_ADJECTIVES.get((label or "").split(" ")[0].lower())
    base = (species or {}).get("name") or ""
    if not region or not base:
        return None
    for v in (species or {}).get("varieties") or []:
        vname = (v.get("pokemon") or {}).get("name") or ""
        if vname.startswith(base + "-" + region):
            return vname
    return None


def _extra_dex_entries(species_name, game):
    """Scraped entries (data/extra_dex_entries.json) for one species and
    game, as [{"version", "text"}]. Shape of the file:
    {"legends-za": {"pikachu": [{"version": "Legends Z-A", "text": "..."}]}}
    """
    rows = (_load_extra("extra_dex_entries.json").get(game) or {}).get(
        species_name or "", []
    )
    return [
        {"version": r.get("version") or "", "text": r["text"]}
        for r in rows
        if isinstance(r, dict) and r.get("text")
    ]


def _dex_by_game(species):
    """{game: {"entries": [...], "dex": [...]}} for every game with a
    Pokedex entry or a regional number, for the Details tab."""
    result = {}
    species_name = (species or {}).get("name") or ""
    for game in GAME_VERSIONS:
        entries, seen = [], set()
        versions = GAME_VERSIONS[game]
        for e in species.get("flavor_text_entries") or []:
            if (e.get("language") or {}).get("name") != "en":
                continue
            v = (e.get("version") or {}).get("name")
            if not _version_in_game(game, v):
                continue
            text = " ".join(
                (e.get("flavor_text") or "").replace("\u00ad", "").split()
            )
            if text and (v, text) not in seen:
                seen.add((v, text))
                entries.append({
                    "version": _VERSION_LABELS.get(v, _pretty(v)),
                    "text": text,
                    "_order": versions.index(v) if v in versions else 0,
                })
        # one line per version, in the game's own version order
        entries.sort(key=lambda e: e["_order"])
        for e in entries:
            del e["_order"]
        if not entries:
            # PokeAPI has nothing for this game: use the scraped entries
            entries = _extra_dex_entries(species_name, game)
        dex = [
            {"name": _pretty(p["pokedex"]["name"]),
             "number": p.get("entry_number")}
            for p in species.get("pokedex_numbers") or []
            if _dex_matches(game, (p.get("pokedex") or {}).get("name"))
        ]
        if entries or dex:
            result[game] = {"entries": entries, "dex": dex}
    return result


# ---- moves of a form -------------------------------------------------------
# PokeAPI gives the Gigantamax records ("charizard-gmax") an empty move list:
# what they use in battle are Max Moves, one per move type, plus the
# Pokemon's own G-Max Move. Those are built here from the normal form's moves.
MAX_MOVE_BY_TYPE = {
    "normal": "max-strike", "fire": "max-flare", "water": "max-geyser",
    "electric": "max-lightning", "grass": "max-overgrowth",
    "ice": "max-hailstorm", "fighting": "max-knuckle", "poison": "max-ooze",
    "ground": "max-quake", "flying": "max-airstream",
    "psychic": "max-mindstorm", "bug": "max-flutterby", "rock": "max-rockfall",
    "ghost": "max-phantasm", "dragon": "max-wyrmwind", "dark": "max-darkness",
    "steel": "max-steelspike", "fairy": "max-starfall",
}
GMAX_MOVES = {
    "venusaur-gmax": "g-max-vine-lash", "charizard-gmax": "g-max-wildfire",
    "blastoise-gmax": "g-max-cannonade", "butterfree-gmax": "g-max-befuddle",
    "pikachu-gmax": "g-max-volt-crash", "meowth-gmax": "g-max-gold-rush",
    "machamp-gmax": "g-max-chi-strike", "gengar-gmax": "g-max-terror",
    "kingler-gmax": "g-max-foam-burst", "lapras-gmax": "g-max-resonance",
    "eevee-gmax": "g-max-cuddle", "snorlax-gmax": "g-max-replenish",
    "garbodor-gmax": "g-max-malodor", "melmetal-gmax": "g-max-meltdown",
    "rillaboom-gmax": "g-max-drum-solo", "cinderace-gmax": "g-max-fireball",
    "inteleon-gmax": "g-max-hydrosnipe", "corviknight-gmax": "g-max-wind-rage",
    "orbeetle-gmax": "g-max-gravitas", "drednaw-gmax": "g-max-stonesurge",
    "coalossal-gmax": "g-max-volcalith", "flapple-gmax": "g-max-tartness",
    "appletun-gmax": "g-max-sweetness", "sandaconda-gmax": "g-max-sandblast",
    "toxtricity-amped-gmax": "g-max-stun-shock",
    "toxtricity-low-key-gmax": "g-max-stun-shock",
    "centiskorch-gmax": "g-max-centiferno", "hatterene-gmax": "g-max-smite",
    "grimmsnarl-gmax": "g-max-snooze", "alcremie-gmax": "g-max-finale",
    "copperajah-gmax": "g-max-steelsurge", "duraludon-gmax": "g-max-depletion",
    "urshifu-single-strike-gmax": "g-max-one-blow",
    "urshifu-rapid-strike-gmax": "g-max-rapid-flow",
}
_MOVE_TYPE_CACHE = {}   # move name -> type name, filled once from /type/


def _is_gmax(name):
    return (name or "").endswith("-gmax")


def _moves_from_data(data):
    """The learnset rows of one /pokemon/ record, lowest level first."""
    moves = []
    for m in (data or {}).get("moves", []):
        move_name = m["move"]["name"]
        for vgd in m.get("version_group_details", []):
            moves.append({
                "name": move_name,
                "version_group": _norm_vg(vgd["version_group"]["name"]),
                "level": vgd.get("level_learned_at", 0),
                "method": vgd["move_learn_method"]["name"],
            })
    moves.sort(key=lambda m: (m["level"], m["name"]))
    return moves


def _move_type_map():
    """{move name: type name} for every move, from the 18 /type/ records."""
    if _MOVE_TYPE_CACHE:
        return _MOVE_TYPE_CACHE
    with ThreadPoolExecutor(max_workers=6) as pool:
        loaded = list(pool.map(
            lambda t: (t, _get_json(POKEAPI_TYPE.format(t))),
            MAX_MOVE_BY_TYPE,
        ))
    if not all(isinstance(d, dict) for _, d in loaded):
        return {}   # try again next time rather than cache a partial map
    for type_name, d in loaded:
        for m in d.get("moves") or []:
            _MOVE_TYPE_CACHE[m["name"]] = type_name
    return _MOVE_TYPE_CACHE


def _gmax_moves(name, own_types, base_moves):
    """Max Moves (and the G-Max Move) for a Gigantamax form.

    A Max Move takes the type of the move it replaces, so the list holds the
    Max Move of every type the normal form learns a Sword / Shield move of,
    plus Max Guard (which replaces status moves).
    """
    row = lambda move, how: {
        "name": move, "version_group": "sword-shield",
        "level": 0, "method": how,
    }
    learned = {
        m["name"] for m in base_moves if m["version_group"] == "sword-shield"
    }
    type_of = _move_type_map()
    types = {type_of[n] for n in learned if n in type_of}
    if not types:   # type data unavailable: fall back to its own type(s)
        types = set(own_types)
    rows = []
    if name in GMAX_MOVES:
        rows.append(row(GMAX_MOVES[name], "G-Max move"))
    for t, move in MAX_MOVE_BY_TYPE.items():
        if t in types:
            rows.append(row(move, "Max move"))
    rows.append(row("max-guard", "Max move"))
    return rows


# PokeAPI is slowest to fill in Legends Z-A (and Champions) per form, so a
# form can have moves for every older game and none for those. Where that
# happens it borrows the rows of its species' other forms.
_NEW_MOVE_GAMES = ("legends-za", "champions")


def _borrow_missing_games(own, name, species):
    have = {m["version_group"] for m in own}
    missing = [g for g in _NEW_MOVE_GAMES if g not in have]
    if not missing:
        return own
    varieties = [
        (v.get("pokemon") or {}).get("name")
        for v in (species or {}).get("varieties") or []
    ]
    # the default form first, then the rest
    for v in (species or {}).get("varieties") or []:
        if v.get("is_default"):
            default = (v.get("pokemon") or {}).get("name")
            varieties.sort(key=lambda n: 0 if n == default else 1)
            break
    rows = list(own)
    for cand in varieties:
        if not missing:
            break
        if not cand or cand == name or _is_gmax(cand):
            continue
        other = _get_json(POKEAPI_POKEMON.format(quote(cand)))
        if not isinstance(other, dict):
            continue
        other_rows = _moves_from_data(other)
        for game in list(missing):
            found = [m for m in other_rows if m["version_group"] == game]
            if found:
                rows.extend(found)
                missing.remove(game)
    rows.sort(key=lambda m: (m["level"], m["name"]))
    return rows


def _moves_for_record_raw(data, species):
    """The moves to show for a /pokemon/ record.

    Normally just its own learnset. A Gigantamax form gets Max / G-Max Moves,
    and a form with no learnset of its own shows its base form's moves.
    """
    name = data.get("name") or ""
    own = _moves_from_data(data)
    gmax = _is_gmax(name)
    if own and not gmax:
        return _borrow_missing_games(own, name, species)
    candidates = []
    if gmax:
        candidates.append(name[:-len("-gmax")])
    for v in (species or {}).get("varieties") or []:
        if v.get("is_default"):
            candidates.append((v.get("pokemon") or {}).get("name"))
    base = []
    for cand in candidates:
        if not cand or cand == name:
            continue
        base_data = _get_json(POKEAPI_POKEMON.format(quote(cand)))
        if isinstance(base_data, dict):
            base = _moves_from_data(base_data)
            if base:
                break
    if gmax:
        types = _unique_types(data.get("types"))
        return _gmax_moves(name, types, base)
    return _borrow_missing_games(base, name, species) if base else base


# Moves a game does not have at all, whatever a data source says: Legends Z-A
# has no weather-setting moves.
_NOT_IN_GAME = {
    "legends-za": {
        "sunny-day", "rain-dance", "sandstorm", "hail", "snowscape",
        "chilly-reception",
    },
}


def _drop_unavailable(rows):
    """Remove the rows for moves that do not exist in that game."""
    return [
        m for m in rows
        if m["name"] not in _NOT_IN_GAME.get(m["version_group"], ())
    ]


def _moves_for_record(data, species):
    """_moves_for_record_raw plus the rows PokeAPI is missing
    (supplements.EXTRA_LEARNSETS)."""
    rows = _moves_for_record_raw(data, species)
    have = {(m["name"], m["version_group"]) for m in rows}
    pname = data.get("name") or ""
    # Hand-written rows plus the scraped ones (data/extra_learnsets.json:
    # {"pikachu": [[move, game, level, method], ...]}). A scraped row is
    # only used for a game where PokeAPI has no moves for this Pokemon at
    # all, so it can never contradict PokeAPI's own data.
    have_games = {m["version_group"] for m in rows}
    scraped = []
    # Scraped rows are filed under the species' default form, so a form
    # with moves of its own in PokeAPI (Mega Rayquaza has its ORAS ones)
    # still needs the default form's rows for a game it has none in.
    scrape_names = [pname]
    default_name = _default_variety(species)
    if default_name and default_name != pname and not _is_gmax(pname):
        scrape_names.append(default_name)
    scraped_rows = []
    covered = set()          # games a more specific form already has rows for
    for n in scrape_names:
        mine = [
            r for r in _load_extra("extra_learnsets.json").get(n) or []
            if r[1] not in covered
        ]
        covered |= {r[1] for r in mine}
        scraped_rows.extend(mine)
    for r in scraped_rows:
        try:
            move, game, level, method = r
        except (TypeError, ValueError):
            continue
        # Champions: Showdown's rows are added on top of PokeAPI's (a move
        # Showdown has added since), never replacing them.
        if game in have_games and game != "champions":
            continue
        scraped.append({
            "name": move, "version_group": game,
            "level": level or 0, "method": method,
        })
    extra = [
        dict(r) for r in
        list(supplements.EXTRA_LEARNSETS.get(pname, [])) + scraped
        if (r["name"], r["version_group"]) not in have
    ]
    if extra:
        rows = sorted(rows + extra, key=lambda m: (m["level"], m["name"]))
    return _drop_unavailable(_mega_zygarde_moves(pname, species, rows))


# Mega Zygarde keeps Zygarde's Legends Z-A moveset, but its signature move
# Core Enforcer becomes Nihil Light, learned at the very same level.
_MOVE_SWAPS = {"zygarde-mega": {"core-enforcer": "nihil-light"}}
# Whose Z-A learnset a swapped form copies when the species record gives
# no default variety (PokeAPI down, or a bare test record).
_SWAP_BASES = {"zygarde-mega": "zygarde-50"}


def _scraped_rows(pokemon, game):
    """data/extra_learnsets.json rows of one Pokemon for one game."""
    out = []
    for r in (_load_extra("extra_learnsets.json").get(pokemon) or []):
        try:
            move, g, level, method = r
        except (TypeError, ValueError):
            continue
        if g == game:
            out.append({
                "name": move, "version_group": g,
                "level": level or 0, "method": method,
            })
    return out


def _mega_zygarde_moves(pname, species, rows):
    swaps = _MOVE_SWAPS.get(pname)
    if not swaps:
        return rows
    game = "legends-za"
    base_name = _default_variety(species) or _SWAP_BASES.get(pname)
    base_rows = []
    if base_name and base_name != pname:
        base_data = _get_pokemon_json(base_name)
        if isinstance(base_data, dict):
            base_rows = [
                m for m in _moves_for_record(base_data, species)
                if m["version_group"] == game
            ]
    # The base form's rows may be missing, or lack the move being replaced,
    # so fall back to the scraped Z-A learnset for exactly those moves.
    scraped = _scraped_rows(_SWAP_BASES.get(pname) or base_name, game)
    have = {m["name"] for m in base_rows}
    if not base_rows:
        base_rows = scraped
    else:
        base_rows = base_rows + [
            r for r in scraped
            if r["name"] in swaps and r["name"] not in have
        ]
    if not any(m["name"] in swaps for m in base_rows):
        return rows
    placeholder = set(swaps.values())
    kept = [
        m for m in rows
        if m["version_group"] == game and m["name"] not in placeholder
    ]
    if not [m for m in base_rows if m["name"] not in swaps]:
        # Only the replaced move is known (the base form could not be
        # loaded): keep the Z-A rows we already have around it.
        base_rows = base_rows + kept
    rows = [m for m in rows if m["version_group"] != game]
    swapped, seen = [], set()
    for m in base_rows:
        row = dict(m, name=swaps.get(m["name"], m["name"]))
        key = (row["name"], row["level"], row["method"])
        if key not in seen:
            seen.add(key)
            swapped.append(row)
    return sorted(rows + swapped, key=lambda m: (m["level"], m["name"]))


# ---- Egg, Mirror Herb and Sketch moves --------------------------------------
# Level column labels for the moves that are not learned by level or machine.
_METHOD_LABELS = {
    "egg": "Egg", "light-ball-egg": "Egg",
    "mirror-herb": "Mirror Herb", "sketch": "Sketch",
}
_MIRROR_HERB_FILE = "extra_mirror_herb.json"   # {pokemon: [move, ...]}
_SKETCH_FILE = "sketch_moves.json"             # optional {game: [move, ...]}

# Moves Smeargle's Sketch cannot copy (besides Sketch, Chatter and Struggle):
# Z-Moves, Max Moves and the Colosseum / XD Shadow moves.
_NO_SKETCH = {
    "sketch", "chatter", "struggle",
    "catastropika", "10-000-000-volt-thunderbolt", "stoked-sparksurfer",
    "extreme-evoboost", "genesis-supernova", "guardian-of-alola",
    "light-that-burns-the-sky", "malicious-moonsault",
    "menacing-moonraze-maelstrom", "lets-snuggle-forever",
    "clangorous-soulblaze", "oceanic-operetta", "pulverizing-pancake",
    "searing-sunraze-smash", "soul-stealing-7-star-strike",
    "splintered-stormshards", "sinister-arrow-raid",
    "shadow-blitz", "shadow-bolt", "shadow-break", "shadow-chill",
    "shadow-down", "shadow-end", "shadow-fire", "shadow-half",
    "shadow-hold", "shadow-mist", "shadow-panic", "shadow-rave",
    "shadow-rush", "shadow-shed", "shadow-sky", "shadow-storm",
    "shadow-wave",
}


def _sketchable_moves(game):
    """The moves Sketch can copy in one game. data/sketch_moves.json (when
    present) lists them exactly; otherwise every move introduced by that
    game's generation, which can include a few the game removed."""
    exact = _load_extra(_SKETCH_FILE).get(game)
    if exact:
        return list(exact)
    gen = GAME_GENERATION.get(game, 9)
    if game == "brilliant-diamond-shining-pearl":
        gen = 4   # the remakes only have moves up to Generation IV
    out = []
    for name, meta in _load_extra("filters_move.json").items():
        if (name in _NO_SKETCH or "--" in name or name.startswith("max-")
                or name.startswith("g-max-")):
            continue
        if (meta.get("g") or 1) <= gen:
            out.append(name)
    return out


def _add_special_moves(rows, pname, species):
    """Rows PokeAPI does not have: the Scarlet / Violet moves that need a
    Mirror Herb (scraped, see _fill_mirror_herb) and everything Smeargle can
    Sketch."""
    rows = list(rows or [])
    default = _default_variety(species) or pname
    herb = set(_load_extra(_MIRROR_HERB_FILE).get(default) or [])
    if herb:
        rows = [
            m for m in rows
            if not (m["version_group"] == "scarlet-violet"
                    and m["name"] in herb and m["method"] == "egg")
        ]
        have = {(m["name"], m["version_group"]) for m in rows}
        rows += [
            {"name": mv, "version_group": "scarlet-violet", "level": 0,
             "method": "mirror-herb"}
            for mv in sorted(herb) if (mv, "scarlet-violet") not in have
        ]
    if pname == "smeargle":
        games = {m["version_group"] for m in rows if m["name"] == "sketch"}
        have = {(m["name"], m["version_group"]) for m in rows}
        for game in sorted(games):
            rows += [
                {"name": mv, "version_group": game, "level": 0,
                 "method": "sketch"}
                for mv in _sketchable_moves(game) if (mv, game) not in have
            ]
    return rows


def _moves_to_show(data, species):
    """The finished move list of a /pokemon/ record for the tables."""
    rows = _add_special_moves(
        _moves_for_record(data, species), data.get("name") or "", species)
    return _finish_moves(rows)


def _fill_mirror_herb(species, data):
    """Read which Scarlet / Violet moves of this Pokémon need a Mirror Herb
    from Bulbapedia, once (data/extra_mirror_herb.json). Never raises."""
    global _scrape_backoff_until
    name = (species or {}).get("name")
    if not (LAZY_SCRAPE and name and isinstance(data, dict)):
        return
    default = _default_variety(species) or name
    if default in _load_extra(_MIRROR_HERB_FILE):
        return
    if time.time() < _scrape_backoff_until or not _in_game(
            species, "scarlet-violet"):
        return
    try:
        with _SCRAPE_LOCK:
            known = dict(_load_extra(_MIRROR_HERB_FILE))
            if default in known:
                return
            fetcher = bulbapedia.Fetcher(
                _DATA_DIR / ".bulbapedia_cache", delay=0.5, timeout=8)
            title = bulbapedia.pokemon_title(_english_name(species, name))
            result = bulbapedia.scrape_page(
                fetcher, title, "scarlet-violet", dex=False, moves=True)
            if result is None:
                if fetcher.failed:
                    _scrape_backoff_until = time.time() + SCRAPE_BACKOFF_SECONDS
                return
            known[default] = sorted(
                r[0] for r in result["moves"] if r[3] == "mirror-herb")
            _write_extra(_MIRROR_HERB_FILE, known)
    except Exception as exc:
        logging.getLogger(__name__).warning(
            "Could not read Mirror Herb moves for %s: %s", name, exc)
        _scrape_backoff_until = time.time() + SCRAPE_BACKOFF_SECONDS


# ---- TM / TR labels for the Level column of a Pokémon's moves --------------
# PokeAPI only says a move is learned by "machine". Sword / Shield is the one
# game with both TMs and TRs, so its TR moves are looked up once from PokeAPI
# (/item/tr00 ... /item/tr99 -> machine -> move) and kept in data/tr_moves.json.
_TR_FILE = "tr_moves.json"
_TR_MOVES = {}
_TR_LAST_TRY = [0.0]


def _fetch_one_tr(i):
    item = _get_json(POKEAPI_ITEM.format("tr%02d" % i))
    if not isinstance(item, dict):
        return None
    for m in item.get("machines") or []:
        if (m.get("version_group") or {}).get("name") != "sword-shield":
            continue
        rec = _get_json((m.get("machine") or {}).get("url") or "")
        move = ((rec or {}).get("move") or {}).get("name")
        if move:
            return move
    return None


def _sword_shield_trs():
    """{move name: \"TR10\"} for the Technical Records of Sword / Shield, or
    {} when they cannot be loaded (those moves then just say TM)."""
    if _TR_MOVES:
        return _TR_MOVES
    _TR_MOVES.update(store.get(_TR_FILE) or {})
    if _TR_MOVES or time.time() - _TR_LAST_TRY[0] < 600:
        return _TR_MOVES
    _TR_LAST_TRY[0] = time.time()
    try:
        with ThreadPoolExecutor(max_workers=12) as pool:
            moves = list(pool.map(_fetch_one_tr, range(100)))
    except Exception:
        return _TR_MOVES
    found = {m: "TR%02d" % i for i, m in enumerate(moves) if m}
    if len(found) < 90:   # PokeAPI had a hiccup: do not keep half a list
        return _TR_MOVES
    _TR_MOVES.update(found)
    store.put(_TR_FILE, _TR_MOVES)   # still kept in memory if this fails
    return _TR_MOVES


def _other_label(method):
    """Level column text for a move that is none of the usual kinds (Tutor,
    Form change, Max move, Mega evolution...), so it never just says 0."""
    method = str(method or "").strip()
    if not method:
        return "Other"
    if method != method.lower() or " " in method:
        return method   # already written for people, e.g. "G-Max move"
    return method.replace("-", " ").capitalize()


def _finish_moves(rows):
    """The moves of a Pokémon ready to show: each row gets `level_label`
    (the level it is learned at, or TM / TR / Egg / Sketch / Mirror Herb).

    Order: level-up moves (lowest level first), then TM, TR, Egg, Sketch and
    Mirror Herb moves, then anything else (Tutor, Max moves...) last.
    """
    trs = None
    levelled, other = [], []
    kinds = {k: [] for k in ("TM", "TR", "Train", "Egg", "Sketch", "Mirror Herb")}
    for m in rows or []:
        row = dict(m)
        method = row.get("method")
        if method == "machine":
            if trs is None:
                trs = (_sword_shield_trs()
                       if any(r.get("method") == "machine"
                              and r.get("version_group") == "sword-shield"
                              for r in rows) else {})
            is_tr = (row.get("version_group") == "sword-shield"
                     and row["name"] in trs)
            row["level_label"] = ("Train" if row.get("version_group") == "champions"
                                  else "TR" if is_tr else "TM")
            kinds[row["level_label"]].append(row)
        elif method in _METHOD_LABELS:
            row["level_label"] = _METHOD_LABELS[method]
            kinds[row["level_label"]].append(row)
        elif not method or method == "level-up":
            row["level_label"] = str(row.get("level", 0))
            levelled.append(row)
        else:
            row["level_label"] = _other_label(method)
            other.append(row)
    key = lambda m: (m["name"], m["version_group"])
    out = sorted(levelled, key=lambda m: (m.get("level", 0), m["name"]))
    for label in ("TM", "TR", "Train", "Egg", "Sketch", "Mirror Herb"):
        out += sorted(kinds[label], key=key)
    return out + other


def fetch_form_moves(name):
    """Moves of one form (None when the Pokemon is unknown)."""
    data = _get_pokemon_json(name)
    if not data:
        return None
    species = _fetch_species((data.get("species") or {}).get("name"))
    return _moves_to_show(data, species)


# Species whose forms are only a different look (Vivillon's 20 patterns,
# Furfrou's 10 trims). PokeAPI has no /pokemon/ record per form for them, just
# a /pokemon-form/ record with the sprites, so the form buttons are built from
# the Pokémon's own list of forms; stats and moves are the Pokémon's own.
_COSMETIC_FORM_SPECIES = {"vivillon", "furfrou"}
# Arceus / Silvally (18 type forms) and Unown (28 letters): the forms live on the
# base record, so a form page loads them from there
_TYPE_FORM_SPECIES = ("arceus", "silvally", "unown")
_COSMETIC_DEFAULT_LABEL = {"vivillon": "Meadow", "furfrou": "Natural"}
_MAX_COSMETIC_FORMS = 30   # Alcremie's 63 would be 63 requests per page
_COSMETIC_LABELS = {"poke-ball": "Poké Ball", "la-reine": "La Reine"}


_COSMETIC_RECORDS = {}     # /pokemon-form/ url -> its record (never changes)


def _cosmetic_record(url):
    rec = _COSMETIC_RECORDS.get(url)
    if rec is None:
        rec = _get_json(url)
        if isinstance(rec, dict):
            _COSMETIC_RECORDS[url] = rec
    return rec if isinstance(rec, dict) else None


def _cosmetic_forms(species_name, data):
    """[(form name, button label, its /pokemon-form/ record)] for a Pokémon
    whose forms are only a different look (Vivillon, Furfrou, Unown,
    Burmy...): the base form first, then the rest A-Z. [] for one with a
    single form."""
    refs = [f for f in data.get("forms") or []
            if isinstance(f, dict) and f.get("name") and f.get("url")
            and f["name"] != "arceus-unknown"]
    if len(refs) < 2 or len(refs) > _MAX_COSMETIC_FORMS:
        return []
    with ThreadPoolExecutor(max_workers=8) as pool:
        records = list(pool.map(lambda f: _cosmetic_record(f["url"]), refs))
    base, rest = None, []
    for i, (ref, rec) in enumerate(zip(refs, records)):
        if not rec or not rec.get("sprites"):
            continue
        name = ref["name"]
        if i == 0:      # PokeAPI lists the base form first
            label = _COSMETIC_DEFAULT_LABEL.get(species_name) or _pretty(
                rec.get("form_name") or "") or "Normal"
            base = (name, label, rec)
        else:
            key = name[len(species_name) + 1:]
            label = _COSMETIC_LABELS.get(key) or _form_label(
                name, species_name)
            rest.append((name, label, rec))
    if species_name == "unown":     # A-Z, then ! and ?
        rest.sort(key=lambda t: (not t[1].isalpha(), t[1].casefold()))
    else:
        rest.sort(key=lambda t: t[1].casefold())
    return ([base] if base else []) + rest


def _fetch_cosmetic_forms(species_name, species, data):
    """The Form buttons of a look-only Pokémon. Stats, types, abilities and
    games are the Pokémon's own, built once; each form only swaps in its own
    sprites (no extra requests per form: Unown has 28)."""
    forms = _cosmetic_forms(species_name, data)
    if len(forms) < 2:
        return []
    current = data.get("name")
    base_name = forms[0][0]
    both = _both_genders(species)
    template = _form_entry(
        base_name, species_name, data, current, _extra_games(species),
        _default_variety(species), both)
    pretty = _pretty_name(species_name, species_name)
    entries = []
    for name, label, rec in forms:
        raw = rec.get("sprites") or {}
        entry = dict(template)
        entry.update(
            name=name, label=label, current=name == current,
            display_name=pretty if name == base_name
            else _FORM_TITLE_OVERRIDES.get(name) or "%s %s" % (pretty, label),
        )
        # Arceus / Silvally: the form IS a type, so it carries its own types
        rec_types = _unique_types(rec.get("types"))
        if rec_types:
            entry.update(types=rec_types, types_history=[])
        if name != base_name or not (
                template["sprite"] or template["sprites_by_gen"]):
            front = raw.get("front_default") or ""
            # the form's own HOME render (Fairy Arceus, not base Arceus);
            # the 2D sprite stays as the fallback
            stem = form_stem(name, data.get("id"), species_name)
            pid = str(data.get("id"))
            # look-only forms HOME has no separate render for (Scatterbug,
            # Spewpa, Mothim, Sinistea / Poltchageist...) use the base render
            home = (form_home_url(stem) if stem != pid else "") \
                or HOME_SPRITE_URL.format(pid)
            home_shiny = (form_home_url(stem, True) if stem != pid else "") \
                or HOME_SPRITE_URL.format("shiny/" + pid)
            by_gen = _sprites_by_gen(raw, merge_aliases=True)
            shiny_by_gen = _sprites_by_gen(
                raw, "front_shiny", merge_aliases=True)
            # Scarlet / Violet has no PokeAPI sprite of these looks: use the
            # HOME render, with its shiny twin so the Shiny toggle works
            if any(g[0] == "scarlet-violet"
                   for g in template.get("games") or []):
                by_gen.setdefault("scarlet-violet", home)
                shiny_by_gen.setdefault("scarlet-violet", home_shiny)
            entry.update(
                icon=home or front, icon_alt=front if home else "",
                sprite=home or _latest_sprite(raw) or front,
                shiny_sprite=home_shiny or _latest_sprite(
                    raw, "front_shiny") or "",
                form_item=form_required_item(name),
                sprites_by_gen=by_gen,
                shiny_sprites_by_gen=shiny_by_gen,
                **_female_sprites(raw, both),
            )
        entries.append(entry)
    entries = [e for e in entries if e["sprite"] or e["sprites_by_gen"]]
    return entries if len(entries) >= 2 else []


_SPR = "https://raw.githubusercontent.com/PokeAPI/sprites/master/sprites/pokemon/versions/"
# PokeAPI files the wrong art for some Zygarde Power-Construct sprites:
# 10% PC's USUM file is the 50% art, and 50% PC has no Sword / Shield file.
_ZYGARDE_PC_FIXES = {
    "zygarde-10-power-construct": {
        "ultra-sun-ultra-moon": (_SPR + "generation-vii/ultra-sun-ultra-moon/10181.gif",
                                 _SPR + "generation-vii/ultra-sun-ultra-moon/shiny/10181.gif"),
    },
    "zygarde-50-power-construct": {
        "sword-shield": (_SPR + "generation-viii/sword-shield/718.webp",
                         _SPR + "generation-viii/sword-shield/shiny/718.webp"),
    },
}


def _fix_sprites(name, normal, shiny):
    """Patch known-bad sprites, and give Sun / Moon the Ultra Sun / Ultra
    Moon art (PokeAPI has no Sun / Moon folder)."""
    for game, (n, sh) in _ZYGARDE_PC_FIXES.get(name, {}).items():
        normal[game] = n
        shiny[game] = sh
    for table in (normal, shiny):
        if "sun-moon" not in table and "ultra-sun-ultra-moon" in table:
            table["sun-moon"] = table["ultra-sun-ultra-moon"]


def _cosmetic_sprite_list(rec):
    """_sprite_list for one look, without probing for extra sprite files."""
    raw = rec.get("sprites") or {}
    normal = _sprites_by_gen(raw)
    shiny = _sprites_by_gen(raw, "front_shiny")
    _drop_bw_sprites(rec, normal, shiny)
    _fix_sprites(rec.get("name"), normal, shiny)
    return [
        {"game": g, "url": normal[g], "shiny": shiny.get(g, "")}
        for g in sorted(normal, key=_sprite_game_rank)
    ]


# Species whose only forms are Male / Female. The gender picks the form, so
# they get no Form buttons (on the Details or the Sprites tab).
_GENDER_FORM_SPECIES = {"indeedee", "basculegion"}


def _form_names_with_current(species_name, species, data,
                             hide_regional=False):
    current = data.get("name")
    if species_name in _GENDER_FORM_SPECIES:
        return current, [current] if current else []
    names = _form_names(species_name, species)
    if current and current not in names:
        names.insert(0, current)  # e.g. someone searched "charizard-mega-x"
    if species_name in BATTLE_BASE_ONLY:
        names = [n for n in names if n == species_name]
    if hide_regional:
        # regional forms, Megas and Gigantamax are in the evolution line,
        # not in the Form buttons
        names = [n for n in names if not _in_evolution_line(n)]
    # forms are listed alphabetically by the label on their button
    names.sort(key=lambda n: _display_label(n, species_name).casefold())
    # the base form is the first button (Zygarde keeps its 10% / 50% order)
    base = _default_variety(species)
    if species_name != "zygarde" and base in names:
        names.remove(base)
        names.insert(0, base)
    return current, names


def _load_form_data(names, current, data):
    """{form name: its /pokemon/ record (None if it could not be loaded)}."""
    def load(n):
        if n == current:
            return n, data
        return n, _get_json(POKEAPI_POKEMON.format(quote(n)))

    with ThreadPoolExecutor(max_workers=6) as pool:
        return dict(pool.map(load, names))


def _fetch_forms(species_name, species, data):
    """Sprite data for each form of this Pokemon ([] when it has just one)."""
    if _in_evolution_line(data.get("name")):
        return []   # a regional / Mega / Gigantamax page has no Form buttons
    if species_name in _COLOR_LINE:
        return []   # the colours are lines of the evolution tree instead
    if species_name in _COSMETIC_FORM_SPECIES or species_name in _TYPE_FORM_SPECIES:
        return _fetch_cosmetic_forms(species_name, species, data)
    current, names = _form_names_with_current(
        species_name, species, data, hide_regional=True)
    if len(names) < 2:
        if species_name in _GENDER_FORM_SPECIES:
            return []
        return _fetch_cosmetic_forms(species_name, species, data)
    loaded = _load_form_data(names, current, data)
    extra = _extra_games(species)
    valid = [n for n in names if isinstance(loaded.get(n), dict)]
    with ThreadPoolExecutor(max_workers=6) as pool:
        entries = list(pool.map(
            lambda n: _form_entry(
                n, species_name, loaded[n], current, extra,
                _default_variety(species), _both_genders(species),
            ),
            valid,
        ))
    forms = [e for e in entries if e["sprite"] or e["sprites_by_gen"]]
    return forms if len(forms) >= 2 else []


def fetch_pokemon(name):
    data = _get_pokemon_json(name)
    if not data:
        return None

    stats = _form_stats(name, data)
    types = _unique_types(data.get("types"))

    abilities = _abilities_for(data)

    raw_sprites = data.get("sprites", {})
    sprites_by_gen = _sprites_by_gen(raw_sprites, merge_aliases=True)
    shiny_by_gen = _sprites_by_gen(
        raw_sprites, "front_shiny", merge_aliases=True
    )

    # Only offer the games this Pokemon is actually in. Move data is the
    # most reliable signal; fall back to sprites if it has none.
    species_name = (data.get("species") or {}).get("name")
    species = _fetch_species(species_name)
    _fill_gaps(species, data)
    _fill_mirror_herb(species, data)
    moves = _moves_to_show(data, species)
    present = {m["version_group"] for m in moves} or set(sprites_by_gen)
    present |= _extra_games(species)
    chain = _fetch_chain(species)
    # Warm the sprite probe cache for everything this page touches — the base
    # record, every form of the species, and every evolution-tree node — in one
    # parallel round BEFORE the base-record fallbacks below. A classic Pokemon
    # that a newer game (Champions) added has no Z-A / Champions sprite in
    # PokeAPI's JSON, so those fallbacks would otherwise fire a sequential
    # 5s-timeout probe each (which is what made gengar hang on "Loading…",
    # 502 past the worker timeout, and left its tree node greyed out, since a
    # timed-out probe is never persisted). Prefetching first makes the
    # fallbacks hit the cache, and the cache-only tree probes find the result.
    try:
        _prefetch_sprite_urls(
            {data.get("id")} | _species_form_ids(species) | _tree_node_ids(chain))
    except Exception:
        logging.getLogger(__name__).exception(
            "Could not prefetch sprites for %s", species_name)
    # PokeAPI's JSON often omits Z-A and Champions sprites, so look for them
    # in the sprite repo. Both run whenever the form has no entry, so a Mega
    # form whose JSON only lists old-generation sprites still finds its new
    # Legends Z-A / Champions render (e.g. Mega Abomasnow). A sprite the
    # fallbacks just found means the form is in that game.
    if "legends-za" not in sprites_by_gen:
        _add_za_fallback(data.get("id"), sprites_by_gen, shiny_by_gen)
    if "champions" not in sprites_by_gen:
        _add_champions_fallback(data.get("id"), sprites_by_gen, shiny_by_gen)
    if "legends-za" in sprites_by_gen:
        present.add("legends-za")
    if "champions" in sprites_by_gen:
        present.add("champions")
    present = _limit_form_games(data.get("name"), present)
    games = [(vg, label) for vg, label in VERSION_GROUPS if vg in present]
    if "scarlet-violet" in present:
        _add_home_fallback(data.get("id"), sprites_by_gen, shiny_by_gen)
    _add_champions_latest_fallback(present, sprites_by_gen, shiny_by_gen)
    national_id = None
    for p in species.get("pokedex_numbers") or []:
        if (p.get("pokedex") or {}).get("name") == "national":
            national_id = p.get("entry_number")
            break
    evolution = _evolution_edges(chain, species_name)
    current_form = data.get("name")
    evolution_tree = None
    suppress_forms = False
    form_tree = False
    try:
        evolution_tree = _evolution_tree(chain, species_name, current_form)
        if species_name in _FORM_CHANGE_IN_EVO:
            # _evolution_tree already attached the form-change branches to the
            # base-form node(s) of the line (Aegislash, Palafin, Greninja, ...),
            # including a form-changer that sits inside the line (the Greninja
            # of Froakie's). Suppress the separate Forms section only when
            # those branches were actually built.
            if _form_change_branches(species_name, species):
                suppress_forms = True
        elif species_name == "meowstic":
            # Male and Female are two branches of Espurr's line now, so the
            # separate Forms section is not needed
            if evolution_tree:
                suppress_forms = True
        elif species_name == "zygarde":
            zt = _zygarde_tree(species, data, current_form)
            if zt is not None:
                evolution_tree = zt
                # The Forms section is gone (the forms live in the tree), so
                # the section is titled "Forms", not "Evolution".
                suppress_forms = True
                form_tree = True
        elif species_name == "necrozma":
            nt = _necrozma_tree(species, data, current_form)
            if nt is not None:
                evolution_tree = nt
                suppress_forms = True
                form_tree = True
        elif species_name == "minior":
            # a dedicated tree (the selected colour's Core ⇄ Meteor), but the
            # other colours stay Form buttons, so the Forms section is kept
            mt = _minior_tree(species, data, current_form)
            if mt is not None:
                evolution_tree = mt
        elif species_name == "tatsugiri":
            # A dedicated tree: three rows stacked, each form the root of its
            # own row beside the Mega that belongs to it (Curly / Droopy /
            # Stretchy, in order). The form on the page is highlighted in its
            # own row — a "-mega" page highlights only the Mega, not the base
            # form. No dashed separators between the rows. The Form buttons
            # are removed (the forms live in the tree), and the section is
            # titled "Evolution", not "Forms".
            tt = _tatsugiri_tree(species, data, current_form)
            if tt is not None:
                evolution_tree = tt
                suppress_forms = True
        elif species_name == "magearna":
            # Like Tatsugiri: the two forms (Magearna / Original Color) as
            # two rows, each beside its own Mega; no separate Forms section.
            mg = _magearna_tree(species, data, current_form)
            if mg is not None:
                evolution_tree = mg
                suppress_forms = True
        elif species_name == "terapagos":
            # A dedicated tree: a straight three-tier form line, Normal →
            # Terastal → Stellar. Terapagos does not evolve, so the forms live
            # in the tree and the separate Forms section is removed — and the
            # section is titled "Forms", not "Evolution".
            tr = _terapagos_tree(species, data, current_form)
            if tr is not None:
                evolution_tree = tr
                suppress_forms = True
                form_tree = True
        elif evolution_tree is None:
            # a form-change Pokémon with no evolution line of its own
            # (Hoopa, the genies, Kyurem, ...): the form tree IS the line
            fct = _form_change_tree(species_name, species, data, current_form)
            if fct is not None:
                evolution_tree = fct
                suppress_forms = True
                form_tree = True
    except Exception:
        logging.getLogger(__name__).exception(
            "Could not build the evolution line for %s", species_name)
        evolution_tree = None
    # a Pokémon whose form tree was built shows its forms in the tree, not in
    # a separate Forms section. Only suppressed when a tree was actually
    # built — a form-change species whose forms are not in the seed yet keeps
    # the Forms section until the data lands.
    forms = _fetch_forms(species_name, species, data) \
        if species_name else []
    if suppress_forms:
        forms = []
    # Look / type forms (Arceus, Silvally, Unown, Vivillon, Furfrou): opening
    # a form's own page ("arceus-fire") loads the base record, so the page's
    # own sprite + types would be the base form's. Lend it the form's.
    cur_form = next((f for f in forms
                     if f.get("current")
                     and f.get("name") == data.get("name")), None) \
        if (species_name in _TYPE_FORM_SPECIES
            or species_name in _COSMETIC_FORM_SPECIES) else None
    overlay = {}
    if cur_form:
        for k in ("sprite", "shiny_sprite", "sprites_by_gen",
                  "shiny_sprites_by_gen", "female_sprite",
                  "shiny_female_sprite", "female_sprites_by_gen",
                  "shiny_female_sprites_by_gen", "types", "types_history"):
            if k in cur_form:
                overlay[k] = cur_form[k]
    result = {
        **_female_sprites(raw_sprites, _both_genders(species)),
        "id": data.get("id"),
        "dex_number": national_id or data.get("id"),
        "display_name": _title_for(
            data.get("name"), species_name, _default_variety(species)
        ),
        "name": data.get("name"),
        "species": species_name or data.get("name"),
        # The species' gender rate (PokeAPI: chance of female in eighths —
        # -1 genderless, 0 male-only, 8 female-only, else 1-7). The gender
        # button uses it to pick the default gender (the more likely one) and
        # to know whether it is even clickable (a single-gender species is not).
        "gender_rate": species.get("gender_rate"),
        "forms": forms,
        "sprite": _detail_latest_sprite(
            sprites_by_gen, raw_sprites, data.get("id")),
        "shiny_sprite": _detail_latest_sprite(
            shiny_by_gen, raw_sprites, data.get("id"), "front_shiny"),
        "sprites_by_gen": sprites_by_gen,
        "shiny_sprites_by_gen": shiny_by_gen,
        "games": games,
        "types": types,
        "stats": stats,
        "stat_total": sum(st["value"] or 0 for st in stats),
        "moves": moves,
        "abilities": abilities,
        "types_history": _types_history(data),
        "stats_history": _stats_history(data),
        "abilities_history": _abilities_history(data),
        "species_facts": _species_facts(species),
        "dex_by_game": _dex_by_game(species),
        "evolution": evolution,
        "evolution_family": _evolution_family(evolution, species_name),
        "evolution_tree": evolution_tree,
        # True when the tree is a pure form-change tree (no evolution line of
        # its own — Hoopa, Kyurem, Rotom, ...). The Details tab titles that
        # section "Forms" instead of "Evolution".
        "form_tree": form_tree,
        # forms that need a held item, and the form that needs none: the
        # team builder swaps between them as the item is given / removed
        "item_forms": _item_forms(species),
        "base_form": _default_variety(species),
        **_form_facts(data),
    }
    result.update(overlay)
    return result


_BDSP_MOVE_GENS = {
    "generation-i", "generation-ii", "generation-iii", "generation-iv",
}
_machine_cache = {}


def _machine_info(url):
    """What one PokeAPI machine record tells us about a TM / HM / TR:
    {"label": "TM24", "cost": 3000} (label "" if it is not a machine)."""
    if url in _machine_cache:
        return _machine_cache[url]
    empty = {"label": "", "cost": None}
    # Through _get_json: cached + throttled (machine and item records are
    # immutable).
    rec = _get_json(url)
    item = (rec or {}).get("item") or {}
    name = (item.get("name") or "").lower()
    if not (name[:2] in ("tm", "hm", "tr") and name[2:].isdigit()):
        _machine_cache[url] = empty
        return empty
    info = {"label": name.upper(), "cost": None}
    # The item record holds the shop price.
    if item.get("url"):
        cost_rec = _get_json(item["url"])
        if cost_rec:
            info["cost"] = cost_rec.get("cost")
    _machine_cache[url] = info
    return info


# Where each TM is found, per game: data/tm_locations.json, shaped like
# {"games": {"scarlet-violet": {"TM001": "text"}}}. PokeAPI has the TM
# numbers and prices but not their locations, so this file is the source.
_TM_LOCATIONS_FILE = "tm_locations.json"
_tm_locations = None


def _tm_location(game, label):
    global _tm_locations
    if _tm_locations is None:
        _tm_locations = (store.get(_TM_LOCATIONS_FILE) or {}).get("games") or {}
    return (_tm_locations.get(game) or {}).get(label, "")


# Where a machine is found and what it costs comes from its Bulbapedia page
# (TM024, HM01...), cached on disk like every other page Bulbapedia is asked
# for. data/tm_locations.json, when it has a note for a TM, wins over it.
_TM_ROWS_CACHE = {}
_tm_backoff_until = 0.0


def _tm_rows(label):
    """parse_tm_page() rows for a machine label, or None when the page
    could not be read right now."""
    global _tm_backoff_until
    title = bulbapedia.tm_title(label)
    if not title:
        return []
    if title in _TM_ROWS_CACHE:
        return _TM_ROWS_CACHE[title]
    if time.time() < _tm_backoff_until:
        return None
    try:
        fetcher = bulbapedia.Fetcher(
            _DATA_DIR / ".bulbapedia_cache", delay=0.2, timeout=8
        )
        rows = bulbapedia.scrape_tm(fetcher, label)
        if rows is None:
            if fetcher.failed:                # network trouble: retry later
                _tm_backoff_until = time.time() + 60
                return None
            rows = []                         # Bulbapedia has no such page
    except Exception as exc:
        # e.g. beautifulsoup4 not installed: show it in the server console
        logging.getLogger(__name__).warning(
            "Could not read %s from Bulbapedia: %s", label, exc
        )
        _tm_backoff_until = time.time() + 60
        return None
    _TM_ROWS_CACHE[title] = rows
    return rows


def _tm_where_info(rows, game, move_name):
    """{"lines": [...], "price": str, "sell": str} for one game from a
    machine's rows; empty values when Bulbapedia has nothing for it."""
    row = bulbapedia.pick_tm_row(rows or [], game, move_name)
    if not row:
        return {"lines": [], "price": "", "sell": ""}
    return {"lines": row["where"], "price": row["cost"], "sell": row["sell"]}


# ---- type / category / power / accuracy of many moves at once --------------
# Looked up one move at a time from PokeAPI, so the answers are kept in
# memory and in data/move_meta.json: each move is only ever fetched once.
_MOVE_META_FILE = "move_meta.json"
_move_meta = None
_MOVE_NAME_OK = set("abcdefghijklmnopqrstuvwxyz0123456789-")


def _load_move_meta():
    global _move_meta
    if _move_meta is None:
        _move_meta = store.get(_MOVE_META_FILE) or {}
    return _move_meta


def _fetch_one_move_meta(name):
    data = _get_json(POKEAPI_MOVE.format(quote(name)))
    if not isinstance(data, dict):
        extra = extra_moves().get(name)
        if not extra:
            return None
        return {
            "type": extra["type"], "category": extra["damage_class"],
            "power": extra["power"], "accuracy": extra["accuracy"],
            "priority": extra.get("priority", 0),
            "pp": extra.get("pp"),
            "past": [],
        }
    # what the move had in older games (PokeAPI past_values: the values up
    # to and including that version group), for the per-game lookup
    past = []
    for pv in data.get("past_values") or []:
        vg = _norm_vg((pv.get("version_group") or {}).get("name", ""))
        if vg not in _GAME_ORDER:
            continue
        past.append({
            "order": _GAME_ORDER.index(vg),
            "power": pv.get("power"),
            "accuracy": pv.get("accuracy"),
            "pp": pv.get("pp"),
            "type": (pv.get("type") or {}).get("name"),
        })
    past.sort(key=lambda p: p["order"])
    return {
        "type": (data.get("type") or {}).get("name", ""),
        "category": (data.get("damage_class") or {}).get("name", ""),
        "power": data.get("power"),
        "accuracy": data.get("accuracy"),
        "priority": data.get("priority", 0),
        "pp": data.get("pp"),
        "past": past,
    }


def _game_override(name, game):
    """Per-game move fixes: the nightly sync's, then the hand-kept ones (which win)."""
    auto = (_load_extra("move_game_overrides_auto.json").get(name) or {}).get(game) or {}
    return {**auto, **(supplements.MOVE_GAME_OVERRIDES.get(name, {}).get(game) or {})}


def _meta_for_game(name, meta, game):
    """One move's meta as it was in `game`: the same rule as the Moves page
    (the oldest past value at or after the game wins), plus the manual fixes
    for games PokeAPI has not updated."""
    out = {k: v for k, v in meta.items() if k != "past"}
    game = _norm_vg(game or "")
    if game not in _GAME_ORDER:
        return out
    order = _GAME_ORDER.index(game)
    seen = set()
    for pv in meta.get("past") or []:
        if pv["order"] < order:
            continue
        for field in ("power", "accuracy", "pp", "type"):
            if field not in seen and pv.get(field) is not None:
                out[field] = pv[field]
                seen.add(field)
    out.update({k: v for k, v in _game_override(name, game).items() if k != "effect_chance"})
    return out


_move_meta_pending = set()


def _fill_move_meta_async(names):
    """Look the given moves up in the background (one thread per batch), so a
    request that only needs types never waits on PokeAPI."""
    names = [n for n in names if n not in _move_meta_pending]
    if not names:
        return
    _move_meta_pending.update(names)

    def work():
        try:
            cache = _load_move_meta()
            with ThreadPoolExecutor(max_workers=12) as pool:
                found = list(pool.map(_fetch_one_move_meta, names))
            added = False
            for n, m in zip(names, found):
                if m:
                    cache[n] = m
                    added = True
            if added:
                store.put(_MOVE_META_FILE, cache)
        finally:
            _move_meta_pending.difference_update(names)

    threading.Thread(target=work, daemon=True).start()


def fetch_move_meta(names, game="", types_only=False):
    """{move name: {"type", "category", "power", "accuracy", "priority",
    "pp"}} for the moves that exist (unknown names are left out).
    `types_only`: answer at once from what is cached (the move-picker only
    needs the type) and look the rest up in the background."""
    cache = _load_move_meta()
    wanted = []
    for n in names:
        n = (n or "").strip().lower()
        if n and set(n) <= _MOVE_NAME_OK and n not in wanted:
            wanted.append(n)
    if types_only:
        _fill_move_meta_async([n for n in wanted if n not in cache])
        return {
            n: {k: v for k, v in cache[n].items() if k != "past"}
            for n in wanted if n in cache
        }
    # entries cached before priority / pp were added are looked up again
    missing = [
        n for n in wanted
        if n not in cache
        or "priority" not in cache[n]
        or "pp" not in cache[n]
        or (game and "past" not in cache[n])
    ]
    if missing:
        with ThreadPoolExecutor(max_workers=12) as pool:
            found = list(pool.map(_fetch_one_move_meta, missing))
        added = False
        for n, m in zip(missing, found):
            if m:
                cache[n] = m
                added = True
        if added:
            store.put(_MOVE_META_FILE, cache)   # still cached in memory
    if game:
        return {
            n: _meta_for_game(n, cache[n], game)
            for n in wanted if n in cache
        }
    return {
        n: {k: v for k, v in cache[n].items() if k != "past"}
        for n in wanted if n in cache
    }


def _mon_id(url):
    tail = (url or "").rstrip("/").rsplit("/", 1)[-1]
    return int(tail) if tail.isdigit() else None


def _move_learners(rows, move_name):
    """Pokémon that learn a move, as {id, name, sprite} sorted by Pokédex
    number: PokeAPI's list plus the ones only in supplements."""
    seen = {}
    for p in rows or []:
        pid = _mon_id(p.get("url"))
        if pid and p.get("name"):
            seen[p["name"]] = pid
    for mon, extra in supplements.EXTRA_LEARNSETS.items():
        if mon not in seen and any(r["name"] == move_name for r in extra):
            data = _get_json(POKEAPI_POKEMON.format(quote(mon)))
            if isinstance(data, dict) and data.get("id"):
                seen[mon] = data["id"]
    mons = _add_types([
        {"id": pid, "name": n, "sprite": SPRITE_URL.format(pid)}
        for n, pid in sorted(seen.items(), key=lambda kv: (kv[1], kv[0]))
    ])
    # Dex order, so a Mega sits right after its base Pokemon
    mons.sort(key=lambda m: (m["dex"], m["id"]))
    return mons


# ---- who can use a Z-Move / Max Move ----------------------------------------
# PokeAPI has no learner list for these. A signature Z-Move belongs to a few
# Pokémon (supplements.Z_MOVE_LEARNERS); a type's Z-Move or Max Move can be
# used by any Pokémon in the games that has a damaging move of that type; Max
# Guard by every Pokémon that can Dynamax.
_MAX_TYPE_BY_MOVE = {m: t for t, m in MAX_MOVE_BY_TYPE.items()}
_NO_DYNAMAX = {"eternatus", "zacian", "zamazenta"}   # cannot Dynamax
_SPECIAL_LEARNER_CACHE = {}
_Z_MOVE_GAME_KEYS = ("sun-moon", "ultra-sun-ultra-moon")


def _named_learners(names, move_name):
    """{id, name, sprite} for Pokémon given by PokeAPI name, Dex order."""
    def load(n):
        d = _get_json(POKEAPI_POKEMON.format(quote(n)))
        if isinstance(d, dict) and d.get("id"):
            return {"name": n, "url": POKEAPI_POKEMON.format(d["id"])}
        return None
    with ThreadPoolExecutor(max_workers=6) as pool:
        rows = [r for r in pool.map(load, names) if r]
    return _move_learners(rows, move_name)


def _type_move_learner_rows(type_name, max_gen, games):
    """PokeAPI learner rows ({name, url}) of the Pokémon in `games` that
    learn at least one damaging move of that type (up to generation
    `max_gen`)."""
    type_of = _move_type_map()
    meta = _load_extra("filters_move.json")
    names = [
        n for n, t in type_of.items()
        if t == type_name and n in meta and "--" not in n
        and not n.startswith(("max-", "g-max-"))
        and (meta[n].get("g") or 99) <= max_gen
        and meta[n].get("c") != "status"
    ]
    species = set()
    for g in games:
        species |= _game_species(g)
    dex = _species_dex_map()

    def load(n):
        d = _get_json(POKEAPI_MOVE.format(quote(n)))
        return (d or {}).get("learned_by_pokemon") or []

    with ThreadPoolExecutor(max_workers=8) as pool:
        lists = list(pool.map(load, names))
    rows = {}
    for lst in lists:
        for p in lst:
            nm = p.get("name") or ""
            sp = _species_of(nm, dex)
            if (sp in species and sp not in _NO_DYNAMAX
                    and any(_form_in_game(nm, g) for g in games)):
                rows[nm] = p
    return list(rows.values())


def _special_move_learners(name, type_name):
    """Learners of a Z-Move / Max Move that PokeAPI lists none for ([] for
    any other move)."""
    hit = _SPECIAL_LEARNER_CACHE.get(name)
    if hit is not None:
        return hit
    out = []
    if name in supplements.Z_MOVE_LEARNERS:
        out = _named_learners(supplements.Z_MOVE_LEARNERS[name], name)
    elif name in supplements.Z_MOVE_GAMES:
        out = _move_learners(_type_move_learner_rows(
            type_name, 7, _Z_MOVE_GAME_KEYS), name)
    elif name in _MAX_TYPE_BY_MOVE:
        out = _move_learners(_type_move_learner_rows(
            _MAX_TYPE_BY_MOVE[name], 8, ("sword-shield",)), name)
    elif name == "max-guard":
        dex = _species_dex_map()
        rows = [
            {"name": s, "url": POKEAPI_POKEMON.format(dex[s])}
            for s in _game_species("sword-shield")
            if s in dex and s not in _NO_DYNAMAX
        ]
        out = _move_learners(rows, name)
    if out:
        _SPECIAL_LEARNER_CACHE[name] = out
    return out


def _supplement_move(name):
    """A move PokeAPI does not have, built from supplements.EXTRA_MOVES."""
    extra = extra_moves().get(name)
    if not extra:
        return None
    labels = dict(MOVE_GAMES)
    games = [
        {
            "key": g, "label": labels.get(g, g), "type": extra["type"],
            "power": extra["power"], "accuracy": extra["accuracy"],
            "pp": extra["pp"], "tm": "", "tm_cost": None, "tm_where": "",
            "tm_price": "", "tm_sell": "",
        }
        for g in extra["games"]
    ]
    learners = []
    for mon in extra.get("learned_by", []):
        data = _get_json(POKEAPI_POKEMON.format(quote(mon)))
        if isinstance(data, dict) and data.get("id"):
            learners.append({
                "id": data["id"], "name": mon,
                "sprite": SPRITE_URL.format(data["id"]),
            })
    _add_types(learners)
    return {
        "id": extra["id"], "name": extra["name"],
        "learned_by": learners,
        "type": extra["type"], "power": extra["power"],
        "accuracy": extra["accuracy"], "pp": extra["pp"],
        "damage_class": extra["damage_class"], "effect": extra["effect"],
        "priority": extra.get("priority", 0),
        "games": games, "tm_table": [],
    }



_NOT_IN_CHAMPIONS_MOVES = {"nihil-light"}


def fetch_move(name):
    # "ice beam" / "Ice Beam" -> "ice-beam"
    clean = name.strip().lower().replace(" ", "-")
    # Through _get_json: cached + throttled (a move record is immutable).
    data = _get_json(POKEAPI_MOVE.format(quote(clean)))
    if not isinstance(data, dict):
        # a move PokeAPI does not have yet (Nihil Light...)
        return _supplement_move(clean)

    # Newer moves (Fickle Beam, Tera Starstorm...) have "meta": null and
    # sometimes no effect_entries, so every nested field is read defensively.
    chance = data.get("effect_chance")
    effect = _en_text(data.get("effect_entries"), "effect")
    if not effect:
        effect = _en_text(data.get("effect_entries"), "short_effect")
    if not effect:
        flavor = [
            f for f in data.get("flavor_text_entries") or []
            if (f.get("language") or {}).get("name") == "en"
        ]
        if flavor:
            effect = flavor[-1].get("flavor_text", "")
            effect = " ".join(effect.split())
    effect_tpl = effect
    if effect and chance is not None:
        effect = effect.replace("$effect_chance", str(chance))

    base = {
        "type": (data.get("type") or {}).get("name", ""),
        "power": data.get("power"),
        "accuracy": data.get("accuracy"),
        "pp": data.get("pp"),
    }

    # Which games is this move in? PokeAPI's flavor text alone misses games
    # (Thunderbolt has none for BDSP or Z-A), so TM/HM records count too.
    keys = set()
    for f in data.get("flavor_text_entries") or []:
        vg = _norm_vg((f.get("version_group") or {}).get("name", ""))
        if vg in _GAME_LABELS:
            keys.add(vg)
    machine_urls = {}
    for m in data.get("machines") or []:
        vg = _norm_vg((m.get("version_group") or {}).get("name", ""))
        url = (m.get("machine") or {}).get("url")
        if vg in _GAME_LABELS and url:
            machine_urls.setdefault(vg, url)
    keys |= set(machine_urls)
    # Brilliant Diamond / Shining Pearl have every Gen 1-4 move.
    if (data.get("generation") or {}).get("name") in _BDSP_MOVE_GENS:
        keys.add("brilliant-diamond-shining-pearl")
    tm_by_game = {}
    tm_rows = {}
    if machine_urls:
        with ThreadPoolExecutor(max_workers=8) as pool:
            infos = list(pool.map(_machine_info, machine_urls.values()))
        tm_by_game = {
            vg: info for vg, info in zip(machine_urls, infos)
            if info["label"]
        }
        # one Bulbapedia page per distinct machine (they are cached)
        labels = sorted({i["label"] for i in tm_by_game.values()})
        if labels:
            with ThreadPoolExecutor(max_workers=4) as pool:
                tm_rows = dict(zip(labels, pool.map(_tm_rows, labels)))
    # Pokemon Champions has no TMs and PokeAPI has no per-move data for it
    # yet, so a move counts as being in Champions when PokeAPI says so
    # (above) or when at least one Pokemon can learn it.
    if "champions" not in keys and data.get("learned_by_pokemon"):
        keys.add("champions")
    if not keys:
        gen = (data.get("generation") or {}).get("name", "")
        for vg in GEN_SET_MAP.get(gen, []):
            vg = _norm_vg(vg)
            if vg in _GAME_LABELS:
                keys.add(vg)
    # Moves whose only users are not in Champions yet (Nihil Light is Mega
    # Zygarde's, and Zygarde is not in Champions): the "some Pokemon learns
    # it" rule above must not put them there. Remove from this set once the
    # Pokemon arrives.
    if data.get("name") in _NOT_IN_CHAMPIONS_MOVES:
        keys.discard("champions")
    # A Z-Move is only in the games that have Z-Moves (not Let's Go or
    # Sword / Shield, whatever PokeAPI's flavour text says).
    z_games = supplements.Z_MOVE_GAMES.get(data.get("name"))
    if z_games:
        keys = set(z_games)

    # past_values: stats the move had up to and including `version_group`.
    past = []
    for pv in data.get("past_values") or []:
        vg = _norm_vg((pv.get("version_group") or {}).get("name", ""))
        if vg not in _GAME_ORDER:
            continue
        past.append({
            "order": _GAME_ORDER.index(vg),
            "power": pv.get("power"),
            "accuracy": pv.get("accuracy"),
            "pp": pv.get("pp"),
            "type": (pv.get("type") or {}).get("name"),
        })
    past.sort(key=lambda p: p["order"])

    games = []
    for key, label in MOVE_GAMES:
        if key not in keys:
            continue
        stats = dict(base)
        seen = set()
        for pv in past:
            if pv["order"] < _GAME_ORDER.index(key):
                continue
            for field in ("power", "accuracy", "pp", "type"):
                if field not in seen and pv[field] is not None:
                    stats[field] = pv[field]
                    seen.add(field)
        tm = tm_by_game.get(key) or {}
        found = (
            _tm_where_info(tm_rows.get(tm["label"]), key, data.get("name"))
            if tm else {"lines": [], "price": "", "sell": ""}
        )
        note = _tm_location(key, tm["label"]) if tm else ""
        stats.update({
            "key": key, "label": label, "tm": tm.get("label", ""),
            "tm_cost": tm.get("cost"),
            # one location note per line; a hand-written note wins
            "tm_where": note or "\n".join(found["lines"]),
            "tm_price": found["price"],
            "tm_sell": found["sell"],
        })
        # Fixes for games PokeAPI has not updated (Champions balance...)
        ov = _game_override(data.get("name"), key)
        stats.update({k: v for k, v in ov.items() if k != "effect_chance"})
        if ov.get("effect_chance") is not None and "$effect_chance" in (effect_tpl or ""):
            stats["effect"] = effect_tpl.replace("$effect_chance", str(ov["effect_chance"]))
        games.append(stats)

    return {
        "id": data.get("id"),
        "name": data.get("name"),
        "learned_by": _move_learners(
            data.get("learned_by_pokemon"), data.get("name")
        ) or _special_move_learners(data.get("name"), base["type"]),
        "type": base["type"],
        "power": base["power"],
        "accuracy": base["accuracy"],
        "pp": base["pp"],
        # physical / special / status lives at the top level, not in "meta"
        "damage_class": (data.get("damage_class") or {}).get("name", ""),
        "priority": data.get("priority", 0),
        "effect": effect,
        "games": games,
        # every game that teaches this move by TM / HM / TR
        "tm_table": [
            {"game": g["label"], "tm": g["tm"], "cost": g["tm_cost"],
             "price": g.get("tm_price", "")}
            for g in games if g["tm"]
        ],
    }


def fetch_ability(name):
    return _fetch_ability(name)


# ---- which games an ability (and each Pokemon with it) is in ---------------
# Games with no abilities at all.
ABILITY_NO_GAMES = {
    "legends-za", "legends-arceus", "lets-go-pikachu-lets-go-eevee",
}
# Abilities that are still real abilities in Legends Z-A, and the species
# that have them there. These get a Legends Z-A tab on the Abilities page
# (with just those Pokemon); every other ability has no Z-A tab. The other
# Z-A passives (Sacred Sword, Volt Tackle) are not abilities and only show
# on the Pokemon details page.
ZA_ABILITY_SPECIES = {
    "stance-change": {"aegislash"},
    "disguise": {"mimikyu"},
    "hunger-switch": {"morpeko"},
    "commander": {"tatsugiri", "dondozo"},
    "power-construct": {"zygarde"},
}
# Species that have an ability in a game although PokeAPI's pokedexes for that
# game do not list them: {ability: {game: {species}}}. Zygarde is in Sword /
# Shield's game data (Power Construct, Zygarde Cube) but in none of its dexes.
ABILITY_EXTRA_GAME_SPECIES = {
    "power-construct": {"sword-shield": {"zygarde"}},
}
_POKEDEX_NAMES = []        # every PokeAPI pokedex name, read once
_DEX_SPECIES = {}          # pokedex name -> {species names}
# Forms that only exist from this generation on.
_REGIONAL_FORM_MIN_GEN = {"alola": 7, "galar": 8, "hisui": 9, "paldea": 9}


def _all_pokedex_names():
    if _POKEDEX_NAMES:
        return _POKEDEX_NAMES
    data = _get_json(POKEAPI_POKEDEX.format("") + "?limit=200")
    if isinstance(data, dict):
        _POKEDEX_NAMES.extend(
            d["name"] for d in data.get("results") or [] if d.get("name")
        )
    return _POKEDEX_NAMES


def _dex_species(dex_name):
    """Species names listed in one pokedex (None if it cannot be loaded)."""
    if dex_name in _DEX_SPECIES:
        return _DEX_SPECIES[dex_name]
    data = _get_json(POKEAPI_POKEDEX.format(quote(dex_name)))
    if not isinstance(data, dict):
        return None
    found = {
        (e.get("pokemon_species") or {}).get("name")
        for e in data.get("pokemon_entries") or []
    }
    found.discard(None)
    _DEX_SPECIES[dex_name] = found
    return found


def _game_species(game):
    """Species that are in a game, from the pokedexes the game uses (empty
    when PokeAPI has no pokedex for it)."""
    names = [n for n in _all_pokedex_names() if _dex_matches(game, n)]
    species = set()
    for n in names:
        species |= _dex_species(n) or set()
    return species


def _species_of(name, species_dex):
    """Species name of a Pokemon form ("charizard-mega-x" -> "charizard")."""
    parts = (name or "").split("-")
    while parts:
        cand = "-".join(parts)
        if cand in species_dex:
            return cand
        parts.pop()
    return name


def _form_in_game(name, game):
    """False when this form cannot exist in the game (a Mega in Sword /
    Shield, an Alolan form in a Gen 3 game...)."""
    tokens = (name or "").split("-")
    for t in tokens:
        limit = _FORM_GAME_LIMITS.get(t)
        if limit is not None and game not in limit:
            return False
        min_gen = _REGIONAL_FORM_MIN_GEN.get(t)
        if min_gen and GAME_GENERATION.get(game, 9) < min_gen:
            return False
    if name in _NEW_MEGA_FORMS and game not in _NEW_MEGA_GAMES:
        return False
    only = _FORM_ONLY_GAMES.get(name)
    return game in only if only else True


def add_ability_games(ability):
    """Add the games tabs to a fetch_ability() result: ability["games"] (the
    games the ability is in, newest first) and, on every Pokemon in
    ability["pokemon"], "games": the games that Pokemon has it in. A game
    counts when the ability existed by then (and the game has abilities),
    the Pokemon is in that game's pokedex, the form can exist there, and a
    hidden ability is not counted before Gen 5. Changes ability in place."""
    mons = (ability or {}).get("pokemon") or []
    if not mons:
        return ability
    intro = _ROMAN_GEN.get(
        "generation-" + (ability.get("generation") or "").lower(), 3
    )
    za_species = ZA_ABILITY_SPECIES.get(
        (ability.get("name") or "").lower().replace(" ", "-")
    )
    candidates = [
        (k, label) for k, label in MOVE_GAMES
        if GAME_GENERATION.get(k, 9) >= max(intro, 3)
        and (k not in ABILITY_NO_GAMES
             or (k == "legends-za" and za_species))
    ]
    species_dex = _species_dex_map()
    sets = {}
    # Legends Z-A: the species are known, so no pokedex lookup is needed.
    lookup = [c for c in candidates if c[0] != "legends-za"]
    with ThreadPoolExecutor(max_workers=6) as pool:
        for (k, _), found in zip(
            lookup, pool.map(lambda c: _game_species(c[0]), lookup)
        ):
            sets[k] = found
    if any(k == "legends-za" for k, _ in candidates):
        sets["legends-za"] = set(za_species)
    ab_key = (ability.get("name") or "").lower().replace(" ", "-")
    for k, extra in ABILITY_EXTRA_GAME_SPECIES.get(ab_key, {}).items():
        if k in sets:
            sets[k] = set(sets[k]) | extra
    in_games = [(k, label) for k, label in candidates if sets[k]]
    extras = {g for m in mons for g in m.get("extra_games") or []}
    if not in_games and not extras:
        return ability
    for m in mons:
        sp = _species_of(m.get("name"), species_dex)
        m["games"] = [
            k for k, _ in in_games
            if sp in sets[k] and _form_in_game(m.get("name"), k)
            # Mega Zygarde has no Power Construct (or any ability) in Z-A
            and not (k == "legends-za" and "-mega" in (m.get("name") or ""))
            and not (m.get("hidden") and GAME_GENERATION.get(k, 9) < 5)
        ]
        # games the form gets the ability in from the nightly sync (Champions)
        for g in m.pop("extra_games", None) or []:
            if g not in m["games"]:
                m["games"].append(g)
    keys = {k for k, _ in in_games} | extras
    ability["games"] = [
        {"key": k, "label": label} for k, label in MOVE_GAMES
        if k in keys and any(k in m["games"] for m in mons)
    ]
    for g in ability["games"]:
        txt = supplements.ABILITY_GAME_EFFECTS.get(ab_key, {}).get(g["key"])
        if txt:
            g["effect"] = txt
    return ability


def _sprite_game_rank(game):
    """Release order, newest first (Champions, Z-A, then MOVE_GAMES, whose
    Gold / Silver entry covers the separate gold and silver sprites)."""
    order = ["champions", "legends-za"]
    for key, _ in MOVE_GAMES:
        order.extend(["gold", "silver"] if key == "gold-silver" else [key])
    return order.index(game) if game in order else len(order)


_LAST_BW2_DEX = 649      # Victini..Genesect: the last Pokémon in Black 2 / White 2
_BW_SPRITE_GAMES = ("black-white", "black-2-white-2")


def _after_bw2(data):
    """True for a Pokémon (or form) that did not exist yet in Black 2 /
    White 2: a species past #649, or a Mega / regional / Gigantamax form."""
    species_url = (data.get("species") or {}).get("url")
    dex = _id_from_url(species_url) if species_url else None
    if dex is None:
        dex = data.get("id")
    if isinstance(dex, int) and dex > _LAST_BW2_DEX and dex < 10000:
        return True
    return _in_evolution_line(data.get("name") or "")


def _drop_bw_sprites(data, *by_game):
    """Take the Black / White and Black 2 / White 2 sprites out of the given
    {game: url} dicts when the Pokémon came after those games."""
    if not _after_bw2(data):
        return
    for sprites in by_game:
        for game in _BW_SPRITE_GAMES:
            sprites.pop(game, None)


def _sprite_list(data):
    """List of {"game", "url", "shiny"} dicts for one /pokemon/ record, one
    per game with a sprite, newest game first."""
    raw = data.get("sprites") or {}
    normal = _sprites_by_gen(raw)
    shiny = _sprites_by_gen(raw, "front_shiny")
    _drop_bw_sprites(data, normal, shiny)
    _add_champions_fallback(data.get("id"), normal, shiny)
    _add_za_fallback(data.get("id"), normal, shiny)
    _fix_sprites(data.get("name"), normal, shiny)
    games = sorted(normal, key=_sprite_game_rank)  # stable for unknowns
    return [
        {"game": game, "url": normal[game], "shiny": shiny.get(game, "")}
        for game in games
    ]


def fetch_sprites(name):
    """Sprites per game for a Pokemon (species names like "minior" work
    too), or None when it is not found."""
    data = _get_pokemon_json(name)
    if not data:
        return None
    return _sprite_list(data)


def fetch_sprite_forms(name):
    """One {"name", "label", "current", "sprites"} per form, where
    "sprites" is that form's own sprite list. [] when it has one form."""
    data = _get_pokemon_json(name)
    if not data:
        return []
    species_name = (data.get("species") or {}).get("name")
    if not species_name:
        return []
    species = _fetch_species(species_name)
    current, names = _form_names_with_current(species_name, species, data)
    # Basculin has three striped forms. PokeAPI uses "basculin" as the
    # default Red-Striped record, so explicitly request the three named forms
    # instead of accidentally replacing Red-Striped with White-Striped.
    if species_name == "basculin":
        names = [
            "basculin-red-striped",
            "basculin-blue-striped",
            "basculin-white-striped",
        ]
        current = data.get("name")
        if current == "basculin":
            current = "basculin-red-striped"
        if current not in names:
            current = "basculin-red-striped"
    if len(names) < 2:
        if species_name in _GENDER_FORM_SPECIES:
            return []
        cosmetic = _cosmetic_forms(species_name, data)
        current = data.get("name")
        forms = [
            {"name": n, "label": label, "current": n == current,
             "sprites": _cosmetic_sprite_list(rec)}
            for n, label, rec in cosmetic
        ]
        forms = [f for f in forms if f["sprites"]]
        return forms if len(forms) >= 2 else []
    loaded = _load_form_data(names, current, data)
    valid = [n for n in names if isinstance(loaded.get(n), dict)]
    with ThreadPoolExecutor(max_workers=6) as pool:
        lists = list(pool.map(lambda n: _sprite_list(loaded[n]), valid))
    forms = [
        {
            "name": n,
            "label": _display_label(n, species_name),
            "current": n == current,
            "sprites": sprites,
        }
        for n, sprites in zip(valid, lists)
        if sprites
    ]
    return forms if len(forms) >= 2 else []


# ---------------------------------------------------------------------------
# Game info (the "Game Info" tab of a Pokemon page)
# ---------------------------------------------------------------------------

# PokeAPI "version" names that belong to each game button.
GAME_VERSIONS = {
    "champions": ["champions"],
    "legends-za": ["legends-za"],
    "scarlet-violet": ["scarlet", "violet"],
    "sword-shield": ["sword", "shield"],
    "brilliant-diamond-shining-pearl": ["brilliant-diamond", "shining-pearl"],
    "legends-arceus": ["legends-arceus"],
    "lets-go-pikachu-lets-go-eevee": ["lets-go-pikachu", "lets-go-eevee"],
    "ultra-sun-ultra-moon": ["ultra-sun", "ultra-moon"],
    "sun-moon": ["sun", "moon"],
    "omega-ruby-alpha-sapphire": ["omega-ruby", "alpha-sapphire"],
    "x-y": ["x", "y"],
    "black-2-white-2": ["black-2", "white-2"],
    "black-white": ["black", "white"],
    "heartgold-soulsilver": ["heartgold", "soulsilver"],
    "diamond-pearl": ["diamond", "pearl"],
    "platinum": ["platinum"],
    "firered-leafgreen": ["firered", "leafgreen"],
    "ruby-sapphire": ["ruby", "sapphire"],
    "emerald": ["emerald"],
    "gold-silver": ["gold", "silver"],
    "crystal": ["crystal"],
    "yellow": ["yellow"],
    "red-blue": ["red", "blue"],
}

# Generation each game belongs to.
GAME_GENERATION = {
    "red-blue": 1, "yellow": 1,
    "gold-silver": 2, "crystal": 2,
    "ruby-sapphire": 3, "emerald": 3, "firered-leafgreen": 3,
    "diamond-pearl": 4, "platinum": 4, "heartgold-soulsilver": 4,
    "black-white": 5, "black-2-white-2": 5,
    "x-y": 6, "omega-ruby-alpha-sapphire": 6,
    "sun-moon": 7, "ultra-sun-ultra-moon": 7,
    "lets-go-pikachu-lets-go-eevee": 7,
    "sword-shield": 8, "brilliant-diamond-shining-pearl": 8,
    "legends-arceus": 8,
    "scarlet-violet": 9, "legends-za": 9, "champions": 9,
}

for _g in _AUTO_GAMES:
    GAME_VERSIONS[_g["key"]] = list(_g.get("versions") or [_g["key"]])
    GAME_GENERATION[_g["key"]] = _g.get("gen") or 9

# The regional Pokedexes (PokeAPI names) each game uses.
GAME_DEXES = {
    "red-blue": ("kanto",),
    "yellow": ("kanto",),
    "gold-silver": ("original-johto",),
    "crystal": ("original-johto",),
    "ruby-sapphire": ("hoenn",),
    "emerald": ("hoenn",),
    "firered-leafgreen": ("kanto",),
    "diamond-pearl": ("original-sinnoh",),
    "platinum": ("extended-sinnoh",),
    "heartgold-soulsilver": ("updated-johto",),
    "black-white": ("original-unova",),
    "black-2-white-2": ("updated-unova",),
    "x-y": ("kalos-central", "kalos-coastal", "kalos-mountain"),
    "omega-ruby-alpha-sapphire": ("updated-hoenn",),
    "sun-moon": (
        "original-alola", "original-melemele", "original-akala",
        "original-ulaula", "original-poni",
    ),
    "ultra-sun-ultra-moon": (
        "updated-alola", "updated-melemele", "updated-akala",
        "updated-ulaula", "updated-poni",
    ),
    "lets-go-pikachu-lets-go-eevee": ("letsgo-kanto",),
    "sword-shield": ("galar", "isle-of-armor", "crown-tundra"),
    "brilliant-diamond-shining-pearl": ("original-sinnoh",),
    "legends-arceus": ("hisui",),
    "scarlet-violet": ("paldea", "kitakami", "blueberry"),
}

# National Dex number of the last Pokemon of each generation.
_GEN_LAST_ID = ((151, 1), (251, 2), (386, 3), (493, 4),
                (649, 5), (721, 6), (809, 7), (905, 8))
_ROMAN_GEN = {
    "generation-i": 1, "generation-ii": 2, "generation-iii": 3,
    "generation-iv": 4, "generation-v": 5, "generation-vi": 6,
    "generation-vii": 7, "generation-viii": 8, "generation-ix": 9,
}
# Games where Pokemon have no abilities (the Abilities section is hidden and
# Game Info says so). Legends: Z-A is the one asked for; "legends-arceus"
# could be added here too, since it has no abilities either.
NO_ABILITY_GAMES = {"legends-za"}
MAX_ENCOUNTER_ROWS = 40
NO_ENCOUNTER_DATA = {
    "champions", "legends-za", "scarlet-violet", "sword-shield",
    "brilliant-diamond-shining-pearl", "legends-arceus",
    "lets-go-pikachu-lets-go-eevee",
}

# PokeAPI has no wild-location data for Scarlet/Violet, Legends Arceus, BDSP
# or Legends Z-A, so the Game Info tab falls back to written locations in
# data/location_notes.json (credited inside that file).
_LOCATION_NOTES_FILE = "location_notes.json"
_location_notes = None


def _load_location_notes():
    global _location_notes
    if _location_notes is None:
        _location_notes = store.get(_LOCATION_NOTES_FILE) or {}
    return _location_notes
_GAME_INFO_CACHE = {}       # Pokemon name -> (time fetched, source data)
GAME_INFO_CACHE_SECONDS = 3600


def _pretty(name):
    return (name or "").replace("-", " ").title()


def _id_from_url(url):
    try:
        return int((url or "").rstrip("/").split("/")[-1])
    except ValueError:
        return None


def _species_generation(species_id):
    """Generation a species first appeared in, from its National Dex number."""
    if not species_id:
        return 1
    for last, gen in _GEN_LAST_ID:
        if species_id <= last:
            return gen
    return 9


def _flatten_chain(node, out=None):
    """Every evolution step of a PokeAPI evolution chain, in order."""
    out = [] if out is None else out
    species = node.get("species") or {}
    for child in node.get("evolves_to") or []:
        child_species = child.get("species") or {}
        out.append({
            "from": species.get("name"),
            "to": child_species.get("name"),
            "to_id": _id_from_url(child_species.get("url")),
            "from_id": _id_from_url(species.get("url")),
            "details": child.get("evolution_details") or [],
        })
        _flatten_chain(child, out)
    return out


_TRIGGER_TEXT = {
    "trade": "Trade",
    "shed": "Level up Nincada with an empty party slot and a Poké Ball",
    "spin": "Spin around",
    "tower-of-two-fists": "Complete the Tower of Two Fists",
    "three-critical-hits": "Land three critical hits in one battle",
    "take-damage": "Take damage, then visit the stone arch",
    "agile-style-move": "Use an agile-style move enough times",
    "strong-style-move": "Use a strong-style move enough times",
    "recoil-damage": "Take recoil damage",
}


def _spin_conditions(d):
    """(direction, seconds) of one Milcery spin record, read from PokeAPI's
    condition_expression ("SPIN_DIR 0 == SPIN_SEC 5 < &&"): direction is
    "clockwise" / "counterclockwise" (None = either way), seconds is
    ("under", 5) / ("over", 10) or None."""
    expr = ((d.get("condition_expression") or {}).get("expression")) or ""
    direction = None
    m = re.search(r"SPIN_DIR (\d+) ==", expr)
    if m:
        direction = "clockwise" if m.group(1) == "0" else "counterclockwise"
    secs = None
    m = re.search(r"SPIN_SEC (\d+) (<|>=)", expr)
    if m:
        secs = ("under" if m.group(2) == "<" else "over", int(m.group(1)))
    return direction, secs


def _spin_text(d, short=False):
    """The spin part of a Milcery method: "clockwise for under 5 seconds"
    (short: "clockwise, under 5 sec")."""
    direction, secs = _spin_conditions(d)
    if not direction and not secs:
        return ""
    way = direction or ("either direction" if short
                        else "in either direction")
    if not secs:
        return way
    amount = ("under %d" if secs[0] == "under" else "%d+") % secs[1]
    if short:
        return "%s, %s sec" % (way, amount)
    return "%s for %s seconds" % (way, amount)


def _evolution_method(d):
    """One evolution_details record as a sentence ("Level 16",
    "Use Fire Stone", "Level up with high friendship during the day")."""
    def name(key):
        return ((d.get(key) or {}).get("name")) or ""

    trigger = name("trigger")
    if trigger == "use-item":
        base = "Use " + _pretty(name("item")) if name("item") else "Use an item"
    elif trigger == "level-up":
        base = "Level %s" % d["min_level"] if d.get("min_level") else "Level up"
    else:
        base = _TRIGGER_TEXT.get(trigger) or _pretty(trigger) or "Special"
        if d.get("min_level") and trigger not in ("shed",):
            base += " (level %s)" % d["min_level"]

    extra = []
    if trigger == "spin" and _spin_text(d):
        extra.append(_spin_text(d))     # which way, and for how long
    if d.get("min_happiness"):
        extra.append("with high friendship")
    if d.get("min_affection"):
        extra.append("with %s+ affection" % d["min_affection"])
    if d.get("min_beauty"):
        extra.append("with %s+ beauty" % d["min_beauty"])
    if name("held_item"):
        extra.append("holding " + _pretty(name("held_item")))
    if name("known_move") and not d.get("min_move_count"):
        extra.append("knowing " + _pretty(name("known_move")))
    if name("known_move_type"):
        extra.append("knowing a %s-type move" % _pretty(name("known_move_type")))
    if name("location"):
        extra.append("at " + _pretty(name("location")))
    if d.get("time_of_day"):
        extra.append({"day": "during the day", "night": "at night",
                      "dusk": "at dusk"}.get(d["time_of_day"], d["time_of_day"]))
    if d.get("gender") in (1, 2):
        extra.append("if female" if d["gender"] == 1 else "if male")
    stats = d.get("relative_physical_stats")
    if stats is not None:
        extra.append({1: "if Attack is higher than Defense",
                      -1: "if Defense is higher than Attack",
                      0: "if Attack equals Defense"}.get(stats, ""))
    if name("party_species"):
        extra.append("with %s in the party" % _pretty(name("party_species")))
    if name("party_type"):
        extra.append("with a %s-type in the party" % _pretty(name("party_type")))
    if name("trade_species"):
        extra.append("with " + _pretty(name("trade_species")))
    if d.get("needs_overworld_rain"):
        extra.append("while it is raining")
    if d.get("turn_upside_down"):
        extra.append("with the console held upside down")
    if d.get("min_move_count"):
        move = _pretty(name("known_move") or name("used_move"))
        extra.append("after using %s %s times" % (move or "the move",
                                                  d["min_move_count"]))
    if d.get("min_steps"):
        extra.append("after walking %s steps" % d["min_steps"])
    if d.get("min_damage_taken"):
        extra.append("after taking %s+ damage" % d["min_damage_taken"])
    return " ".join([base] + [e for e in extra if e])


# Evolution triggers the Evolution line on the Details tab can show in a few
# words (a level, an item, a trade...). Anything else, and any requirement
# that needs a sentence (use a move 20 times, take 49 damage, three critical
# hits...), is explained on the Game Info tab instead.
_PLAIN_TRIGGERS = {"level-up", "use-item", "trade", "shed", "spin"}


def _evolution_is_special(d):
    """True when one evolution_details record has a requirement too long
    for the Evolution line (most of the Generation 8+ special methods)."""
    trigger = ((d.get("trigger") or {}).get("name")) or ""
    if trigger not in _PLAIN_TRIGGERS:
        return True
    return any(d.get(k) for k in (
        "min_move_count", "min_steps", "min_damage_taken",
        "needs_multiplayer", "base_form_id", "region_id",
    ))


_SPIN_WHEN = {"day": "during the day", "night": "at night",
              "dusk": "at dusk"}


def _spin_summary(details):
    """Milcery -> Alcremie as one line per cream for the Game Info tab
    (the 63 records differ only by the Sweet, which sets the decoration):
    [] when the step is not a spin."""
    rows, seen = [], set()
    for d in details or []:
        if ((d.get("trigger") or {}).get("name")) != "spin" \
                or not _spin_text(d):
            continue
        form = (d.get("evolved_pokemon_form") or {}).get("name") or ""
        cream = re.sub(r"-[a-z]+-sweet$", "", re.sub(r"^alcremie-", "", form))
        if cream in seen:
            continue
        seen.add(cream)
        when = _SPIN_WHEN.get(d.get("time_of_day") or "", "")
        rows.append("%s: spin %s%s" % (
            _pretty(cream) or "Alcremie", _spin_text(d),
            " " + when if when else ""))
    if rows:
        rows.insert(0, "Hold a Sweet (Strawberry, Love, Berry, Clover, "
                       "Flower, Star or Ribbon) and spin. The Sweet sets "
                       "the decoration, the spin sets the cream:")
    return rows


def _evolution_info(source, game_gen, game=None):
    """The evolution line, each step marked as available (or not) in a game
    of this generation. With `game` (a version group), a step that works
    differently from game to game (Leafeon / Glaceon: a Moss / Ice Rock, then
    a stone; Sylveon: affection, then friendship) only gives the way it works
    in that game."""
    chain = (source.get("chain") or {}).get("chain") or {}
    current = source.get("species_name")
    # a line drawn as a ring (Eevee) leaves the steps that need a place or
    # affection to this tab
    ring = len(chain.get("evolves_to") or []) > _COMPACT_BRANCHES
    edges = []
    for step in _flatten_chain(chain):
        methods = []
        if game and step["details"]:
            methods = [m["text"] for m in
                       _evolution_step_methods(step["details"], [game])]
        spin = _spin_summary(step["details"])
        if spin:
            methods = spin
        if not methods:
            for d in step["details"]:
                m = _evolution_method(d)
                if m and m not in methods:
                    methods.append(m)
        edges.append({
            "src": _pretty(step["from"]),
            "dst": _pretty(step["to"]),
            # PokeAPI species names, for the links to those Pokemon
            "src_slug": step["from"],
            "dst_slug": step["to"],
            "method": ("\n" if spin else " or ").join(methods) or "Special",
            "available": _species_generation(step["to_id"]) <= game_gen,
            "current": current in (step["from"], step["to"]),
            # no record at all (PokeAPI has no method yet) counts as special
            "special": bool(spin) or not step["details"] or any(
                _evolution_is_special(d) for d in step["details"]
            ) or (ring and step["from"] == (chain.get("species") or {}).get(
                "name") and _needs_game_info(step["details"])),
        })
    return {
        "root": _pretty((chain.get("species") or {}).get("name") or current),
        "edges": edges,
        # the steps the Evolution line cannot explain: the Game Info tab
        # only lists these (and nothing at all when there are none)
        "special_edges": ([] if game == "champions"
                          else [e for e in edges if e["special"]]),
    }


def _evolution_edges(chain, current):
    """The evolution line of a species for the Details tab, one dict per
    step: names, the slugs to link to, the method and the generation the
    evolved form first appeared in (so a game can grey out a step that
    does not exist in it). [] for a Pokemon that does not evolve."""
    root = (chain or {}).get("chain") or {}
    edges = []
    for step in _flatten_chain(root):
        methods = []
        for d in step["details"]:
            m = _evolution_method(d)
            if m and m not in methods:
                methods.append(m)
        edges.append({
            "src": _pretty(step["from"]),
            "dst": _pretty(step["to"]),
            "src_slug": step["from"],
            "dst_slug": step["to"],
            "method": " or ".join(methods) or "Special",
            "gen": _species_generation(step["to_id"]),
            "src_gen": _species_generation(step.get("from_id")),
            "current": current in (step["from"], step["to"]),
        })
    return edges


# PokeAPI lists every way a species can evolve, regional forms included, on
# the species' own step. Vulpix -> Ninetales therefore carries both the Fire
# Stone (Kantonian) and the Ice Stone (Alolan). The Alolan one is drawn in its
# own line (see _REGIONAL_EVO_ITEMS), so the normal line drops it.
# (from species, to species) -> items that belong to a regional form only.
_REGIONAL_ONLY_STONES = {
    ("vulpix", "ninetales"): {"ice-stone"},
}


def _clean_chain(chain):
    """The chain with the regional-only evolution items taken out of the
    normal line's steps (a step is left alone if that would empty it)."""
    root = (chain or {}).get("chain") if isinstance(chain, dict) else None
    if not root:
        return chain

    def walk(node):
        parent = (node.get("species") or {}).get("name")
        for child in node.get("evolves_to") or []:
            drop = _REGIONAL_ONLY_STONES.get(
                (parent, (child.get("species") or {}).get("name")))
            if drop:
                kept = [d for d in child.get("evolution_details") or []
                        if ((d.get("item") or {}).get("name")) not in drop]
                if kept:
                    child["evolution_details"] = kept
            walk(child)

    walk(root)
    return chain


def _fetch_chain(species):
    """The PokeAPI evolution chain record of a species ({} when unavailable).

    The runtime cache is consulted first; when it has no record (for example
    PokeAPI is slow or down) the committed evolution-chain seed
    is used instead — the same floor as _fetch_species, so the evolution
    trees render on the live site."""
    url = (species.get("evolution_chain") or {}).get("url")
    chain = _get_json(url) if url else None
    if not isinstance(chain, dict) and url:
        # The seed is keyed by chain id as a string (JSON keys are strings).
        seeded = _evolution_chain_seed().get(
            (url or "").rstrip("/").split("/")[-1])
        chain = seeded if isinstance(seeded, dict) else None
    return _clean_chain(chain) if isinstance(chain, dict) else {}


def _tree_node_ids(chain):
    """The Pokémon id of every node in an evolution chain (the default form
    of each species, falling back to the species id) — the set the sprite
    probe cache is warmed for before the tree is built."""
    ids = set()

    def collect(n):
        sp = n.get("species") or {}
        sid = sp.get("id") or _id_from_url(sp.get("url"))
        if sid:
            ids.add(sid)
        for v in sp.get("varieties") or []:
            pid = _id_from_url((v.get("pokemon") or {}).get("url"))
            if pid:
                ids.add(pid)
        for child in n.get("evolves_to") or []:
            collect(child)

    root = (chain or {}).get("chain") or {}
    if (root.get("species") or {}).get("name"):
        collect(root)
    return ids


def _species_form_ids(species):
    """The id of every variety (form) of a species from PokeAPI's varieties
    list — so the sprite probe cache is warmed for the forms too, not just the
    default."""
    ids = set()
    for v in (species or {}).get("varieties") or []:
        pid = _id_from_url((v.get("pokemon") or {}).get("url"))
        if pid:
            ids.add(pid)
    return ids


def _evolution_family(edges, current):
    """Every Pokemon of the evolution line in order, for the Evolution
    buttons: [{"name", "slug", "gen", "current"}]. [] when it has no line."""
    order, found = [], {}
    for e in edges or []:
        for side, gen_key in (("src", "src_gen"), ("dst", "gen")):
            slug = e.get(side + "_slug")
            if slug and slug not in found:
                found[slug] = {
                    "name": e[side], "slug": slug,
                    "gen": e.get(gen_key) or 1, "current": slug == current,
                }
                order.append(slug)
    return [found[slug] for slug in order] if len(order) > 1 else []


# ---- the evolution line on the Details tab ---------------------------------
# A tree of Pokémon buttons joined by arrows. Above each arrow sits what makes
# the Pokémon evolve: the level, an item (a link to its Items entry), or a
# short word (Trade, Friendship...). Mega Evolutions and Primal Reversions
# hang off their Pokémon the same way, with the Mega Stone / Orb above the
# arrow.

# Mega Stone name, without the -x / -y / -z ending, for each Pokémon that has
# a Mega Evolution. Every stone here is in MEGA_STONES.
_MEGA_STONE_STEMS = {
    "venusaur": "venusaurite", "charizard": "charizardite",
    "blastoise": "blastoisinite", "beedrill": "beedrillite",
    "pidgeot": "pidgeotite", "alakazam": "alakazite",
    "slowbro": "slowbronite", "gengar": "gengarite",
    "kangaskhan": "kangaskhanite", "pinsir": "pinsirite",
    "gyarados": "gyaradosite", "aerodactyl": "aerodactylite",
    "mewtwo": "mewtwonite", "ampharos": "ampharosite",
    "steelix": "steelixite", "scizor": "scizorite",
    "heracross": "heracronite", "houndoom": "houndoominite",
    "tyranitar": "tyranitarite", "sceptile": "sceptilite",
    "blaziken": "blazikenite", "swampert": "swampertite",
    "gardevoir": "gardevoirite", "sableye": "sablenite",
    "mawile": "mawilite", "aggron": "aggronite", "medicham": "medichamite",
    "manectric": "manectite", "sharpedo": "sharpedonite",
    "camerupt": "cameruptite", "altaria": "altarianite",
    "banette": "banettite", "absol": "absolite", "glalie": "glalitite",
    "salamence": "salamencite", "metagross": "metagrossite",
    "latias": "latiasite", "latios": "latiosite", "lopunny": "lopunnite",
    "garchomp": "garchompite", "lucario": "lucarionite",
    "abomasnow": "abomasite", "gallade": "galladite", "audino": "audinite",
    "diancie": "diancite",
    # Legends: Z-A and its Mega Dimension DLC
    "clefable": "clefablite", "victreebel": "victreebelite",
    "starmie": "starminite", "dragonite": "dragoninite",
    "meganium": "meganiumite", "feraligatr": "feraligite",
    "skarmory": "skarmorite", "froslass": "froslassite",
    "heatran": "heatranite", "darkrai": "darkranite",
    "emboar": "emboarite", "excadrill": "excadrite",
    "scolipede": "scolipite", "scrafty": "scraftinite",
    "eelektross": "eelektrossite", "chandelure": "chandelurite",
    "chesnaught": "chesnaughtite", "delphox": "delphoxite",
    "greninja": "greninjite", "pyroar": "pyroarite", "floette": "floettite",
    "malamar": "malamarite", "barbaracle": "barbaracite",
    "dragalge": "dragalgite", "hawlucha": "hawluchanite",
    "zygarde": "zygardite", "drampa": "drampanite", "zeraora": "zeraorite",
    "falinks": "falinksite", "raichu": "raichunite",
    "chimecho": "chimechite", "staraptor": "staraptite",
    "golurk": "golurkite", "meowstic": "meowsticite",
    "crabominable": "crabominite", "golisopod": "golisopite",
    "magearna": "magearnite", "scovillain": "scovillainite",
    "glimmora": "glimmoranite", "tatsugiri": "tatsugirinite",
    "baxcalibur": "baxcalibrite",
}
_PRIMAL_ORBS = {"groudon": "red-orb", "kyogre": "blue-orb"}

# Item names PokeAPI spells without punctuation.
_ITEM_DISPLAY_NAMES = {
    "kings-rock": "King's Rock", "leaders-crest": "Leader's Crest",
    "up-grade": "Upgrade", "dubious-disc": "Dubious Disc",
    # form-change items (the form-change tree labels use these)
    "dna-splicers": "DNA Splicers",
    "n-solarizer": "N-Solarizer", "n-lunarizer": "N-Lunarizer",
    "ultranecrozium-z": "Ultraganium Z",
    "reins-of-unity": "Reins of Unity",
    "prison-bottle": "Prison Bottle",
    "reveal-glass": "Reveal Glass",
    "rotom-catalog": "Rotom Catalogue",
    "adamant-crystal": "Adamant Crystal",
    "lustrous-globe": "Lustrous Globe",
    "griseous-orb": "Griseous Orb", "griseous-core": "Griseous Core",
    "rusted-sword": "Rusted Sword", "rusted-shield": "Rusted Shield",
    "rustor-core": "Rustor Core", "bug-core": "Bug Core",
    "ghost-core": "Ghost Core", "shadow-core": "Shadow Core",
}


def _item_display(slug):
    return _ITEM_DISPLAY_NAMES.get(slug) or _pretty(slug)


# PokeAPI spells a few moves the way the games print them in a particular
# language; the display name is the canonical English one.
_MOVE_DISPLAY_NAMES = {"percuision": "Percussion"}


def _move_display(slug):
    return _MOVE_DISPLAY_NAMES.get(slug) or _pretty(slug)


def _mega_stone_for(form_name, species_name):
    """The Mega Stone that turns a Pokémon into this Mega form ("charizard-
    mega-x" -> "charizardite-x"), or None (Mega Rayquaza has none)."""
    base, sep, rest = (form_name or "").partition("-mega")
    if not sep:
        return None
    variant = rest.lstrip("-")
    stem = _MEGA_STONE_STEMS.get(species_name or base)
    if not stem:
        return None
    for candidate in ((stem + "-" + variant) if variant else None, stem):
        if candidate and candidate in MEGA_STONES:
            return candidate
    return None


# The item a form change needs the Pokémon to hold, so the team builder can
# pre-equip it when the form is chosen. Mega forms take their Mega Stone
# (Mega Rayquaza needs none); Primal forms their orb; the Origin forms their
# orb. G-Max / Eternamax / Tera need no held item (they trigger from the
# battle, not a held item).
# The plate for each Arceus type form. The base (Normal) Arceus and the
# "unknown" type take the Blank Plate — but the Blank Plate only *exists* in
# Legends: Arceus, so in every other game the "unknown" Arceus is just the
# default Arceus with no plate.
_ARCEUS_PLATES = {
    "normal": "blank-plate",
    "fire": "flame-plate", "water": "splash-plate",
    "grass": "meadow-plate", "electric": "zap-plate",
    "ice": "icicle-plate", "fighting": "fist-plate",
    "poison": "toxic-plate", "ground": "earth-plate",
    "flying": "sky-plate", "psychic": "mind-plate",
    "ghost": "spooky-plate", "dark": "dread-plate",
    "steel": "iron-plate", "rock": "stone-plate",
    "dragon": "draco-plate", "bug": "insect-plate",
    "fairy": "pixie-plate",
}

# The Orb a fully-evolved Dragon-God Origin form is held with.
_ORIGIN_ORBS = {
    "dialga": "adamant-orb", "palkia": "lustrous-orb", "giratina": "griseous-orb",
}

# The item a Crowned form is held with (the Rusted Sword / Shield it evolves
# from — in SV it is a held item for the Crowned form).
_CROWNED_ITEMS = {
    "zacian": "rusted-sword", "zamazenta": "rusted-shield",
}

# Forms made by *fusing* with another Pokémon using a Key Item. The Key Item is
# not held during the form, so we equip it to represent the transformation.
# (DNA Splicers fuse Kyurem with Black/White Kyurem; the Solarizer / Lunarizer
# fuse Necrozma with Solgaleo / Lunala.) Names are the plain item slugs the
# item search returns; the slot icon falls back to --held / --merge when the
# plain file has no sprite.
_KEY_ITEM_FORMS = {
    "kyurem": "dna-splicers", "kyurem-black": "dna-splicers",
    "kyurem-white": "dna-splicers",
    "necrozma-dawn": "n-lunarizer",
    "necrozma-dusk": "n-solarizer",
    # The Prison Bottle is what frees Hoopa (Confined -> Unbound) and back.
    "hoopa": "prison-bottle", "hoopa-unbound": "prison-bottle",
    # The Reins of Unity fuse Calyrex with Glastrier (Ice Rider) or Spectrier
    # (Shadow Rider) — not the Freezall / Great Horn those two carry.
    "calyrex-ice": "reins-of-unity", "calyrex-shadow": "reins-of-unity",
    # The Reveal Glass switches the genies between their Incarnate and
    # Therian forms.
    "tornadus": "reveal-glass", "tornadus-therian": "reveal-glass",
    "thundurus": "reveal-glass", "thundurus-therian": "reveal-glass",
    "landorus": "reveal-glass", "landorus-therian": "reveal-glass",
    "enamorus": "reveal-glass", "enamorus-therian": "reveal-glass",
}

# Ultra Necrozma is the exception among the fusions: it *holds* its Z-Crystal
# to become Ultra, so it needs the item held (not just equipped).
_HELD_KEY_FORMS = {
    "necrozma-ultra": "ultranecrozium-z",
}


def form_required_item(form_name, game=None):
    """The item this form needs equipped, so the team builder can pre-equip it
    when the form is chosen. Returns the item slug, or None.

    ``game`` is the selected game slug ("" = All games). It matters for one
    case: Arceus's Blank Plate only exists in Legends: Arceus, so the
    "unknown" Arceus form is plate-less in every other game.
    """
    name = (form_name or "").lower()
    if "-mega" in name:
        species = name.split("-mega")[0]
        return _mega_stone_for(name, species)
    if "-primal" in name:
        return _PRIMAL_ORBS.get(name.split("-primal")[0])
    if "-origin" in name:
        return _ORIGIN_ORBS.get(name.split("-origin")[0])
    if "-crowned" in name:
        return _CROWNED_ITEMS.get(name.split("-crowned")[0])
    if name in _HELD_KEY_FORMS:
        return _HELD_KEY_FORMS[name]
    if name in _KEY_ITEM_FORMS:
        return _KEY_ITEM_FORMS[name]
    if name.startswith("arceus"):
        if name == "arceus":
            return None  # the base Arceus carries no plate
        type_ = name.split("-")[1]
        return _ARCEUS_PLATES.get(type_)
    return None


_SPECIES_CACHE = {}               # species name -> (time fetched, record)
_SPECIES_CACHE_SECONDS = 3600


def _fetch_species_cached(species_name):
    """_fetch_species, remembered for an hour: one evolution line means a
    species lookup for every Pokémon in it."""
    hit = _SPECIES_CACHE.get(species_name)
    if hit and time.time() - hit[0] < _SPECIES_CACHE_SECONDS:
        return hit[1]
    data = _fetch_species(species_name)
    if data:
        _SPECIES_CACHE[species_name] = (time.time(), data)
    return data


_SHORT_TRIGGER = {
    "trade": "Trade", "shed": "Shed", "spin": "Spin",
    "tower-of-two-fists": "Tower", "three-critical-hits": "3 crits",
    "take-damage": "Damage", "agile-style-move": "Agile move",
    "strong-style-move": "Strong move", "recoil-damage": "Recoil",
    "use-move": "Move", "other": "Special",
}


def _evolution_label(d):
    """What goes above the arrow for one evolution_details record:
    {"text", "sub", "item", "item_name", "item_sprite", "title"}.
    text is the big part ("16", "Trade", "Friendship"), sub the small
    condition under it ("night", "♀"), item an Items-tab link."""
    def name(key):
        return ((d.get(key) or {}).get("name")) or ""

    trigger = name("trigger")
    if _evolution_is_special(d):
        return {
            "text": "Special", "sub": "See Game Info tab", "special": True,
            "item": "", "item_name": "", "item_sprite": "",
            "title": _evolution_method(d),
        }
    item = name("item") if trigger == "use-item" else ""
    item = item or name("held_item")

    text = ""
    used = set()          # conditions already said by the big text
    if trigger == "use-item":
        text = "" if item else "Item"
    elif trigger == "level-up":
        if d.get("min_level"):
            text = str(d["min_level"])
        elif d.get("min_happiness"):
            text = "Friendship"
            used.add("happiness")
        elif d.get("min_affection"):
            text = "Affection"
            used.add("affection")
        elif d.get("min_beauty"):
            text = "Beauty"
            used.add("beauty")
        elif name("known_move"):
            text = "Move"
        elif name("location"):
            text = "Place"
        else:
            text = "" if item else "Level up"
    else:
        text = _SHORT_TRIGGER.get(trigger) or _pretty(trigger) or "Special"

    sub = []
    if trigger == "spin" and _spin_text(d, short=True):
        sub.append(_spin_text(d, short=True))   # Alcremie: way + duration
    if d.get("min_happiness") and "happiness" not in used:
        sub.append("friendship")
    if d.get("min_affection") and "affection" not in used:
        sub.append("affection")
    if d.get("min_beauty") and "beauty" not in used:
        sub.append("beauty")
    if d.get("time_of_day"):
        sub.append(d["time_of_day"])
    if d.get("gender") in (1, 2):
        sub.append("♀" if d["gender"] == 1 else "♂")
    if name("known_move"):
        sub.append(_pretty(name("known_move")))
    if name("known_move_type"):
        sub.append("%s move" % _pretty(name("known_move_type")))
    if name("location"):
        sub.append(_pretty(name("location")))
    stats = d.get("relative_physical_stats")
    if stats is not None:
        sub.append({1: "Atk > Def", -1: "Def > Atk", 0: "Atk = Def"}
                   .get(stats, ""))
    if name("party_species"):
        sub.append("with " + _pretty(name("party_species")))
    if name("party_type"):
        sub.append("with %s-type" % _pretty(name("party_type")))
    if name("trade_species"):
        sub.append("for " + _pretty(name("trade_species")))
    if d.get("needs_overworld_rain"):
        sub.append("rain")
    if d.get("turn_upside_down"):
        sub.append("upside down")

    return {
        "text": text,
        "sub": ", ".join(s for s in sub if s),
        "item": item,
        "item_name": _item_display(item) if item else "",
        "item_sprite": (ITEM_SPRITE_BASE + item + ".png") if item else "",
        "title": _evolution_method(d),
    }


def _evolution_labels(details):
    """The labels above one arrow, one per different way to evolve."""
    details = [d for d in details or [] if isinstance(d, dict)]
    # The Linking Cord (a Legends: Arceus item) is offered by PokeAPI as a
    # separate "use-item" record next to a bare trade. Outside LA a trade is
    # just a trade, so drop the cord when a plain trade is also on record
    # (_label_groups re-adds it for the LA group).
    bare_trade = any(
        (d.get("trigger") or {}).get("name") == "trade"
        and not (d.get("item") or {}).get("name")
        for d in details)
    labels, seen = [], set()
    for d in details:
        if (bare_trade
                and (d.get("trigger") or {}).get("name") == "use-item"
                and (d.get("item") or {}).get("name") == "linking-cord"):
            continue
        lab = _evolution_label(d)
        key = (lab["text"], lab["sub"], lab["item"])
        if key not in seen:
            seen.add(key)
            labels.append(lab)
    return labels or [{
        "text": "Special", "sub": "See Game Info tab", "special": True,
        "item": "", "item_name": "", "item_sprite": "", "title": "Special",
    }]


# ---- regional forms in the evolution line ----------------------------------
# Pokémon with a regional form get it drawn as its own sprite and its own
# line (Alolan Vulpix -> Alolan Ninetales) instead of reusing the normal
# sprites. Each entry is (region, (species, regional variety or None,
# [evolutions...])). A line that starts with a regional variety is a line of
# its own, below the normal one. A line that starts with None is a regional
# evolution of a normal Pokémon (Quilava -> Hisuian Typhlosion), so it hangs
# off that Pokémon as another branch.
_REGION_ADJ = {
    "alola": "Alolan", "galar": "Galarian", "hisui": "Hisuian",
    "paldea": "Paldean",
}
# The games each region's forms exist in (edit here if one is missing).
_REGION_GAMES = {
    "alola": {"sun-moon", "ultra-sun-ultra-moon",
              "lets-go-pikachu-lets-go-eevee", "scarlet-violet",
              "champions"},
    "galar": {"sword-shield", "scarlet-violet", "champions"},
    "hisui": {"legends-arceus", "scarlet-violet", "champions"},
    "paldea": {"scarlet-violet", "champions"},
}
# Games a regional form (or what only it evolves into) is in on top of its
# region's games (Hisuian Qwilfish and Overqwil are in Legends Z-A).
_REGIONAL_EXTRA_GAMES = {
    "qwilfish-hisui": {"legends-za"},
    "overqwil": {"legends-za"},
    # Galarian Slowpoke (Side Mission 39 / Hyperspace Lumiose) and its
    # evolutions are in Legends: Z-A (Bulbapedia, Galarian form)
    "slowpoke-galar": {"legends-za"},
    "slowbro-galar": {"legends-za"},
    "slowking-galar": {"legends-za"},
    # Alolan / Galarian Meowth (Hyperspace Lumiose) and what they evolve into
    "meowth-alola": {"legends-za"},
    "persian-alola": {"legends-za"},
    "meowth-galar": {"legends-za"},
    "perrserker": {"legends-za"},
}
_REGIONAL_LINES = [
    ("alola", ("rattata", "rattata-alola", [("raticate", "raticate-alola", [])])),
    ("alola", ("sandshrew", "sandshrew-alola", [("sandslash", "sandslash-alola", [])])),
    ("alola", ("vulpix", "vulpix-alola", [("ninetales", "ninetales-alola", [])])),
    ("alola", ("diglett", "diglett-alola", [("dugtrio", "dugtrio-alola", [])])),
    ("alola", ("meowth", "meowth-alola", [("persian", "persian-alola", [])])),
    ("alola", ("geodude", "geodude-alola", [("graveler", "graveler-alola", [
        ("golem", "golem-alola", [])])])),
    ("alola", ("grimer", "grimer-alola", [("muk", "muk-alola", [])])),
    ("alola", ("pikachu", None, [("raichu", "raichu-alola", [])])),
    ("alola", ("exeggcute", None, [("exeggutor", "exeggutor-alola", [])])),
    ("alola", ("cubone", None, [("marowak", "marowak-alola", [])])),
    ("galar", ("meowth", "meowth-galar", [("perrserker", None, [])])),
    ("galar", ("ponyta", "ponyta-galar", [("rapidash", "rapidash-galar", [])])),
    ("galar", ("slowpoke", "slowpoke-galar", [
        ("slowbro", "slowbro-galar", []),
        ("slowking", "slowking-galar", [])])),
    ("galar", ("farfetchd", "farfetchd-galar", [("sirfetchd", None, [])])),
    ("galar", ("mime-jr", None, [("mr-mime", "mr-mime-galar", [
        ("mr-rime", None, [])])])),
    ("galar", ("corsola", "corsola-galar", [("cursola", None, [])])),
    ("galar", ("zigzagoon", "zigzagoon-galar", [("linoone", "linoone-galar", [
        ("obstagoon", None, [])])])),
    ("galar", ("yamask", "yamask-galar", [("runerigus", None, [])])),
    ("galar", ("darumaka", "darumaka-galar", [
        ("darmanitan", "darmanitan-galar-standard", [])])),
    ("galar", ("koffing", None, [("weezing", "weezing-galar", [])])),
    ("hisui", ("growlithe", "growlithe-hisui", [("arcanine", "arcanine-hisui", [])])),
    ("hisui", ("voltorb", "voltorb-hisui", [("electrode", "electrode-hisui", [])])),
    ("hisui", ("qwilfish", "qwilfish-hisui", [("overqwil", None, [])])),
    ("hisui", ("sneasel", "sneasel-hisui", [("sneasler", None, [])])),
    ("hisui", ("zorua", "zorua-hisui", [("zoroark", "zoroark-hisui", [])])),
    ("hisui", ("basculin", "basculin-white-striped", [("basculegion", None, [])])),
    ("hisui", ("quilava", None, [("typhlosion", "typhlosion-hisui", [])])),
    ("hisui", ("dewott", None, [("samurott", "samurott-hisui", [])])),
    ("hisui", ("dartrix", None, [("decidueye", "decidueye-hisui", [])])),
    ("hisui", ("petilil", None, [("lilligant", "lilligant-hisui", [])])),
    ("hisui", ("rufflet", None, [("braviary", "braviary-hisui", [])])),
    ("hisui", ("bergmite", None, [("avalugg", "avalugg-hisui", [])])),
    ("hisui", ("goomy", None, [("sliggoo", "sliggoo-hisui", [
        ("goodra", "goodra-hisui", [])])])),
    ("paldea", ("wooper", "wooper-paldea", [("clodsire", None, [])])),
]
# What a regional step needs instead of what PokeAPI's chain says (it only
# knows the species): (from, to) -> item.
_REGIONAL_EVO_ITEMS = {
    ("slowpoke-galar", "slowbro-galar"): "galarica-cuff",
    ("slowpoke-galar", "slowking-galar"): "galarica-wreath",
    ("darumaka-galar", "darmanitan-galar-standard"): "ice-stone",
    # Kantonian Vulpix needs a Fire Stone (the chain's own step); the Alolan
    # one needs an Ice Stone
    ("vulpix-alola", "ninetales-alola"): "ice-stone",
    ("sandshrew-alola", "sandslash-alola"): "ice-stone",
    ("voltorb-hisui", "electrode-hisui"): "leaf-stone",
}


def _regional_walk(node):
    yield node
    for kid in node[2]:
        for n in _regional_walk(kid):
            yield n


# Every regional form that has a place in an evolution line. The Details tab
# leaves them out of its Form buttons, since the line shows them.
REGIONAL_VARIETIES = {
    n[1] for _, spec in _REGIONAL_LINES for n in _regional_walk(spec) if n[1]
} | {"darmanitan-galar-zen"}
# Mega Evolutions, Primal Reversions and Gigantamax forms are in the line too
_TRANSFORM_TOKENS = {"mega", "gmax", "primal", "eternamax"}


# Shown in the evolution line AND as a Form button (Basculin's three striped
# forms are all buttons, on every Basculin page; Qwilfish gets Johtoian /
# Hisuian buttons)
_FORM_BUTTON_TOO = {"basculin-white-striped", "qwilfish-hisui",
                    "farfetchd-galar"}


# Pumpkaboo -> Gourgeist: each size is a line of its own in the evolution
# tree (Small | Average, then Large | Super), so there are no Form buttons.
_SIZE_LINES = {"pumpkaboo": ("gourgeist", ("small", "average", "large", "super"))}
_SIZE_FORM_VARIETIES = {
    "%s-%s" % (sp, size)
    for base, (evo, sizes) in _SIZE_LINES.items()
    for sp in (base, evo) for size in sizes
}


# Flabébé -> Floette -> Florges: one line per flower colour in the tree.
_COLOR_LINE = ("flabebe", "floette", "florges")


def _color_node(sp, species, data, name, label, rec, is_base):
    """A tree node for one colour of a cosmetic-form species."""
    sid = (species or {}).get("id")
    pid = data.get("id")
    pretty = _pretty_name(sp, sp)
    if is_base:
        icons = _sprite_candidates(pid)
    else:
        raw = (rec or {}).get("sprites") or {}
        front = raw.get("front_default") or ""
        stem = form_stem(name, pid, sp)
        home = (form_home_url(stem) if stem != str(pid) else "") \
            or HOME_SPRITE_URL.format(pid)
        icons = [u for u in (home, front) if u]
    return {
        "slug": sp,
        # the colours have no page of their own: they open the species page
        "q": sp, "form": name,
        "name": "%s %s" % (label, pretty),
        "sprite": icons[0] if icons else "",
        "sprite_alt": " ".join(icons[1:]),
        "gen": _species_generation(sid) if sid else 1,
        "mega": False, "current": False,
        "games": _species_games(species, sid), "branches": [],
    }


def _color_lines(tree, species_of):
    """One Flabébé -> Floette -> Florges line per colour, or None."""
    if not all(sp in species_of for sp in _COLOR_LINE):
        return None
    forms, datas = {}, {}
    for sp in _COLOR_LINE:
        datas[sp] = _get_pokemon_json(sp)
        if not datas[sp]:
            return None
        forms[sp] = _cosmetic_forms(sp, datas[sp])
    if len(forms["flabebe"]) < 2:
        return None

    def by_label(sp):
        return {l.casefold(): (n, l, r) for n, l, r in forms[sp]}

    maps = {sp: by_label(sp) for sp in _COLOR_LINE}
    # the arrows' labels come from the normal line
    b1 = tree["branches"][0]
    b2 = b1["node"]["branches"][0] if b1["node"]["branches"] else None
    if b2 is None:
        return None
    lines = []
    for i, (name, label, rec) in enumerate(forms["flabebe"]):
        nodes = []
        for sp in _COLOR_LINE:
            hit = maps[sp].get(label.casefold())
            if hit is None:
                break
            n, l, r = hit
            nodes.append(_color_node(
                sp, species_of.get(sp), datas[sp], n, l, r,
                n == forms[sp][0][0]))
        if len(nodes) < len(_COLOR_LINE):
            continue
        nodes[1]["branches"] = [{"labels": b2["labels"], "node": nodes[2]}]
        nodes[0]["branches"] = [{"labels": b1["labels"], "node": nodes[1]}]
        lines.append(nodes[0])
    return lines if len(lines) >= 2 else None


def _in_evolution_line(name):
    """True for a form the evolution line shows (so no Form button)."""
    if name in _FORM_BUTTON_TOO:
        return False
    if name in _FORM_EVO_VARIETIES or name in _SIZE_FORM_VARIETIES:
        # a form-evolution form (Urshifu): fixed by the evolution, no swap
        return True
    return name in REGIONAL_VARIETIES or bool(
        set((name or "").split("-")) & _TRANSFORM_TOKENS)


# Pokémon that only evolve from a regional form (Perrserker, Sirfetchd...):
# the normal line leaves them out.
_REGIONAL_ONLY = set()
for _region, _spec in _REGIONAL_LINES:
    for _kid in _spec[2]:
        for _n in _regional_walk(_kid):
            if _n[1] is None:
                _REGIONAL_ONLY.add(_n[0])


def _transformation_name(variety, species_slug):
    """"charizard-mega-x" -> "Mega Charizard X", "kyogre-primal" -> "Primal
    Kyogre"."""
    sp = _pretty(species_slug)
    rest = variety[len(species_slug) + 1:] if variety.startswith(
        species_slug + "-") else ""
    parts = rest.split("-") if rest else []
    if parts and parts[0] == "mega":
        return "Mega " + sp + (" " + parts[1].upper() if len(parts) > 1 else "")
    if parts and parts[0] == "primal":
        return "Primal " + sp
    if "eternamax" in parts:
        return "Eternamax " + sp
    if "gmax" in parts:
        # "toxtricity-amped-gmax" -> "Gigantamax Toxtricity (Amped)"
        extra = " ".join(p for p in parts if p != "gmax").title()
        return "Gigantamax " + sp + (" (%s)" % extra if extra else "")
    return _pretty(variety)


# A Mega that only the Pokémon's other form can reach: Mega Floette needs the
# Eternal Flower Floette, not the Floette of the normal line. It is drawn as its
# own line below the normal one: base form -> (variety name, label).
_MEGA_BASE_FORMS = {
    "floette-mega": ("floette-eternal", "Eternal Flower"),
}


def _transformation_branches(slug, species, species_gen):
    """Mega Evolution / Primal Reversion branches of one Pokémon: the forms
    PokeAPI lists as varieties of its species, each reached with a Mega Stone
    or Orb (Mega Rayquaza with the move Dragon Ascent).

    Returns (branches, extra_lines): a Mega that needs another form of the
    Pokémon (_MEGA_BASE_FORMS) is not a branch of it, but sits under a node
    for that form, which is returned as a line of its own."""
    out = []
    extras = {}              # base form's variety name -> its node
    varieties = {
        (v.get("pokemon") or {}).get("name"): v.get("pokemon") or {}
        for v in species.get("varieties") or []
    }
    for v in species.get("varieties") or []:
        vp = v.get("pokemon") or {}
        vname = vp.get("name") or ""
        tokens = vname.split("-")
        if "mega" in tokens:
            item = _mega_stone_for(vname, slug)
            title = "Hold %s to Mega Evolve" % (
                _item_display(item) if item else "its Mega Stone")
        elif "primal" in tokens:
            item = _PRIMAL_ORBS.get(slug)
            title = "Hold the %s for Primal Reversion" % (
                _item_display(item) if item else "Orb")
        elif "gmax" in tokens:
            item = None
            title = "Dynamax into its Gigantamax form"
        elif "eternamax" in tokens:
            item = None
            title = "Eternamax: its Dynamax form"
        else:
            continue
        vid = _id_from_url(vp.get("url"))
        icons = _sprite_candidates(vid)
        label = {
            "text": "", "sub": "", "item": item or "",
            "item_name": _item_display(item) if item else "",
            "item_sprite": (ITEM_SPRITE_BASE + item + ".png") if item else "",
            "title": title, "move": "",
        }
        if "gmax" in tokens or "eternamax" in tokens:
            # no item: the Dynamax logo goes above the arrow
            label.update(dynamax=True)
        elif not item:
            if vname == "rayquaza-mega":
                label.update(text="Dragon Ascent", move="dragon-ascent",
                             title="Know Dragon Ascent to Mega Evolve")
            else:
                label.update(text="Mega", title="Mega Evolution")
        branch = {
            "labels": [label],
            "node": {
                "slug": slug, "q": vname, "form": vname,
                "name": _transformation_name(vname, slug),
                "sprite": icons[0] if icons else "",
                "sprite_alt": " ".join(icons[1:]),
                "gen": species_gen, "mega": True,
                # the games this form exists in (a Mega is not in Sword /
                # Shield...), so the page can grey it out
                "games": [vg for vg, _ in VERSION_GROUPS
                          if _form_in_game(vname, vg)],
                "gated": True,
                "branches": [], "current": False,
            },
        }
        base = _MEGA_BASE_FORMS.get(vname)
        if not base:
            out.append(branch)
            continue
        base_name, base_label = base
        node = extras.get(base_name)
        if node is None:
            bp = varieties.get(base_name) or {}
            bid = _id_from_url(bp.get("url"))
            base_icons = _sprite_candidates(bid)
            node = extras[base_name] = {
                "slug": slug, "q": base_name, "form": base_name,
                "name": "%s %s" % (base_label, _pretty(slug)),
                "sprite": base_icons[0] if base_icons else "",
                "sprite_alt": " ".join(base_icons[1:]),
                "gen": species_gen, "mega": False, "games": [],
                "branches": [], "current": False,
            }
        node["branches"].append(branch)
    return out, list(extras.values())


def _species_games(species, species_id):
    """Games (newest first) a species is in, read from the Pokedexes it is
    listed in. [] when PokeAPI has no Pokedex list for it."""
    dexes = [(d.get("pokedex") or {}).get("name", "")
             for d in species.get("pokedex_numbers") or []]
    if not dexes:
        return []
    games = {vg for vg, _ in VERSION_GROUPS
             if any(_dex_matches(vg, d) for d in dexes)}
    # BDSP's own dex is the Sinnoh one, but the games hold every Pokemon
    # up to Gen 4
    if _species_generation(species_id) <= 4:
        games.add("brilliant-diamond-shining-pearl")
    return [vg for vg, _ in VERSION_GROUPS if vg in games]


def _base_form_games(species, species_id, data):
    """The games a base form is in, from the same source the detail page uses
    for its own game list: its move learnsets (or its sprites when it has no
    moves), plus the games PokeAPI only records through the Pokedex list
    (Champions, Z-A) and its sprite renders.

    This is what a base-form node of the evolution tree greys against, so a
    Pokémon that the detail page shows as being in the selected game is never
    greyed out in the tree. (The older _species_games read only the Pokedex
    list, which omits Alola / Hoenn for many Gen-6 Pokémon — that is what
    greyed out Froakie / Frogadier in Sun / Moon.)"""
    present = set()
    if isinstance(data, dict):
        # exactly the "present" set the detail page builds for its own game
        # list: the ENRICHED move learnsets (which carry the version groups the
        # raw record omits — raw `data["moves"]` has none in the committed
        # seed), falling back to the sprite generations when there are none.
        # Sourcing from the same place is what keeps a node from being greyed
        # out in a game the detail page says the Pokémon is in.
        vgs = {m.get("version_group")
               for m in _moves_to_show(data, species)}
        vgs.discard(None)
        sprites = _sprites_by_gen(
            (data.get("sprites") or {}), merge_aliases=True)
        present = vgs or set(sprites)
        if "legends-za" in sprites:
            present.add("legends-za")
        if "champions" in sprites:
            present.add("champions")
    present |= _extra_games(species)
    # BDSP holds every Pokémon up to Generation 4
    if _species_generation(species_id) <= 4:
        present.add("brilliant-diamond-shining-pearl")
    return [vg for vg, _ in VERSION_GROUPS if vg in present]


# ---- the compact evolution list (lines with many branches) -------------------
# A line that splits into more than this many branches (Eevee: eight
# evolutions and Gigantamax) is not drawn as a tree, which would be far wider
# and taller than the rest of the page. The Details tab lists the methods
# instead, only the ones that work in the game selected on the page.
_COMPACT_BRANCHES = 3

# Some steps work differently from game to game. When a step lists both ways,
# each way is tied to the games it works in:
#  - Leafeon / Glaceon: level up near a Moss Rock / Ice Rock in the games up to
#    Generation 7 (and BDSP), a Leaf Stone / Ice Stone in the newer ones
#  - Sylveon: affection in Generations 6 and 7, friendship from Generation 8
_ROCK_ITEMS = {"leaf-stone": "Moss Rock", "ice-stone": "Ice Rock"}
# where each of those rocks is, by generation of the game ({} = any)
_ROCK_PLACES = {
    "eterna-forest": {4, "bdsp"}, "route-217": {4, "bdsp"},
    "pinwheel-forest": {5}, "twist-mountain": {5},
    "kalos-route-20": {6}, "frost-cavern": {6},
    "lush-jungle": {7}, "mount-lanakila": {7},
}


def _rock_game(vg, places):
    """True when game `vg` is one of the games `places` (generation numbers,
    or "bdsp") stands for."""
    if vg == "brilliant-diamond-shining-pearl":
        return "bdsp" in places
    return GAME_GENERATION.get(vg, 9) in places


# Evolutions that only work in Legends Arceus (use a strong / agile style move)
_STYLE_TRIGGERS = {"strong-style-move", "agile-style-move"}


def _ok_games(d, details, games):
    """The games (from `games`) in which the way to evolve `d` works, when a
    step lists several ways: a rock or a stone, affection or friendship, a
    style move in Legends Arceus or something else in the other games."""
    def name(x, key):
        return ((x.get(key) or {}).get("name")) or ""

    has_place = any(name(x, "location") for x in details)
    has_item = any(name(x, "trigger") == "use-item" for x in details)
    has_aff = any(x.get("min_affection") for x in details)
    has_hap = any(x.get("min_happiness") for x in details)
    has_style = any(name(x, "trigger") in _STYLE_TRIGGERS for x in details)
    old_rock = {vg for vg in games
                if GAME_GENERATION.get(vg, 9) <= 7
                or vg == "brilliant-diamond-shining-pearl"}
    place = name(d, "location")
    if name(d, "trigger") in _STYLE_TRIGGERS:
        return [vg for vg in games if vg == "legends-arceus"]
    if place and has_item:
        where = _ROCK_PLACES.get(place)
        return [vg for vg in games if vg in old_rock
                and (where is None or _rock_game(vg, where))]
    if name(d, "trigger") == "use-item" and has_place:
        return [vg for vg in games if vg not in old_rock]
    if d.get("min_affection") and has_hap:
        return [vg for vg in games if GAME_GENERATION.get(vg, 9) in (6, 7)]
    if d.get("min_happiness") and has_aff:
        return [vg for vg in games
                if GAME_GENERATION.get(vg, 9) not in (6, 7)]
    if has_style:
        # the other ways are for the games after Legends Arceus
        return [vg for vg in games if vg != "legends-arceus"]
    return list(games)


def _label_groups(details, games, ring=False):
    """The labels of one arrow for each way the step works in the different
    games: [{"games": [...], "labels": [...]}], the group of the newest game
    first. Games that share the same ways share a group. The page shows the
    group of the selected game only."""
    details = [d for d in details or [] if isinstance(d, dict)]
    games = list(games or [])
    if not details or not games:
        return []
    ok = [_ok_games(d, details, games) for d in details]
    by_set = {}
    for g in games:
        idx = tuple(i for i, o in enumerate(ok) if g in o)
        if not idx:
            idx = tuple(range(len(details)))     # no way on record: all
        by_set.setdefault(idx, []).append(g)
    groups = []
    for idx, gs in by_set.items():
        subset = [details[i] for i in idx]
        labels = _ring_labels(subset) if ring else _evolution_labels(subset)
        groups.append({"games": gs, "labels": labels})
    # A bare trade evolution can also be done with the Linking Cord, but that
    # item only exists in Legends: Arceus — every other game is a plain trade.
    # The cord is dropped from the labels above, so carve the LA game out of
    # its group and give it its own group whose trade label carries the cord.
    if not ring and "legends-arceus" in games:
        bare_trade = any(
            (d.get("trigger") or {}).get("name") == "trade"
            and not (d.get("item") or {}).get("name")
            for d in details)
        if bare_trade:
            # Carve Legends: Arceus out of its group and give it its own
            # group (its trade label carries the Linking Cord). The new
            # groups are collected in a separate list and `groups` is
            # extended afterwards: appending to `groups` while iterating it
            # (the old code) looped forever, because each carved-out group
            # contains "legends-arceus" and was re-processed on the next
            # pass, growing the list without bound — the gengar/abra 502.
            new_groups = []
            for grp in groups:
                if "legends-arceus" not in grp["games"]:
                    continue
                grp["games"] = [g for g in grp["games"]
                                if g != "legends-arceus"]
                la = []
                for l in grp["labels"]:
                    if not l.get("item") and (l.get("text") == "Trade"
                                             or not l.get("text")):
                        la.append({**l, "text": "Trade",
                                   "item": "linking-cord",
                                   "item_name": "Linking Cord",
                                   "item_sprite": (ITEM_SPRITE_BASE
                                                   + "linking-cord.png")})
                    else:
                        la.append(l)
                new_groups.append({"games": ["legends-arceus"], "labels": la})
            groups.extend(new_groups)
    return groups


def _evolution_step_methods(details, games):
    """The ways one evolution step works, each with the games it works in:
    [{"text", "games"}], the games taken from `games` (the games the
    evolved Pokémon is in). Ways that read the same are joined."""
    def name(d, key):
        return ((d.get(key) or {}).get("name")) or ""

    details = details or []
    has_place = any(name(d, "location") for d in details)
    has_item = any(name(d, "trigger") == "use-item" for d in details)
    old_rock = {vg for vg in games
                if GAME_GENERATION.get(vg, 9) <= 7
                or vg == "brilliant-diamond-shining-pearl"}
    out = []
    for d in details:
        place = name(d, "location")
        text = _evolution_method(d)
        if place and has_item:
            stone = next((name(o, "item") for o in details
                          if name(o, "trigger") == "use-item"), "")
            rock = _ROCK_ITEMS.get(stone)
            if rock:
                text = "Level up near the %s (%s)" % (rock, _pretty(place))
        ok = _ok_games(d, details, games)
        if not ok:
            continue
        for row in out:
            if row["text"] == text:
                row["games"] = [g for g in games
                                 if g in set(row["games"]) | set(ok)]
                break
        else:
            out.append({"text": text, "games": ok})
    # a game none of the records above covers (no rock place on record for it)
    # still gets a way to evolve
    covered = {g for row in out for g in row["games"]}
    missing = [g for g in games if g not in covered]
    if missing and details:
        stone = next((name(o, "item") for o in details
                      if name(o, "trigger") == "use-item"), "")
        rock = _ROCK_ITEMS.get(stone) if has_place else None
        near = [g for g in missing if g in old_rock] if rock else []
        if near:
            out.append({"text": "Level up near the %s" % rock, "games": near})
        rest = [g for g in missing if g not in near]
        if rest:
            joined = " or ".join(dict.fromkeys(
                _evolution_method(d) for d in details)) or "Special"
            out.append({"text": joined, "games": rest})
    return out


def _evolution_methods(tree, edge_details):
    """The compact evolution list of a line with many branches:

        {"root": {...the first Pokémon...},
         "rows": [{"name", "slug", "q", "form", "sprite", "sprite_alt",
                  "mega", "current", "games", "methods": [{"text",
                  "games"}]}]}

    One row per Pokémon (or Mega / Gigantamax form) the line leads to from its
    first Pokémon. The page shows the rows and methods of the selected game."""
    def games_of(node):
        # no Pokédex list for it: every game from its generation on
        return node.get("games") or [
            vg for vg, _ in VERSION_GROUPS
            if GAME_GENERATION.get(vg, 9) >= (node.get("gen") or 1)]

    rows = []
    for b in tree["branches"]:
        node = b["node"]
        games = games_of(node)
        if node.get("mega"):
            methods = [{"text": l["title"], "games": games}
                       for l in b["labels"] if l.get("title")]
        else:
            details = edge_details.get((tree["slug"], node["slug"]))
            methods = _evolution_step_methods(details, games)
            if not methods:
                methods = [{"text": l["title"] or "Special", "games": games}
                           for l in b["labels"]]
        rows.append({
            "name": node["name"], "slug": node["slug"], "q": node["q"],
            "form": node["form"], "sprite": node["sprite"],
            "sprite_alt": node["sprite_alt"], "mega": bool(node.get("mega")),
            "current": False, "games": games, "methods": methods,
        })
    root = {k: tree[k] for k in ("name", "slug", "q", "form", "sprite",
                                "sprite_alt")}
    root["games"] = games_of(tree)
    return {"root": root, "rows": rows}


# ---- the Eevee ring (lines with many branches) -------------------------------
# A line with this many branches is drawn as a ring on the Details tab: the
# first Pokémon in the middle, what it evolves into around it, and its
# Gigantamax / Mega forms to the right of it (as in the normal evolution line,
# greyed out in the games they are not in). Evolutions that need a place or affection
# (Leafeon, Glaceon, Sylveon) only say "See Game Info tab" there.
def _needs_game_info(details):
    """True when a step has a place or an affection / move-type requirement
    too long for the ring (the Game Info tab explains it)."""
    def name(d, key):
        return ((d.get(key) or {}).get("name")) or ""
    return any(
        name(d, "location") or d.get("min_affection")
        or name(d, "known_move_type")
        for d in details or [])


def _ring_labels(details):
    if _needs_game_info(details):
        methods = []
        for d in details or []:
            m = _evolution_method(d)
            if m and m not in methods:
                methods.append(m)
        return [{
            "text": "Special", "sub": "See Game Info tab", "special": True,
            "item": "", "item_name": "", "item_sprite": "",
            "title": " or ".join(methods) or "Special",
        }]
    return _evolution_labels(details)


def _evolution_ring(tree, edge_details):
    """Where everything goes in the ring (percentages of a box 100 wide and
    `height` tall) and the arrows between them (in the box's own units)."""
    evo = [b for b in tree["branches"] if not b["node"].get("mega")]
    extra = [b for b in tree["branches"] if b["node"].get("mega")]
    cx, cy, radius = 50.0, 50.0, 38.0
    r_node, r_root = 10.0, 11.0
    # where on its arrow the label sits, from the evolved Pokémon's end (so
    # labels of neighbours near the middle Pokémon do not touch)
    label_at = 0.36
    height = 100.0

    def f(v):
        return "%.2f" % v

    def games_of(node):
        return node.get("games") or [
            vg for vg, _ in VERSION_GROUPS
            if GAME_GENERATION.get(vg, 9) >= (node.get("gen") or 1)]

    def entry(node, px, py, labels, extra=False, groups=None):
        # the arrow runs from the middle Pokémon out to this one, so its head
        # (marker-end) always points away from the middle
        dx, dy = px - cx, py - cy
        dist = math.hypot(dx, dy) or 1.0
        ux, uy = dx / dist, dy / dist
        x1, y1 = cx + ux * r_root, cy + uy * r_root
        x2, y2 = px - ux * r_node, py - uy * r_node
        return {
            "name": node["name"], "slug": node["slug"], "q": node["q"],
            "form": node["form"], "sprite": node["sprite"],
            "sprite_alt": node["sprite_alt"], "gen": node.get("gen") or 1,
            "games": games_of(node), "mega": bool(node.get("mega")),
            "current": bool(node.get("current")), "extra": extra,
            "left": f(px), "top": f(py / height * 100),
            "x1": f(x1), "y1": f(y1), "x2": f(x2), "y2": f(y2),
            "lx": f(x2 + (x1 - x2) * label_at),
            "ly": f((y2 + (y1 - y2) * label_at) / height * 100),
            "labels": labels,
            # the labels of each game, when they differ between games
            "label_groups": groups or [],
        }

    def place(angle_deg):
        a = math.radians(angle_deg)                     # clockwise from top
        return cx + radius * math.sin(a), cy - radius * math.cos(a)

    # Gigantamax / Mega forms take the slots centred on the right-hand side
    # (90 degrees), the evolutions the rest, so the ring has the same layout
    # in every game (a form that is not in the game is greyed out, not
    # removed)
    slots = len(evo) + len(extra)
    step = 360.0 / max(slots, 1)
    extras = []
    for j, b in enumerate(extra):
        px, py = place(90.0 + (j - (len(extra) - 1) / 2.0) * step)
        extras.append(entry(b["node"], px, py, b["labels"], extra=True))
    # the slots left over, numbered clockwise from the top
    start = (90.0 + (len(extra) - 1) / 2.0 * step + step) if extra else step / 2
    free = sorted((start + k * step) % 360 for k in range(len(evo)))
    nodes = []
    for i, b in enumerate(evo):
        px, py = place(free[i])
        details = edge_details.get((tree["slug"], b["node"]["slug"]))
        groups = _label_groups(details, games_of(b["node"]), ring=True)
        nodes.append(entry(b["node"], px, py, _ring_labels(details),
                           groups=groups if len(groups) > 1 else None))
    root = {k: tree[k] for k in ("name", "slug", "q", "form", "sprite",
                                "sprite_alt", "current")}
    root["games"] = games_of(tree)
    root["gen"] = tree.get("gen") or 1
    root["left"] = "50.00"
    root["top"] = f(cy / height * 100)
    return {"height": f(height), "root": root, "nodes": nodes,
            "extras": extras}


# ---- form-change trees (backlog §0 / §1) ------------------------------------
# A Pokémon whose form changes because of an item / ability / move / weather /
# battle shows *how* it changes in the evolution tree (Details tab) and loses
# the separate "Forms" section. `base` is the root form; each branch is one
# other form with the condition that produces it. `bidirectional` draws the
# two-headed arrow (the form toggles back and forth).
#   trigger: item (item + optional partner) | ability | move | weather |
#            battle | text
# Not in the map: Burmy / Deerling / Sawsbuck (PokeAPI has no seasonal-form
# variety for them, so a form node cannot be built — the evo line stays),
# Genesect / Xerneas / Cherrim (their other forms are not in the seed yet,
# §7), and Silvally / Arceus (18 types each — too wide for a tree, they keep
# the Forms section).
# Legends: Arceus and newer: the Origin Forme items are the Core / Crystal /
# Globe (used, not held) instead of the Orbs.
_CORE_GAMES = ["legends-arceus", "scarlet-violet", "legends-za"]
_FORM_CHANGE_TRIGGERS = {
    # Ogerpon does not evolve; its four mask forms are a pure form-change.
    # The base form is the Teal Mask (the Well-Styled Grass Tera); the other
    # three masks are the Water / Fire / Rock Teras, reached by making the
    # Pokémon hold the matching mask.
    "ogerpon": {"base": "ogerpon", "branches": [
        {"form": "ogerpon-wellspring-mask", "trigger": "item",
         "item": "wellspring-mask",
         "title": "Make Ogerpon hold the Wellspring Mask (Water Tera)"},
        {"form": "ogerpon-hearthflame-mask", "trigger": "item",
         "item": "hearthflame-mask",
         "title": "Make Ogerpon hold the Hearthflame Mask (Fire Tera)"},
        {"form": "ogerpon-cornerstone-mask", "trigger": "item",
         "item": "cornerstone-mask",
         "title": "Make Ogerpon hold the Cornerstone Mask (Rock Tera)"},
    ]},
    "kyurem": {"base": "kyurem", "branches": [
        {"form": "kyurem-black", "trigger": "item",
         "item": "dna-splicers", "partner": "Zekrom",
         "title": "Fuse with Zekrom using the DNA Splicers"},
        {"form": "kyurem-white", "trigger": "item",
         "item": "dna-splicers", "partner": "Reshiram",
         "title": "Fuse with Reshiram using the DNA Splicers"},
    ]},
    "necrozma": {"base": "necrozma", "branches": [
        {"form": "necrozma-dusk", "trigger": "item",
         "item": "n-solarizer", "partner": "Solgaleo",
         "title": "Fuse with Solgaleo using the N-Solarizer"},
        {"form": "necrozma-dawn", "trigger": "item",
         "item": "n-lunarizer", "partner": "Lunala",
         "title": "Fuse with Lunala using the N-Lunarizer"},
        {"form": "necrozma-ultra", "trigger": "item",
         "item": "ultranecrozium-z", "partner": "Solgaleo + Lunala",
         "title": "Hold the Ultraganium Z with both Solgaleo and Lunala "
                  "nearby to Ultra Burst"},
    ]},
    "calyrex": {"base": "calyrex", "branches": [
        {"form": "calyrex-ice", "trigger": "item",
         "item": "reins-of-unity", "partner": "Glastrier",
         "title": "Fuse with Glastrier using the Reins of Unity"},
        {"form": "calyrex-shadow", "trigger": "item",
         "item": "reins-of-unity", "partner": "Spectrier",
         "title": "Fuse with Spectrier using the Reins of Unity"},
    ]},
    "hoopa": {"base": "hoopa", "branches": [
        {"form": "hoopa-unbound", "trigger": "item",
         "item": "prison-bottle", "bidirectional": True,
         "title": "Break out of the Prison Bottle (and back)"},
    ]},
    "tornadus": {"base": "tornadus-incarnate", "branches": [
        {"form": "tornadus-therian", "trigger": "item",
         "item": "reveal-glass", "bidirectional": True,
         "title": "Hold the Reveal Glass to switch form"},
    ]},
    "thundurus": {"base": "thundurus-incarnate", "branches": [
        {"form": "thundurus-therian", "trigger": "item",
         "item": "reveal-glass", "bidirectional": True,
         "title": "Hold the Reveal Glass to switch form"},
    ]},
    "landorus": {"base": "landorus-incarnate", "branches": [
        {"form": "landorus-therian", "trigger": "item",
         "item": "reveal-glass", "bidirectional": True,
         "title": "Hold the Reveal Glass to switch form"},
    ]},
    "enamorus": {"base": "enamorus-incarnate", "branches": [
        {"form": "enamorus-therian", "trigger": "item",
         "item": "reveal-glass", "bidirectional": True,
         "title": "Hold the Reveal Glass to switch form"},
    ]},
    "rotom": {"base": "rotom", "branches": [
        {"form": "rotom-heat", "trigger": "item",
         "item": "rotom-catalog",
         "title": "Absorb the appliance with the Rotom Catalogue"},
        {"form": "rotom-wash", "trigger": "item",
         "item": "rotom-catalog",
         "title": "Absorb the appliance with the Rotom Catalogue"},
        {"form": "rotom-frost", "trigger": "item",
         "item": "rotom-catalog",
         "title": "Absorb the appliance with the Rotom Catalogue"},
        {"form": "rotom-fan", "trigger": "item",
         "item": "rotom-catalog",
         "title": "Absorb the appliance with the Rotom Catalogue"},
        {"form": "rotom-mow", "trigger": "item",
         "item": "rotom-catalog",
         "title": "Absorb the appliance with the Rotom Catalogue"},
    ]},
    "dialga": {"base": "dialga", "branches": [
        {"form": "dialga-origin", "trigger": "item",
         "item": "adamant-orb", "bidirectional": True,
         "title": "Hold the Adamant Orb to restore its Origin Form",
         "alt": [{"games": _CORE_GAMES, "item": "adamant-crystal",
                  "title": "Hold the Adamant Crystal to restore its Origin Form"}]},
    ]},
    "palkia": {"base": "palkia", "branches": [
        {"form": "palkia-origin", "trigger": "item",
         "item": "lustrous-orb", "bidirectional": True,
         "title": "Hold the Lustrous Orb to restore its Origin Form",
         "alt": [{"games": _CORE_GAMES, "item": "lustrous-globe",
                  "title": "Hold the Lustrous Globe to restore its Origin Form"}]},
    ]},
    "giratina": {"base": "giratina-altered", "branches": [
        {"form": "giratina-origin", "trigger": "item",
         "item": "griseous-orb", "bidirectional": True,
         "title": "Hold the Griseous Orb to enter Distortion World",
         "alt": [{"games": _CORE_GAMES, "item": "griseous-core",
                  "title": "Use the Griseous Core to change to Origin Form"}]},
    ]},
    "shaymin": {"base": "shaymin-land", "branches": [
        {"form": "shaymin-sky", "trigger": "item",
         "item": "griseous-core", "bidirectional": True,
         "title": "Hold the Griseous Core to take to the sky"},
    ]},
    "zacian": {"base": "zacian", "branches": [
        {"form": "zacian-crowned", "trigger": "item",
         "item": "rusted-sword", "bidirectional": True,
         "title": "Held while a Crowned form (it carries the Rusted Sword)"},
    ]},
    "zamazenta": {"base": "zamazenta", "branches": [
        {"form": "zamazenta-crowned", "trigger": "item",
         "item": "rusted-shield", "bidirectional": True,
         "title": "Held while a Crowned form (it carries the Rusted Shield)"},
    ]},
    "deoxys": {"base": "deoxys-normal", "branches": [
        {"form": "deoxys-attack", "trigger": "item",
         "item": "blank-plate", "bidirectional": True,
         "text": "DNA plate", "title": "Its DNA plate changes its form"},
        {"form": "deoxys-defense", "trigger": "item",
         "item": "blank-plate", "bidirectional": True,
         "text": "DNA plate", "title": "Its DNA plate changes its form"},
        {"form": "deoxys-speed", "trigger": "item",
         "item": "blank-plate", "bidirectional": True,
         "text": "DNA plate", "title": "Its DNA plate changes its form"},
    ]},
    "oricorio": {"base": "oricorio-baile", "branches": [
        {"form": "oricorio-pom-pom", "trigger": "item",
         "item": "yellow-nectar", "bidirectional": True,
         "title": "Hold the Yellow Nectar for the Pom-Pom style"},
        {"form": "oricorio-pau", "trigger": "item",
         "item": "pink-nectar", "bidirectional": True,
         "title": "Hold the Pink Nectar for the Pau style"},
        {"form": "oricorio-sensu", "trigger": "item",
         "item": "purple-nectar", "bidirectional": True,
         "title": "Hold the Purple Nectar for the Sensu style"},
    ]},
    "aegislash": {"base": "aegislash-shield", "branches": [
        {"form": "aegislash-blade", "trigger": "ability",
         "ability": "Stance Change", "bidirectional": True,
         "title": "Stance Change flips between the two stances"},
    ]},
    "wishiwashi": {"base": "wishiwashi-solo", "branches": [
        {"form": "wishiwashi-school", "trigger": "ability",
         "ability": "Schooling", "bidirectional": True,
         "title": "Schooling gathers it into a School form"},
    ]},
    "cramorant": {"base": "cramorant", "branches": [
        {"form": "cramorant-gulping", "trigger": "ability",
         "ability": "Gulp Missile", "bidirectional": True,
         "title": "Gulp Missile changes its form"},
        {"form": "cramorant-gorging", "trigger": "ability",
         "ability": "Gulp Missile", "bidirectional": True,
         "title": "Gulp Missile changes its form"},
    ]},
    "mimikyu": {"base": "mimikyu-disguised", "branches": [
        {"form": "mimikyu-busted", "trigger": "ability",
         "ability": "Disguise", "bidirectional": True,
         "title": "Busted: its Disguise breaks when it takes damage"},
    ]},
    "eiscue": {"base": "eiscue-ice", "branches": [
        {"form": "eiscue-noice", "trigger": "ability",
         "ability": "Ice Scape", "bidirectional": True,
         "title": "Ice Scape swaps the head with Noice"},
    ]},
    "morpeko": {"base": "morpeko-full-belly", "branches": [
        {"form": "morpeko-hangry", "trigger": "ability",
         "ability": "Hangry", "bidirectional": True,
         "title": "Hangry: it turns hangry when it gets hungry"},
    ]},
    "meloetta": {"base": "meloetta-aria", "branches": [
        {"form": "meloetta-pirouette", "trigger": "move",
         "move": "percuision", "bidirectional": True,
         "title": "Learning the move Percussion changes its form"},
    ]},
    "keldeo": {"base": "keldeo-ordinary", "branches": [
        {"form": "keldeo-resolute", "trigger": "move",
         "move": "secret-sword", "bidirectional": True,
         "title": "Learning the move Secret Sword changes its form"},
    ]},
    "xerneas": {"base": "xerneas", "branches": [
        {"form": "xerneas-battle", "trigger": "battle",
         "text": "In battle", "title": "It changes to Battle Form in battle"},
    ]},
    "cherrim": {"base": "cherrim", "branches": [
        {"form": "cherrim-sunshine", "trigger": "weather",
         "text": "In battle", "sub": "Weather", "bidirectional": True,
         "cosmetic": True,
         "title": "Overcast in most weather, Sunshine in harsh sunlight"},
    ]},
    "castform": {"base": "castform", "branches": [
        {"form": "castform-sunny", "trigger": "weather",
         "text": "Sunny", "bidirectional": True,
         "title": "Its form follows the weather"},
        {"form": "castform-rainy", "trigger": "weather",
         "text": "Rain", "bidirectional": True,
         "title": "Its form follows the weather"},
        {"form": "castform-snowy", "trigger": "weather",
         "text": "Snow", "bidirectional": True,
         "title": "Its form follows the weather"},
    ]},
    "darmanitan": {"base": "darmanitan-standard", "branches": [
        {"form": "darmanitan-zen", "trigger": "ability",
         "ability": "Darmanited", "bidirectional": True,
         "title": "Darmanited switches it to Zen Mode"},
    ]},
    "greninja": {"base": "greninja", "branches": [
        {"form": "greninja-ash", "trigger": "ability",
         "ability": "Battle Bond", "bidirectional": True,
         "title": "Battle Bond: it transforms with its trainer's bond"},
    ]},
    "palafin": {"base": "palafin-zero", "branches": [
        {"form": "palafin-hero", "trigger": "battle",
         "text": "In battle", "bidirectional": True,
         "title": "It becomes Hero Form when it has set up at least "
                  "three allies before battle"},
    ]},
    "toxtricity": {"base": "toxtricity-amped", "branches": [
        {"form": "toxtricity-low-key", "trigger": "ability",
         "ability": "Amped / Low-Key", "bidirectional": True,
         "title": "The other form of Toxtricity"},
    ]},
    # (Meowstic is not here: Male and Female are two evolutions of Espurr,
    # split in _split_meowstic, not a form change.)
}
# The species a form-change tree is built for — the Forms section is
# suppressed for them (the forms are in the tree now).
_FORM_CHANGE_SPECIES = frozenset(_FORM_CHANGE_TRIGGERS)
# …of which these already have an evolution line, so the form-change branches
# are merged into it rather than replacing it.
# …of which these already have an evolution line (Cherubi→Cherrim,
# Honedge→Aegislash, Kubfu's line, …), so the form-change branches are merged
# into that line rather than replacing it.
_FORM_CHANGE_IN_EVO = {
    "aegislash", "cherrim", "darmanitan", "greninja",
    "palafin", "toxtricity",
}


def _form_change_branches(species_name, species):
    """The base -> form branches of a form-change species, or [] if it has
    no buildable forms (a form missing from the seed skips the whole tree)."""
    spec = _FORM_CHANGE_TRIGGERS.get(species_name)
    if not spec:
        return []
    varieties = {
        (v.get("pokemon") or {}).get("name"): v.get("pokemon") or {}
        for v in (species or {}).get("varieties") or []
    }
    out = []
    for b in spec["branches"]:
        form = b["form"]
        if form not in varieties and not b.get("cosmetic"):
            return []            # that form is not in the seed yet (§7)
        trig = b["trigger"]
        if trig == "item":
            label = {"text": b.get("text") or "",
                     "item": b.get("item") or "",
                     "item_name": _item_display(b.get("item")) if b.get("item")
                     else "",
                     "item_sprite": (ITEM_SPRITE_BASE + b["item"] + ".png")
                     if b.get("item") else "",
                     "partner": b.get("partner") or ""}
        elif trig == "ability":
            label = {"ability": b.get("ability") or "",
                     "item": b.get("item") or "",
                     "item_name": _item_display(b.get("item")) if b.get("item")
                     else "",
                     "item_sprite": (ITEM_SPRITE_BASE + b["item"] + ".png")
                     if b.get("item") else ""}
        elif trig == "move":
            label = {"move": b.get("move") or "",
                     "text": _move_display(b.get("move") or "")}
        elif trig == "weather":
            label = {"text": b.get("text") or "Weather"}
        elif trig == "battle":
            label = {"text": b.get("text") or "In battle"}
        else:
            label = {"text": b.get("text") or ""}
        label["sub"] = b.get("sub") or ""
        label["title"] = b.get("title") or ""
        entry = {
            "labels": [label],
            "bidirectional": bool(b.get("bidirectional")),
            "node": _form_node(species_name, form, species),
        }
        if trig == "item" and b.get("alt"):
            # a different item in some games (Orb -> Core): one label group
            # per set of games, the front end shows the selected game's
            alt_games = set()
            groups = []
            for alt in b["alt"]:
                alt_games |= set(alt["games"])
                groups.append({"games": list(alt["games"]), "labels": [{
                    **label, "item": alt["item"],
                    "item_name": _item_display(alt["item"]),
                    "item_sprite": ITEM_SPRITE_BASE + alt["item"] + ".png",
                    "title": alt.get("title") or label["title"],
                }]})
            rest = [vg for vg, _ in VERSION_GROUPS if vg not in alt_games]
            entry["label_groups"] = [
                {"games": rest, "labels": [label]}] + groups
        out.append(entry)
    return out


def _form_node(species_name, form, species):
    """A tree node for one form of a form-change species."""
    vp = {
        (v.get("pokemon") or {}).get("name"): v.get("pokemon") or {}
        for v in (species or {}).get("varieties") or []
    }.get(form) or {}
    pid = _id_from_url(vp.get("url"))
    sid = (species or {}).get("id")
    if pid:
        icons = _sprite_candidates(pid)
    else:
        # a look that is not its own Pokémon on PokeAPI (Cherrim Sunshine):
        # the species' id, with the form's own render ("421-sunshine") first
        pid = sid
        own = form_home_url(form_stem(form, sid, species_name))
        icons = ([own] if own else []) + _sprite_candidates(sid)
    games = [vg for vg, _ in VERSION_GROUPS
             if _form_in_game(form, vg)]
    if pid and any(_url_exists_cached(tmpl.format(pid)) is True
                   for tmpl in CHAMPIONS_SPRITE_URLS):
        if "champions" not in games:
            games.append("champions")
    if pid and any(_url_exists_cached(
                       "{}{}{}".format(_ZA_SPRITE_REPO, pid, ext)) is True
                   for ext in ("png", "webp")):
        if "legends-za" not in games:
            games.append("legends-za")
    games = [vg for vg, _ in VERSION_GROUPS if vg in games]
    return {
        "slug": species_name, "q": form, "form": form,
        "name": _pretty_name(form, species_name),
        "sprite": icons[0] if icons else "",
        "sprite_alt": " ".join(icons[1:]),
        "gen": _species_generation(sid) if sid else 1,
        "mega": False, "gated": True, "current": False,
        "games": games, "branches": [],
    }


def _form_change_tree(species_name, species, data, current):
    """The Details-tab tree of a Pokémon whose forms change (not evolve):
    the base form, with a branch per other form, the trigger above each
    arrow (and a two-headed arrow when the form toggles). Same shape as
    _evolution_tree. None when it has no buildable forms."""
    branches = _form_change_branches(species_name, species)
    if not branches:
        return None
    base = _FORM_CHANGE_TRIGGERS[species_name]["base"]
    species = species or {}
    sid = species.get("id")
    root = _form_node(species_name, base, species)
    root["current"] = (current == base)
    root["branches"] = branches
    for b in branches:
        if b["node"]["form"] == current:
            b["node"]["current"] = True
    return root


def _zygarde_tree(species, data, current):
    """Zygarde's form tree, drawn with the same building blocks as the other
    form-change trees (Aegislash, …): a 2×2 grid of the standard square
    evolution cards — the 10% / 50% forms and their Power-Construct
    counterparts, each pair swapped two-way with the Zygarde Cube — and, to
    the right, the Complete form (which the Power-Construct forms become
    under 50% HP) and its Mega Evolution. The front end lays the six nodes
    out in the grid; this only supplies the node data and the arrow labels."""
    species = species or {}
    varieties = {
        (v.get("pokemon") or {}).get("name"): v.get("pokemon") or {}
        for v in (species or {}).get("varieties") or []
    }
    need = ["zygarde-10", "zygarde-50", "zygarde-10-power-construct",
            "zygarde-50-power-construct", "zygarde-complete", "zygarde-mega"]
    if any(f not in varieties for f in need):
        return None
    sid = species.get("id")

    def node(form, mega=False):
        vp = varieties.get(form) or {}
        pid = _id_from_url(vp.get("url"))
        icons = _sprite_candidates(pid)
        return {
            "slug": "zygarde", "q": form, "form": form,
            "name": _pretty_name(form, "zygarde"),
            "sprite": icons[0] if icons else "",
            "sprite_alt": " ".join(icons[1:]),
            "gen": _species_generation(sid) if sid else 1,
            "mega": mega, "gated": True,
            "current": (form == current),
            "games": [vg for vg, _ in VERSION_GROUPS
                      if _form_in_game(form, vg)],
        }

    item = _mega_stone_for("zygarde-mega", "zygarde")
    cube_lbl = {"icon": (
        "https://raw.githubusercontent.com/PokeAPI/sprites/master/"
        "sprites/items/zygarde-cube.png"),
        "title": "The Zygarde Cube converts between the 10% and 50% forms"}
    pc_lbl = {"text": "Power Construct", "sub": "under 50% HP",
              "title": "Power Construct: it becomes the Complete form when "
                       "its HP drops below 50%"}
    mega_lbl = {"item": item or "",
                "item_name": _item_display(item) if item else "Zygardite",
                "item_sprite": (ITEM_SPRITE_BASE + item + ".png") if item
                else "", "title": "Mega Evolution"}

    cur = current or "zygarde-50"
    base = "zygarde-10" if cur == "zygarde-10" else "zygarde-50"
    return {
        "slug": "zygarde", "q": cur, "form": cur,
        "name": _pretty_name(cur, "zygarde"),
        "sprite": node(base)["sprite"],
        "sprite_alt": "",
        "gen": _species_generation(sid) if sid else 1,
        "mega": False, "gated": True,
        "current": True,
        "games": [vg for vg, _ in VERSION_GROUPS if _form_in_game(cur, vg)],
        "branches": [],
        "compact": True,
        "zygarde": {
            # Keyed so the front end can place each card in the 2×2 grid.
            "nodes": {
                "10": node("zygarde-10"),
                "50": node("zygarde-50"),
                "10pc": node("zygarde-10-power-construct"),
                "50pc": node("zygarde-50-power-construct"),
                "comp": node("zygarde-complete"),
                "mega": node("zygarde-mega", mega=True),
            },
            "cube": cube_lbl,
            "pc": pc_lbl,
            "mega": mega_lbl,
        },
    }


def _necrozma_tree(species, data, current):
    """Necrozma's form diagram: the base form, the two fusions (Dusk Mane
    with Solgaleo via the N-Solarizer, Dawn Wings with Lunala via the
    N-Lunarizer) and, joined to both of those, Ultra Necrozma (Ultra Burst,
    holding the Ultranecrozium Z). Every arrow is a two-way form arrow, like
    Aegislash's. The front end lays the four nodes out; this supplies the node
    data and the arrow labels. None when a form is missing from the seed."""
    species = species or {}
    varieties = {
        (v.get("pokemon") or {}).get("name")
        for v in species.get("varieties") or []
    }
    need = ["necrozma", "necrozma-dusk", "necrozma-dawn", "necrozma-ultra"]
    if any(f not in varieties for f in need):
        return None
    cur = current if current in need else "necrozma"

    def node(form):
        n = _form_node("necrozma", form, species)
        n["current"] = (form == cur)
        return n

    def label(slug, english, partner, title, fallback=""):
        # PokeAPI has no picture for the N-Solarizer / N-Lunarizer, so the
        # image comes from Bulbapedia, the PokeAPI file being the fallback.
        sprite = (_item_hq_image(english) or fallback
                  or ITEM_SPRITE_BASE + slug + ".png")
        return {"text": "", "sub": "", "item": slug, "item_name": english,
                "item_sprite": sprite, "partner": partner, "title": title}

    root = node(cur)
    root["compact"] = True
    root["necrozma"] = {
        "nodes": {
            "base": node("necrozma"),
            "dusk": node("necrozma-dusk"),
            "dawn": node("necrozma-dawn"),
            "ultra": node("necrozma-ultra"),
        },
        "solar": label("n-solarizer", "N-Solarizer", "+ Solgaleo",
                       "Fuse with Solgaleo using the N-Solarizer"),
        "lunar": label("n-lunarizer", "N-Lunarizer", "+ Lunala",
                       "Fuse with Lunala using the N-Lunarizer"),
        "ultra": label(
            "ultranecrozium-z", "Ultranecrozium Z", "",
            "Ultra Burst: hold the Ultranecrozium Z",
            ITEM_SPRITE_BASE + "ultranecrozium-z--held.png"),
    }
    return root


def _minior_tree(species, data, current):
    """Minior's dedicated form tree: the selected colour's Core form toggles
    into its Meteor form (⇄) when **Shields Down** fires — it reassembles into
    a Meteor once its HP falls to a quarter of its max. The other colours stay
    as Form buttons, so this does NOT suppress the Forms section (unlike the
    other form-change species)."""
    species = species or {}
    varieties = {
        (v.get("pokemon") or {}).get("name"): (v.get("pokemon") or {})
        for v in (species or {}).get("varieties") or []
    }
    cur = current or ""
    if cur.endswith("-meteor"):
        core, meteor = cur[:-len("-meteor")], cur
    else:
        core, meteor = cur, cur + "-meteor"
    if core not in varieties or meteor not in varieties:
        return None
    label = {
        "text": "", "sub": "HP falls to a quarter",
        "ability": "Shields Down",
        "title": "Shields Down: when its HP drops to a quarter of its max, the "
                 "Core reassembles into a Meteor",
    }
    root = _form_node("minior", core, species)
    child = _form_node("minior", meteor, species)
    root["current"] = (cur == core)
    child["current"] = (cur == meteor)
    root["branches"] = [
        {"labels": [label], "bidirectional": True, "node": child},
    ]
    return root


def _terapagos_tree(species, data, current):
    """Terapagos' form tree: a straight three-tier line, Terapagos →
    Terapagos (Terastal) → Terapagos (Stellar). Terapagos does not evolve, so
    the tiers are a pure form-change chain (the form on the page is
    highlighted, never moved) and the separate Forms section is suppressed
    (the section is titled "Forms"). Both arrows are form arrows (the
    two-headed style, like the Aegislash form-change): the first is labelled
    by its ability, Tera Shift; the second by "Terastallize". PokeAPI has
    exactly one Terastal and one Stellar form, so the line has three nodes,
    not a fan of Tera types. None when a form is missing from the seed."""

    species = species or {}
    forms = ["terapagos", "terapagos-terastal", "terapagos-stellar"]
    varieties = {
        (v.get("pokemon") or {}).get("name"): (v.get("pokemon") or {})
        for v in (species or {}).get("varieties") or []
    }
    if any(f not in varieties for f in forms):
        return None

    def node(form):
        n = _form_node("terapagos", form, species)
        n["current"] = ((current or "") == form)
        return n

    # The node names are the display names, the form in parentheses
    # (matching the page title) — not the raw "Terapagos Terastal".
    normal = node("terapagos")
    normal["name"] = "Terapagos"
    terastal = node("terapagos-terastal")
    terastal["name"] = "Terapagos (Terastal)"
    stellar = node("terapagos-stellar")
    stellar["name"] = "Terapagos (Stellar)"
    # The Terastal form comes from Terapagos' own ability, Tera Shift. Both
    # arrows are form arrows (the two-headed ⇄ style, like the Aegislash
    # form-change), not one-way evolution arrows.
    normal["branches"] = [
        {
            "labels": [{
                "ability": "Tera Shift",
                "sub": "Ability",
                "title": "Tera Shift: when Terapagos enters battle, it takes "
                         "the Terastal form",
            }],
            "bidirectional": True,
            "node": terastal,
        },
    ]
    # The Stellar form comes from a Terastallize in battle.
    terastal["branches"] = [
        {
            "labels": [{
                "text": "Terastallize",
                "sub": "In battle",
                "title": "The Terastal form takes the Stellar form when it "
                         "Terastalizes in battle",
            }],
            "bidirectional": True,
            "node": stellar,
        },
    ]
    return normal

def _magearna_tree(species, data, current):
    """Magearna's tree, built like Tatsugiri's: each form (Magearna /
    Original Color) is the root of its own row, beside the Mega Evolution that
    belongs to it (hold the Magearnite). The form on the page is highlighted
    in its own row (a Mega page highlights only the Mega). None when a form is
    missing from the seed."""
    species = species or {}
    forms = ["magearna", "magearna-original"]
    varieties = {
        (v.get("pokemon") or {}).get("name")
        for v in species.get("varieties") or []
    }
    if any(f not in varieties for f in forms):
        return None
    is_mega = (current or "").endswith("-mega")
    cur = (current or "magearna")
    if is_mega:
        cur = cur[:-len("-mega")]
    if cur not in forms:
        cur = "magearna"

    def mega_branch(form):
        item = _mega_stone_for("magearna-mega", "magearna")
        return {
            "labels": [{
                "text": "", "sub": "",
                "item": item or "",
                "item_name": _item_display(item) if item else "",
                "item_sprite": (ITEM_SPRITE_BASE + item + ".png") if item else "",
                "title": "Hold the %s to Mega Evolve" % (
                    _item_display(item) if item else "its Mega Stone"),
            }],
            "node": _form_node("magearna", form + "-mega", species),
        }

    def form_row(form):
        node = _form_node("magearna", form, species)
        node["branches"] = [mega_branch(form)]
        node["current"] = (form == cur and not is_mega)
        if form == cur and is_mega:
            node["branches"][0]["node"]["current"] = True
        return node

    root = form_row(forms[0])
    root["extra_lines"] = [form_row(f) for f in forms[1:]]
    root["stacked_rows"] = True
    return root


def _tatsugiri_tree(species, data, current):
    """Tatsugiri's tree: the three forms (Curly / Droopy / Stretchy) as three
    rows stacked on top of each other, EACH form the root of its own row
    beside the Mega Evolution that belongs to it (hold the Tatsugirinite).
    There is no evolution line for a Tatsugiri to hang the forms from, so the
    rows are not joined by a shared species node — they sit in their natural
    order (Curly → Droopy → Stretchy) and the form on the page is simply
    highlighted in its own row, never moved. The separate Forms section is
    suppressed (the forms live here). The section is titled "Evolution". None
    when a form is missing from the seed."""
    species = species or {}
    forms = ["tatsugiri-curly", "tatsugiri-droopy", "tatsugiri-stretchy"]
    varieties = {
        (v.get("pokemon") or {}).get("name"): (v.get("pokemon") or {})
        for v in (species or {}).get("varieties") or []
    }
    if any(f not in varieties for f in forms):
        return None
    # The form on the page: a Mega page opens on its base form, so a
    # "tatsugiri-curly-mega" page is about Curly — but only its Mega node
    # is highlighted, not the base form.
    cur = current or "tatsugiri-curly"
    is_mega = (current or "").endswith("-mega")
    if cur.endswith("-mega"):
        cur = cur[:-len("-mega")]
    if cur not in forms:
        cur = "tatsugiri-curly"

    def mega_branch(form):
        item = _mega_stone_for(form + "-mega", "tatsugiri")
        return {
            "labels": [{
                "text": "", "sub": "",
                "item": item or "",
                "item_name": _item_display(item) if item else "",
                "item_sprite": (ITEM_SPRITE_BASE + item + ".png") if item else "",
                "title": "Hold the %s to Mega Evolve" % (
                    _item_display(item) if item else "its Mega Stone"),
            }],
            "node": _form_node("tatsugiri", form + "-mega", species),
        }

    def form_row(form):
        node = _form_node("tatsugiri", form, species)
        node["branches"] = [mega_branch(form)]
        # A form page highlights its form; a "-mega" page highlights only
        # the Mega node, not the base form.
        node["current"] = (form == cur and not is_mega)
        if form == cur and is_mega:
            node["branches"][0]["node"]["current"] = True
        return node

    # The first form is the tree's root; the other two are side rows
    # (`extra_lines`), so the three forms stack top to bottom in their
    # natural order and the current one is just highlighted, not moved.
    root = form_row(forms[0])
    root["extra_lines"] = [form_row(f) for f in forms[1:]]
    # The rows carry no dashed separator between them (unlike a regional
    # line): just the normal spacing, each row on its own.
    root["stacked_rows"] = True
    return root


def _merge_form_change(tree, species_of, current):
    """Attach the form-change branches to every form-changer in an existing
    evolution tree (Aegislash, Zygarde, Palafin, Greninja, Darmanitan,
    Toxtricity, ...). A node already carrying Mega / Gigantamax branches gets
    the form-change ones first.

    The whole tree is walked and the branch is added to EVERY node whose
    species changes form — not just the Pokémon the page is about. That is
    what lets a Pokémon that appears inside another species' line show its
    form change too: on the Froakie / Frogadier page, the Greninja node of the
    line now carries the Ash-Greninja branch, not only its Mega Evolution.
    `species_of` maps a species name to its species record (the tree builder's
    `species_of`), so a form-changer deep in the line is resolved on the
    spot."""
    if not tree:
        return None

    def attach(node):
        slug = node.get("slug")
        # Only the base form of a form-changer takes the branch (the normal
        # Greninja, not the Ash form that results from it) — that is what
        # keeps this from adding the branch to its own result and looping.
        if slug in _FORM_CHANGE_TRIGGERS and \
                node.get("form") == _FORM_CHANGE_TRIGGERS[slug]["base"]:
            sp = species_of.get(slug)
            branches = _form_change_branches(slug, sp) if sp else []
            if branches:
                have = {b["node"]["form"] for b in node.get("branches") or []}
                node["branches"] = [
                    b for b in branches if b["node"]["form"] not in have
                ] + list(node.get("branches") or [])
        for b in node.get("branches") or []:
            attach(b["node"])

    attach(tree)
    for line in tree.get("extra_lines") or []:
        attach(line)
    return tree


# A Pokémon whose forms each have a line of their own: Kubfu evolves into
# Single Strike Urshifu with the Scroll of Darkness and into Rapid Strike
# Urshifu with the Scroll of Waters, and each of them has its own Gigantamax
# form. species -> [(variety, the item that leads to it)]
_FORM_EVOLUTIONS = {
    "urshifu": [
        ("urshifu-single-strike", "scroll-of-darkness"),
        ("urshifu-rapid-strike", "scroll-of-waters"),
    ],
}
# Every form reached by a form evolution (Urshifu's two forms): the form is
# fixed by how the Pokémon evolved, so these are shown in the evolution line
# and get NO switchable Form buttons.
_FORM_EVO_VARIETIES = {
    variety
    for forms in _FORM_EVOLUTIONS.values()
    for variety, _item in forms
}


def _split_meowstic(tree, species_of):
    """Espurr evolves into Meowstic (Male) or Meowstic (Female): two arrows
    from Espurr, one to each, each with the Mega Meowstic of its own gender
    (like a Mega Evolution's X / Y forms), instead of one Meowstic node with
    a form-change arrow."""
    species = species_of.get("meowstic") or {}
    varieties = {
        (v.get("pokemon") or {}).get("name"): v.get("pokemon") or {}
        for v in species.get("varieties") or []
    }
    genders = (("meowstic-male", "\u2642", "Male"),
               ("meowstic-female", "\u2640", "Female"))
    if any(g[0] not in varieties for g in genders):
        return

    def walk(node):
        out = []
        for b in node["branches"]:
            child = b["node"]
            if child["slug"] != "meowstic" or child.get("mega"):
                walk(child)
                out.append(b)
                continue
            for variety, symbol, word in genders:
                icons = _sprite_candidates(
                    _id_from_url(varieties[variety].get("url")))
                n = dict(child)
                n.update(
                    name="Meowstic (%s)" % word, q=variety, form=variety,
                    sprite=icons[0] if icons else child["sprite"],
                    sprite_alt=" ".join(icons[1:]) if icons
                    else child["sprite_alt"],
                    branches=[],
                )
                for mb in child["branches"]:
                    if (mb["node"].get("form") or "").startswith(
                            variety + "-"):
                        mn = dict(mb["node"])
                        mn["name"] = "Mega Meowstic (%s)" % word
                        n["branches"].append(dict(mb, node=mn))
                label = dict((b["labels"] or [{}])[0])
                label["sub"] = "%s %s only" % (symbol, word)
                out.append(dict(b, labels=[label], node=n))
        node["branches"] = out

    walk(tree)


_REGIONAL_ONLY_ITEMS = {"galarica-cuff", "galarica-wreath"}


def _strip_regional_items(node):
    """Remove the Galarica Cuff / Wreath labels from the normal (Kanto /
    Johto) line: PokeAPI lumps them into Slowpoke's evolution details, but
    they only evolve Galarian Slowpoke (its own line)."""
    for b in node.get("branches") or []:
        b["labels"] = [l for l in b["labels"]
                       if l.get("item") not in _REGIONAL_ONLY_ITEMS]
        # the per-game label groups are built from the same PokeAPI details,
        # so the Cuff / Wreath come back through them unless dropped here too
        if b.get("label_groups"):
            for g in b["label_groups"]:
                g["labels"] = [l for l in g["labels"]
                               if l.get("item") not in _REGIONAL_ONLY_ITEMS]
        _strip_regional_items(b["node"])


def _split_form_evolutions(tree, species_of):
    """Replace the single node of a species in _FORM_EVOLUTIONS by one node
    per form, each with the Gigantamax form that belongs to it."""
    def walk(node):
        branches = []
        for b in node["branches"]:
            child = b["node"]
            forms = _FORM_EVOLUTIONS.get(child["slug"])
            if forms and not child["mega"]:
                branches.extend(_form_branches(b, child, forms, species_of))
            else:
                walk(child)
                branches.append(b)
        node["branches"] = branches

    walk(tree)


def _form_branches(branch, child, forms, species_of):
    species = species_of.get(child["slug"]) or {}
    varieties = {
        (v.get("pokemon") or {}).get("name"): v.get("pokemon") or {}
        for v in species.get("varieties") or []
    }
    out = []
    for variety, item in forms:
        vp = varieties.get(variety)
        if not vp:
            return [branch]     # PokeAPI does not list it: keep the one node
        icons = _sprite_candidates(_id_from_url(vp.get("url")))
        node = dict(child)
        node.update(
            q=variety, form=variety, name=_pretty(variety),
            sprite=icons[0] if icons else child["sprite"],
            sprite_alt=" ".join(icons[1:]),
            # that form's own Gigantamax form, not the other one's
            branches=[
                g for g in child["branches"]
                if (g["node"]["form"] or "").startswith(variety + "-")
            ],
        )
        labels = [lab for lab in branch["labels"] if lab.get("item") == item]
        out.append({"labels": labels or branch["labels"], "node": node})
    return out


# Rockruff evolves into one of three Lycanroc forms. A normal Rockruff turns
# into Midday Lycanroc (in the day) or Midnight Lycanroc (at night); Dusk
# Lycanroc only comes from an Own Tempo Rockruff (at dusk), so that is a line
# of its own, drawn below the other.
_LYCANROC_NORMAL = (
    ("lycanroc-midday", "Lycanroc (Midday)", "day",
     "Level %s during the day"),
    ("lycanroc-midnight", "Lycanroc (Midnight)", "night",
     "Level %s at night"),
)
_LYCANROC_DUSK = (
    "lycanroc-dusk", "Lycanroc (Dusk)", "dusk",
    "Level %s at dusk. Only a Rockruff with the Own Tempo ability evolves "
    "into Dusk Lycanroc",
)


def _variety_of(species, name):
    """The {"name", "url"} record of one variety of a species, or None."""
    for v in (species or {}).get("varieties") or []:
        vp = v.get("pokemon") or {}
        if vp.get("name") == name:
            return vp
    return None


def _find_line_node(node, slug):
    """The node of a species in a line (not its Mega forms), or None."""
    if node["slug"] == slug and not node.get("mega"):
        return node
    for b in node["branches"]:
        hit = _find_line_node(b["node"], slug)
        if hit:
            return hit
    return None


def _split_lycanroc(tree, species_of, edge_details, extra_lines):
    """Draw every Lycanroc form in Rockruff's line: Midday and Midnight
    from Rockruff, Dusk from Own Tempo Rockruff in a line of its own (added
    to `extra_lines`). Leaves the line alone when PokeAPI does not list a
    form."""
    rock = _find_line_node(tree, "rockruff")
    lyc = species_of.get("lycanroc") or {}
    rock_species = species_of.get("rockruff") or {}
    if rock is None or not lyc:
        return
    branch = next((b for b in rock["branches"]
                   if b["node"]["slug"] == "lycanroc"), None)
    if branch is None:
        return
    child = branch["node"]
    details = edge_details.get(("rockruff", "lycanroc")) or []
    level = next((d["min_level"] for d in details if d.get("min_level")), 25)

    def label(when, title):
        return {"text": str(level), "sub": when, "item": "", "move": "",
                "item_name": "", "item_sprite": "", "title": title % level}

    def form_node(spec):
        variety, name, when, title = spec
        vp = _variety_of(lyc, variety)
        if not vp:
            return None, None
        icons = _sprite_candidates(_id_from_url(vp.get("url")))
        node = dict(child)
        node.update(
            q=variety, form=variety, name=name, current=False,
            sprite=icons[0] if icons else child["sprite"],
            sprite_alt=" ".join(icons[1:]) if icons else child["sprite_alt"],
            branches=[],
        )
        return node, {"labels": [label(when, title)], "node": node}

    normal = [form_node(spec)[1] for spec in _LYCANROC_NORMAL]
    if not all(normal):
        return
    at = rock["branches"].index(branch)
    rock["branches"][at:at + 1] = normal
    dusk_branch = form_node(_LYCANROC_DUSK)[1]
    own = _variety_of(rock_species, "rockruff-own-tempo")
    if dusk_branch and own:
        icons = _sprite_candidates(_id_from_url(own.get("url")))
        root = dict(rock)
        root.update(
            q="rockruff-own-tempo", form="rockruff-own-tempo",
            name="Own Tempo Rockruff", current=False,
            sprite=icons[0] if icons else rock["sprite"],
            sprite_alt=" ".join(icons[1:]) if icons else rock["sprite_alt"],
            branches=[dusk_branch],
        )
        extra_lines.append(root)


# Toxel reaches level 30 and becomes one of two Toxtricity forms: an Amped
# one when its Attack is at least its Special Attack, a Low-Key one when its
# Special Attack is at least its Attack. PokeAPI lists a single "toxtricity"
# node (the default, Amped) that the form-change and Gigantamax passes dress
# up; the tree draws the two forms as two branches of Toxel instead, each
# keeping the Gigantamax form that belongs to it.
def _split_toxtricity(tree, species_of, edge_details):
    parent = _find_line_node(tree, "toxel")
    if parent is None:
        return
    branch = next((b for b in parent["branches"]
                   if b["node"]["slug"] == "toxtricity"), None)
    if branch is None:
        return
    node = branch["node"]
    amped_gmax = next((b for b in node["branches"]
                      if (b["node"].get("form") or "")
                      == "toxtricity-amped-gmax"), None)
    lowkey_gmax = next((b for b in node["branches"]
                        if (b["node"].get("form") or "")
                        == "toxtricity-low-key-gmax"), None)
    if amped_gmax is None or lowkey_gmax is None:
        return            # no Gigantamax data: keep the single node
    details = edge_details.get(("toxel", "toxtricity")) or []
    level = next((d["min_level"] for d in details if d.get("min_level")), 30)

    def label(stat):
        return {"text": str(level), "sub": stat, "item": "", "move": "",
                "item_name": "", "item_sprite": "",
                "title": "Level %d with %s" % (level, stat)}

    # The Amped form is the existing node: keep it, drop the form-change
    # branch to Low Key (that is now its own branch of Toxel), and keep only
    # its own Gigantamax form.
    amped = dict(node)
    amped.update(
        q="toxtricity-amped", form="toxtricity-amped",
        name="Toxtricity (Amped)", current=False,
        branches=[amped_gmax],
    )
    # The Low Key form is a variety of its own (own sprite and id).
    species = species_of.get("toxtricity") or {}
    vp = _variety_of(species, "toxtricity-low-key")
    lowkey = dict(node)
    lowkey.update(
        q="toxtricity-low-key", form="toxtricity-low-key",
        name="Toxtricity (Low Key)", current=False,
        branches=[lowkey_gmax],
    )
    if vp:
        icons = _sprite_candidates(_id_from_url(vp.get("url")))
        lowkey["sprite"] = icons[0] if icons else node["sprite"]
        lowkey["sprite_alt"] = (" ".join(icons[1:]) if icons
                                else node["sprite_alt"])
    at = parent["branches"].index(branch)
    parent["branches"][at:at + 1] = [
        {"labels": [label("Attack ≥ 30")], "node": amped},
        {"labels": [label("Sp. Atk ≥ 30")], "node": lowkey},
    ]


# A Pokémon that evolves into a different form depending on its gender:
# species -> (requirement, [(variety, gender symbol, gender word)]). The
# requirement is the big text above both arrows, the symbol what tells them
# apart.
_GENDER_EVOLUTIONS = {
    "basculegion": (
        "294 recoil",
        "Level up after losing at least 294 HP to recoil damage without "
        "fainting (Legends: Arceus: no level up needed)",
        [("basculegion-male", "\u2642", "Male"),
         ("basculegion-female", "\u2640", "Female")],
    ),
}


def _gender_branches(child, spec, species):
    """Two branches for one evolution that depends on gender: the male form
    and the female form, each labelled with the requirement and which
    gender evolves into it. Both link to the Pokémon's own page, which has
    no Form buttons."""
    text, how, forms = spec
    varieties = {
        (v.get("pokemon") or {}).get("name"): v.get("pokemon") or {}
        for v in (species or {}).get("varieties") or []
    }
    out = []
    for variety, symbol, word in forms:
        vp = varieties.get(variety)
        icons = _sprite_candidates(_id_from_url((vp or {}).get("url")))
        node = dict(child)
        node.update(
            name="%s (%s)" % (child["name"], word),
            q=variety, form=variety,
            gender_split=True,
            sprite=icons[0] if icons else child["sprite"],
            sprite_alt=" ".join(icons[1:]) if icons else child["sprite_alt"],
        )
        out.append({
            "labels": [{
                "text": text,
                "sub": "%s %s only" % (symbol, word),
                "item": "", "move": "", "item_name": "", "item_sprite": "",
                "title": "%s. Only a %s White-Striped Basculin evolves into "
                         "%s." % (how, word.lower(), node["name"]),
            }],
            "node": node,
        })
    return out


# Species whose normal form has no evolution, so the line drawn is the
# regional form's: on the normal form's page that regional node must not be
# highlighted (Johtoian Qwilfish, Kantonian Farfetch'd).
_LINE_IS_REGIONAL_ONLY = {"qwilfish", "farfetchd"}


def _alcremie_lines(tree, edge_details):
    """Milcery -> Alcremie -> Gigantamax Alcremie, one line per Alcremie
    form (9 creams x 7 Sweets), each arrow saying the Sweet to hold and the
    way, length and time of day of the spin. [] when the tree is not that
    line (or PokeAPI has no per-form records)."""
    if tree.get("slug") != "milcery" or not tree.get("branches"):
        return []
    details = [d for d in edge_details.get(("milcery", "alcremie")) or []
               if (d.get("evolved_pokemon_form") or {}).get("name")]
    alc_branch = next((b for b in tree["branches"]
                       if b["node"]["slug"] == "alcremie"), None)
    if not details or alc_branch is None:
        return []
    alc = alc_branch["node"]
    pid = (_get_pokemon_json("alcremie") or {}).get("id") or 869
    lines = []
    for d in details:
        form = d["evolved_pokemon_form"]["name"]    # alcremie-ruby-cream-...
        suffix = form[len("alcremie-"):]
        home = form_home_url("%s-%s" % (pid, suffix))
        node = dict(alc)
        node.update(q="alcremie", form=form)
        if home:
            node.update(sprite=home,
                        sprite_alt=" ".join([alc["sprite"]]
                                            + alc["sprite_alt"].split()))
        # that form's own Gigantamax form (same Dynamax label, form name in
        # the title so every line reads as its own form)
        node["branches"] = []
        for gb in alc["branches"]:
            g = dict(gb["node"])
            g["form"] = "alcremie-gmax-" + suffix
            node["branches"].append(dict(gb, node=g))
        label = _evolution_label(d)
        line = {k: v for k, v in tree.items() if k != "extra_lines"}
        line["branches"] = [{"labels": [label], "node": node}]
        lines.append(line)
    return lines


def _evolution_tree(chain, current_species, current_form):
    """The whole evolution line as a tree for the Details tab, or None for a
    Pokémon that neither evolves nor has a Mega Evolution:

        {"slug", "q", "form", "name", "sprite", "gen", "mega", "games",
         "current", "branches": [{"labels": [...], "node": {...}}]}

    Branches are the Pokémon it evolves into, then its Mega / Primal forms.
    The node for `current_form` (the form on screen) is marked current; when
    that form has no node, the Pokémon's own node is."""
    root = (chain or {}).get("chain") or {}
    if not (root.get("species") or {}).get("name"):
        return None

    slugs = []

    def collect(n):
        slug = (n.get("species") or {}).get("name")
        if slug and slug not in slugs:
            slugs.append(slug)
        for child in n.get("evolves_to") or []:
            collect(child)

    collect(root)
    with ThreadPoolExecutor(max_workers=6) as pool:
        species_of = dict(zip(slugs, pool.map(_fetch_species_cached, slugs)))

    # the evolution_details of each step of the chain, for the labels above
    # the arrows of the regional lines
    edge_details = {}

    def collect_edges(n):
        parent = (n.get("species") or {}).get("name")
        for child in n.get("evolves_to") or []:
            edge_details[(parent, (child.get("species") or {}).get("name"))] \
                = child.get("evolution_details")
            collect_edges(child)

    collect_edges(root)
    by_slug = {}

    def build(n):
        sp = n.get("species") or {}
        slug = sp.get("name")
        species = species_of.get(slug) or {}
        sid = species.get("id") or _id_from_url(sp.get("url"))
        default = {}
        for v in species.get("varieties") or []:
            if v.get("is_default"):
                default = v.get("pokemon") or {}
                break
        pid = _id_from_url(default.get("url")) or sid
        gen = _species_generation(sid) if sid else 1
        icons = _sprite_candidates(pid)
        # The games this base form is in, from the same source the detail page
        # uses for its own game list (move learnsets / sprites, plus the
        # Champions / Z-A that PokeAPI's Pokedex list records). _species_games
        # alone read only the Pokedex list, which omits Alola / Hoenn for many
        # Gen-6 Pokémon — that is what greyed out Froakie / Frogadier in
        # Sun / Moon even though the detail page listed them.
        data = _get_pokemon_json(slug)
        game_set = set(_base_form_games(species, sid, data))
        if pid:
            # Cache-only probes (never a live HTTP request): the tree is built
            # on every page load for every node, so a cold cache would turn it
            # into dozens of slow requests. The regular detail path warms the
            # cache as people browse, and these checks pick the result up.
            if any(_url_exists_cached(tmpl.format(pid)) is True
                   for tmpl in CHAMPIONS_SPRITE_URLS):
                game_set.add("champions")
            if any(_url_exists_cached(
                       "{}{}{}.{}".format(_ZA_SPRITE_REPO, "", pid, ext))
                       is True for ext in ("png", "webp")):
                game_set.add("legends-za")
        node = {
            "slug": slug, "q": slug, "form": default.get("name") or slug,
            "name": _pretty(slug),
            "sprite": icons[0] if icons else "",
            "sprite_alt": " ".join(icons[1:]),
            "gen": gen, "mega": False, "current": False,
            "games": [vg for vg, _ in VERSION_GROUPS if vg in game_set],
            "branches": [],
        }
        by_slug[slug] = node
        for child in n.get("evolves_to") or []:
            if (child.get("species") or {}).get("name") in _REGIONAL_ONLY:
                continue    # only reached from a regional form: its own line
            node["branches"].append({
                "labels": _evolution_labels(child.get("evolution_details")),
                "node": build(child),
            })
        branches, extras = _transformation_branches(slug, species, gen)
        node["branches"].extend(branches)
        extra_lines.extend(extras)
        return node

    def regional_node(slug, variety, region):
        """A node of a regional line: the regional form (its own sprite and
        id) or, for variety None, the Pokémon's normal form."""
        species = species_of.get(slug) or {}
        sid = species.get("id")
        pokemon = {}
        for v in species.get("varieties") or []:
            vp = v.get("pokemon") or {}
            if (variety and vp.get("name") == variety) or (
                    not variety and v.get("is_default")):
                pokemon = vp
                break
        if not pokemon:
            return None
        pid = _id_from_url(pokemon.get("url")) or sid
        icons = _sprite_candidates(pid)
        gated = bool(variety) or slug in _REGIONAL_ONLY
        if variety == "basculin-white-striped":
            name = "White-Striped Basculin"
        elif variety:
            name = "%s %s" % (_REGION_ADJ[region], _pretty(slug))
        else:
            name = _pretty(slug)
        return {
            "slug": slug, "q": pokemon.get("name") or slug,
            "form": pokemon.get("name") or slug, "name": name,
            "sprite": icons[0] if icons else "",
            "sprite_alt": " ".join(icons[1:]),
            "gen": _species_generation(sid) if sid else 1,
            "mega": False, "regional": gated, "gated": gated,
            "games": [vg for vg, _ in VERSION_GROUPS
                      if (vg in _REGION_GAMES[region]
                          or vg in _REGIONAL_EXTRA_GAMES.get(
                              variety or slug, ()))
                      and not (vg == "champions"
                               and variety in _NOT_IN_CHAMPIONS)] if gated
                     else _species_games(species, sid),
            "branches": [], "current": False,
        }

    def regional_line(spec, region):
        slug, variety, kids = spec
        node = regional_node(slug, variety, region)
        if node is None:
            return None
        for kid in kids:
            child = regional_line(kid, region)
            if child is None:
                continue
            if kid[0] in _GENDER_EVOLUTIONS:
                node["branches"].extend(_gender_branches(
                    child, _GENDER_EVOLUTIONS[kid[0]],
                    species_of.get(kid[0])))
                continue
            item = _REGIONAL_EVO_ITEMS.get(
                (variety or slug, kid[1] or kid[0]))
            labels = [{
                "text": "", "sub": "", "item": item, "move": "",
                "item_name": _item_display(item),
                "item_sprite": ITEM_SPRITE_BASE + item + ".png",
                "title": _item_display(item),
            }] if item else _evolution_labels(
                edge_details.get((slug, kid[0])))
            node["branches"].append({"labels": labels, "node": child})
        return node

    extra_lines = []
    tree = build(root)
    _strip_regional_items(tree)
    _split_form_evolutions(tree, species_of)
    _split_meowstic(tree, species_of)
    if "rockruff" in species_of and "lycanroc" in species_of:
        _split_lycanroc(tree, species_of, edge_details, extra_lines)
    for region, spec in _REGIONAL_LINES:
        if not all(n[0] in species_of for n in _regional_walk(spec)):
            continue            # that line is not part of this chain
        if spec[1]:
            line = regional_line(spec, region)      # a line of its own
            if line is not None:
                extra_lines.append(line)
            continue
        host = by_slug.get(spec[0])                 # hangs off a normal one
        if host is None:
            continue
        for kid in spec[2]:
            child = regional_line(kid, region)
            if child is None:
                continue
            labels = _evolution_labels(edge_details.get((spec[0], kid[0])))
            # after the normal evolutions, before the Mega / Gigantamax ones
            at = sum(1 for b in host["branches"] if not b["node"]["mega"])
            host["branches"].insert(at, {"labels": labels, "node": child})
    # Flabébé: one line per flower colour, the Eternal Flower line after them
    if root["species"]["name"] == "flabebe" and tree["branches"]:
        color_lines = _color_lines(tree, species_of)
        if color_lines:
            tree = color_lines[0]
            extra_lines[:0] = color_lines[1:]
    # Pumpkaboo: one Pumpkaboo -> Gourgeist line per size
    size_spec = _SIZE_LINES.get(root["species"]["name"])
    if size_spec and tree["branches"] and size_spec[0] in species_of:
        evo, sizes = size_spec
        base_sp = root["species"]["name"]
        labels = tree["branches"][0]["labels"]
        size_lines = []
        for size in sizes:
            line = _form_node(base_sp, "%s-%s" % (base_sp, size),
                              species_of.get(base_sp))
            line["branches"] = [{
                "labels": labels,
                "node": _form_node(evo, "%s-%s" % (evo, size),
                                   species_of.get(evo)),
            }]
            size_lines.append(line)
        tree = size_lines[0]
        extra_lines[:0] = size_lines[1:]
    # The normal (Unovian Red / Blue-Striped) Basculin is not drawn: the line
    # is just White-Striped -> Basculegion, on every Basculin page. All three
    # striped forms are the Form buttons instead.
    basculin_species = current_species == "basculin"
    if extra_lines and basculin_species:
        tree = extra_lines.pop(0)
    elif (not tree["branches"] and extra_lines
          and current_species not in _LINE_IS_REGIONAL_ONLY):
        # nothing evolves the normal way: the regional line is the line
        tree = extra_lines.pop(0)
    # Qwilfish / Farfetch'd: the normal form (no evolution) is drawn as its
    # own line beside the regional one, so that is what a Johto / Kanto page
    # highlights, never the Hisuian / Galarian form
    if not tree["branches"] and not extra_lines:
        return None
    # lines for forms that have a Mega of their own (Eternal Flower Floette),
    # drawn below the normal line
    tree["extra_lines"] = extra_lines

    nodes = []

    def flatten(node):
        nodes.append(node)
        for b in node["branches"]:
            flatten(b["node"])

    flatten(tree)
    for line in extra_lines:
        flatten(line)

    # A step that works differently from game to game (a stone in one, a
    # place in another, a style move in Legends Arceus) shows only the way
    # of the selected game: the labels of each game's way are drawn and the
    # page keeps the one that applies.
    def per_game_labels(node):
        for b in node["branches"]:
            child = b["node"]
            games = child.get("games") or []
            details = edge_details.get((node["slug"], child["slug"]))
            if (details and games and not child.get("mega")
                    and (node.get("q"), child.get("q"))
                    not in _REGIONAL_EVO_ITEMS):
                groups = _label_groups(details, games)
                if len(groups) > 1:
                    b["label_groups"] = groups
            per_game_labels(child)

    per_game_labels(tree)
    for line in extra_lines:
        per_game_labels(line)
    # the normal Slowpoke line never shows the Galarica Cuff / Wreath (they
    # only evolve Galarian Slowpoke, which has its own line)
    if tree["slug"] != "slowpoke-galar":
        _strip_regional_items(tree)
    # Attach a form-change branch (Greninja → Ash-Greninja, Aegislash ⇄ Blade,
    # ...) to EVERY node in the line whose species changes form — not just the
    # Pokémon the page is about. This is what puts the Ash-Greninja branch on
    # the Greninja node of the Froakie / Frogadier lines, not only their Mega.
    _merge_form_change(tree, species_of, current_form)
    for line in extra_lines:
        _merge_form_change(line, species_of, current_form)
    # Toxel -> Toxtricity: the single node the form-change / Gigantamax passes
    # dressed up becomes two branches (Amped, Low Key), each with its own
    # Gigantamax form and its "30 + (stat)" trigger.
    _split_toxtricity(tree, species_of, edge_details)
    # _merge_form_change / _split_toxtricity can add nodes (the Meowstic
    # female, the Aegislash blade, the Toxtricity Low Key, ...) that the
    # `nodes` list above was built before; re-collect so the page's own form is
    # found and marked current (a meowstic-female page, an aegislash-blade
    # page, a toxtricity-low-key page, ...).
    # Milcery -> Alcremie: one line per Alcremie form instead of one node
    # with a pile of Sweets above the arrow
    alcremie = _alcremie_lines(tree, edge_details)
    if alcremie:
        tree["branches"] = alcremie[0]["branches"]
        extra_lines.extend(alcremie[1:])
    nodes = []
    flatten(tree)
    for line in extra_lines:
        flatten(line)
    if current_species == "zygarde":
        # Mega Zygarde comes from Zygarde Complete, so on every Zygarde page
        # the Zygarde in the line is drawn (and linked) as that form
        complete = _get_pokemon_json("zygarde-complete")
        icons = _sprite_candidates((complete or {}).get("id"))
        if icons:
            for n in nodes:
                if n["slug"] == "zygarde" and not n["mega"]:
                    n["form"] = n["q"] = "zygarde-complete"
                    n["name"] = "Zygarde Complete"
                    n["sprite"] = icons[0]
                    n["sprite_alt"] = " ".join(icons[1:])
    # on the Red / Blue-Striped pages no node of the line is the page viewed
    basculin_page = (basculin_species
                     and current_form != "basculin-white-striped")
    target = None
    if not basculin_page:
        target = next((n for n in nodes if n["form"] == current_form), None)
        if target is None:
            target = next((n for n in nodes
                           if n["slug"] == current_species and not n["mega"]
                           and not n.get("regional")), None)
        if target is None and current_species not in _LINE_IS_REGIONAL_ONLY:
            target = next((n for n in nodes
                           if n["slug"] == current_species
                           and not n["mega"]), None)
    if target is not None:
        target["current"] = True
        # both gender forms are this one page
        for n in nodes:
            if n.get("gender_split") and n["slug"] == target["slug"]:
                n["current"] = True
    # a line with this many branches is listed (by game) rather than drawn
    tree["compact"] = len(tree["branches"]) > _COMPACT_BRANCHES
    if tree["compact"]:
        tree["methods"] = _evolution_methods(tree, edge_details)
        tree["ring"] = _evolution_ring(tree, edge_details)
    return tree


_BULBA_LOCATIONS = {}          # (page title, game, form word) -> notes
_bulba_loc_backoff = 0.0


def _bulbapedia_locations(source, game):
    """Written wild locations of a Pokémon in a game PokeAPI has none for,
    read from its Bulbapedia page (the page HTML is cached on disk, the
    result in memory). Never raises: [] on any problem."""
    global _bulba_loc_backoff
    if game not in bulbapedia.LOCATION_ROWS:
        return []
    species = source.get("species") or {}
    name = source.get("name") or ""
    form_word = ""
    for token, word in (("-galar", "Galarian"), ("-alola", "Alolan"),
                        ("-hisui", "Hisuian"), ("-paldea", "Paldean")):
        if token in name:
            form_word = word
    title = bulbapedia.pokemon_title(_english_name(
        species, source.get("species_name") or name))
    key = (title, game, form_word)
    if key in _BULBA_LOCATIONS:
        return _BULBA_LOCATIONS[key]
    if time.time() < _bulba_loc_backoff:
        return []
    try:
        fetcher = bulbapedia.Fetcher(
            _DATA_DIR / ".bulbapedia_cache", delay=0.2, timeout=8)
        notes = bulbapedia.scrape_game_locations(
            fetcher, title, game, form_word)
    except Exception:
        logging.getLogger(__name__).exception(
            "Could not read locations for %s", title)
        return []
    if notes is None:
        if fetcher.failed:           # offline: try again later
            _bulba_loc_backoff = time.time() + SCRAPE_BACKOFF_SECONDS
            return []
        notes = []                   # no such page
    _BULBA_LOCATIONS[key] = notes
    return notes


# Hand-written encounter rows for games where PokeAPI has none. Same shape
# as the rows _encounter_info builds; key is (game, National Dex number).
MANUAL_ENCOUNTERS = {
    ("brilliant-diamond-shining-pearl", "493"): [
        {"location": "Spear Pillar", "method": "Static", "levels": "80",
         "chance": 100, "versions": ""},
    ],
}


def _encounter_info(source, game):
    """Where the Pokemon is found in the wild in this game."""
    versions = GAME_VERSIONS.get(game, [])
    wanted = set(versions)
    rows = {}
    chance = {}
    for area in source.get("encounters") or []:
        loc = (area.get("location_area") or {}).get("name") or ""
        if loc.endswith("-area"):
            loc = loc[:-5]
        loc = _pretty(loc)
        for vd in area.get("version_details") or []:
            v = (vd.get("version") or {}).get("name")
            if v not in wanted:
                continue
            for ed in vd.get("encounter_details") or []:
                method = (ed.get("method") or {}).get("name") or "unknown"
                row = rows.setdefault((loc, method), {
                    "location": loc,
                    "method": re.sub(r"\bSos\b", "SOS", _pretty(method)),
                    "min": None, "max": None, "chance": 0,
                    "versions": set(),
                })
                lo, hi = ed.get("min_level"), ed.get("max_level")
                if lo is not None:
                    row["min"] = lo if row["min"] is None else min(row["min"], lo)
                if hi is not None:
                    row["max"] = hi if row["max"] is None else max(row["max"], hi)
                row["versions"].add(v)
                key = (loc, method, v)
                chance[key] = chance.get(key, 0) + (ed.get("chance") or 0)
    out = []
    for (loc, method), row in sorted(rows.items()):
        best = max(chance[(loc, method, v)] for v in row["versions"])
        if row["min"] is None:
            levels = ""
        elif row["min"] == row["max"]:
            levels = str(row["min"])
        else:
            levels = "%s–%s" % (row["min"], row["max"])
        out.append({
            "location": loc,
            "method": row["method"],
            "levels": levels,
            "chance": min(best, 100),
            # blank when it is in every version of the game
            "versions": "" if row["versions"] == wanted else ", ".join(
                _pretty(v) for v in versions if v in row["versions"]
            ),
        })
    if not out:
        pid = str(source.get("species_id") or "")
        out = [dict(r) for r in MANUAL_ENCOUNTERS.get((game, pid), [])]
    more = max(0, len(out) - MAX_ENCOUNTER_ROWS)

    # No rows from PokeAPI: use the written locations for this game.
    blocks = _load_location_notes().get(game) or []
    notes = []
    if not out:
        pid = str(source.get("species_id") or "")
        for block in blocks:
            hit = (block.get("pokemon") or {}).get(pid)
            if hit:
                notes.append({
                    "region": block.get("region", ""),
                    "text": hit.get("t", ""),
                    "version": hit.get("v", ""),
                })
    # Still nothing (Sword / Shield: PokeAPI has none): read Bulbapedia
    if not out and not notes:
        notes = _bulbapedia_locations(source, game)
    return {
        "rows": out[:MAX_ENCOUNTER_ROWS],
        "more": more,
        "notes": notes,
        # PokeAPI has no wild-location data for these games, but the
        # written locations cover them
        "supported": game not in NO_ENCOUNTER_DATA or bool(blocks) or bool(notes),
        "from_notes": bool(blocks) or bool(notes),
    }


def _dex_matches(game, dex_name):
    d = dex_name or ""
    if game == "legends-za":
        return "lumiose" in d or "hyperspace" in d
    if game == "champions":
        return "champions" in d
    return d in GAME_DEXES.get(game, ())


def _pick_past(records, key, game_gen):
    """past_types / past_abilities hold what a Pokemon had up to and including
    the generation named. The earliest such record at or after this game's
    generation is what applied in the game; None if the current data does."""
    best = None
    for rec in records or []:
        gen = _ROMAN_GEN.get((rec.get("generation") or {}).get("name"))
        if gen and gen >= game_gen and (best is None or gen < best[0]):
            best = (gen, rec.get(key) or [])
    return best[1] if best else None


def _gender_text(rate):
    if rate is None:
        return ""
    if rate < 0:
        return "Genderless"
    female = rate * 12.5
    return "%g%% male / %g%% female" % (100 - female, female)


def _form_natures(chain, form):
    """The natures that let a form-change evolution into `form` happen, as
    labels (Toxtricity: the natures that keep Attack >= Sp. Atk become Amped,
    those that keep Sp. Atk >= Attack become Low Key). Read from the chain's
    `allowed_natures` and labelled from the nature list; [] when the form has
    no such record (so the Game Info section is simply not shown)."""
    root = (chain or {}).get("chain") or {}
    found = []

    def walk(n):
        for child in n.get("evolves_to") or []:
            for d in child.get("evolution_details") or []:
                ef = (d.get("evolved_pokemon_form") or {}).get("name")
                if ef == form and d.get("allowed_natures"):
                    found.extend(
                        (x or {}).get("name")
                        for x in d["allowed_natures"])
            walk(child)

    walk(root)
    if not found:
        return []
    table = _load_extra("nature_list.json")
    return [(table.get(n) or {}).get("label") or _pretty(n)
            for n in dict.fromkeys(found)]


def build_game_info(source, game):
    """Everything the Game Info tab shows for one game, from the data
    fetch_game_info_source collected. Pure, so it is cheap to call again
    each time another game button is picked."""
    gen = GAME_GENERATION.get(game, 9)
    versions = GAME_VERSIONS.get(game, [])
    species = source.get("species") or {}

    # types in that game
    types = _unique_types(source.get("types"))
    past = _pick_past(source.get("past_types"), "types", gen)
    if past:
        types = _unique_types(past)

    # abilities in that game (none before Gen 3, no hidden ones before Gen 5,
    # and none in Legends Arceus / Legends Z-A, which dropped abilities)
    abilities = []
    if gen >= 3 and game not in NO_ABILITY_GAMES:
        slots = _pick_past(source.get("past_abilities"), "abilities", gen)
        if slots is None:
            slots = source.get("abilities") or []
        for a in slots:
            ab = (a.get("ability") or {}).get("name")
            if not ab or (a.get("is_hidden") and gen < 5):
                continue
            abilities.append({"name": ab, "hidden": bool(a.get("is_hidden"))})

    # Pokedex entries and regional numbers
    entries = []
    seen = set()
    for e in species.get("flavor_text_entries") or []:
        if (e.get("language") or {}).get("name") != "en":
            continue
        v = (e.get("version") or {}).get("name")
        if not _version_in_game(game, v):
            continue
        text = " ".join((e.get("flavor_text") or "").split())
        if text and text not in seen:
            seen.add(text)
            entries.append({"version": _pretty(v), "text": text})
    if not entries:
        entries = _extra_dex_entries(species.get("name"), game)
    dex = [
        {"name": _pretty(p["pokedex"]["name"]), "number": p.get("entry_number")}
        for p in species.get("pokedex_numbers") or []
        if _dex_matches(game, (p.get("pokedex") or {}).get("name"))
    ]

    # facts
    # Twelve cards, two rows of six: nine Pokédex cards, then the three
    # breeding cards (Egg groups, Gender ratio, Egg cycles) as the last three.
    ff = _form_facts({
        "height": source.get("height"), "weight": source.get("weight"),
        "base_experience": source.get("base_experience"),
        "stats": source.get("stats") or [],
    })
    genus = next((g.get("genus") for g in species.get("genera") or []
                  if (g.get("language") or {}).get("name") == "en"), None)
    intro = _species_generation(species.get("id") or source.get("species_id"))
    bh = species.get("base_happiness")
    eggs = [_pretty(g["name"]) for g in species.get("egg_groups") or []]
    hc = species.get("hatch_counter")
    cr = species.get("capture_rate")
    gr = species.get("growth_rate")
    facts = [
        ("Species", genus or "—"),
        ("Height", "%s m" % ff["height"] if ff["height"] else "—"),
        ("Weight", "%s kg" % ff["weight"] if ff["weight"] else "—"),
        ("EV yield", ff["ev_yield"]),
        ("Base exp", ff["base_exp"] if ff["base_exp"] is not None else "—"),
        ("Introduced in", "Generation %d" % intro),
    ]
    if gen >= 2:
        facts += [
            ("Base friendship", bh if bh is not None else "—"),
            ("Catch rate", cr if cr is not None else "—"),
            ("Growth rate", _pretty(gr["name"]) if gr else "—"),
            ("Egg groups", ", ".join(eggs) if eggs else "—"),
            ("Gender ratio", _gender_text(species.get("gender_rate")) or "—"),
            ("Egg cycles", hc if hc is not None else "—"),
        ]
    else:
        facts += [
            ("Catch rate", cr if cr is not None else "—"),
            ("Growth rate", _pretty(gr["name"]) if gr else "—"),
        ]

    encounters = _encounter_info(source, game)
    # Z-A: a Pokemon only found in the Mega Dimension is in Hyperspace
    if (game == "legends-za" and not encounters.get("rows")
            and not encounters.get("notes")
            and any("hyperspace" in ((p.get("pokedex") or {}).get("name") or "")
                    for p in species.get("pokedex_numbers") or [])):
        encounters["notes"] = [{"region": "Hyperspace", "text": "Hyperspace",
                                "version": ""}]
    # Mega Evolution is drawn in the Evolution line (stone on the arrow), so
    # it is not repeated here: this tab only lists what the line cannot say.
    evolution = _evolution_info(source, gen, game)
    # Zygarde in Z-A: found under Prism Tower after the story (its Mega
    # Evolution is in the Evolution line too)
    if game == "legends-za" and species.get("name") == "zygarde":
        encounters = {
            "rows": [{"location": "Prism Tower (Post Game)",
                      "method": "Battle",
                      "levels": "84", "chance": 100, "versions": ""}],
            "more": 0, "notes": [], "supported": True, "from_notes": False,
        }
        evolution["special_edges"] = []
    return {
        "game": game,
        "label": dict(VERSION_GROUPS).get(game, _pretty(game)),
        "generation": gen,
        "name": _pretty(source.get("species_name") or source.get("name")),
        "species": source.get("species_name") or source.get("name"),
        "evolution": evolution,
        # The natures that let THIS form happen (Toxtricity: the natures that
        # keep Attack >= Sp. Atk become Amped, the rest Low Key). [] when the
        # form has no such record — the Game Info section is then not shown.
        "evolution_natures": _form_natures(
            source.get("chain"), source.get("name")),
        "encounters": encounters,
        "evolves_from": _pretty(
            (species.get("evolves_from_species") or {}).get("name")
        ),
        "types": types,
        "abilities": abilities,
        "no_abilities": gen < 3 or game in NO_ABILITY_GAMES,
        "dex": dex,
        "entries": entries,
        "facts": facts,
        "not_yet": intro > gen,
    }


def fetch_game_info_source(name):
    """Everything the Game Info tab needs about a Pokemon, game-independent:
    its record, species, evolution chain and wild encounters. Cached for an
    hour so flicking between games does not re-download it. None when the
    Pokemon is not found."""
    key = (name or "").strip().lower()
    if not key:
        return None
    hit = _GAME_INFO_CACHE.get(key)
    if hit and time.time() - hit[0] < GAME_INFO_CACHE_SECONDS:
        return hit[1]
    data = _get_pokemon_json(key)
    if not data:
        return None
    species_name = (data.get("species") or {}).get("name")
    species = _fetch_species(species_name)
    species_id = species.get("id") or data.get("id")
    chain_url = (species.get("evolution_chain") or {}).get("url")
    with ThreadPoolExecutor(max_workers=2) as pool:
        chain_job = pool.submit(_get_json, chain_url) if chain_url else None
        enc_job = (
            pool.submit(_get_json, POKEAPI_ENCOUNTERS.format(species_id))
            if species_id else None
        )
        chain = chain_job.result() if chain_job else None
        chain = _clean_chain(chain) if isinstance(chain, dict) else chain
        encounters = enc_job.result() if enc_job else None
    source = {
        "name": data.get("name"),
        "species_name": species_name or data.get("name"),
        "species_id": species_id,
        "species": species,
        "types": data.get("types") or [],
        "past_types": data.get("past_types") or [],
        "abilities": data.get("abilities") or [],
        "past_abilities": data.get("past_abilities") or [],
        # size, base experience and EV yield of this form (Pokédex data box)
        "height": data.get("height"),
        "weight": data.get("weight"),
        "base_experience": data.get("base_experience"),
        "stats": data.get("stats") or [],
        "chain": chain if isinstance(chain, dict) else {},
        "encounters": encounters if isinstance(encounters, list) else [],
    }
    if len(_GAME_INFO_CACHE) > 200:
        _GAME_INFO_CACHE.clear()
    _GAME_INFO_CACHE[key] = (time.time(), source)
    return source


def fetch_game_info(name, game):
    """Game Info for one Pokemon in one game (None if either is unknown)."""
    if game not in GAME_VERSIONS:
        return None
    source = fetch_game_info_source(name)
    if not source:
        return None
    return build_game_info(source, game)


# ---- search filters --------------------------------------------------------
# The filter bars next to every search box (Type, Generation, Gender, Form...)
# narrow the suggestion lists. Each build_*_filters() returns a small dict
# keyed by name, which views.filter_data() caches on disk; the browser does
# the actual filtering (static/pokedex/filters.js), so nothing here runs per
# keystroke. A builder returns None when PokeAPI could not be reached, so a
# partial answer is never cached.
POKEAPI_ROOT = "https://pokeapi.co/api/v2/"
_GENERATION_CACHE = []


def _names_at(data, key):
    """[name, ...] of the {name, url} entries under data[key]."""
    return [e["name"] for e in (data.get(key) or []) if e.get("name")]


def _generation_data():
    """[{n, species (ids), moves, abilities}] for every generation PokeAPI
    lists (one request each); [] when it cannot be reached."""
    if _GENERATION_CACHE:
        return _GENERATION_CACHE
    index = _get_json(POKEAPI_ROOT + "generation?limit=100")
    ids = [
        _mon_id(g.get("url"))
        for g in ((index or {}).get("results") or [])
    ]
    ids = [i for i in ids if i]
    if not ids:
        return []
    with ThreadPoolExecutor(max_workers=6) as pool:
        loaded = list(pool.map(
            lambda i: _get_json(POKEAPI_ROOT + "generation/%d" % i), ids,
        ))
    if not all(isinstance(d, dict) for d in loaded):
        return []   # retry next time rather than cache a partial list
    for n, d in zip(ids, loaded):
        _GENERATION_CACHE.append({
            "n": n,
            "species": {
                _mon_id(e.get("url")) for e in d.get("pokemon_species") or []
            },
            "moves": set(_names_at(d, "moves")),
            "abilities": set(_names_at(d, "abilities")),
        })
    return _GENERATION_CACHE


def _form_kind(name, pid):
    """base / mega / gmax / tera / other, for the Form filter."""
    name = name or ""
    if not pid or int(pid) < 10000:
        return "base"
    if "-mega" in name:
        return "mega"
    if "-gmax" in name or "-eternamax" in name:
        return "gmax"
    if "-tera" in name or "-stellar" in name:
        return "tera"
    if any(r in name for r in ("-alola", "-galar", "-hisui", "-paldea")):
        return "regional"
    if name.endswith("-female"):
        return "gender"
    return "other"


def _gender_sets():
    """(species ids that can be female, species ids that can be male), or
    None. A species in neither set is genderless."""
    sets = []
    for g in ("female", "male"):
        d = _get_json(POKEAPI_ROOT + "gender/" + g)
        if not isinstance(d, dict):
            return None
        sets.append({
            _mon_id((e.get("pokemon_species") or {}).get("url"))
            for e in d.get("pokemon_species_details") or []
        })
    return sets[0], sets[1]


def build_pokemon_filters(mons):
    """{pokemon name: {"t": [types], "g": generation, "x": gender, "f": form}}
    for the [{id, name}, ...] of the Pokemon search list. Gender is "both",
    "female" (only), "male" (only) or "none" (genderless)."""
    types = _mon_type_map()
    species_dex = _species_dex_map()
    gens = _generation_data()
    genders = _gender_sets()
    if not (types and gens and genders and species_dex):
        return None
    gen_of = {}
    for g in gens:
        for sid in g["species"]:
            gen_of[sid] = g["n"]
    female, male = genders
    out = {}
    for m in mons:
        try:
            pid = int(m["id"])
        except (KeyError, TypeError, ValueError):
            continue
        name = m.get("name") or ""
        sid = _dex_number(name, pid, species_dex)
        can_f, can_m = sid in female, sid in male
        out[name] = {
            "t": types.get(pid, []),
            "g": gen_of.get(sid),
            "x": ("both" if can_f and can_m else "female" if can_f
                  else "male" if can_m else "none"),
            "f": _form_kind(name, pid),
        }
    return out


def build_move_filters():
    """{move name: {"t": type, "c": physical / special / status,
    "g": generation}}."""
    index = _get_json(POKEAPI_ROOT + "type?limit=100")
    type_names = [
        t["name"] for t in (index or {}).get("results") or []
        if t.get("name") and t["name"] not in ("unknown", "shadow")
    ]
    classes = ("physical", "special", "status")
    gens = _generation_data()
    if not (type_names and gens):
        return None
    with ThreadPoolExecutor(max_workers=6) as pool:
        by_type = list(pool.map(
            lambda t: _get_json(POKEAPI_TYPE.format(t)), type_names,
        ))
        by_class = list(pool.map(
            lambda c: _get_json(POKEAPI_ROOT + "move-damage-class/" + c),
            classes,
        ))
    if not all(isinstance(d, dict) for d in by_type + by_class):
        return None
    out = {}
    for t, d in zip(type_names, by_type):
        for move in _names_at(d, "moves"):
            out.setdefault(move, {})["t"] = t
    for c, d in zip(classes, by_class):
        for move in _names_at(d, "moves"):
            out.setdefault(move, {})["c"] = c
    for g in gens:
        for move in g["moves"]:
            if move in out:
                out[move]["g"] = g["n"]
    # moves PokeAPI does not have yet (supplements.EXTRA_MOVES)
    newest = max(g["n"] for g in gens)
    for name, extra in extra_moves().items():
        out[name] = {
            "t": extra.get("type"), "c": extra.get("damage_class"),
            "g": newest,
        }
    return out


def build_ability_filters():
    """{ability name: {"g": generation}}."""
    gens = _generation_data()
    if not gens:
        return None
    out = {}
    for g in gens:
        for ability in g["abilities"]:
            out[ability] = {"g": g["n"]}
    return out


def build_nature_filters():
    """{nature slug: {"boost": stat-or-None, "decrease": stat-or-None}}.

    Built from the baked-in data/nature_list.json (the same table the Nature
    page searches), so the Nature page's filter bar can narrow the
    suggestions by what a nature does: neutral, or a specific stat up / down.
    """
    table = store.get("nature_list.json")
    if not table:
        return None
    out = {}
    for slug, row in table.items():
        out[slug] = {
            "boost": row.get("boost"),
            "decrease": row.get("decrease"),
        }
    return out


def build_item_filters():
    """{battle item name: {"c": category, "u": ["battle", "held"]}}. "battle"
    items can be used from the bag in a fight, "held" ones do something
    while a Pokemon holds them."""
    index = _get_json(POKEAPI_ROOT + "item-category?limit=200")
    cats = [
        c["name"] for c in (index or {}).get("results") or [] if c.get("name")
    ]
    attrs = ("usable-in-battle", "holdable", "holdable-passive",
             "holdable-active")
    if not cats:
        return None
    with ThreadPoolExecutor(max_workers=6) as pool:
        by_cat = list(pool.map(
            lambda c: _get_json(POKEAPI_ROOT + "item-category/" + c), cats,
        ))
        by_attr = list(pool.map(
            lambda a: _get_json(POKEAPI_ROOT + "item-attribute/" + a), attrs,
        ))
    if not all(isinstance(d, dict) for d in by_cat + by_attr):
        return None
    out = {}
    for c, d in zip(cats, by_cat):
        for item in _names_at(d, "items"):
            out[_plain_item_name(item)] = {"c": c, "u": []}
    for a, d in zip(attrs, by_attr):
        use = "battle" if a == "usable-in-battle" else "held"
        for item in _names_at(d, "items"):
            entry = out.get(_plain_item_name(item))
            if entry is not None and use not in entry["u"]:
                entry["u"].append(use)
    # Mega Stones and Z-Crystals are held, whatever PokeAPI tags them
    for item in MEGA_STONES + Z_CRYSTALS:
        entry = out.get(item)
        if entry is not None and "held" not in entry["u"]:
            entry["u"].append("held")
    return out