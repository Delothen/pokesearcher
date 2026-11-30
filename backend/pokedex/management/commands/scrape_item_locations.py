import json
import os

from django.core.management.base import BaseCommand

from pokedex import api, views


class Command(BaseCommand):
    help = (
        "Read every item's Bulbapedia page and list the (item, game) pairs "
        "that have no location or price data. Writes the report to "
        "data/item_location_gaps.json. Pages are cached, so reruns are fast."
    )

    def add_arguments(self, parser):
        parser.add_argument("--item", help="Only check this item (e.g. dna-splicers).")

    def handle(self, *args, **opts):
        names = views.get_item_list()
        games = views.get_item_games()
        if opts.get("item"):
            names = [n for n in names if n == opts["item"]]
        gaps, unreadable = {}, []
        for i, name in enumerate(names, 1):
            where = api.fetch_item_where({"name": name})
            if where is None:
                unreadable.append(name)
                continue
            missing = []
            for g in games.get(name, []):
                w = where.get(g) or {}
                if not (w.get("finite") or w.get("repeatable") or w.get("cost")
                        or w.get("bp")):
                    missing.append(g)
            if missing:
                gaps[name] = missing
                self.stdout.write(f"{name}: {', '.join(missing)}")
            if i % 50 == 0:
                self.stdout.write(f"... {i}/{len(names)}")
        out = os.path.join(os.path.dirname(api.__file__), "data",
                           "item_location_gaps.json")
        with open(out, "w", encoding="utf-8") as f:
            json.dump({"gaps": gaps, "unreadable": unreadable}, f, indent=1)
        self.stdout.write(
            f"{len(gaps)} item(s) with gaps, {len(unreadable)} page(s) "
            f"unreadable. Report: {out}")
