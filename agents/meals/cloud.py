#!/usr/bin/env python3
"""The Meal Planner in a Claude Code cloud session, where nobody can open the local dashboard.

  request FORM.json   save this week's request, as Request plan does (FORM may be - for stdin)
  pack BUNDLE.json    gather the household's state in one file, to keep outside the container
  unpack BUNDLE.json  put a kept bundle back in state/meals/ before planning

A cloud container is thrown away, so the price log, the saved recipes and the plan must be kept elsewhere.
The bundle holds private household data: it never goes into git (this repository is public).
This command does not start the planner; /meals does that. Standard library only.
"""

import argparse
import json
import os
import sys
from datetime import date

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from agents.meals import dashboard, plan as plan_module, runner, stores  # noqa: E402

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
    parser.add_argument("command", choices=("request", "pack", "unpack"))
    parser.add_argument("file", help="the form or bundle (JSON)")
    parser.add_argument("--project", default=ROOT, help=argparse.SUPPRESS)
    args = parser.parse_args()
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
        else:
            print("unpacked " + ", ".join(unpack(args.project, load_input(args.file))))
    except (OSError, ValueError) as error:
        sys.exit("could not %s: %s" % (args.command, error))
    return 0


if __name__ == "__main__":
    sys.exit(main())
