"""Pack the data/*.json files and data/pokeapi_cache/ into the read-only seed
database data/reference.sqlite3 (see store.py). Afterwards the JSON files can
be deleted."""
import json
import sqlite3
import zlib
from pathlib import Path

from django.core.management.base import BaseCommand

from pokedex import store

DATA = Path(store.SEED_PATH).parent


def _pack(obj):
    raw = json.dumps(obj, ensure_ascii=False, separators=(",", ":"))
    return zlib.compress(raw.encode("utf-8"), 9)


class Command(BaseCommand):
    help = "Build data/reference.sqlite3 from the JSON files in data/."

    def handle(self, *args, **opts):
        out = store.SEED_PATH
        # Additive: existing rows stay, JSON files found in data/ are added
        # or replace the row of the same name (so the scripts in scripts/
        # that still write JSON can be followed by this command).
        db = sqlite3.connect(out)
        db.execute("CREATE TABLE IF NOT EXISTS json_doc "
                   "(name TEXT PRIMARY KEY, data BLOB)")
        db.execute("CREATE TABLE IF NOT EXISTS api_cache "
                   "(key TEXT PRIMARY KEY, data BLOB)")
        n_docs = n_cache = 0
        for f in sorted(DATA.glob("*.json")):
            db.execute("INSERT OR REPLACE INTO json_doc VALUES (?, ?)",
                       (f.name, _pack(json.loads(f.read_text("utf-8")))))
            n_docs += 1
        # "<name>.json.version" marker files become documents too
        for f in sorted(DATA.glob("*.json.version")):
            db.execute("INSERT OR REPLACE INTO json_doc VALUES (?, ?)",
                       (f.name, _pack(f.read_text("utf-8").strip())))
            n_docs += 1
        for f in (DATA / "pokeapi_cache").glob("*.json"):
            try:
                data = json.loads(f.read_text("utf-8"))
            except ValueError:
                continue
            db.execute("INSERT OR REPLACE INTO api_cache VALUES (?, ?)",
                       (f.stem, _pack(data)))
            n_cache += 1
        db.commit()
        db.execute("VACUUM")
        db.close()
        size = out.stat().st_size / 1e6
        self.stdout.write(f"{n_docs} documents, {n_cache} cached responses, "
                          f"{size:.1f} MB -> {out}")
