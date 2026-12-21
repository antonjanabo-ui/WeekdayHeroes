#!/usr/bin/env python3
"""The stores the household can pick on the dashboard: each chain's stores in its city, as Matpriskollen lists them.

  --refresh   read each chain's city page (one page per chain) and save state/meals/stores.json
  --show      print the saved list

The planner reads the offers of the picked stores from their own pages, so the household says which stores are
near instead of the program guessing. Names and addresses come from a web page: only store pages of
matpriskollen.se with a short printable name are kept. Standard library only.
"""

import argparse
import html
import json
import os
import re
import sys
import time
from datetime import date
from urllib.parse import urlsplit

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from agents.meals import prices, recipes  # noqa: E402

LIST = "state/meals/stores.json"
STORE_PAGE = re.compile(r"^https://matpriskollen\.se/butiker/[a-z0-9-]+--[0-9a-f-]{36}$")
LINKED_DATA = re.compile(r'<script type="application/ld\+json"[^>]*>(.*?)</script>', re.S)
MAX_PAGE = 2 * 1000 * 1000
MAX_PICKED = 20


def clean_store(entry):
    """{"chain", "name", "url"} for a store that is safe to keep and show, or None."""
    if not isinstance(entry, dict):
        return None
    chain, name, url = entry.get("chain"), entry.get("name"), entry.get("url")
    if chain not in prices.STORES or not isinstance(name, str) or not isinstance(url, str):
        return None
    name = " ".join(html.unescape(name).split())
    if not 2 <= len(name) <= 80 or not name.isprintable() or not STORE_PAGE.match(url):
        return None
    return {"chain": chain, "name": name, "url": url}


def ordered(stores):
    """By chain (as in prices.STORES), then name, one entry per address."""
    found = {}
    for store in stores:
        found.setdefault(store["url"], store)
    return sorted(found.values(), key=lambda s: (prices.STORES.index(s["chain"]), s["name"].lower()))


def parse_list(page, chain):
    """The chain's stores listed in a city page (its JSON-LD ItemList)."""
    found = []
    for block in LINKED_DATA.findall(page):
        try:
            data = json.loads(block)
        except ValueError:
            continue
        nodes = data.get("@graph", [data]) if isinstance(data, dict) else data if isinstance(data, list) else []
        for node in nodes:
            if not isinstance(node, dict) or node.get("@type") != "ItemList":
                continue
            for element in node.get("itemListElement") or []:
                if not isinstance(element, dict):
                    continue
                item = element.get("item") if isinstance(element.get("item"), dict) else element
                store = clean_store({"chain": chain, "name": item.get("name"), "url": item.get("url")})
                if store:
                    found.append(store)
    return found


def rules(url):
    """Only Matpriskollen's city pages may be read for the list."""
    parts = urlsplit(url)
    if parts.hostname != "matpriskollen.se" or not parts.path.startswith("/mataffarer/"):
        return "only matpriskollen.se/mataffarer/ pages list the stores"
    return None


def load(project):
    """{"area", "fetched", "stores": [...]} as saved; empty when there is none."""
    try:
        with open(os.path.join(project, LIST), encoding="utf-8") as handle:
            saved = json.load(handle)
    except (OSError, ValueError):
        saved = {}
    if not isinstance(saved, dict):
        saved = {}
    stores = [clean_store(entry) for entry in saved.get("stores") or []]
    return {"area": saved.get("area") or "", "fetched": saved.get("fetched") or "",
            "stores": ordered([store for store in stores if store])}


def refresh(project, area, get=recipes.fetch, wait=time.sleep, today=None):
    """Read every chain's city page and save the list. Returns (stores found, problems).

    A chain whose page could not be read keeps the stores it had.
    """
    old = load(project)
    kept = old["stores"] if old["area"] == area else []
    found, problems = [], []
    for number, (chain, url) in enumerate(prices.area_pages(area, prices.STORES).items()):
        if number:
            wait(1)
        try:
            data = get(url, "text/html", MAX_PAGE, page_rules=rules, truncate=True)[0]
            stores = parse_list(data.decode("utf-8", "replace"), chain)
            if not stores:
                raise recipes.Refused("the page listed no stores")
        except recipes.Refused as error:
            problems.append("%s: %s" % (chain, error))
            stores = [store for store in kept if store["chain"] == chain]
        found += stores
    if found:
        path = os.path.join(project, LIST)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path + ".tmp", "w", encoding="utf-8") as handle:
            json.dump({"area": area, "fetched": (today or date.today()).isoformat(), "stores": ordered(found)},
                      handle, ensure_ascii=False, indent=1)
        os.replace(path + ".tmp", path)
    return len(ordered(found)), problems


def main():
    parser = argparse.ArgumentParser(description="The stores to pick from")
    parser.add_argument("--refresh", action="store_true", help="read the city pages and save the list")
    parser.add_argument("--show", action="store_true", help="print the saved list")
    parser.add_argument("--area", default=prices.DEFAULT_AREA, help="the city, e.g. Göteborg")
    parser.add_argument("--project", default=ROOT, help=argparse.SUPPRESS)
    args = parser.parse_args()
    if args.refresh:
        count, problems = refresh(args.project, args.area)
        for problem in problems:
            print("could not read " + problem)
        print("%d stores saved" % count)
        return 0 if count else 1
    for store in load(args.project)["stores"]:
        print("%s | %s | %s" % (store["chain"], store["name"], store["url"]))
    return 0


if __name__ == "__main__":
    sys.exit(main())
