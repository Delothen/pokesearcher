#!/usr/bin/env python3
"""Diff Pokemon Showdown's Champions mod against the seed; optionally write merged JSON.

  python scripts/sync_champions.py          # report only
  python scripts/sync_champions.py --write  # write merged JSON into backend/pokedex/data/
then: python manage.py build_reference_db
"""
import json, re, sqlite3, sys, urllib.request, zlib
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "backend" / "pokedex" / "data"
SEED = DATA / "reference.sqlite3"
BASE = "https://raw.githubusercontent.com/smogon/pokemon-showdown/master/data/mods/champions/"
GAME = "champions"
norm = lambda s: re.sub(r"[^a-z0-9]", "", s.lower())
sys.path.insert(0, str(ROOT / "scripts"))
import champions_hold
HOLD_SP, HOLD_IT = champions_hold.ids("species"), champions_hold.ids("items")


MAIN = BASE.replace("mods/champions/", "")


def fetch(name, base=BASE):
    with urllib.request.urlopen(base + name + ".ts", timeout=60) as r:
        return r.read().decode()


def entries(ts):
    return {k: b for k, b in re.findall(r"\n\t(\w+): \{(.*?)\n\t\},", ts, re.S)}


def seed(name):
    row = sqlite3.connect(SEED).execute("select data from json_doc where name=?", (name,)).fetchone()
    return json.loads(zlib.decompress(row[0])) if row else None


def main(write):
    # Showdown: a species with no isNonstandard flag is legal in Champions.
    legal_species = {k for k, b in entries(fetch("formats-data")).items() if "isNonstandard" not in b}
    legal_items = {k for k, b in entries(fetch("items")).items() if "isNonstandard: null" in b}
    legal_abil = {k for k, b in entries(fetch("abilities")).items() if "isNonstandard: null" in b}
    legal_moves = {k for k, b in entries(fetch("moves")).items() if "isNonstandard: null" in b}

    games = seed("pokemon_games_seed.json")
    by_norm = {norm(s): s for s in games}
    # Showdown shortens gendered forms (meowsticmmega); the seed spells them
    # out (meowstic-male-mega). Index every seed slug under both spellings.
    short = {"male": "m", "female": "f"}
    for s in games:
        by_norm.setdefault(norm("-".join(short.get(x, x) for x in s.split("-"))), s)
    have = {s for s, g in games.items() if GAME in g}
    want, unknown, variants = set(), [], []
    for sid in legal_species:
        slug = by_norm.get(sid)
        if slug in games:
            want.add(slug)
            continue
        # Showdown uses one id for a species with several seed forms
        # (indeedee, squawkabilly, toxtricity...): take every plain form.
        forms = [s for n, s in by_norm.items() if n.startswith(sid)
                 and not any(x in s for x in ("mega", "gmax", "totem"))]
        if forms:
            want.update(forms)
        elif any(sid.startswith(n) for n in by_norm if len(n) > 3):
            variants.append(sid)    # a battle-only form of a species we have (greninjabond)
        else:
            unknown.append(sid)

    want = {s for s in want if norm(s) not in HOLD_SP}
    added = sorted(want - have)
    # Showdown uses base-form ids (mimikyu), the seed uses form slugs, so
    # "removed" is unreliable: report it, apply only with --prune.
    removed = sorted(have - want) if "--prune" in sys.argv else sorted(s for s in have if norm(s) in HOLD_SP)
    print(f"Species: showdown legal {len(legal_species)}, seed has champions on {len(have)}")
    print(f"  to add ({len(added)}): {added}")
    print(f"  possibly gone (NOT applied without --prune; form-name mismatches are likely): {sorted(have - want)}")
    print(f"  battle-only forms of known species, skipped ({len(variants)}): {sorted(variants)}")
    print(f"  unknown to seed ({len(unknown)}): {sorted(unknown)}")

    iv = seed("item_games_verified.json")
    cur_items = [x for x in iv.get(GAME, []) if norm(x) not in HOLD_IT]
    cur_n = {norm(x) for x in cur_items}
    new_items = sorted(legal_items - cur_n - HOLD_IT)
    print(f"Items: showdown legal {len(legal_items)}, verified list {len(cur_items)}; new: {new_items}")
    # Items that are in no PokeAPI list yet get their own record (name + effect),
    # so the Items tab lists them now; PokeAPI's record takes over once it exists.
    have_items = {norm(x) for x in seed("item_list.json") or []}
    try:
        with urllib.request.urlopen("https://pokeapi.co/api/v2/item?limit=4000", timeout=60) as r:
            have_items |= {norm(i["name"]) for i in json.load(r)["results"]}
    except Exception as e:
        print(f"  (PokeAPI item list unavailable, using the seed only: {e})")
    for alias, plain in {"leek": "stick"}.items():   # same item, PokeAPI uses another name
        if plain in have_items:
            have_items.add(alias)
    main_items, item_text = entries(fetch("items", MAIN)), entries(fetch("text/items", MAIN))
    sd_items = {}
    for iid in sorted(set(new_items) | legal_items):
        if iid in have_items or iid in HOLD_IT or iid not in main_items:
            continue
        nm = re.search(r'name: "([^"]+)"', main_items[iid])
        if not nm:
            continue
        desc = re.search(r'shortDesc: "(.*?)",?$', item_text.get(iid, ""), re.M)
        sd_items[re.sub(r"[^a-z0-9-]", "", nm.group(1).lower().replace(" ", "-"))] = {
            "name": nm.group(1), "effect": desc.group(1) if desc else ""}
    print(f"Items PokeAPI lacks (listed on the site now): {sorted(sd_items)}")
    if write and sd_items != (seed("showdown_items_auto.json") or {}):
        (DATA / "showdown_items_auto.json").write_text(json.dumps(sd_items, separators=(",", ":"), sort_keys=True))
        print("wrote showdown_items_auto.json")

    abil_n = {norm(a) for a in seed("ability_list.json")}
    # The seed list is only as new as the last build: also compare against
    # PokeAPI's live list, so an ability PokeAPI has added since is not
    # kept as a Showdown-only addition.
    try:
        with urllib.request.urlopen("https://pokeapi.co/api/v2/ability?limit=3000", timeout=60) as r:
            abil_n |= {norm(a["name"]) for a in json.load(r)["results"]}
    except Exception as e:
        print(f"  (PokeAPI ability list unavailable, using the seed only: {e})")
    print(f"New abilities not in ability_list: {sorted(legal_abil - abil_n)}")
    # Abilities PokeAPI does not have yet: Showdown's own species data names the
    # abilities of every form, so any ability on a Champions-legal species that
    # is missing from ability_list becomes an addition on those forms.
    pdx = entries(fetch("pokedex", MAIN))
    atext = {k: b for k, b in re.findall(r"\n\t(\w+): \{(.*?)\n\t\},", fetch("text/abilities", MAIN), re.S)}
    auto = {}
    for sid, b in pdx.items():
        slug = by_norm.get(sid)
        m = re.search(r"abilities: \{(.*?)\}", b)
        if slug not in want or not m:
            continue
        for key, name in re.findall(r"(\w+): \"([^\"]+)\"", m.group(1)):
            if key == "S" or norm(name) in abil_n:
                continue
            desc = re.search(r'shortDesc: "(.*?)",?$', atext.get(norm(name), ""), re.M)
            auto.setdefault(slug, []).append([
                re.sub(r"[^a-z0-9-]", "", name.lower().replace(" ", "-")),
                key == "H", desc.group(1) if desc else ""])
    # Every ability Showdown lists as legal in Champions, or that sits on a
    # Champions species, which PokeAPI has no record of yet: the Abilities tab
    # lists it straight away (slug -> effect), without waiting for PokeAPI.
    mainab = {k: re.search(r'name: "([^"]+)"', b) for k, b in entries(fetch("abilities", MAIN)).items()}
    wanted = set(legal_abil)
    for sid, b in pdx.items():
        m = re.search(r"abilities: \{(.*?)\}", b)
        if by_norm.get(sid) in want and m:
            wanted.update(norm(n) for _, n in re.findall(r"(\w+): \"([^\"]+)\"", m.group(1)))
    sd_abil = {}
    for aid in sorted(wanted - abil_n):
        nm = mainab.get(aid)
        if not nm:
            continue
        slug = re.sub(r"[^a-z0-9-]", "", nm.group(1).lower().replace(" ", "-"))
        desc = re.search(r'shortDesc: "(.*?)",?$', atext.get(aid, ""), re.M)
        sd_abil[slug] = desc.group(1) if desc else ""
    print(f"Abilities PokeAPI lacks (listed on the site now): {sd_abil}")
    if write and sd_abil != (seed("showdown_abilities_auto.json") or {}):
        (DATA / "showdown_abilities_auto.json").write_text(json.dumps(sd_abil, separators=(",", ":"), sort_keys=True))
        print("wrote showdown_abilities_auto.json")
    print(f"Form abilities PokeAPI lacks (added automatically): {auto}")
    if write and auto != (seed("form_ability_additions_auto.json") or {}):
        (DATA / "form_ability_additions_auto.json").write_text(json.dumps(auto, separators=(",", ":"), sort_keys=True))
        print("wrote form_ability_additions_auto.json")
    move_n = {norm(m if isinstance(m, str) else m.get('name', '')) for m in seed("move_list.json")}
    print(f"New moves not in move_list: {sorted(legal_moves - move_n)}")
    # Moves PokeAPI lacks: a full record from Showdown's data (the Champions mod
    # values win over the main ones), so the Moves tab lists them now.
    try:
        with urllib.request.urlopen("https://pokeapi.co/api/v2/move?limit=3000", timeout=60) as r:
            move_n |= {norm(m["name"]) for m in json.load(r)["results"]}
    except Exception as e:
        print(f"  (PokeAPI move list unavailable, using the seed only: {e})")
    ls_entries = {k: b for k, b in re.findall(
        r"\n\t(\w+): \{\n(?:\t\tinherit: true,\n)?\t\tlearnset: \{(.*?)\n\t\t\},?\n", fetch("learnsets"), re.S)}
    # Showdown has no learnset entry for Floette-Mega (floettemega): it uses Floette-Eternal's.
    ls_alias = {"floette-mega": "floetteeternal"}

    def ls_body(slug):
        if slug in ls_alias:
            return ls_entries.get(ls_alias[slug])
        parts = slug.split("-")
        for i in range(len(parts), 0, -1):   # longest matching name prefix
            body = ls_entries.get(norm("-".join(parts[:i])))
            if body is not None:
                return body
        return None
    mod_moves, main_moves = entries(fetch("moves")), entries(fetch("moves", MAIN))
    move_text = entries(fetch("text/moves", MAIN))

    def mfield(mid, fld):
        for b in (mod_moves.get(mid, ""), main_moves.get(mid, "")):
            m = re.search(r"\n\t\t%s: (\"?[\w ]+\"?)," % fld, b)
            if m:
                return m.group(1).strip('"')
        return None
    sd_moves = {}
    for mid in sorted(legal_moves - move_n):
        nm = re.search(r'name: "([^"]+)"', main_moves.get(mid, ""))
        if not nm:
            continue
        slug = re.sub(r"[^a-z0-9-]", "", nm.group(1).lower().replace(" ", "-"))
        acc, power = mfield(mid, "accuracy"), mfield(mid, "basePower")
        desc = re.search(r'shortDesc: "(.*?)",?$', move_text.get(mid, ""), re.M)
        learners = []
        for sl in sorted(want | set(added)):
            body = ls_body(sl)
            if body and re.search(r"\n\t\t\t%s: \[" % mid, body):
                learners.append(sl)
        sd_moves[slug] = {
            "id": None, "name": slug, "type": (mfield(mid, "type") or "").lower(),
            "damage_class": (mfield(mid, "category") or "status").lower(),
            "power": int(power) if power and power.isdigit() and int(power) else None,
            "accuracy": int(acc) if acc and acc.isdigit() else None,
            "pp": int(mfield(mid, "pp") or 0) or None, "priority": int(mfield(mid, "priority") or 0),
            "effect": desc.group(1) if desc else "", "games": [GAME], "learned_by": learners}
    print(f"Moves PokeAPI lacks (listed on the site now): {sorted(sd_moves)}")
    if write and sd_moves != (seed("showdown_moves_auto.json") or {}):
        (DATA / "showdown_moves_auto.json").write_text(json.dumps(sd_moves, separators=(",", ":"), sort_keys=True))
        print("wrote showdown_moves_auto.json")

    # Champions move rebalances (power/accuracy/pp/type) -> move_game_overrides_auto.json
    meta, slugs = seed("move_meta.json"), {norm(m): m for m in seed("move_list.json")}
    ov = {}
    for k, b in entries(fetch("moves")).items():
        slug = slugs.get(k)
        if not slug or slug not in meta:
            continue
        cur, ch = meta[slug], {}
        for fld, key in (("basePower", "power"), ("accuracy", "accuracy"), ("pp", "pp"), ("type", "type")):
            m = re.search(r"\n\t\t%s: (\"?\w+\"?)," % fld, b)
            if not m:
                continue
            v = m.group(1).strip('"')
            v = None if v == "true" else v.lower() if fld == "type" else int(v)
            if v != cur.get(key):
                ch[key] = v
        sec = re.search(r"secondary: \{\s*chance: (\d+)", b)
        if sec and int(sec.group(1)) != cur.get("effect_chance"):
            ch["effect_chance"] = int(sec.group(1))
        if ch:
            ov[slug] = {GAME: ch}
    print(f"Move overrides vs PokeAPI values: {len(ov)}")
    for s_, v in ov.items():
        print("  ", s_, v[GAME])
    if write:
        (DATA / "move_game_overrides_auto.json").write_text(json.dumps(ov, separators=(",", ":"), sort_keys=True))

    # Champions learnsets from Showdown -> extra_learnsets.json, rebuilt on
    # every run (all rows here come from Showdown), so a move Showdown adds or
    # removes follows. The site only uses these rows for a game where PokeAPI
    # has no moves for the Pokemon, so PokeAPI's own data is never contradicted.
    # Moves Showdown has and PokeAPI lacks (sd_moves) are included.
    mslug = {norm(m): m for m in seed("move_list.json")}
    mslug.update({norm(m): m for m in sd_moves})
    extra = seed("extra_learnsets.json") or {}
    new_rows, nomatch = {}, []
    for slug in sorted(want | set(added)):
        body = ls_body(slug)
        if body is None:
            nomatch.append(slug)
            continue
        moves = sorted({mslug[m] for m in re.findall(r"\n\t\t\t(\w+): \[", body) if m in mslug})
        rows = [[m, GAME, 0, "machine"] for m in moves]
        if moves and rows != [r for r in extra.get(slug) or [] if r[1] == GAME]:
            new_rows[slug] = rows
    print(f"Champions learnsets to add or update for {len(new_rows)} Pokemon; no Showdown learnset: {nomatch}")
    if write and new_rows:
        for slug, rows in new_rows.items():
            extra[slug] = [r for r in extra.get(slug) or [] if r[1] != GAME] + rows
        (DATA / "extra_learnsets.json").write_text(json.dumps(extra, separators=(",", ":")))
        print("wrote extra_learnsets.json (Champions learnsets)")

    if write and (added or removed):
        for s in added:
            games[s].append(GAME)
        for s in removed:
            games[s].remove(GAME)
        (DATA / "pokemon_games_seed.json").write_text(json.dumps(games, separators=(",", ":")))
        print("wrote pokemon_games_seed.json (full merged document)")
    if write and (new_items or len(cur_items) != len(iv.get(GAME, []))):
        iv[GAME] = cur_items + new_items  # check slug style against existing entries
        (DATA / "item_games_verified.json").write_text(json.dumps(iv, separators=(",", ":")))
        print("wrote item_games_verified.json (review: slug style)")


if __name__ == "__main__":
    main("--write" in sys.argv)
