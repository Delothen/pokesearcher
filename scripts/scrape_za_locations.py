#!/usr/bin/env python3
"""BACKLOG §49: fill the missing Legends: Z-A location notes from Bulbapedia.

location_notes.json already has Z-A text for 232 Pokémon (and Scarlet / Violet
for all of them); this finds the Pokémon that are in Z-A (Lumiose or Hyperspace
Pokédex) but have no text yet, reads each one's "Game locations" row for
Legends: Z-A through the MediaWiki API, and merges the result into
backend/pokedex/data/location_notes.json as one extra "legends-za" block.

Run it on a machine with network access (the production VM has none), then
commit the JSON:

    python scripts/scrape_za_locations.py --dry-run    # print, write nothing
    python scripts/scrape_za_locations.py              # merge into the JSON

Bulbapedia blocks plain page fetches, but the API accepts a descriptive
User-Agent. Be polite: one request per second.
"""
import argparse
import json
import re
import sys
import time
from pathlib import Path

import requests
from bs4 import BeautifulSoup

DATA = Path(__file__).resolve().parent.parent / "backend" / "pokedex" / "data"
API = "https://bulbapedia.bulbagarden.net/w/api.php"
UA = {"User-Agent": "pokedex-course-project/1.0 (ITEC4012; location seed)"}
ZA_DEXES = {"lumiose-city", "hyperspace"}


def gaps():
    notes = json.load(open(DATA / "location_notes.json", encoding="utf-8"))
    have = set()
    for block in notes.get("legends-za", []):
        have |= set(block["pokemon"])
    seed = json.load(open(DATA / "species_seed.json", encoding="utf-8"))
    out = []
    for sp in seed.values():
        if not isinstance(sp, dict):
            continue
        dexes = {p["pokedex"]["name"] for p in sp.get("pokedex_numbers", [])}
        if dexes & ZA_DEXES and str(sp["id"]) not in have:
            out.append((sp["id"], sp["name"]))
    return sorted(out)


def page_title(slug):
    name = slug.replace("-", " ").title()
    special = {"Farfetchd": "Farfetch'd", "Mr Mime": "Mr. Mime",
               "Mime Jr": "Mime Jr.", "Type Null": "Type: Null"}
    return special.get(name, name) + " (Pokémon)"


def za_text(title):
    """The Legends: Z-A location text of a Pokémon's page, or ''."""
    r = requests.get(API, headers=UA, timeout=30, params={
        "action": "parse", "page": title, "prop": "text",
        "format": "json", "redirects": 1})
    html = (r.json().get("parse") or {}).get("text", {}).get("*", "")
    soup = BeautifulSoup(html, "html.parser")
    parts = []
    for row in soup.find_all("tr"):
        cells = row.find_all(["th", "td"])
        if len(cells) < 2:
            continue
        head = cells[0].get_text(" ", strip=True)
        if "Legends" in head and "Z-A" in head:
            parts.append(cells[-1].get_text(" ", strip=True))
        elif "Mega Dimension" in head or "Hyperspace" in head:
            parts.append("Hyperspace Lumiose: " +
                         cells[-1].get_text(" ", strip=True))
    return re.sub(r"\s+", " ", "; ".join(p for p in parts if p)).strip()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()
    todo = gaps()
    print("%d Pokémon in Z-A without location text" % len(todo))
    found = {}
    for dex, slug in todo:
        try:
            text = za_text(page_title(slug))
        except Exception as exc:        # network / parse error: keep going
            print("  ! %s: %s" % (slug, exc), file=sys.stderr)
            text = ""
        print("  %-14s %s" % (slug, text or "(nothing found)"))
        if text:
            found[str(dex)] = {"t": text}
        time.sleep(1)
    if args.dry_run or not found:
        return
    path = DATA / "location_notes.json"
    notes = json.load(open(path, encoding="utf-8"))
    notes.setdefault("legends-za", []).append(
        {"region": "Hyperspace Lumiose", "pokemon": found})
    with open(path, "w", encoding="utf-8") as f:
        json.dump(notes, f, ensure_ascii=False, separators=(",", ":"))
    print("wrote %d entries" % len(found))


if __name__ == "__main__":
    main()
