#!/usr/bin/env python3
"""The Meal Planner in a Claude Code cloud session, where nobody can open the local dashboard.

  request FORM.json   save this week's request, as Request plan does (FORM may be - for stdin)
  pack BUNDLE.json    gather the household's state in one file, to keep outside the container
  unpack BUNDLE.json  put a kept bundle back in state/meals/ before planning
                      (BUNDLE may be the file db_list saves for the page's "bundle" collection)
  weekly SETTINGS OUT write the documents the phone page (phone.html) takes from a session: this week's offers
                      at the stores in its settings (SETTINGS is its app/settings document, or -) and, for a Willys
                      or Hemköp among them, the chain's shelf prices (about 16 minutes; Willys 04:00-08:45 UTC)
  offers              save the text of the picked stores' Matpriskollen pages to state/meals/offers-<n>.txt,
                      for a session where the planner's own web tool cannot reach them

A cloud container is thrown away, so the price log, the saved recipes and the plan must be kept elsewhere.
The bundle holds private household data: it never goes into git (this repository is public).
This command does not start the planner; /meals does that. Standard library only.
"""

import argparse
import html.parser
import json
import os
import re
import sys
import time
from datetime import date

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from agents.meals import dashboard, plan as plan_module, prices, recipes, runner, stores, storeweb, typical  # noqa: E402
from tools import meals_policy  # noqa: E402

VERSION = 1
MAX_BUNDLE = 5 * 1000 * 1000
# Only these travel. Photos are fetched again; run files, locks and logs belong to one container.
KEPT = ("request.json", "preferences.json", "stores.json", "price_log.txt", "liked.json", "to_try.json",
        "shopping.json", "reprice.json", "plan.json", "observed_prices.txt")


def kept_name(name):
    return name in KEPT or bool(plan_module.RECIPE_FILE.match(name))


def pack(project):
    """{"version", "files": {name: text}} of what is in state/meals/."""
    folder = os.path.join(project, dashboard.DIR)
    files = {}
    with runner.state_lock(project):
        for name in sorted(os.listdir(folder)):
            path = os.path.join(folder, name)
            if kept_name(name) and os.path.isfile(path) and not os.path.islink(path):
                with open(path, encoding="utf-8") as handle:
                    files[name] = handle.read()
    return {"version": VERSION, "files": files}


def unpack(project, bundle):
    """Write a bundle's files to state/meals/. Nothing is written when any part of it is wrong."""
    files = bundle.get("files") if isinstance(bundle, dict) else None
    if not isinstance(files, dict) or bundle.get("version") != VERSION:
        raise ValueError("this is not a meal planner bundle")
    for name, text in files.items():
        if not kept_name(name) or not isinstance(text, str):
            raise ValueError("the bundle holds a file that is not the meal planner's: %r" % name)
    with runner.state_lock(project):
        for name, text in files.items():
            dashboard.write_bytes(project, os.path.join(dashboard.DIR, name), text.encode("utf-8"))
    return sorted(files)


def typical_table():
    """typical.py's prices for the phone page, which prices the groceries added by hand."""
    sections = {"Fruit and vegetables": "Frukt & grönt", "Dairy and eggs": "Mejeri & ägg", "Pantry": "Skafferi"}
    cat, rows = "Övrigt", []
    for line in typical.TABLE.splitlines():
        line = line.strip()
        if line.startswith("#"):
            cat = sections.get(line.lstrip("# "), "Övrigt")
        elif line:
            names, unit, price, usual, *extra = [part.strip() for part in line.split("|")]
            words = [name.strip() for name in names.split(",") if name.strip()]
            found = cat
            if words[0] in ("bröd", "fralla", "tortilla", "pitabröd", "hamburgerbröd", "knäckebröd", "naan"):
                found = "Bröd"
            elif words[0] in ("salt", "peppar", "sojasås", "ketchup", "senap", "majonnäs", "pesto"):
                found = "Kryddor & såser"
            elif words[0] in ("kyckling", "kycklinglår", "kycklingfärs", "kalkon", "kalkonbacon"):
                found = "Fågel"
            elif words[0] in ("rökt lax", "lax", "torsk", "sej", "pollock", "fiskpinnar", "fisk", "räkor", "tonfisk",
                              "makrill", "sill"):
                found = "Fisk & skaldjur"
            rows.append({"names": words, "unit": unit, "price": float(price), "usual": float(usual),
                         "extra": float(extra[0]) if extra and extra[0] else None, "cat": found})
    meat = ["köttfärs", "köttbullar", "hamburgare", "korv", "bacon", "skinka", "fläskfilé", "biff", "lammfärs"]
    for name, price in zip(meat, (130, 110, 120, 90, 160, 140, 130, 250, 190)):
        rows.append({"names": [name], "unit": "kg", "price": float(price), "usual": 0.5, "extra": None,
                     "cat": "Kött & chark"})
    return {"rows": rows, "generic": typical.GENERIC_OTHER}


SHELF_CHAINS = ("Willys", "Hemköp")  # the chains whose websites list shelf prices that may be read
CHUNK = 150 * 1000  # bytes of products in one of the page's documents, which hold 256 KiB each


def shelf_documents(chain, listed, fetched):
    """The shelf prices for the page: app/shelf with the matching rules, and shelf/<n> with the products,
    each one line "name|maker|kr|st or kg|size"."""
    chunks, size = [[]], 0
    for category, products in listed.items():
        lines = ["|".join(str(value).replace("|", "/") for value in
                          (p["name"], p["maker"], p["sek"], p["unit"], p["size"])) for p in products]
        length = len(json.dumps([category, lines], ensure_ascii=False).encode("utf-8"))
        if size + length > CHUNK and chunks[-1]:
            chunks.append([])
            size = 0
        chunks[-1].append({"c": category, "p": lines})
        size += length
    docs = {"app/shelf": dict(storeweb.matching_rules(), chain=chain, fetched=fetched, parts=len(chunks))}
    docs.update({"shelf/%d" % n: {"fetched": fetched, "categories": chunk} for n, chunk in enumerate(chunks)})
    return docs


def weekly(project, settings, folder, get=recipes.fetch, wait=time.sleep, today=None, clock=time.time):
    """The documents the phone page needs from a session: this week's offers at the picked stores, the list of
    stores and the typical prices. settings is the page's app/settings document (or None before it is saved).

    Returns (manifest, problems). A store that could not be read is left out, so the page says so.
    """
    problems = []
    if not stores.load(project)["stores"]:
        _, problems = stores.refresh(project, prices.DEFAULT_AREA, get=get, wait=wait)
    known = {store["url"]: store for store in stores.load(project)["stores"]}
    docs = {"app/typical": typical_table()}
    if known:
        docs["app/shops"] = {"names": [store["name"] for store in stores.load(project)["stores"]]}
    wanted = settings.get("shops") if isinstance(settings, dict) else None
    found = {}
    for number, name in enumerate(wanted if isinstance(wanted, list) else []):
        store = next((store for store in known.values() if store["name"] == name), None)
        if store is None:
            problems.append("%s: not a store on the list" % str(name)[:80])
            continue
        if number:
            wait(2)
        try:
            found[store["name"]] = read_offers(project, store, get)[1]
        except recipes.Refused as error:
            problems.append("%s: %s" % (store["name"], error))
    docs["app/offers"] = {"fetched": (today or date.today()).isoformat(), "stores": found}
    chain = next((chain for chain in SHELF_CHAINS
                  if any(str(name).startswith(chain) for name in (wanted if isinstance(wanted, list) else []))), None)
    if chain:
        listed, trouble = storeweb.catalogue(project, chain, get=get, sleep=wait, clock=clock)
        problems += trouble[:3]
        total = len(storeweb.all_categories())
        if len(listed) >= 0.9 * total:
            docs.update(shelf_documents(chain, listed, docs["app/offers"]["fetched"]))
        else:
            problems.append("%s: %d of %d categories read, so the earlier shelf prices stay" % (chain, len(listed), total))
    os.makedirs(folder, exist_ok=True)
    manifest = []
    for path, document in docs.items():
        name = os.path.abspath(os.path.join(folder, path.replace("/", "-") + ".json"))
        with open(name, "w", encoding="utf-8") as out:
            json.dump(document, out, ensure_ascii=False)
        manifest.append({"path": path, "file_path": name})
    with open(os.path.join(folder, "manifest.json"), "w", encoding="utf-8") as out:
        json.dump(manifest, out, ensure_ascii=False)
    return manifest, problems


def read_bundle(path, parts=None):
    """A bundle file, or one put together from the page's bundle documents as db_list saves them: one JSON
    object per line, {"id": "000", "data": {"text": ...}}. parts is app/bundle's count: a shorter list left over
    documents from a longer bundle behind, which are not read."""
    with open(path, encoding="utf-8") as handle:
        text = handle.read(2 * MAX_BUNDLE + 1)
    if len(text) > 2 * MAX_BUNDLE:
        raise ValueError("the file is too large")
    first = json.loads(text.split("\n", 1)[0])
    if "files" in first:
        return json.loads(text)
    rows = sorted((json.loads(line) for line in text.splitlines() if line.strip()), key=lambda row: row["id"])
    if parts is not None:
        if len(rows) < parts:
            raise ValueError("only %d of %d bundle documents are in the file" % (len(rows), parts))
        rows = rows[:parts]
    return json.loads("".join(row["data"]["text"] for row in rows))


class PageText(html.parser.HTMLParser):
    """The words a page shows, one piece per line: no scripts, styles or markup."""

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.lines, self._hidden = [], 0

    def handle_starttag(self, tag, attrs):
        self._hidden += tag in ("script", "style", "svg")

    def handle_endtag(self, tag):
        self._hidden -= tag in ("script", "style", "svg") and self._hidden > 0

    def handle_data(self, data):
        text = " ".join(data.split())
        if text and not self._hidden:
            self.lines.append(text)


# The offers are not in the page's visible text: the page builds them from data in its scripts.
FLIGHT = re.compile(r'self\.__next_f\.push\(\[1,("(?:[^"\\]|\\.)*")\]\)')
OFFER_FIELDS = ("title", "subtitle", "volume", "priceLabel", "comprice", "condition", "validFrom", "validTo")


def offers_in(page):
    """One line per offer in a store page's data: its fields in OFFER_FIELDS order, separated by " | "."""
    chunks = []
    for text in FLIGHT.findall(page):
        try:
            chunks.append(json.loads(text))
        except ValueError:
            continue
    data, found, decoder = "".join(chunks), {}, json.JSONDecoder()
    for start in re.finditer(r'\{"id":', data):
        try:
            entry = decoder.raw_decode(data, start.start())[0]
        except ValueError:
            continue
        if not isinstance(entry, dict) or "offerKey" not in entry:
            continue
        values = [entry.get(key) for key in OFFER_FIELDS]
        line = " | ".join(" ".join(str(v).split())[:120] for v in values
                          if isinstance(v, (str, int, float)) and v not in ("", "$undefined"))  # the page's "no value"
        found[str(entry["offerKey"])] = line
    return list(found.values())


def read_offers(project, store, get=recipes.fetch):
    """(the page's words, its offers) of one store's page. Only pages the planner may open are read."""
    def rules(url):
        return meals_policy.check("WebFetch", {"url": url}, project, "meal-planner")

    data = get(store["url"], "text/html", recipes.MAX_PAGE, page_rules=rules, truncate=True)[0]
    source = data.decode("utf-8", "replace")
    page = PageText()
    page.feed(source)
    return page.lines, offers_in(source)


def save_offers(project, get=recipes.fetch, wait=time.sleep):
    """Save each picked store's page as text. Returns [(store name, file name or None, problem or "")]."""
    request_saved = dashboard.read_json(project, dashboard.DIR + "/request.json", None)
    picked = dashboard.area_settings(request_saved, dashboard.load_prefs(project))["stores"]
    out = []
    for number, store in enumerate(picked, 1):
        if number > 1:
            wait(2)
        try:
            lines, offers = read_offers(project, store, get)
        except recipes.Refused as error:
            out.append((store["name"], None, str(error)))
            continue
        lines += ["", "OFFERS (%s): %d" % (" | ".join(OFFER_FIELDS), len(offers))] + offers
        name = "offers-%d.txt" % number
        text = "%s | %s | %s\n%s\n" % (store["chain"], store["name"], store["url"], "\n".join(lines))
        dashboard.write_bytes(project, os.path.join(dashboard.DIR, name), text.encode("utf-8"))
        out.append((store["name"], "%s, %d offers" % (name, len(offers)), ""))
    return out


def store_addresses(wanted, known):
    """The addresses of the stores named in wanted. Each name must match exactly one known store."""
    out = []
    for name in wanted:
        text = str(name).strip().lower()
        found = [url for url, store in known.items() if store["name"].lower() == text]
        if not found:
            found = [url for url, store in known.items() if text and text in store["name"].lower()]
        if len(found) != 1:
            raise ValueError("%r matches %d stores; see python3 agents/meals/stores.py --show" % (name, len(found)))
        out.append(found[0])
    return out


def request(project, form, today, now=None):
    """Save the form as this week's request. What the form leaves out comes from the saved preferences.

    "shops" may name the stores (["Willys Elisedal", ...]) in place of their addresses in "store_pages".
    """
    if not isinstance(form, dict):
        raise ValueError("the form must be a JSON object")
    form = dict(form)
    prefs = dashboard.load_prefs(project)
    for key in ("budget_sek", "max_stores", "min_saving", "matlador", "max_cook_min", "household_notes"):
        form.setdefault(key, prefs[key])
    if "shops" in form:
        shops = form.pop("shops")
        if not isinstance(shops, list):
            raise ValueError("shops must be a list of store names")
        form["store_pages"] = store_addresses(shops, dashboard.known_stores(project, prefs))
    form.setdefault("store_pages", [store["url"] for store in prefs["store_pages"]])
    with runner.state_lock(project):
        return dashboard.save_request(project, form, "request", today, now)


def load_input(path):
    if path == "-":
        text = sys.stdin.read(MAX_BUNDLE + 1)
    else:
        with open(path, encoding="utf-8") as handle:
            text = handle.read(MAX_BUNDLE + 1)
    if len(text) > MAX_BUNDLE:
        raise ValueError("the file is too large")
    return json.loads(text)


def main():
    parser = argparse.ArgumentParser(description="The Meal Planner in a cloud session")
    parser.add_argument("command", choices=("request", "pack", "unpack", "weekly", "offers"))
    parser.add_argument("file", nargs="?", help="the form, bundle or settings (JSON)")
    parser.add_argument("out", nargs="?", help="weekly: the folder to write to")
    parser.add_argument("--project", default=ROOT, help=argparse.SUPPRESS)
    args = parser.parse_args()
    if args.file is None and args.command != "offers":
        parser.error("%s needs a file" % args.command)
    os.makedirs(os.path.join(args.project, dashboard.DIR), exist_ok=True)
    try:
        if args.command == "request":
            if not stores.load(args.project)["stores"] and not dashboard.load_prefs(args.project)["store_pages"]:
                raise ValueError("no stores known yet; run python3 agents/meals/stores.py --refresh first")
            saved = request(args.project, load_input(args.file), date.today())
            for warning in saved["warnings"]:
                print("note: " + warning)
            print("requested %s (week of %s)" % (saved["request"]["id"], saved["request"]["week_of"]))
        elif args.command == "pack":
            bundle = pack(args.project)
            handle = os.open(args.file, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
            with os.fdopen(handle, "w", encoding="utf-8") as out:
                json.dump(bundle, out, ensure_ascii=False)
            print("packed %d files" % len(bundle["files"]))
        elif args.command == "offers":
            for store, saved, problem in save_offers(args.project):
                print("%s: %s" % (store, saved or problem))
        elif args.command == "weekly":
            if not args.out:
                raise ValueError("weekly needs a folder to write to")
            manifest, problems = weekly(args.project, load_input(args.file), args.out)
            for problem in problems:
                print("could not read " + problem)
            print("wrote " + ", ".join(entry["path"] for entry in manifest))
        else:
            print("unpacked " + ", ".join(unpack(args.project, read_bundle(args.file, args.parts))))
    except (OSError, ValueError, KeyError, TypeError) as error:
        sys.exit("could not %s: %s" % (args.command, error))
    return 0


if __name__ == "__main__":
    sys.exit(main())
