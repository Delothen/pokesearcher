"""Database-backed replacement for the data/*.json files.

Two layers, mirroring how the JSON files worked:

* the **seed**: data/reference.sqlite3, a read-only SQLite file committed with
  the code (the production VM has no network, so it is the only source for
  PokeAPI data). Built once by ``manage.py build_reference_db``.
* the **runtime layer**: the ``JsonDoc`` / ``PokeApiCache`` tables of the
  normal Django database, where anything the running site fetches or computes
  is written. It wins over the seed.
"""
import hashlib
import json
import sqlite3
import threading
import time
import zlib
from pathlib import Path

SEED_PATH = Path(__file__).resolve().parent / "data" / "reference.sqlite3"
_local = threading.local()


def _seed():
    """A read-only connection to the seed (one per thread), or None."""
    conn = getattr(_local, "conn", None)
    if conn is None:
        if not SEED_PATH.exists():
            return None
        conn = sqlite3.connect(f"file:{SEED_PATH}?mode=ro", uri=True)
        _local.conn = conn
    return conn


def _seed_row(sql, arg):
    conn = _seed()
    if conn is None:
        return None
    try:
        row = conn.execute(sql, (arg,)).fetchone()
    except sqlite3.Error:
        return None
    return json.loads(zlib.decompress(row[0])) if row else None


def url_key(url):
    return hashlib.md5(url.encode("utf-8")).hexdigest()


def _models():
    from .models import JsonDoc, PokeApiCache   # late: avoids app-loading cycles
    return JsonDoc, PokeApiCache


# ---- named documents (the old data/<name>.json files) ---------------------
def get(name, default=None):
    """The parsed document `name`, runtime copy first, then the seed."""
    try:
        JsonDoc, _ = _models()
        row = JsonDoc.objects.filter(name=name).only("data").first()
        if row is not None:
            return row.data
    except Exception:
        pass            # table missing / DB busy: fall through to the seed
    data = _seed_row("SELECT data FROM json_doc WHERE name = ?", name)
    return default if data is None else data


def seed_get(name, default=None):
    """The document from the read-only seed only (no database access, so it
    is safe at import time)."""
    data = _seed_row("SELECT data FROM json_doc WHERE name = ?", name)
    return default if data is None else data


def age(name):
    """Seconds since `name` was last written (None when it does not exist).
    A seed-only document is as old as the seed file itself."""
    try:
        JsonDoc, _ = _models()
        row = JsonDoc.objects.filter(name=name).only("updated").first()
        if row is not None:
            return time.time() - row.updated.timestamp()
    except Exception:
        pass
    if _seed_row("SELECT data FROM json_doc WHERE name = ?", name) is None:
        return None
    return time.time() - SEED_PATH.stat().st_mtime


def put(name, data):
    """Save `data` as the document `name`. Returns False if it could not."""
    try:
        JsonDoc, _ = _models()
        JsonDoc.objects.update_or_create(name=name, defaults={"data": data})
        return True
    except Exception:
        return False


# ---- PokeAPI responses (the old data/pokeapi_cache/<md5>.json files) ------
def cache_get(url):
    try:
        _, PokeApiCache = _models()
        row = PokeApiCache.objects.filter(key=url_key(url)).only("data").first()
        if row is not None and isinstance(row.data, dict):
            return row.data
    except Exception:
        pass
    data = _seed_row("SELECT data FROM api_cache WHERE key = ?", url_key(url))
    return data if isinstance(data, dict) else None


def cache_put(url, data):
    try:
        _, PokeApiCache = _models()
        PokeApiCache.objects.update_or_create(
            key=url_key(url), defaults={"data": data})
    except Exception:
        pass            # a cache write must never break a request
