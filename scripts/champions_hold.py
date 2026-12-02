#!/usr/bin/env python3
"""Champions "not live yet" hold list, stored in the seed database
(json_doc row "champions_hold.json"). The sync scripts skip held entries.

  python scripts/champions_hold.py list
  python scripts/champions_hold.py add item absolitez garchompitez
  python scripts/champions_hold.py add species heatran-mega
  python scripts/champions_hold.py remove item absolitez
Commit backend/pokedex/data/reference.sqlite3 afterwards.
"""
import json, re, sqlite3, sys, zlib
from pathlib import Path

SEED = Path(__file__).resolve().parent.parent / "backend" / "pokedex" / "data" / "reference.sqlite3"
NAME = "champions_hold.json"
norm = lambda s: re.sub(r"[^a-z0-9]", "", s.lower())


def load():
    """-> {"species": [...], "items": [...]} (empty if never set)."""
    row = sqlite3.connect(SEED).execute("select data from json_doc where name=?", (NAME,)).fetchone()
    doc = json.loads(zlib.decompress(row[0])) if row else {}
    return {"species": doc.get("species", []), "items": doc.get("items", [])}


def ids(kind):
    return {norm(x) for x in load()[kind]}


def save(doc):
    raw = json.dumps(doc, separators=(",", ":")).encode()
    db = sqlite3.connect(SEED)
    db.execute("create table if not exists json_doc (name text primary key, data blob)")
    db.execute("insert or replace into json_doc values (?, ?)", (NAME, zlib.compress(raw, 9)))
    db.commit()
    db.close()


if __name__ == "__main__":
    a = sys.argv[1:]
    doc = load()
    if a[:1] == ["list"] or not a:
        print(json.dumps(doc, indent=1))
    elif a[0] in ("add", "remove") and len(a) >= 3 and a[1] in ("item", "species"):
        key = "items" if a[1] == "item" else "species"
        cur = {norm(x): x for x in doc[key]}
        for x in a[2:]:
            cur.pop(norm(x), None)
            if a[0] == "add":
                cur[norm(x)] = x
        doc[key] = sorted(cur.values())
        save(doc)
        print(json.dumps(doc, indent=1))
    else:
        sys.exit(__doc__)
