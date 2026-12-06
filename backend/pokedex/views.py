"""The JSON API behind the React single-page app.

There is no server-rendered HTML here: every view returns JSON. The two
kinds of endpoints are:

* data endpoints, which call into `pokedex.api` (the PokeAPI / Bulbapedia
  client) to look a thing up by name and hand the result back, and
* account endpoints (register / login / logout / me) and favourites, which
  talk to the database.

The heavy lifting lives in `api.py`; these views are thin. Every call into
the external APIs is wrapped so that an outage degrades to a clean JSON
error instead of an HTTP 500.
"""

import json
import logging
import os
import threading
import time
from hashlib import sha256
from concurrent.futures import ThreadPoolExecutor

import requests
from django.conf import settings
from django.contrib.auth import authenticate, login, logout
from django.contrib.auth.models import User
from django.core.cache import cache as _login_cache
from django.db import transaction
from django.db.models import Avg, Count
from django.http import HttpResponse, HttpResponseNotFound
from django.views.decorators.csrf import ensure_csrf_cookie
from django.utils.decorators import method_decorator
from rest_framework import status
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from . import api, store, supplements
from .contentfilter import is_offensive_multilingual, mask_game_words
from .models import (
    Favourite, SharedTeam, Team, TeamRating, UserProfile,
    generate_share_code,
)
from .serializers import (
    ChangePasswordSerializer, EmailSerializer,
    LoginSerializer, RegisterSerializer, UsernameSerializer,
)


def spa_index(request):
    """Serve the built React app's index.html for any non-API page.

    This is the file Vite generates at build time (``pokedex/static/dist/
    index.html``); unlike a hand-written template it references the
    CONTENT-HASHED asset names (``assets/index-<hash>.js``). It is served with
    ``Cache-Control: no-cache``: the browser must revalidate it on every load,
    so after a deploy it fetches the fresh shell and thereby the new hashed
    bundle. (Serving the old unhashed ``assets/index.js`` with no cache
    header let browsers keep it indefinitely — the cause of "searched a new
    Pokémon but the old one stays on screen until a lucky cache flush".)
    The hashed assets themselves are immutable and get their long
    ``Cache-Control`` from WhiteNoise postprocess.
    """
    # Production serves the collected copy (STATIC_ROOT, after
    # collectstatic); local dev and the test server fall back to the source
    # copy the Vite build writes into the app's static directory.
    for base in (settings.STATIC_ROOT, os.path.join(settings.BASE_DIR, 'pokedex', 'static')):
        path = os.path.join(base, 'dist', 'index.html')
        try:
            with open(path, 'r', encoding='utf-8') as f:
                html = f.read()
            break
        except OSError:
            continue
    else:
        return HttpResponseNotFound(
            "The frontend bundle is missing; run the frontend build."
        )
    response = HttpResponse(html, content_type='text/html')
    response['Cache-Control'] = 'no-cache'
    return response


# ---------------------------------------------------------------------------
# The cached entity lists.
#
# These live in the database (store.py: JsonDoc rows over the read-only
# seed data/reference.sqlite3) and are refreshed when they get
# old, exactly like the original site did. They are written here (not in
# api.py) because they are about *what can be searched for*, not about
# fetching one thing's details.
# ---------------------------------------------------------------------------

POKEMON_CACHE_MAX_AGE = 7 * 24 * 3600
POKEMON_CACHE_MIN_ENTRIES = 1050
# Alternate forms that are searchable by name (id 10001+ in PokeAPI).
SEARCHABLE_FORM_MARKERS = (
    "-mega", "-gmax",
    "-tera", "-stellar", "ogerpon-",
    "-alola", "-galar", "-hisui", "-paldea",
    "-female",
)
# Looks that are not worth a search result of their own.
HIDDEN_FORM_MARKERS = ("-totem",)
# Bump whenever the searchable forms above change, so a stale cached list is
# rebuilt instead of reused for a week.
POKEMON_LIST_VERSION = "forms-6"


def _data_path(filename):
    """The name of a stored document (see store.py). Kept as a function so
    the call sites below still read like they did when these were files."""
    return filename


def _read_json(name):
    return store.get(name)


def _write_json_atomic(name, data):
    store.put(name, data)


def _doc_fresh(name, max_age):
    """True when the stored document `name` exists and is younger than
    `max_age` seconds."""
    a = store.age(name)
    return a is not None and a < max_age


def _fetch_pokemon_list():
    """Every base Pokémon plus Mega and Gigantamax forms, sorted by name."""
    if not api._network_available():
        # PokeAPI unreachable: don't let this 30s request hang the list —
        # return [] so the caller falls back to the committed cache.
        return []
    r = requests.get(
        "https://pokeapi.co/api/v2/pokemon",
        params={"limit": 3000},
        timeout=30,
    )
    r.raise_for_status()
    data = []
    for p in r.json().get("results", []):
        pid = p["url"].rstrip("/").split("/")[-1]
        if not pid.isdigit():
            continue
        if int(pid) >= 10000 and any(
                m in p["name"] for m in HIDDEN_FORM_MARKERS):
            continue
        data.append({
            "id": pid,
            "name": p["name"],
            "sprite": (
                "https://raw.githubusercontent.com/"
                "PokeAPI/sprites/master/sprites/pokemon/"
                + pid + ".png"
            ),
        })
    data.extend(_cosmetic_form_entries(data))
    data.sort(key=lambda x: x["name"])
    return data


def _cosmetic_form_entries(data):
    """Searchable entries for the looks PokeAPI only has as a /pokemon-form/
    (Vivillon patterns, Unown letters, Furfrou trims, Alcremie flavours...).
    They reuse their Pokémon's id and sprite."""
    if not api._network_available():
        return []
    try:
        r = requests.get(
            "https://pokeapi.co/api/v2/pokemon-form",
            params={"limit": 3000}, timeout=30)
        r.raise_for_status()
        forms = r.json().get("results", [])
    except Exception:
        return []
    have = {p["name"]: p for p in data}
    out = []
    for f in forms:
        name = f.get("name") or ""
        if (not name or name in have
                or any(m in name for m in HIDDEN_FORM_MARKERS)):
            continue
        parts = name.split("-")
        base = next((have["-".join(parts[:i])]
                     for i in range(len(parts) - 1, 0, -1)
                     if "-".join(parts[:i]) in have), None)
        if base is None:
            continue
        out.append({"id": base["id"], "name": name,
                    "sprite": base["sprite"]})
    out = [p for p in out if p.get("name") != "arceus-unknown"]
    return out


def _with_3d_sprites(data):
    """The list with the 3D (Pokémon HOME) render on every entry, plus a 2D
    fallback, and the main-series games each one is in (for the team
    builder's game filter). Done when the list is sent, so an older cached
    list gets it too."""
    species_dex = api._species_dex_map()
    out = []
    # Arceus / Silvally: the plain name duplicates their "-normal" entry, so
    # only the typed ones ("Arceus (Normal)", "Arceus (Dark)", ...) are listed.
    names = {p.get("name") for p in data}
    # (Unown: its plain name duplicates "unown-a".)
    data = [p for p in data
            if (p.get("name") or "") + "-normal" not in names
            and (p.get("name") != "unown" or "unown-a" not in names)
            # Flabébé / Floette / Florges: the plain name is the Red one
            and not (p.get("name") in api._COLOR_LINE
                     and p["name"] + "-red" in names)]
    # A Pokémon whose default look also has an entry named for it (Cherrim /
    # Cherrim (Overcast), Burmy / Burmy (Plant), Shellos / Shellos (West)...):
    # only the named one is listed. Others keep their plain name, since it is a
    # different form (Genesect, Pichu, Gimmighoul, Xerneas...).
    by_id = {}
    for p in data:
        by_id.setdefault(p.get("id"), []).append(p.get("name") or "")
    keep_bare = {"pichu", "genesect", "gimmighoul", "xerneas",
                 "koraidon", "miraidon"}
    data = [p for p in data
            if (p.get("name") or "") in keep_bare
            or not any(o.startswith((p.get("name") or "") + "-")
                       for o in by_id.get(p.get("id"), []))]
    # Unown: ! and ? go after Z, not in the middle of the alphabet
    tail = [p for p in data if p.get("name") in
            ("unown-exclamation", "unown-question")]
    tail.sort(key=lambda p: p["name"] != "unown-exclamation")
    data = [p for p in data if p not in tail]
    z = next((i for i, p in enumerate(data)
              if p.get("name") == "unown-z"), None)
    if z is not None:
        data[z + 1:z + 1] = tail
    else:
        data += tail
    for p in data:
        if any((p.get("name") or "").startswith(b + "-")
               for b in api.BATTLE_BASE_ONLY):
            continue   # Koraidon / Miraidon builds and modes: not battle-usable
        if p.get("id"):
            sprite, alt = api.list_sprite(p.get("name"), p["id"], p["sprite"])
            # small Gen 5 pixel icon for the search suggestions (the HOME
            # render is ~100 KB, too slow on a poor connection)
            icon, icon_alt = api.list_icon(p.get("name"), p["id"])
            p = dict(p, sprite=sprite, sprite_alt=alt, sprite_3d=True,
                     sprite_sm=icon, sprite_sm_alt=icon_alt,
                     games=api.pokemon_in_games(p.get("name"), p.get("id")),
                     # The species a form belongs to ("rayquaza-mega" ->
                     # "rayquaza"), so the team builder can keep one species
                     # off the list once any of its forms is on the team.
                     species=api._species_of(p.get("name"), species_dex))
        out.append(p)
    return out


def get_pokemon_list():
    cache_path = _data_path("pokemon_list.json")
    version_path = cache_path + ".version"
    cached = None
    fresh = False
    if store.get(cache_path) is not None:
        try:
            cached = store.get(cache_path)
            age = store.age(cache_path)
            right_version = store.get(version_path) == POKEMON_LIST_VERSION
            has_forms = right_version and any(
                m in p["name"] for p in cached
                for m in SEARCHABLE_FORM_MARKERS
            )
            fresh = (
                len(cached) >= POKEMON_CACHE_MIN_ENTRIES
                and has_forms
                and age < POKEMON_CACHE_MAX_AGE
            )
        except Exception:
            cached = None
    if fresh:
        return _with_3d_sprites(cached)

    try:
        data = _fetch_pokemon_list()
    except Exception:
        return _with_3d_sprites(cached or [])

    # No network makes _fetch_pokemon_list() return [] (not raise): keep the
    # cached list instead of overwriting it with an empty one.
    if not data or (cached and len(data) < len(cached) // 2):
        return _with_3d_sprites(cached or [])

    store.put(cache_path, data)
    store.put(version_path, POKEMON_LIST_VERSION)
    return _with_3d_sprites(data)


def _with_extra_moves(names):
    """Add the moves PokeAPI does not have yet (supplements.EXTRA_MOVES)."""
    return sorted(set(names) | set(api.extra_moves()))


def get_move_list():
    cache_path = _data_path("move_list.json")
    data = store.get(cache_path)
    if data is not None:
        return _with_extra_moves(data)

    if not api._network_available():
        # PokeAPI unreachable: nothing to fetch, and the committed list is
        # already stored in the normal case — never hang 30s here.
        return _with_extra_moves([])
    moves = []
    offset = 0
    try:
        while True:
            r = requests.get(
                "https://pokeapi.co/api/v2/move",
                params={"limit": 1000, "offset": offset},
                timeout=30,
            )
            r.raise_for_status()
            batch = r.json().get("results", [])
            for m in batch:
                moves.append(m["name"])
            if not batch:
                break
            offset += 1000
    except Exception:
        pass
    moves.sort()
    store.put(cache_path, moves)
    return _with_extra_moves(moves)


def _cached_list(filename, build):
    """A list of names built by build() (which may raise), cached on disk and
    refreshed monthly. If the source is down an old list beats an empty one."""
    cache_path = _data_path(filename)
    cached = store.get(cache_path)
    if cached and _doc_fresh(cache_path, 30 * 24 * 3600):
        return cached
    try:
        names = sorted(set(build()))
    except Exception:
        return cached or []
    if not names:
        return cached or []
    store.put(cache_path, names)
    return names


def _cached_name_list(filename, url):
    def build():
        if not api._network_available():
            return []   # no network: let the caller fall back to the cache
        names = []
        offset = 0
        while True:
            r = requests.get(
                url, params={"limit": 500, "offset": offset}, timeout=30,
            )
            r.raise_for_status()
            batch = r.json().get("results", [])
            if not batch:
                break
            names.extend(a["name"] for a in batch)
            offset += 500
        return names
    return _cached_list(filename, build)


def get_ability_list():
    names = _cached_name_list(
        "ability_list.json", "https://pokeapi.co/api/v2/ability"
    )
    # Abilities PokeAPI does not have yet (from the nightly Showdown sync)
    return sorted(set(names) | api.extra_ability_names())


def get_nature_list():
    """The 25 natures, as a dict of slug -> {name, label, boost, decrease,
    description}. Stored as the `nature_list.json` document (stable, no need to
    re-fetch), so the lookup is instant and network-free."""
    return store.get("nature_list.json") or {}


def get_nature(name):
    """One nature by name (slug, case-insensitive), or None."""
    table = get_nature_list()
    key = (name or "").strip().lower()
    if not key:
        return None
    # Allow "Adamant" / "adamant" / "Adamant Nature" all to match "adamant".
    for slug, entry in table.items():
        if slug == key or entry.get("label", "").lower() == key:
            return entry
    return None


def _item_cats():
    d = store.get("filters_item.json")
    if not isinstance(d, dict):
        return {}
    return {n: (e.get("c", ""), e.get("u", []))
            for n, e in d.items() if isinstance(e, dict)}


def get_item_list():
    """Battle items only, A to Z."""
    def build():
        if not api._network_available():
            return []   # no network: let the caller fall back to the cache
        names = []
        for attr in api.BATTLE_ITEM_ATTRIBUTES:
            r = requests.get(
                "https://pokeapi.co/api/v2/item-attribute/" + attr,
                timeout=30,
            )
            r.raise_for_status()
            names.extend(i["name"] for i in r.json().get("items", []))
        return names
    names = _cached_list("battle_item_list.json", build)
    # Newer items PokeAPI has not tagged as battle items are added here, on
    # every call, so an older cached list still gets them.
    # Z-Crystals: show "firium-z", not PokeAPI's "firium-z--held"; the
    # "--bag" copies are left out.
    names = [api._plain_item_name(n) for n in names if "--bag" not in n]
    cats = _item_cats()
    if cats:
        names = [n for n in names
                 if api.is_battle_item(n, *cats.get(n, ("", ())))]
    # items only Showdown has so far (the nightly sync)
    return sorted(set(names) | set(api.BATTLE_ITEM_EXTRAS) | set(api.showdown_items()))


def get_held_item_list():
    """The member editor's item picker: only items a Pokémon holds that do
    something in battle (held items, Mega Stones, Z-Crystals, form-changing
    items). Evolution-only items (stones, sweets, apples...) are left out
    unless they also have a held battle effect (King's Rock, Metal Coat...)."""
    cats = _item_cats()
    out = []
    story = ("plot-advancement", "gameplay", "event-items")
    for n in get_item_list():
        # a key item stays only when it changes or fuses a Pokémon's form
        if cats.get(n, ("", ()))[0] in story \
                and n not in api._FORM_CHANGE_ITEM_SET:
            continue
        if n in api._EVOLUTION_ITEM_SET and n not in api._FORM_CHANGE_ITEM_SET \
                and n not in api.MEGA_STONES \
                and n not in ("deep-sea-tooth", "deep-sea-scale"):
            cat, uses = cats.get(n, ("", ()))
            if not (cat in api.HELD_BATTLE_CATEGORIES and "battle" not in uses):
                continue
        out.append(n)
    return out


# Games PokeAPI has little or unreliable item data for: their items come only
# from the Bulbapedia locations the Items page already reads.
# Games PokeAPI is unreliable for. Their items come from Showdown's data (see
# api.showdown_item_verdict) and, for the games Showdown has no data for (Z-A,
# Legends Arceus, Let's Go) and the items it does not list, from the
# Bulbapedia locations the Items page already reads.
_PARTIAL_ITEM_GAMES = api.FLAVOR_UNRELIABLE_GAMES
_where_games_started = False
_where_games_lock = threading.Lock()


def _where_games_path():
    return _data_path("item_games_where6.json")


def _build_where_games(names):
    """Background job: {item: [partial games it is in]} from Bulbapedia.
    Progress is saved as it goes (so the games show up while it runs); the
    ".done" marker is written only when every item has been read."""
    log = logging.getLogger(__name__)
    valid = {k for k, _ in api.MOVE_GAMES}
    path = _where_games_path()

    def save(data):
        store.put(path, data)

    out = _read_json(path) or {}
    failures = 0
    try:
        for n, name in enumerate(names, 1):
            try:
                where = api.fetch_item_where({"name": name})
            except Exception:
                where = None
            if where is None:        # network trouble: skip, give up if it persists
                failures += 1
                if failures >= 25:
                    log.warning("Item games: Bulbapedia unreachable, stopping")
                    save(out)
                    return
                continue
            failures = 0
            games = [g for g in where
                     if g in valid and g in _PARTIAL_ITEM_GAMES]
            if games:
                out[name] = games
            if n % 25 == 0:
                save(out)
        save(out)
        store.put(path + ".done", time.time())
        log.info("Item games: Bulbapedia data complete (%d items)", len(out))
    finally:
        global _where_games_started
        _where_games_started = False


def _start_where_games(names):
    global _where_games_started
    done = _where_games_path() + ".done"
    if _doc_fresh(done, FILTER_CACHE_MAX_AGE):
        return
    with _where_games_lock:
        if _where_games_started:
            return
        _where_games_started = True
    threading.Thread(
        target=_build_where_games, args=(list(names),), daemon=True,
    ).start()


def _with_where_games(base, names):
    """The per-game item lists: the older games from PokeAPI (plus the games
    Showdown's data decides), and the other games PokeAPI is unreliable for
    from the Bulbapedia data a background job collects."""
    _start_where_games(names)
    extra = _read_json(_where_games_path()) or {}
    order = {k: i for i, (k, _) in enumerate(api.VERSION_GROUPS)}
    showdown = set(api.SHOWDOWN_ITEM_GAMES)
    out = {}
    for name in set(base) | set(extra) | set(names):
        games = {
            g for g in base.get(name, [])
            if (g not in _PARTIAL_ITEM_GAMES or g in showdown)
            # Showdown's item data decides every game it covers
            and api.showdown_item_verdict(g, name) is not False
        }
        for g in extra.get(name, []):
            # Showdown decides its games for the items it lists
            if g in showdown and api.showdown_item_verdict(g, name) is not None:
                continue
            games.add(g)
        for g in api.SHOWDOWN_ITEM_GAMES:
            if api.showdown_item_verdict(g, name):
                games.add(g)
        # Z-A and Arceus: from the item targets in api.py, so they show up
        # without the Bulbapedia crawl
        plain = api._plain_item_name(name)
        spec = api._item_target_spec(plain) or {}
        for g in (spec.get("games") or ()):
            if g in order:
                games.add(g)
        if plain in api._ZA_EVOLUTION_ITEMS:
            games.add("legends-za")
        games = {g for g in games if api.item_can_exist_in(name, g)}
        games = api.apply_verified_games(name, games)
        if games:
            out[name] = sorted(games, key=lambda g: order.get(g, len(order)))
    return out


_base_games_started = False


def _build_base_games(names, cache_path):
    """Background job: PokeAPI's per-game item lists, written to disk."""
    global _base_games_started
    try:
        out = {}
        with ThreadPoolExecutor(max_workers=8) as pool:
            for name, games in zip(names, pool.map(api.item_games_of, names)):
                if games:
                    out[name] = games
        if out:
            store.put(cache_path, out)
    except Exception:
        logging.getLogger(__name__).warning(
            "Item games: could not build the PokeAPI lists", exc_info=True)
    finally:
        _base_games_started = False


def get_item_games():
    """{item name: [games it exists in]} for the battle items, so the Game
    filter can restrict item searches. Never blocks on the slow part: when
    the cache is missing or old, the last one on disk is served while a
    background job rebuilds it."""
    global _base_games_started
    names = get_item_list()
    cache_path = _data_path("item_games_v5.json")
    cached = _read_json(cache_path)
    fresh = bool(cached) and _doc_fresh(cache_path, FILTER_CACHE_MAX_AGE)
    if not fresh:
        # the newest older cache, so the filter keeps working meanwhile
        if not cached:
            # an older cache keeps the filter working meanwhile, minus its
            # Scarlet / Violet entries (they were not reliable)
            old = (_read_json(_data_path("item_games_v2.json"))
                   or _read_json(_data_path("item_games.json")) or {})
            cached = {n: [g for g in gs if g not in _PARTIAL_ITEM_GAMES]
                      for n, gs in old.items()}
        if names:
            with _where_games_lock:
                start = not _base_games_started
                _base_games_started = True
            if start:
                threading.Thread(
                    target=_build_base_games, args=(list(names), cache_path),
                    daemon=True,
                ).start()
    return _with_where_games(cached or {}, names)


FILTER_CACHE_MAX_AGE = 30 * 24 * 3600


_effects_started = False
_effects_lock = threading.Lock()


def _build_item_effects(cache_path, names):
    """Background job: one-line effects, written to disk as they come."""
    global _effects_started
    out = {}
    try:
        with ThreadPoolExecutor(max_workers=8) as pool:
            for n, (name, text) in enumerate(
                    zip(names, pool.map(api.item_short_effect, names)), 1):
                if text:
                    out[name] = text
                if n % 40 == 0 and out:
                    _write_json_atomic(cache_path, out)
        if out:
            _write_json_atomic(cache_path, out)
    except Exception:
        logging.getLogger(__name__).warning(
            "Item effects: build failed", exc_info=True)
    finally:
        _effects_started = False


def get_item_effects():
    """{item name: one-line effect} for the team builder's item picker.
    Never blocks on the slow part (hundreds of PokeAPI lookups): the last
    file on disk is served while a background job rebuilds it, so the first
    visit gets a partial list (the client retries) instead of a timeout."""
    global _effects_started
    cache_path = _data_path("item_effects.json")
    cached = _read_json(cache_path) or {}
    fresh = bool(cached) and _doc_fresh(cache_path, FILTER_CACHE_MAX_AGE)
    if not fresh:
        names = get_held_item_list()
        # items the file is still missing first, so a partial file fills up
        missing = [n for n in names if n not in cached]
        if names and (missing or not cached):
            with _effects_lock:
                start = not _effects_started
                _effects_started = True
            if start:
                threading.Thread(
                    target=_build_item_effects, args=(cache_path, names),
                    daemon=True,
                ).start()
    return cached


FILTER_KINDS = ("pokemon", "move", "ability", "item", "nature")


def _only_listed_items(data):
    """Item filter data cut down to the items the Items search can find, so
    the filters never offer a category none of the searchable items use."""
    listed = set(get_item_list())
    if not listed:
        return data
    return {name: v for name, v in data.items() if name in listed}


def _tag_items(data):
    """Add "t": [...] to the items that are Evolution / Form changing, for
    the Tag filter."""
    for name, entry in data.items():
        keys = api.item_tag_keys(name)
        if isinstance(entry, dict):
            if keys:
                entry["it"] = keys
            else:
                entry.pop("it", None)
    return data


def _game_items(data):
    """Add "gm": [games] to each item, for the Game filter."""
    try:
        games = get_item_games()
    except Exception:
        return data
    for name, entry in data.items():
        if isinstance(entry, dict):
            if games.get(name):
                entry["gm"] = games[name]
            else:
                entry.pop("gm", None)
    return data


def _tag_abilities(data):
    """Add "ef": [...] to each ability, for the Effect filter."""
    for name, entry in data.items():
        if isinstance(entry, dict):
            tags = supplements.ability_effect_tags(name)
            if tags:
                entry["ef"] = tags
            else:
                entry.pop("ef", None)
    return data


def _with_showdown_entries(kind, data):
    """Filter rows for what only Showdown has so far (moves, abilities, items
    the nightly sync adds), so the filter bars know them too."""
    data = dict(data or {})
    if kind == "move":
        for name, m in api.extra_moves().items():
            data.setdefault(name, {"t": m.get("type"), "c": m.get("damage_class"), "g": 9})
    elif kind == "ability":
        for name in api.extra_ability_names():
            data.setdefault(name, {"g": 9})
    elif kind == "item":
        for name in api.showdown_items():
            data.setdefault(name, {"c": "other", "u": ["held"]})
    return data


def _trim(kind, data):
    if kind in ("move", "ability", "item"):
        data = _with_showdown_entries(kind, data)
    if kind == "item" and data:
        return _game_items(_tag_items(_only_listed_items(data)))
    if kind == "ability" and data:
        return _tag_abilities(data)
    return data


def get_filter_data(kind):
    """What the filter bars filter on (?kind=): {name: {...}}."""
    if kind not in FILTER_KINDS:
        return None
    cache_path = _data_path("filters_%s.json" % kind)
    cached = store.get(cache_path)
    right_version = True
    if kind == "pokemon":
        right_version = (
            store.get(cache_path + ".version") == POKEMON_LIST_VERSION)
    if cached and right_version and _doc_fresh(cache_path, FILTER_CACHE_MAX_AGE):
        return _trim(kind, cached)
    try:
        if kind == "pokemon":
            data = api.build_pokemon_filters(_fetch_pokemon_list())
        elif kind == "move":
            data = api.build_move_filters()
        elif kind == "ability":
            data = api.build_ability_filters()
        elif kind == "nature":
            data = api.build_nature_filters()
        else:
            data = api.build_item_filters()
    except Exception:
        data = None
    if not data:
        return _trim(kind, cached or {})
    store.put(cache_path, data)
    if kind == "pokemon":
        store.put(cache_path + ".version", POKEMON_LIST_VERSION)
    return _trim(kind, data)


# --- input sanitisation -----------------------------------------------------
# §32: every free-text parameter a client can send (search boxes, filters,
# compare names, …) is treated as DATA, never code. It is used only in
# parameterised ORM queries, `in` / substring matches and dictionary lookups —
# never in raw SQL or HTML — and the React front end escapes it on render.
# These helpers add the last two guards: a hard length cap (so an absurdly
# long value can't be used to make the server do O(n) work) and stripping of
# control characters, so a malformed input degrades to "no match" or a clean
# 400 instead of an error.
def _clean_param(value, limit=64):
    """A request parameter reduced to safe, bounded text.

    Returns a stripped, control-character-free string of at most ``limit``
    characters — or None when the raw value is longer than the cap, so the
    caller can answer 400 instead of processing a payload it was not meant
    to receive."""
    if not isinstance(value, str):
        value = "" if value is None else str(value)
    # drop control characters (except none are useful in a name) and stray
    # whitespace, then collapse runs of spaces
    text = "".join(ch for ch in value if ch >= " " or ch in "\t")
    text = " ".join(text.split())
    if len(text) > limit:
        return None
    return text


def _clean_name_list(value, max_items=60, limit=64):
    """A comma-separated list of names (the moves-meta endpoint), each item
    capped and the list bounded so a huge list can't be smuggled in."""
    if not isinstance(value, str):
        value = ""
    items = [x.strip() for x in value.split(",")]
    items = [x for x in items if x][:max_items]
    return [x[:limit] for x in items]


def get_move_meta(names, game="", types_only=False):
    """Type, category, power, accuracy and PP for up to 60 moves, as they
    were in `game` when one is given."""
    names = [n for n in (names or []) if n][:60]
    game = (game or "").strip().lower()[:64]
    return api.fetch_move_meta(names, game, types_only)


def get_form_moves(q):
    """Moves of one form as [[name, game, level-or-tm], ...]."""
    q = (q or "").strip()[:64]
    moves = api.fetch_form_moves(q) if q else None
    if moves is None:
        return None
    return [[m["name"], m["version_group"], m["level_label"]] for m in moves]


# ---------------------------------------------------------------------------
# Shaping helpers for the detail endpoints.
# ---------------------------------------------------------------------------

# Games with no eggs / breeding.
NO_BREEDING_GAMES = {
    "champions", "legends-za", "legends-arceus",
    "lets-go-pikachu-lets-go-eevee",
}


def shape_game_info(q, game):
    """The Game Info tab of a Pokémon page: evolution, wild locations and
    other facts for one game. The breeding facts are split into their own
    group, in the same order the Pokédex data box shows them."""
    info = api.fetch_game_info(q, game) if q and game else None
    if not info:
        return None
    breeding = ("Egg groups", "Gender ratio", "Egg cycles")
    info = dict(info)
    facts = info.get("facts") or []
    info["facts"] = [f for f in facts if f[0] not in breeding]
    # Games with no eggs / breeding keep only the gender ratio.
    no_breeding = game in NO_BREEDING_GAMES
    keep = ("Gender ratio",) if no_breeding else breeding
    info["no_breeding"] = no_breeding
    info["breeding"] = sorted(
        (f for f in facts if f[0] in keep),
        key=lambda f: breeding.index(f[0]),
    )
    return info


def shape_compare(mode, a, b):
    """Side-by-side data for the Compare feature. `mode` is one of
    pokemon / move / ability / item; `a` and `b` are the two names."""
    mode = (mode or "pokemon")[:16]
    if mode not in ("pokemon", "move", "ability", "item"):
        mode = "pokemon"
    a = (a or "").strip()[:64]
    b = (b or "").strip()[:64]
    result = {"mode": mode, "a": a, "b": b, "type_chart": api.TYPE_CHART}

    def _key(text):
        return " ".join(text.lower().replace("-", " ").split())

    if not a or not b:
        return result
    if _key(a) == _key(b):
        result["same"] = True
        return result

    if mode in ("ability", "item"):
        fetch = api.fetch_ability if mode == "ability" else api.fetch_item
        ra, rb = fetch(a), fetch(b)
        if mode == "item":
            ra = ra if ra and ra.get("battle", True) else None
            rb = rb if rb and rb.get("battle", True) else None
        key = "abil" if mode == "ability" else "item"
        if mode == "ability":
            for r in (ra, rb):
                if not r:
                    continue
                try:
                    api.add_ability_games(r)
                except Exception:
                    pass
        if ra and rb and ra.get("name") == rb.get("name"):
            result["same"] = True
            return result
        if ra and rb:
            if mode == "item":
                try:
                    ra = api.add_item_sprites(api.add_item_locations(ra))
                    rb = api.add_item_sprites(api.add_item_locations(rb))
                except Exception:
                    pass
            result[key + "_a"] = ra
            result[key + "_b"] = rb
        else:
            result["not_found"] = True
            result["missing"] = [
                n for n, found in ((a, ra), (b, rb)) if not found
            ]
    elif mode == "move":
        ma, mb = api.fetch_move(a), api.fetch_move(b)
        if ma and mb and ma.get("name") == mb.get("name"):
            result["same"] = True
            return result
        if ma and mb:
            result["ma"] = ma
            result["mb"] = mb
        else:
            result["not_found"] = True
            result["missing"] = [
                n for n, found in ((a, ma), (b, mb)) if not found
            ]
    else:  # pokemon
        pa, pb = api.fetch_pokemon(a), api.fetch_pokemon(b)
        if pa and pb and pa.get("id") == pb.get("id"):
            result["same"] = True
            return result
        if pa and pb:
            in_b = {g for g, _ in pb.get("games") or []}
            shared = next(
                (g for g, _ in api.VERSION_GROUPS
                 if g in in_b
                 and g in {x for x, _ in pa.get("games") or []}),
                None,
            )
            pa = api.with_default_game(pa, shared)
            pb = api.with_default_game(pb, shared)
            result["pa"] = pa
            result["pb"] = pb
            result["version_groups"] = api.VERSION_GROUPS
        else:
            result["not_found"] = True
            result["missing"] = [
                n for n, found in ((a, pa), (b, pb)) if not found
            ]
    return result


# ---------------------------------------------------------------------------
# API views
# ---------------------------------------------------------------------------

# This is a pure JSON API, so no template ever renders {% csrf_token %} and
# Django's CsrfViewMiddleware would normally never hand the browser a
# csrftoken cookie. But SessionAuthentication enforces CSRF on every
# state-changing request that carries a session (i.e. everything after the
# first register/login), so the SPA needs a token to send back in the
# X-CSRFToken header. This endpoint exists only to mint that cookie; the
# front end calls it once on load, before the first login/register/favourite
# POST.
@method_decorator(ensure_csrf_cookie, name="dispatch")
class CsrfCookieAPIView(APIView):
    permission_classes = [AllowAny]

    def get(self, request):
        return Response({"ok": True})


class PokemonListAPIView(APIView):
    permission_classes = [AllowAny]

    def get(self, request):
        try:
            return Response(get_pokemon_list())
        except Exception:
            return Response({"error": "pokemon list unavailable"},
                            status=status.HTTP_503_SERVICE_UNAVAILABLE)


class MoveListAPIView(APIView):
    permission_classes = [AllowAny]

    def get(self, request):
        try:
            return Response(get_move_list())
        except Exception:
            return Response({"error": "move list unavailable"},
                            status=status.HTTP_503_SERVICE_UNAVAILABLE)


class AutoGamesAPIView(APIView):
    """Games added automatically (scripts/sync_games.py), newest first, so the
    front end can add them to its game pickers without a code change."""
    permission_classes = [AllowAny]

    def get(self, request):
        return Response([
            {"key": k, "label": label,
             "gen": api.GAME_GENERATION.get(k, 9)}
            for k, label in api.VERSION_GROUPS
            if k in {g["key"] for g in api._AUTO_GAMES}
        ])


class AbilityListAPIView(APIView):
    permission_classes = [AllowAny]

    def get(self, request):
        try:
            return Response(get_ability_list())
        except Exception:
            return Response({"error": "ability list unavailable"},
                            status=status.HTTP_503_SERVICE_UNAVAILABLE)


class NatureListAPIView(APIView):
    permission_classes = [AllowAny]

    def get(self, request):
        # A sorted list of nature slugs, for the search suggestions.
        table = get_nature_list()
        return Response(sorted(table.keys()))


class ItemListAPIView(APIView):
    permission_classes = [AllowAny]

    def get(self, request):
        try:
            if request.query_params.get("held"):
                return Response(get_held_item_list())
            return Response(get_item_list())
        except Exception:
            return Response({"error": "item list unavailable"},
                            status=status.HTTP_503_SERVICE_UNAVAILABLE)


class ItemGamesAPIView(APIView):
    permission_classes = [AllowAny]

    def get(self, request):
        try:
            return Response(get_item_games())
        except Exception:
            return Response({"error": "item games unavailable"},
                            status=status.HTTP_503_SERVICE_UNAVAILABLE)


class ItemEffectsAPIView(APIView):
    permission_classes = [AllowAny]

    def get(self, request):
        try:
            return Response(get_item_effects())
        except Exception:
            return Response({"error": "item effects unavailable"},
                            status=status.HTTP_503_SERVICE_UNAVAILABLE)


class FormItemAPIView(APIView):
    """The held item a form needs (a Mega Stone, Primal Orb, Origin Orb), so
    the team builder can pre-equip it when that form is chosen. Open to
    anyone: it is a pure lookup, no Pokemon record is fetched."""
    permission_classes = [AllowAny]

    def get(self, request):
        name = _clean_param(request.query_params.get("q", ""))
        game = _clean_param(request.query_params.get("game", ""))
        if name is None or game is None:
            return Response({"error": "parameter too long"},
                            status=status.HTTP_400_BAD_REQUEST)
        return Response({"item": api.form_required_item(name, game)})


class FilterDataAPIView(APIView):
    permission_classes = [AllowAny]

    def get(self, request):
        kind = request.query_params.get("kind", "")
        if kind not in FILTER_KINDS:
            return Response({"error": "unknown kind"}, status=400)
        try:
            return Response(get_filter_data(kind) or {})
        except Exception:
            return Response({"error": "filter data unavailable"},
                            status=status.HTTP_503_SERVICE_UNAVAILABLE)


class MoveMetaAPIView(APIView):
    permission_classes = [AllowAny]

    def get(self, request):
        names = _clean_name_list(request.query_params.get("names", ""))
        try:
            return Response({"moves": get_move_meta(
                names, request.query_params.get("game", ""),
                bool(request.query_params.get("types_only")))})
        except Exception:
            return Response({"moves": []},
                            status=status.HTTP_503_SERVICE_UNAVAILABLE)


class FormMovesAPIView(APIView):
    permission_classes = [AllowAny]

    def get(self, request):
        q = _clean_param(request.query_params.get("q", ""))
        if q is None:
            return Response({"error": "parameter too long"},
                            status=status.HTTP_400_BAD_REQUEST)
        try:
            moves = get_form_moves(q)
        except Exception:
            moves = None
        if moves is None:
            return Response({"moves": []}, status=404)
        return Response({"moves": moves})


class PokemonAPIView(APIView):
    permission_classes = [AllowAny]

    def get(self, request):
        q = request.query_params.get("q", "").strip()[:64]
        if not q:
            return Response({"q": q}, status=200)
        try:
            pokemon = api.fetch_pokemon(q)
        except Exception:
            return Response({"error": "lookup failed"},
                            status=status.HTTP_503_SERVICE_UNAVAILABLE)
        if not pokemon:
            return Response({"q": q, "not_found": True})
        return Response({
            "q": q,
            "pokemon": pokemon,
            "version_groups": api.VERSION_GROUPS,
            "type_chart": api.TYPE_CHART,
        })


class GameInfoAPIView(APIView):
    permission_classes = [AllowAny]

    def get(self, request):
        q = request.query_params.get("q", "").strip()[:64]
        game = request.query_params.get("game", "").strip()[:64]
        try:
            info = shape_game_info(q, game)
        except Exception:
            return Response({"error": "game info unavailable"},
                            status=status.HTTP_503_SERVICE_UNAVAILABLE)
        if info:
            return Response({"q": q, "info": info})
        return Response({"q": q, "not_found": True})


class MoveAPIView(APIView):
    permission_classes = [AllowAny]

    def get(self, request):
        q = request.query_params.get("q", "").strip()[:64]
        if not q:
            return Response({"q": q})
        try:
            move = api.fetch_move(q)
        except Exception:
            return Response({"error": "lookup failed"},
                            status=status.HTTP_503_SERVICE_UNAVAILABLE)
        if not move:
            return Response({"q": q, "not_found": True})
        return Response({"q": q, "move": move})


class AbilityAPIView(APIView):
    permission_classes = [AllowAny]

    def get(self, request):
        q = request.query_params.get("q", "").strip()[:64]
        if not q:
            return Response({"q": q})
        try:
            ability = api.fetch_ability(q)
            if ability:
                try:
                    api.add_ability_games(ability)
                except Exception:
                    pass
        except Exception:
            return Response({"error": "lookup failed"},
                            status=status.HTTP_503_SERVICE_UNAVAILABLE)
        if not ability:
            return Response({"q": q, "not_found": True})
        return Response({"q": q, "ability": ability})


# Where each game gives out mints (Bulbapedia, "Mint"). Games not listed here
# do not have mints.
MINT_GAMES = [
    ("scarlet-violet", "Scarlet / Violet",
     "Bought at Chansey Supply stores for $20,000 each (after earning 6 Gym "
     "Badges). Also prizes in the Academy Ace Tournament and in 5-star and "
     "6-star Tera Raid Battles, and from Ogre Oustin' in Kitakami."),
    ("legends-za", "Legends Z-A",
     "The mints that raise Attack, Sp. Atk, Defense or Sp. Def are sold in "
     "Rouge Sector 1, in the alley between Autumnal Avenue and Rouge Plaza."),
    ("legends-arceus", "Legends Arceus",
     "Ask for a Mint Harvest at the farm in Jubilife Village ($10,000). The "
     "mints you get from a harvest are random."),
    ("brilliant-diamond-shining-pearl", "BDSP",
     "Bought at the Battle Park for 50 BP."),
    ("sword-shield", "Sword / Shield",
     "Bought at the Battle Tower for 50 BP, and given at random the first "
     "time you reach a higher Battle Tower rank. Also found as randomly "
     "spawning daily items on the Isle of Armor and in the Crown Tundra."),
]
# The five neutral natures have no mint of their own: the Serious Mint.
_NEUTRAL_NATURES = {"hardy", "docile", "serious", "bashful", "quirky"}


def nature_mint(slug):
    """The mint that gives a nature: {item, name, sprite, neutral}."""
    slug = (slug or "").lower()
    neutral = slug in _NEUTRAL_NATURES
    item = "serious-mint" if neutral else slug + "-mint"
    return {
        "item": item,
        "name": item.replace("-", " ").title(),
        "sprite": api.ITEM_SPRITE_BASE + item + ".png",
        "neutral": neutral,
    }


class NatureAPIView(APIView):
    permission_classes = [AllowAny]

    def get(self, request):
        q = request.query_params.get("q", "").strip()[:64]
        if not q:
            return Response({"q": q})
        nature = get_nature(q)
        if not nature:
            return Response({"q": q, "not_found": True})
        return Response({
            "q": q, "nature": nature,
            "mint": nature_mint(nature.get("name") or q),
            "mint_games": [
                {"key": k, "label": label, "where": where}
                for k, label, where in MINT_GAMES
            ],
        })


class ItemAPIView(APIView):
    permission_classes = [AllowAny]

    def get(self, request):
        q = request.query_params.get("q", "").strip()[:64]
        if not q:
            return Response({"q": q})
        try:
            item = api.fetch_item(q)
        except Exception:
            return Response({"error": "lookup failed"},
                            status=status.HTTP_503_SERVICE_UNAVAILABLE)
        if not item:
            return Response({"q": q, "not_found": True})
        if not item.get("battle", True):
            return Response({"q": q, "not_battle": True})
        try:
            item = api.add_item_locations(item)
            item = api.add_item_sprites(item)
        except Exception:
            pass
        return Response({"q": q, "item": item})


class SpriteAPIView(APIView):
    permission_classes = [AllowAny]

    def get(self, request):
        q = request.query_params.get("q", "").strip()[:64]
        if not q:
            return Response({"q": q})
        try:
            sprites = api.fetch_sprites(q)
            forms = api.fetch_sprite_forms(q)
        except Exception:
            return Response({"error": "sprite lookup failed"},
                            status=status.HTTP_503_SERVICE_UNAVAILABLE)
        if not sprites:
            return Response({"q": q, "not_found": True})
        return Response({
            "q": q,
            "sprites": sprites,
            "forms": forms,
            "pokemon_name": q,
            "pokemon_id": q,
        })


class CompareAPIView(APIView):
    permission_classes = [AllowAny]

    def get(self, request):
        mode = request.query_params.get("mode", "pokemon")
        a = request.query_params.get("a", "")
        b = request.query_params.get("b", "")
        try:
            return Response(shape_compare(mode, a, b))
        except Exception:
            return Response({"error": "compare failed"},
                            status=status.HTTP_503_SERVICE_UNAVAILABLE)


# --- Account + favourites ---------------------------------------------------

# Name screening at registration, the way most Pokémon games and sites do
# it. Two layers:
#   * _BANNED_EXACT  — a name that IS one of these (letters only,
#     lowercased) is rejected.
#   * _BANNED_SUBSTR — these are egregious enough that a name CONTAINING
#     one is rejected too (catches "fuckyou", "ashitname", "dicks123").
# The check is deliberately loose on purpose: punctuation is stripped and
# digits are kept, so "F-U-C-K" is caught but "f00k" (a "0" for an "o")
# slips through — trying to out-clever every leet-speak variation is a
# losing game, and a loose net is what the big sites ship.
_BANNED_EXACT = frozenset([
    # swear words and derivatives
    "fuck", "fucked", "fucker", "fucking", "fucks", "fuckyou", "fuk",
    "shit", "shits", "shithead", "shitty", "shite",
    "cunt", "cunts", "cuntface",
    "bitch", "bitches", "bitchass",
    "dick", "dicks", "dickhead", "dickface", "dickhole", "dickless",
    "asshole", "assholes", "assface", "asses",
    "cock", "cocks", "cockhead", "cockshit", "cockface",
    "pussy", "pussies", "pussycat",
    "slut", "sluts", "slutty",
    "whore", "whores",
    "motherfucker", "motherfuckers", "mofo", "mofos",
    "fag", "fagot", "faggot", "faggots", "fagot",
    "nigger", "niggers", "nigga", "niggas",
    "kike", "kikes",
    "spic", "spics",
    "queer",  # only as a whole name; not used as a substring
    "freak", "freaks", "freakshow",
    "skank", "skanks",
    "tramp", "tramps", "trannie",
    "pervert", "perverts", "perverted",
    "creep", "creeps", "creepshow",
    "weirdo", "weirdos",
    "loser", "losers", "loserboy",
    "idiot", "idiots", "idiotic",
    "moron", "morons", "moronic",
    "stupid", "stupidity",
    "hater", "haters", "hate",
    "kill", "killer", "killers", "killing",
    "death", "deathmetal",
    "suck", "sucks", "sucking", "suckmy",
    "piss", "pissed", "pissing",
    "bastard", "bastards",
    "prick", "pricks", "prickhead",
    "jerk", "jerks", "jerkface",
    "trash", "trashy",
    "garbage", "garbagy",
    "damn", "damned",
    "hell", "hellish",
    "satan", "satanic", "satanist",
    "porn", "porno", "pornography", "pornhub",
    "sex", "sexual", "sextoy", "sextoys", "sexylady",
    "drug", "drugs", "drugdealer", "druggy",
    "alcoholic", "alcoholism",
    "crappy", "crappiest",
    "filthy", "filth",
    "gross", "grossly", "grossout",
    "disgusting", "disgust", "disgusted",
    "nasty", "nastiest",
    "rotten", "rottenest",
    "scum", "scummy", "scumbag",
    "vile", "vileness",
    "foul", "foulest",
    "vulgar", "vulgarly",
    "obscene", "obscenely",
    "lewd", "lewdly",
    "perverse", "perversely",
    "ugly", "ugliness", "uglyugly",
    "fat", "fatty", "fats",
    "chubby", "chubby",
    "obese",
    "bald", "baldy",
    "dumb", "dumbass", "dumbasses", "dumbfuk",
    "stupidstupid",
    "idiotidiot",
])

# Substring layer: the words bad enough that containing them disqualifies a
# name. Kept short so the false-positive rate stays low ("gaylord" is a
# real name and must not be blocked).
_BANNED_SUBSTR = frozenset([
    "fuck", "shit", "cunt", "dick", "cock", "pussy",
    "slut", "whore", "bastard", "prick", "asshole",
    "nigger", "nigga", "faggot", "fagot", "kike", "spic",
    "rape", "rapist", "porn", "sex",
])


# Leet-speak digit substitution: "f4gg0t" -> "faggot", "n1gger" -> "nigger".
_LEET_MAP = str.maketrans({
    "0": "o", "1": "i", "3": "e", "4": "a", "5": "s",
    "7": "t", "8": "b", "@": "a", "$": "s",
})

# The most egregious words are also checked with a flexible pattern where
# any letter may be replaced by punctuation, so "F-U-C-K" and "F***" are
# caught. Only the short, unambiguous words get this treatment — a flexible
# match on a short word like "ass" would block "pass" and "grass".
import re  # noqa: E402  (imported here to keep the screening block self-contained)

_BANNED_LEET = [
    "fuck", "shit", "cunt", "dick", "cock",
    "nigger", "nigga", "faggot", "rape", "porn",
]
_LEET_PATTERNS = [
    re.compile("".join(f"[{re.escape(c)}\\W]" for c in w))
    for w in _BANNED_LEET
]


_NOT_ALLOWED_MSG = "That name is not allowed. Pick a different one."


def _collapse(text):
    """Squash repeated letters: "fuuuck" -> "fuck"."""
    return re.sub(r"(.)\1+", r"\1", text)


_BANNED_SUBSTR_COLLAPSED = frozenset(_collapse(w) for w in _BANNED_SUBSTR)


def _username_is_offensive(username):
    """The one content filter for every user-typed name (usernames, Pokémon
    nicknames, team names). True if the text is on the banned list, contains
    a banned substring, or matches a banned word with letters swapped for
    digits / symbols, stretched ("fuuuck"), spaced out ("f u c k") or
    punctuated ("F-U-C-K", "F***"), in whole or word by word."""
    lower = " ".join(str(username or "").split()).lower()
    if not lower:
        return False
    # every other language / script (LDNOOBW lists + homoglyph/accent folding)
    if is_offensive_multilingual(lower):
        return True
    lower = mask_game_words(lower)  # "Spicy", "Thick Fat" are fine
    if not lower:
        return False
    # leet-translate BEFORE stripping symbols so "$h1t" -> "shit"
    variants = {lower, lower.translate(_LEET_MAP)}
    for v in variants:
        clean = "".join(c for c in v if c.isalnum())
        squashed = _collapse(clean)
        if clean in _BANNED_EXACT or squashed in _BANNED_EXACT:
            return True
        if any(w in clean for w in _BANNED_SUBSTR):
            return True
        if any(w in squashed for w in _BANNED_SUBSTR_COLLAPSED):
            return True
        # each word on its own ("big fat" -> "fat")
        for word in re.split(r"[\s_\-.]+", v):
            w = "".join(c for c in word if c.isalnum())
            if w and (w in _BANNED_EXACT or _collapse(w) in _BANNED_EXACT):
                return True
    # punctuation-flexible pattern on the raw text
    return any(p.search(lower) for p in _LEET_PATTERNS)


def _team_content_error(name, members):
    """An `errors` dict if a team name or any member nickname fails the
    content filter, else None. `members` is the already-cleaned list."""
    if _username_is_offensive(name):
        return {"name": "That team name is not allowed. Pick a different one."}
    for m in members:
        if _username_is_offensive(m.get("nickname")):
            return {"nickname":
                    "That nickname is not allowed. Pick a different one."}
    return None


def _offensive_response(errors):
    return Response({"errors": errors}, status=status.HTTP_400_BAD_REQUEST)


def _team_owner_avatar(team):
    """The avatar of the user who posted `team` (\"\" if none / user gone)."""
    try:
        return team.user.profile.avatar if team.user_id else ""
    except UserProfile.DoesNotExist:
        return ""


class RegisterAPIView(APIView):
    permission_classes = [AllowAny]

    def post(self, request):
        ser = RegisterSerializer(data=request.data)
        if not ser.is_valid():
            return Response(
                {"errors": ser.errors}, status=status.HTTP_400_BAD_REQUEST)
        data = ser.validated_data
        if _username_is_offensive(data["username"]):
            return Response(
                {"errors": {"username": _NOT_ALLOWED_MSG}},
                status=status.HTTP_400_BAD_REQUEST)
        if User.objects.filter(username__iexact=data["username"]).exists():
            return Response(
                {"errors": {"username": "That username is already in use."}},
                status=status.HTTP_400_BAD_REQUEST)
        email = (data.get("email") or "").strip()
        if email and _email_taken(email):
            return Response(
                {"errors": {"email":
                            "That email address is already in use."}},
                status=status.HTTP_400_BAD_REQUEST)
        problems = _password_problems(data["password"])
        if problems:
            return Response(
                {"errors": {"password":
                            "The password needs " +
                            " and ".join(problems).lower() + "."}},
                status=status.HTTP_400_BAD_REQUEST)
        user = User.objects.create_user(
            username=data["username"],
            email=email,
            password=data["password"],
        )
        login(request, user)
        return Response(
            {"username": user.username}, status=status.HTTP_201_CREATED)


# Brute-force protection: after _LOGIN_MAX_FAILS wrong passwords for the same
# username from the same address, further attempts are refused for
# _LOGIN_LOCK_SECONDS (counted from the first failure), even with the right
# password. A successful login clears the count. Unknown usernames are counted
# the same way, so the response never reveals whether an account exists.
# Counts live in Django's cache (per worker process).
_LOGIN_MAX_FAILS = 5
_LOGIN_LOCK_SECONDS = 15 * 60


def _login_fail_key(request, username):
    who = (username or "").strip().lower() + "|" + request.META.get("REMOTE_ADDR", "")
    return "login-fails:" + sha256(who.encode("utf-8")).hexdigest()


class LoginAPIView(APIView):
    permission_classes = [AllowAny]

    def post(self, request):
        ser = LoginSerializer(data=request.data)
        if not ser.is_valid():
            return Response(
                {"errors": ser.errors}, status=status.HTTP_400_BAD_REQUEST)
        key = _login_fail_key(request, ser.validated_data["username"])
        if _login_cache.get(key, 0) >= _LOGIN_MAX_FAILS:
            return Response(
                {"errors": {"detail": "Too many failed attempts. "
                            "Please try again in 15 minutes."}},
                status=status.HTTP_429_TOO_MANY_REQUESTS)
        user = authenticate(
            username=ser.validated_data["username"],
            password=ser.validated_data["password"],
        )
        if user is None:
            _login_cache.add(key, 0, timeout=_LOGIN_LOCK_SECONDS)
            try:
                _login_cache.incr(key)
            except ValueError:   # the window expired between add() and incr()
                _login_cache.set(key, 1, timeout=_LOGIN_LOCK_SECONDS)
            return Response(
                {"errors": {"detail": "Invalid credentials."}},
                status=status.HTTP_400_BAD_REQUEST)
        _login_cache.delete(key)
        login(request, user)
        return Response({"username": user.username})


class LogoutAPIView(APIView):
    permission_classes = [AllowAny]

    def post(self, request):
        logout(request)
        return Response({"ok": True})


class MeAPIView(APIView):
    permission_classes = [AllowAny]

    def get(self, request):
        if request.user.is_authenticated:
            return Response({"is_authenticated": True,
                             "username": request.user.username,
                             "email": request.user.email or "",
                             "avatar": _user_avatar(request.user)})
        return Response({"is_authenticated": False}, status=401)


class MeUsernameAPIView(APIView):
    """Change the signed-in user's username. Runs the same checks as
    registration: it must be a valid name, not on the offensive list, and not
    already taken by someone else."""
    permission_classes = [IsAuthenticated]

    def post(self, request):
        ser = UsernameSerializer(data=request.data)
        if not ser.is_valid():
            return Response(
                {"errors": ser.errors}, status=status.HTTP_400_BAD_REQUEST)
        new = ser.validated_data["username"]
        if _username_is_offensive(new):
            return Response(
                {"errors": {"username": _NOT_ALLOWED_MSG}},
                status=status.HTTP_400_BAD_REQUEST)
        taken = User.objects.filter(username__iexact=new).exclude(
            pk=request.user.pk)
        if taken.exists():
            return Response(
                {"errors": {"username": "That username is already in use."}},
                status=status.HTTP_400_BAD_REQUEST)
        request.user.username = new
        request.user.save(update_fields=["username"])
        # A team's community post stores a frozen copy of the owner's name
        # (SharedTeam.owner_name) for anonymous viewers. When the user renames
        # themselves, refresh those copies so the Community Teams tab shows the
        # new name. (The user's saved teams have no name copy — they are looked
        # up live by the FK — so only the shared posts need updating.)
        SharedTeam.objects.filter(user=request.user).update(
            owner_name=new)
        return Response({"username": new})


# The avatar is a base64 data URL the front end sends. Two copies are stored:
# a small compressed one (`avatar`, used in lists) and a larger one
# (`avatar_large`, shown when the picture is opened). The caps keep a hostile
# client from stuffing the database.
_MAX_AVATAR_BYTES = 96 * 1024
_MAX_AVATAR_LARGE_BYTES = 2000 * 1024  # stays under Django's 2.5 MB body limit


def _user_avatar(user):
    """The user's (small) avatar data URL, or "" if they have not set one."""
    try:
        return user.profile.avatar
    except UserProfile.DoesNotExist:
        return ""


def _user_avatar_large(user):
    """The user's full-size avatar (falls back to the small one)."""
    try:
        return user.profile.avatar_large or user.profile.avatar
    except UserProfile.DoesNotExist:
        return ""


def _is_image_data_url(value):
    # Only a data URL is accepted, so a value lands directly in an <img src>
    # and can never point at an external resource. The comma separates the
    # media type from the base64 payload.
    return value.startswith("data:image/") and "," in value


class MeAvatarAPIView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request):
        # The full-size picture, fetched only when it is opened.
        return Response({"avatar": _user_avatar_large(request.user)})

    def post(self, request):
        avatar = str(request.data.get("avatar", ""))
        large = str(request.data.get("avatar_large", "") or "")
        if len(avatar) > _MAX_AVATAR_BYTES or len(large) > _MAX_AVATAR_LARGE_BYTES:
            return Response(
                {"errors": {"detail": "That picture is too large."}},
                status=status.HTTP_400_BAD_REQUEST)
        if not _is_image_data_url(avatar) or (
                large and not _is_image_data_url(large)):
            return Response(
                {"errors": {"detail": "Send a data:image/... data URL."}},
                status=status.HTTP_400_BAD_REQUEST)
        profile, _ = UserProfile.objects.get_or_create(user=request.user)
        profile.avatar = avatar
        profile.avatar_large = large
        profile.save()
        return Response({"ok": True, "avatar": avatar})

    def delete(self, request):
        # Clear the picture (the "Remove" button on the profile page).
        UserProfile.objects.filter(user=request.user).update(
            avatar="", avatar_large="")
        return Response({"ok": True})


class CommunityTeamAvatarAPIView(APIView):
    """The full-size picture of the user who posted a Community team, opened
    from the user popup. Open to anyone, like the Community list itself."""
    permission_classes = [AllowAny]

    def get(self, request, code):
        team = SharedTeam.objects.filter(
            code=code, community=True).select_related("user").first()
        if team is None or not team.user_id:
            return Response({"avatar": ""})
        return Response({"avatar": _user_avatar_large(team.user)})


def _password_problems(pw: str):
    """A list of human-readable rules a new password fails, or [] if it is
    acceptable. The rules are the ones the front end shows as live hints: at
    least 8 characters, and at least one letter, one number and one symbol
    (a "symbol" is any non-alphanumeric character)."""
    problems = []
    if len(pw) < 8:
        problems.append("At least 8 characters")
    if not any(c.isalpha() for c in pw):
        problems.append("A letter")
    if not any(c.isdigit() for c in pw):
        problems.append("A number")
    if not any(not c.isalnum() for c in pw):
        problems.append("A symbol")
    return problems


def _email_taken(email, user=None):
    """True when `email` (case-insensitive) is already on a *different*
    account. A user may keep / re-set their own email; only a second account
    using it is rejected."""
    q = User.objects.filter(email__iexact=email)
    if user is not None:
        q = q.exclude(pk=user.pk)
    return q.exists()


class MeEmailAPIView(APIView):
    """Set the signed-in user's email address (blank clears it)."""
    permission_classes = [IsAuthenticated]

    def post(self, request):
        ser = EmailSerializer(data=request.data)
        if not ser.is_valid():
            return Response(
                {"errors": ser.errors}, status=status.HTTP_400_BAD_REQUEST)
        email = (ser.validated_data.get("email") or "").strip()
        if email and _email_taken(email, request.user):
            return Response(
                {"errors": {"email":
                            "That email address is already in use."}},
                status=status.HTTP_400_BAD_REQUEST)
        request.user.email = email
        request.user.save(update_fields=["email"])
        return Response({"email": email})


class MeLastSearchAPIView(APIView):
    """The user's last search (the "last search" feature, §30).

    ``GET`` is open to anyone: an anonymous caller gets an empty search back,
    a signed-in caller gets whatever was stored for their account. ``POST``
    requires a login and records the most recent search (a kind + a name) on
    the user's profile. Anonymous visitors keep their last search in the
    browser's sessionStorage on the front end, so only signed-in users ever
    reach the POST.
    """
    permission_classes = [AllowAny]

    def get(self, request):
        if not request.user.is_authenticated:
            return Response({"kind": "", "name": "", "searches": {}})
        try:
            profile = request.user.profile
        except UserProfile.DoesNotExist:
            profile = None
        kind = (profile.last_search_kind if profile else "") or ""
        name = (profile.last_search_name if profile else "") or ""
        searches = dict((profile.last_searches if profile else None) or {})
        if kind and name:   # an account from before per-tab memory
            searches.setdefault(kind, name)
        return Response({"kind": kind, "name": name, "searches": searches})

    def post(self, request):
        # Recording needs a login: anonymous visitors keep their last search in
        # the browser instead. (The class is AllowAny so the GET above stays
        # open; this guard protects only the write.)
        if not request.user.is_authenticated:
            return Response(
                {"errors": {"detail": "Log in to save your last search."}},
                status=status.HTTP_403_FORBIDDEN)
        kind = str(request.data.get("kind", "")).strip()[:32]
        name = str(request.data.get("name", "")).strip()[:128]
        profile, _ = UserProfile.objects.get_or_create(user=request.user)
        profile.last_search_kind = kind
        profile.last_search_name = name
        searches = dict(profile.last_searches or {})
        if kind and name:
            searches[kind] = name
        profile.last_searches = searches
        profile.save(update_fields=[
            "last_search_kind", "last_search_name", "last_searches"])
        return Response({"kind": kind, "name": name, "searches": searches})


class MePasswordAPIView(APIView):
    """Change the signed-in user's password. The caller must supply the
    current password (so a session that was logged in elsewhere can't reset
    the account) and the new one, which must satisfy the strength rules."""
    permission_classes = [IsAuthenticated]

    def post(self, request):
        ser = ChangePasswordSerializer(data=request.data)
        if not ser.is_valid():
            return Response(
                {"errors": ser.errors}, status=status.HTTP_400_BAD_REQUEST)
        current = ser.validated_data["current"]
        new = ser.validated_data["new"]
        if not request.user.check_password(current):
            return Response(
                {"errors": {"current": "The current password is not correct."}},
                status=status.HTTP_400_BAD_REQUEST)
        if new == current:
            return Response(
                {"errors": {"new":
                            "The new password must be different."}},
                status=status.HTTP_400_BAD_REQUEST)
        problems = _password_problems(new)
        if problems:
            return Response(
                {"errors": {"new":
                            "The new password needs " +
                            " and ".join(problems).lower() + "."}},
                status=status.HTTP_400_BAD_REQUEST)
        request.user.set_password(new)
        request.user.save(update_fields=["password"])
        return Response({"ok": True})


class MeDeleteAPIView(APIView):
    """Delete the signed-in account and, with it, everything that belongs to
    them: their saved teams, their community-team posts, their favourites,
    their ratings, and their profile. Django's cascade does most of the work
    (the FKs all point at the user with on_delete=CASCADE); this just clears
    the one-to-one profile row the same way and then removes the user."""
    permission_classes = [IsAuthenticated]

    def post(self, request):
        user = request.user
        with transaction.atomic():
            # Community posts (and share links) stay up, credited to
            # "Deleted User". SharedTeam.user is SET_NULL on user delete.
            SharedTeam.objects.filter(user=user).update(
                owner_name="Deleted User")
            # Log out inside the transaction so the session is cleared before
            # the user row goes away.
            logout(request)
            user.delete()
        return Response({"ok": True})

    def delete(self, request):
        UserProfile.objects.filter(user=request.user).update(
            avatar="", avatar_large="")
        return Response({"ok": True})


class FavouriteListAPIView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request):
        favs = Favourite.objects.filter(user=request.user)
        return Response([f.as_dict() for f in favs])

    def post(self, request):
        kind = str(request.data.get("kind", "pokemon"))[:32]
        item_id = str(request.data.get("id", ""))[:128]
        name = str(request.data.get("name", ""))[:64]
        sprite = str(request.data.get("sprite", ""))[:512]
        if not item_id or not name:
            return Response(
                {"errors": {"detail": "id and name are required"}},
                status=status.HTTP_400_BAD_REQUEST)
        fav, _ = Favourite.objects.get_or_create(
            user=request.user, kind=kind, item_id=item_id,
            defaults={"name": name, "sprite": sprite},
        )
        return Response(fav.as_dict(), status=status.HTTP_201_CREATED)


class FavouriteDetailAPIView(APIView):
    permission_classes = [IsAuthenticated]

    def delete(self, request, pk):
        deleted, _ = Favourite.objects.filter(
            pk=pk, user=request.user).delete()
        if not deleted:
            return Response({"errors": {"detail": "Not found"}}, status=404)
        return Response({"ok": True})


# --- Teams (the Pokémon Team Builder) ---------------------------------------

def _clean_int_list(value, length, lo, hi):
    """A list of exactly `length` ints, each clamped to [lo, hi]; missing
    entries default to lo. Anything that is not a number becomes lo, so a
    hostile payload can't store a string in a stat field."""
    if not isinstance(value, list):
        value = []
    out = []
    for i in range(length):
        v = value[i] if i < len(value) else lo
        try:
            v = int(v)
        except (TypeError, ValueError):
            v = lo
        out.append(max(lo, min(hi, v)))
    return out


_TERA_TYPES = frozenset([
    "normal", "fire", "water", "electric", "grass", "ice", "fighting",
    "poison", "ground", "flying", "psychic", "bug", "rock", "ghost",
    "dragon", "dark", "steel", "fairy", "stellar",
])


def _clean_members(raw):
    """A team's members, normalised to a list of up to six dicts.

    Each member is `{"name": <PokeAPI slug>}` (an empty slot is
    `{"name": ""}`) plus the optional team-builder fields the front end sets:
    up to four `moves`, an `item`, an `ability` (`hidden` marks the hidden
    ability), a `shiny` flag, a `level`, and six-element `ivs` / `evs` lists
    (Showdown stat order: HP, Atk, Def, SpA, SpD, Spe). The front end may send
    a member as a dict or a bare name string; an empty slot as None / {}.
    Longer-than-six entries are dropped and every string / number is
    clamped, so a hostile or sloppy payload can't blow up the JSON column or
    the coverage lookup."""
    if not isinstance(raw, list):
        raw = []
    out = []
    for m in raw[:6]:
        if isinstance(m, dict):
            name = str(m.get("name") or "")[:64]
        elif isinstance(m, str):
            name = m[:64]
        else:
            name = ""
        entry = {"name": name}
        if not name:
            out.append(entry)
            continue
        if isinstance(m, dict):
            # Only store a field when the front end actually set it, so a
            # bare `{"name"}` member stays bare (the UI fills in defaults).
            moves = m.get("moves")
            if isinstance(moves, list):
                cleaned = [str(x)[:64] for x in moves[:4] if str(x)[:64]]
                if cleaned:
                    entry["moves"] = cleaned
            nickname = " ".join(str(m.get("nickname") or "").split())[:18]
            if nickname:
                entry["nickname"] = nickname
            item = str(m.get("item") or "")[:64]
            if item:
                entry["item"] = item
            ability = str(m.get("ability") or "")[:64]
            if ability:
                entry["ability"] = ability
                if m.get("hidden"):
                    entry["hidden"] = True
            if m.get("shiny"):
                entry["shiny"] = True
            if m.get("level") is not None:
                try:
                    level = int(m.get("level"))
                except (TypeError, ValueError):
                    level = 50
                entry["level"] = max(1, min(100, level))
            nature = str(m.get("nature") or "")[:32]
            if nature:
                entry["nature"] = nature
            if m.get("gender") in ("male", "female"):
                entry["gender"] = m["gender"]
            tera = str(m.get("tera_type") or "").lower()[:16]
            if tera in _TERA_TYPES:
                entry["tera_type"] = tera
            if isinstance(m.get("ivs"), list) and m["ivs"]:
                entry["ivs"] = _clean_int_list(m["ivs"], 6, 0, 31)
            if isinstance(m.get("evs"), list) and m["evs"]:
                entry["evs"] = _clean_int_list(m["evs"], 6, 0, 255)
        out.append(entry)
    return out


class TeamListAPIView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request):
        teams = Team.objects.filter(user=request.user)
        return Response([t.as_dict() for t in teams])

    def post(self, request):
        name = str(request.data.get("name") or "My team")[:64]
        members = _clean_members(request.data.get("members"))
        bad = _team_content_error(name, members)
        if bad:
            return _offensive_response(bad)
        game = str(request.data.get("game") or "")[:64]
        team = Team.objects.create(
            user=request.user, name=name, members=members, game=game,
        )
        return Response(team.as_dict(), status=status.HTTP_201_CREATED)


class TeamDetailAPIView(APIView):
    permission_classes = [IsAuthenticated]

    def _get(self, request, pk):
        return Team.objects.filter(pk=pk, user=request.user).first()

    def get(self, request, pk):
        team = self._get(request, pk)
        if not team:
            return Response({"errors": {"detail": "Not found"}}, status=404)
        return Response(team.as_dict())

    def put(self, request, pk):
        team = self._get(request, pk)
        if not team:
            return Response({"errors": {"detail": "Not found"}}, status=404)
        name = str(request.data.get("name") or team.name)[:64]
        members = _clean_members(request.data.get("members"))
        bad = _team_content_error(name, members)
        if bad:
            return _offensive_response(bad)
        team.name, team.members = name, members
        if "game" in request.data:
            team.game = str(request.data.get("game") or "")[:64]
        team.save()
        # A team posted to the Community tab stays in step with the saved
        # team: the post (same code, so its link and ratings persist) takes
        # the new name, members and game.
        if team.community_code:
            SharedTeam.objects.filter(
                code=team.community_code, user=request.user, community=True,
            ).update(name=team.name, members=team.members, game=team.game)
        return Response(team.as_dict())

    # PATCH behaves like PUT for this endpoint (the front end sends the whole
    # team object on every save).
    def patch(self, request, pk):
        return self.put(request, pk)

    def delete(self, request, pk):
        team = self._get(request, pk)
        # Removing a team also removes its Community post (ratings cascade).
        if team and team.community_code:
            SharedTeam.objects.filter(
                code=team.community_code, user=request.user, community=True,
            ).delete()
        deleted, _ = Team.objects.filter(pk=pk, user=request.user).delete()
        if not deleted:
            return Response({"errors": {"detail": "Not found"}}, status=404)
        return Response({"ok": True})


class TeamCoverageAPIView(APIView):
    """A team's overall type coverage from its members. Open to anyone: the
    coverage is a pure computation over the members' types (resolved from the
    local Pokémon cache, no live PokeAPI call), so the team builder can show
    it live while a visitor is still choosing, before they log in to save."""
    permission_classes = [AllowAny]

    def post(self, request):
        data = api.team_coverage_for_members(
            request.data.get("members") if isinstance(request.data, dict)
            else request.data
        )
        return Response(data)


class SharedTeamCreateAPIView(APIView):
    """Freeze a copy of a team and hand back a short code the viewer reaches
    at /team/share/<code>/ without logging in. The team can come two ways:
      * ``team_id`` — one of the user's saved teams (the old share flow);
      * ``name`` + ``members`` — the in-progress team straight from the
        builder, so it can be shared before it is ever saved to an account.

    ``game`` (the team's game) and ``community`` (post to the Community Teams
    tab, as opposed to a plain share link) are passed through when present.

    Posting to the Community tab is a **post-once** upsert: if ``community_code``
    names an existing Community post the caller owns, that same post is
    updated in place (same code, so its link and ratings persist) instead of a
    duplicate being created. A team is therefore posted once, then updated.
    """
    permission_classes = [IsAuthenticated]

    def post(self, request):
        data = request.data if isinstance(request.data, dict) else {}
        # Resolve the source team. The payload may carry the in-progress team
        # directly (name + members, from the builder); a `team_id` is used to
        # link the post back to a saved team, and as the content source when
        # no members are in the payload.
        team = None
        team_id = data.get("team_id")
        if team_id:
            try:
                team = Team.objects.filter(pk=team_id, user=request.user).first()
            except (TypeError, ValueError):
                team = None
            if not team:
                return Response(
                    {"errors": {"detail": "Not found"}}, status=404)
        if data.get("members") is not None:
            name = str(data.get("name") or "Shared team")[:64]
            members = _clean_members(data.get("members"))
        elif team is not None:
            name, members = team.name, team.members
        else:
            return Response(
                {"errors": {"detail": "No team to share"}}, status=400)

        bad = _team_content_error(name, members)
        if bad:
            return _offensive_response(bad)

        game = str(data.get("game") or "")[:64]
        community = bool(data.get("community"))
        autoupdate = bool(data.get("autoupdate"))

        # Upsert: a community post the caller already owns is updated in place
        # (same code, so its link and ratings persist) instead of a duplicate.
        existing = None
        code = str(data.get("community_code") or "")[:16]
        if code:
            existing = SharedTeam.objects.filter(
                code=code, user=request.user, community=True).first()
        # "Autoupdate" (the builder's save flow) may only refresh an existing
        # post — it must never create one, or merely saving a team would
        # silently post it to the Community tab. With no existing post it is a
        # no-op: report that and stop.
        if autoupdate and existing is None:
            return Response(
                {"ok": True, "code": code, "updated": False},
                status=status.HTTP_200_OK)

        if existing is not None:
            existing.name = name
            existing.members = members
            existing.game = game
            existing.community = community
            existing.save()
            shared, created = existing, False
        else:
            shared = SharedTeam.objects.create(
                code=generate_share_code(),
                name=name,
                members=members,
                game=game,
                community=community,
                user=request.user,
                owner_name=request.user.username,
            )
            created = True
        # Record the post on the source team (for the builder's update /
        # remove-post flow) when a team_id was given.
        if team is not None and community:
            team.community_code = shared.code
            team.game = game
            team.save()
        return Response(shared.as_dict(),
                        status=status.HTTP_201_CREATED if created
                        else status.HTTP_200_OK)


class SharedTeamDetailAPIView(APIView):
    """View a shared team by its code. AllowAny: the whole point is that a
    link is enough — no account needed."""
    permission_classes = [AllowAny]

    def get(self, request, code):
        shared = SharedTeam.objects.filter(code=code).first()
        if not shared:
            return Response({"errors": {"detail": "Not found"}}, status=404)
        data = shared.as_dict()
        cov = api.team_coverage_for_members(shared.members)
        data["coverage"] = cov["coverage"]
        data["taken"] = cov["taken"]
        data["dealt"] = cov["dealt"]
        data["types"] = cov["types"]
        # 1–5 star ratings: the average, how many there are, and the
        # caller's own (None for a logged-out viewer).
        agg = TeamRating.objects.filter(
            shared_team=shared).aggregate(
            n=Count("id"), avg=Avg("stars"))
        data["rating"] = round(agg["avg"], 2) if agg["avg"] is not None else None
        data["rating_count"] = agg["n"]
        mine = (TeamRating.objects.filter(
            shared_team=shared, user=request.user).first()
            if request.user.is_authenticated else None)
        data["my_rating"] = mine.stars if mine else None
        return Response(data)


class SharedTeamRateAPIView(APIView):
    """Rate a shared team 1–5 stars. One rating per user: a second call
    overwrites the first. ``stars: 0`` removes the user's rating. Requires an
    account."""
    permission_classes = [IsAuthenticated]

    def post(self, request, code):
        shared = SharedTeam.objects.filter(code=code).first()
        if not shared:
            return Response({"errors": {"detail": "Not found"}}, status=404)
        try:
            stars = int(request.data.get("stars"))
        except (TypeError, ValueError):
            return Response(
                {"errors": {"detail": "stars must be 0–5"}}, status=400)
        if not 0 <= stars <= 5:
            return Response(
                {"errors": {"detail": "stars must be 0–5"}}, status=400)
        if stars == 0:
            # Clear the user's rating back to "no rating".
            TeamRating.objects.filter(
                user=request.user, shared_team=shared).delete()
        else:
            TeamRating.objects.update_or_create(
                user=request.user, shared_team=shared,
                defaults={"stars": stars})
        agg = TeamRating.objects.filter(
            shared_team=shared).aggregate(n=Count("id"), avg=Avg("stars"))
        return Response({
            "ok": True,
            "rating": round(agg["avg"], 2) if agg["avg"] is not None else None,
            "rating_count": agg["n"],
            "my_rating": stars,
        })


class CommunityTeamsAPIView(APIView):
    """List the teams posted to the Community Teams tab (shared_team
    community=True). Open to anyone: the list is public. Each entry carries
    the team's members, its game, its poster, and the average of its 1–5 star
    ratings (with the count and the caller's own star).

    Query params (all optional):
      * ``q``        — search by team name, poster, or a Pokémon on the team
      * ``game``     — restrict to one game
      * ``gimmick``  — restrict to teams with a member of that form kind
                       (mega / gmax / tera)
      * ``sort``     — "newest" (default), "oldest", "rating", "lowest", "most_reviews", "least_reviews", "name" or "name_desc"
    """
    permission_classes = [AllowAny]

    def get(self, request):
        # §32: the free-text search is capped so an absurdly long value can't
        # force a huge substring scan; game / gimmick / sort are matched
        # against fixed values below.
        q = _clean_param(request.query_params.get("q", ""), 128)
        if q is None:
            return Response({"error": "parameter too long"},
                            status=status.HTTP_400_BAD_REQUEST)
        q = q.strip().lower()
        game = (_clean_param(request.query_params.get("game", ""))
                or "").strip()
        gimmick = (_clean_param(request.query_params.get("gimmick", ""))
                   or "").strip()
        sort = (_clean_param(request.query_params.get("sort", "newest"))
                or "newest").strip()
        if sort not in ("newest", "oldest", "rating", "lowest",
                        "most_reviews", "least_reviews",
                        "name", "name_desc"):
            sort = "newest"

        teams = list(SharedTeam.objects.filter(community=True)
                     .select_related("user", "user__profile")
                     .order_by("-created", "-id"))

        # One pass over the ratings to average them per team.
        rating_by = {}
        for row in TeamRating.objects.filter(
                shared_team__community=True).values(
                "shared_team_id").annotate(n=Count("id"), avg=Avg("stars")):
            rating_by[row["shared_team_id"]] = (row["n"], row["avg"])

        mine_by = {}
        if request.user.is_authenticated:
            for row in TeamRating.objects.filter(
                    shared_team__community=True,
                    user=request.user).values("shared_team_id", "stars"):
                mine_by[row["shared_team_id"]] = row["stars"]

        out = []
        for t in teams:
            members = t.members or []
            # The team's distinct form kinds (only the battle gimmicks the
            # slot badge shows: mega / gmax / tera). Name-based check (no id
            # available here): mirrors the relevant part of api._form_kind.
            kinds = set()
            for m in members:
                nm = (m.get("name") or "")
                if "-mega" in nm:
                    kinds.add("mega")
                elif "-gmax" in nm or "-eternamax" in nm:
                    kinds.add("gmax")
                elif "-tera" in nm or "-stellar" in nm:
                    kinds.add("tera")
            if gimmick and gimmick not in kinds:
                continue
            if game and t.game != game:
                continue
            if q:
                names = " ".join((m.get("name") or "") for m in members)
                hay = (t.name + " " + t.owner_name + " " + names).lower()
                if q not in hay:
                    continue
            n, avg = rating_by.get(t.id, (0, None))
            cov = api.team_coverage_for_members(members)
            out.append({
                "code": t.code,
                "name": t.name,
                "members": members,
                "game": t.game,
                "owner_name": t.owner_name,
                "owner_avatar": _team_owner_avatar(t),
                "owner_joined": (t.user.date_joined.isoformat()
                                 if t.user_id else None),
                "created": t.created.isoformat(),
                "rating": round(avg, 2) if avg is not None else None,
                "rating_count": n,
                "my_rating": mine_by.get(t.id),
                "types": cov["types"],
                "gimmicks": sorted(kinds),
            })

        if sort == "rating":
            out.sort(key=lambda x: (x["rating"] is None,
                                    -(x["rating"] or 0)))
        elif sort == "lowest":
            out.sort(key=lambda x: (x["rating"] is None,
                                    x["rating"] or 0))
        elif sort == "most_reviews":
            out.sort(key=lambda x: (-x["rating_count"], x["created"]))
        elif sort == "least_reviews":
            out.sort(key=lambda x: (x["rating_count"], x["created"]))
        elif sort == "name":
            out.sort(key=lambda x: x["name"].lower())
        elif sort == "name_desc":
            out.sort(key=lambda x: x["name"].lower(), reverse=True)
        elif sort == "oldest":
            out.sort(key=lambda x: x["created"])
        else:  # newest
            out.sort(key=lambda x: x["created"], reverse=True)

        return Response(out)
