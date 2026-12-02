import json
import os

from django.core.management.base import BaseCommand

from pokedex import api, bulbapedia, store, views


class Command(BaseCommand):
    help = (
        "Read every item's Bulbapedia page and save the locations / prices "
        "to data/item_locations_snapshot.json, so the site still has them if "
        "Bulbapedia is slow or down. Run this with internet, then run "
        "`manage.py build_reference_db` to pack it into the seed. Pages are "
        "cached, so reruns are fast."
    )

    def handle(self, *args, **opts):
        names = set(views.get_item_list())
        names |= set(store.seed_get("item_games.json") or {})
        fetcher = bulbapedia.Fetcher(api.ITEM_PAGES_DIR, delay=0.5, timeout=8)
        snapshot, failed = {}, []
        for i, slug in enumerate(sorted(names), 1):
            title = api._pretty(slug).strip()
            try:
                page = bulbapedia.scrape_item(fetcher, title)
            except Exception as exc:
                self.stderr.write(f"{slug}: {exc}")
                failed.append(slug)
                continue
            if page is None:
                if fetcher.failed:
                    failed.append(slug)
                continue
            where = api._merge_item_page(page)
            if where:
                snapshot[title] = where
            if i % 50 == 0:
                self.stdout.write(f"... {i}/{len(names)}")
        out = os.path.join(os.path.dirname(api.__file__), "data",
                           "item_locations_snapshot.json")
        with open(out, "w", encoding="utf-8") as f:
            json.dump(snapshot, f, ensure_ascii=False, separators=(",", ":"))
        self.stdout.write(
            f"{len(snapshot)} item(s) saved, {len(failed)} unreadable "
            f"(re-run to retry). Now run: manage.py build_reference_db")
