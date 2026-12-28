#!/usr/bin/env python3
"""The Meal Planner in a Claude Code cloud session, where nobody can open the local dashboard.

  request FORM.json   save this week's request, as Request plan does (FORM may be - for stdin)
  pack BUNDLE.json    gather the household's state in one file, to keep outside the container
  unpack BUNDLE.json  put a kept bundle back in state/meals/ before planning
                      (BUNDLE may be the file db_list saves for the page's "bundle" collection)
  export FOLDER       write the documents of the phone page (phone.html): one JSON file each, and
                      manifest.json saying which database path each file goes to
  offers              save the text of the picked stores' Matpriskollen pages to state/meals/offers-<n>.txt,
                      for a session where the planner's own web tool cannot reach them

A cloud container is thrown away, so the price log, the saved recipes and the plan must be kept elsewhere.
The bundle holds private household data: it never goes into git (this repository is public).
This command does not start the planner; /meals does that. Standard library only.
"""

import argparse
import copy
import html.parser
import itertools
import json
import os
import re
import sys
import time
from datetime import date, datetime, timezone

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from agents.meals import choices, dashboard, plan as plan_module, recipes, runner, shopping, stores  # noqa: E402
from tools import meals_policy  # noqa: E402

VERSION = 1
MAX_BUNDLE = 5 * 1000 * 1000
CHUNK = 50 * 1000        # characters of the bundle in one database document (the limit is 256 KiB)
MAX_DOC = 200 * 1000     # bytes of one document
MAX_CHOICES = 3 ** 6     # combinations of dinners the list is worked out for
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


def lists_for_choices(project, plan, request, prefs, state):
    """The shopping list for every way of picking the dinners, so the page only has to look one up.

    {"items": {row id: {item, aisle, unsure, reason}}, "lists": {"r1,r5,r7": [[row id, qty, sek, store]]}}
    """
    meals = choices.cook_meals(plan)
    options = [plan_module.options_of(meal) for meal in meals]
    count = 1
    for found in options:
        count *= max(len(found), 1)
    if count > MAX_CHOICES:
        raise ValueError("too many dinner combinations (%d) for the phone page" % count)
    items, lists = {}, {}
    for combo in itertools.product(*options):
        trial = copy.deepcopy(state)
        trial.update(choices={meal["id"]: ident for meal, ident in zip(meals, combo)}, removed=[], checked=[],
                     resolved={})
        shopping.sync(trial, plan)
        rows = []
        for row in dashboard.compute(project, plan, request, prefs, trial)["shopping"]["rows"]:
            if row["state"] not in ("buy", "unsure"):
                continue
            items[row["id"]] = {"item": row["item"], "aisle": row["aisle"], "unsure": row["state"] == "unsure",
                                "reason": row["reason"]}
            rows.append([row["id"], row["qty"], row["sek"], row["store"]])
        lists[",".join(combo)] = rows
    return {"items": items, "lists": lists}


def documents(project, photos=None):
    """{database path: document} for the phone page. photos is {photo file name: its address on the page}."""
    photos = photos or {}
    docs = {}
    names = [store["name"] for store in stores.load(project)["stores"]]
    if names:
        docs["app/shops"] = {"names": names}
    with runner.state_lock(project):
        request, prefs, plan, (errors, _), state = dashboard.current(project)
    if plan is not None:
        if state is None:
            raise ValueError("plan.json has problems; run python3 agents/meals/plan.py --check")
        found = lists_for_choices(project, plan, request, prefs, state)
        budget = (request or {}).get("budget_sek") or plan.get("budget_sek")
        docs["app/plan"] = {
            "plan_id": plan.get("plan_id"), "week_of": plan.get("week_of"), "budget_sek": budget,
            "made_at": datetime.now(timezone.utc).isoformat(),
            "meals_text": plan_module.count_text(plan_module.meal_count(plan)),
            "meals": [{"id": meal["id"], "options": plan_module.options_of(meal),
                       "portions_packed": meal.get("portions_packed"), "notes": meal.get("notes", "")}
                      for meal in choices.cook_meals(plan)],
            "other_meals": plan.get("other_meals", []), "logistics": plan.get("logistics", {}),
            "problems": errors, "items": found["items"]}
        images = recipes.images_for_plan(project, plan)
        for ident, recipe in plan_module.recipes_by_id(plan).items():
            image = images.get(ident) or {}
            docs["recipes/" + ident] = dict(
                {key: recipe.get(key) for key in ("name", "why", "serves", "time_min", "ingredients", "steps",
                                                  "baby", "toddler", "matlada", "source_name", "source_url")},
                plan_id=plan.get("plan_id"), photo=photos.get(image.get("file"), ""))
        # Split the lists so that no document passes the database's limit.
        part, size = {}, 0
        parts = [part]
        for key, rows in found["lists"].items():
            length = len(json.dumps({key: rows}, ensure_ascii=False).encode("utf-8"))
            if part and size + length > MAX_DOC:
                part, size = {}, 0
                parts.append(part)
            part[key] = rows
            size += length
        for number, lists in enumerate(parts):
            docs["lists/%d" % number] = {"plan_id": plan.get("plan_id"), "lists": lists}
    text = json.dumps(pack(project), ensure_ascii=False)
    for number, start in enumerate(range(0, len(text), CHUNK)):
        docs["bundle/%03d" % number] = {"text": text[start:start + CHUNK]}
    docs["app/bundle"] = {"parts": (len(text) + CHUNK - 1) // CHUNK}
    return docs


def export(project, folder, photos=None):
    """Write the documents to folder, and manifest.json: [{"path", "file_path"}]."""
    os.makedirs(folder, exist_ok=True)
    manifest = []
    for path, document in documents(project, photos).items():
        name = os.path.abspath(os.path.join(folder, path.replace("/", "-") + ".json"))
        handle = os.open(name, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(handle, "w", encoding="utf-8") as out:
            json.dump(document, out, ensure_ascii=False)
        manifest.append({"path": path, "file_path": name})
    with open(os.path.join(folder, "manifest.json"), "w", encoding="utf-8") as out:
        json.dump(manifest, out, indent=1)
    return manifest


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
        line = " | ".join(" ".join(str(v).split())[:120] for v in values if isinstance(v, (str, int, float)) and v != "")
        found[str(entry["offerKey"])] = line
    return list(found.values())


def save_offers(project, get=recipes.fetch, wait=time.sleep):
    """Save each picked store's page as text. Returns [(store name, file name or None, problem or "")].

    Only the pages the planner itself may open are read (tools/meals_policy.py).
    """
    request_saved = dashboard.read_json(project, dashboard.DIR + "/request.json", None)
    picked = dashboard.area_settings(request_saved, dashboard.load_prefs(project))["stores"]

    def rules(url):
        return meals_policy.check("WebFetch", {"url": url}, project, "meal-planner")

    out = []
    for number, store in enumerate(picked, 1):
        if number > 1:
            wait(2)
        try:
            data = get(store["url"], "text/html", recipes.MAX_PAGE, page_rules=rules, truncate=True)[0]
        except recipes.Refused as error:
            out.append((store["name"], None, str(error)))
            continue
        source = data.decode("utf-8", "replace")
        page = PageText()
        page.feed(source)
        offers = offers_in(source)
        page.lines += ["", "OFFERS (%s): %d" % (" | ".join(OFFER_FIELDS), len(offers))] + offers
        name = "offers-%d.txt" % number
        text = "%s | %s | %s\n%s\n" % (store["chain"], store["name"], store["url"], "\n".join(page.lines))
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
    parser.add_argument("command", choices=("request", "pack", "unpack", "export", "offers"))
    parser.add_argument("file", nargs="?", help="the form or bundle (JSON), or the folder to export to")
    parser.add_argument("--photos", help="JSON file {photo file name: its address on the phone page}")
    parser.add_argument("--parts", type=int, help="unpack: how many bundle documents there are (app/bundle)")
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
        elif args.command == "export":
            photos = load_input(args.photos) if args.photos else None
            print("wrote %d documents" % len(export(args.project, args.file, photos)))
        else:
            print("unpacked " + ", ".join(unpack(args.project, read_bundle(args.file, args.parts))))
    except (OSError, ValueError, KeyError, TypeError) as error:
        sys.exit("could not %s: %s" % (args.command, error))
    return 0


if __name__ == "__main__":
    sys.exit(main())
