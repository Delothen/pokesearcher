"""Refresh the Pokemon / move / ability / battle-item lists from PokeAPI.

    python manage.py refresh_data            # fetch, store, print what is new
    python manage.py refresh_data --dry-run  # only print

Writes to the runtime layer (store.put), which wins over the seed, so new
names show up without a deploy. Meant for a daily timer (deploy/*.timer).
Empty or sharply smaller results are ignored, never stored.
"""
import requests
from django.core.management.base import BaseCommand

from pokedex import api, store, views
from pokedex.models import JsonDoc


def _names(url, per=500):
    out, offset = [], 0
    while True:
        r = requests.get(url, params={"limit": per, "offset": offset}, timeout=30)
        r.raise_for_status()
        batch = r.json().get("results", [])
        if not batch:
            return out
        out += [b["name"] for b in batch]
        offset += per


def _battle_items():
    out = []
    for attr in api.BATTLE_ITEM_ATTRIBUTES:
        r = requests.get("https://pokeapi.co/api/v2/item-attribute/" + attr, timeout=30)
        r.raise_for_status()
        out += [i["name"] for i in r.json().get("items", [])]
    return out


class Command(BaseCommand):
    help = "Refresh the name lists from PokeAPI into the runtime database."

    def add_arguments(self, parser):
        parser.add_argument("--dry-run", action="store_true")

    def handle(self, *args, **opts):
        dry = opts["dry_run"]
        if not api._network_available():
            self.stderr.write("PokeAPI is not reachable; nothing changed.")
            return

        # A seed shipped by a deploy must not be hidden by an older runtime
        # copy if today's fetch fails: drop runtime rows older than the seed.
        names = ["pokemon_list.json", "move_list.json",
                 "ability_list.json", "battle_item_list.json"]
        if not dry and store.SEED_PATH.exists():
            from datetime import datetime, timezone
            seed_time = datetime.fromtimestamp(
                store.SEED_PATH.stat().st_mtime, timezone.utc)
            n, _ = JsonDoc.objects.filter(
                name__in=names, updated__lt=seed_time).delete()
            if n:
                self.stdout.write(f"dropped {n} runtime list(s) older than the seed")

        jobs = [
            ("move_list.json", lambda: sorted(set(_names("https://pokeapi.co/api/v2/move", 1000)))),
            ("ability_list.json", lambda: sorted(set(_names("https://pokeapi.co/api/v2/ability")))),
            ("battle_item_list.json", lambda: sorted(set(_battle_items()))),
        ]
        for name, fetch in jobs:
            try:
                self._apply(name, fetch(), lambda x: x, dry)
            except Exception as e:
                self.stderr.write(f"{name}: failed ({e})")

        try:
            data = views._fetch_pokemon_list()
            self._apply("pokemon_list.json", data, lambda p: p["name"], dry,
                        version=views.POKEMON_LIST_VERSION)
        except Exception as e:
            self.stderr.write(f"pokemon_list.json: failed ({e})")

    def _apply(self, name, fresh, key, dry, version=None):
        old = store.get(name) or []
        if not fresh or (old and len(fresh) < len(old) // 2):
            self.stderr.write(f"{name}: fetched {len(fresh or [])} (had {len(old)}); skipped")
            return
        old_keys, new_keys = {key(x) for x in old}, {key(x) for x in fresh}
        added, gone = sorted(new_keys - old_keys), sorted(old_keys - new_keys)
        self.stdout.write(f"{name}: {len(fresh)} entries, +{len(added)} -{len(gone)}")
        if added:
            self.stdout.write("  new: " + ", ".join(added[:40]) + (" ..." if len(added) > 40 else ""))
        if not dry and (added or gone):
            store.put(name, fresh)
            if version:
                store.put(name + ".version", version)
