"""Download the 18 Tera type crystal icons from Bulbapedia.

    python manage.py fetch_tera_icons            # download to frontend/src/assets/tera/
    python manage.py fetch_tera_icons --dry-run  # only print what it would pick

Uses Bulbapedia's MediaWiki API (like bulbapedia.py): one request at a time
with a delay and a User-Agent that says what this is. For each type it searches
the File: namespace for "Tera <Type>", picks the best-looking PNG and saves it
as <type>.png. Run it once; the images are then served with the site.
Bulbapedia's media is CC BY-NC-SA, so credit it (the footer already does).
"""
import re
import time
from pathlib import Path

import requests
from django.conf import settings
from django.core.management.base import BaseCommand

from ...bulbapedia import BULBA_API, USER_AGENT

TYPES = [
    "normal", "fire", "water", "electric", "grass", "ice", "fighting",
    "poison", "ground", "flying", "psychic", "bug", "rock", "ghost",
    "dragon", "dark", "steel", "fairy",
]
# Not the Terapagos / Stellar art, shards, or other large renders.
BAD = re.compile(r"shard|stellar|terapagos|ogerpon|orb|plate|type\s*chart", re.I)


class Command(BaseCommand):
    help = "Download the Tera type crystal icons from Bulbapedia."

    def add_arguments(self, parser):
        parser.add_argument("--dry-run", action="store_true")
        parser.add_argument("--out", default="")
        parser.add_argument("--delay", type=float, default=1.5)

    def _get(self, params):
        r = requests.get(
            BULBA_API, params={**params, "format": "json", "formatversion": "2"},
            headers={"User-Agent": USER_AGENT}, timeout=30,
        )
        r.raise_for_status()
        return r.json()

    def _candidates(self, t):
        data = self._get({
            "action": "query", "generator": "search",
            "gsrsearch": "Tera %s" % t, "gsrnamespace": 6, "gsrlimit": 15,
            "prop": "imageinfo", "iiprop": "url|size|mime",
        })
        out = []
        for p in (data.get("query") or {}).get("pages", []):
            title = p.get("title", "")
            info = (p.get("imageinfo") or [{}])[0]
            if not info.get("url") or "png" not in info.get("mime", ""):
                continue
            if t not in title.lower() or "tera" not in title.lower() or BAD.search(title):
                continue
            out.append((title, info["url"], info.get("width", 0), info.get("height", 0)))
        # prefer square-ish images, then short names ("Tera Fire.png")
        out.sort(key=lambda c: (abs(c[2] - c[3]), len(c[0])))
        return out

    def handle(self, *args, **opts):
        base = Path(settings.BASE_DIR).parent
        out = Path(opts["out"]) if opts["out"] else base / "frontend" / "src" / "assets" / "tera"
        if not opts["dry_run"]:
            out.mkdir(parents=True, exist_ok=True)
        missing = []
        for t in TYPES:
            try:
                cands = self._candidates(t)
            except (requests.RequestException, ValueError) as e:
                self.stderr.write("%s: request failed (%s)" % (t, e))
                missing.append(t)
                continue
            time.sleep(opts["delay"])
            if not cands:
                self.stderr.write("%s: no matching file found" % t)
                missing.append(t)
                continue
            title, url, w, h = cands[0]
            self.stdout.write("%s -> %s (%sx%s)" % (t, title, w, h))
            if opts["dry_run"]:
                for c in cands[1:4]:
                    self.stdout.write("    also: %s" % c[0])
                continue
            r = requests.get(url, headers={"User-Agent": USER_AGENT}, timeout=30)
            r.raise_for_status()
            (out / ("%s.png" % t)).write_bytes(r.content)
            time.sleep(opts["delay"])
        if missing:
            self.stderr.write("Missing: %s" % ", ".join(missing))
        else:
            self.stdout.write("Done: %s" % out)
