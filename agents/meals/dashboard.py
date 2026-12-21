#!/usr/bin/env python3
"""The Meal Planner dashboard: ask for a plan, read it, and edit the shopping list.

  --serve      show the page on this computer: http://localhost:8766
  --export     build the shopping list from the latest plan and write digests/meals-<week>.md
  --status     print one JSON line saying where the request and the plan stand
  --unpriced   print the shopping items that still need a real price (none yet, or only the rough one);
               with --all, every item on the list, to price it all again
  --area       print the city and the pages of the stores the planner reads offers from, as one JSON line
  --webprices  look up a store website's price for every item that has none (see storeweb.py)

The page reads state/meals/ (request, plan, shopping list, recipe photos, price log). The plan,
the recipes and the prices come from other people's material, so the page draws all text with
textContent and loads nothing from the network: recipe photos are fetched beforehand by
agents/meals/recipes.py and shown from state/meals/recipe_images/. Only this computer can reach
the server. "Request plan" saves the request and starts the planner (runner.py).

Standard library only.
"""

import argparse
import json
import os
import sys
import threading
import traceback
from datetime import date, datetime, timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlsplit

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from agents.meals import choices as choices_module  # noqa: E402
from agents.meals import plan as plan_module  # noqa: E402
from agents.meals import prices, recipes, runner, saved, shopping, storeweb, stores as stores_module  # noqa: E402

PORT = 8766
DIR = "state/meals"
MAX_JSON = 120 * 1000
CHIPS = ["Extra cheap week", "Quick meals only", "More fish", "More vegetarian", "Kid finger foods",
         "Use up the freezer", "Comfort food", "Holiday week (jul/nyår)"]
# The adult meals of a week: breakfast, lunch and dinner for two adults. Changed for one week on the request
# (a meal out, guests); it is not remembered, so every new week starts at 42.
DEFAULT_MEALS = 42
DEFAULT_PREFS = {"stores": ["ICA", "Willys", "Coop", "Hemköp"], "max_stores": 2, "min_saving": 25,
                 "matlador": 10, "max_cook_min": 40, "household_notes": "", "budget_sek": None,
                 "area": prices.DEFAULT_AREA, "store_pages": [], "dinner_options": 3}


# --- Files ---------------------------------------------------------------------------


def read_json(project, path, default=None):
    try:
        with open(os.path.join(project, path), encoding="utf-8") as handle:
            return json.load(handle)
    except (OSError, ValueError):
        return default


def write_bytes(project, path, data):
    full = os.path.join(project, path)
    os.makedirs(os.path.dirname(full), exist_ok=True)
    with open(full + ".tmp", "wb") as handle:
        handle.write(data)
    os.replace(full + ".tmp", full)


def write_json(project, path, data):
    write_bytes(project, path, json.dumps(data, ensure_ascii=False, indent=1).encode("utf-8"))


def next_monday(today):
    return today + timedelta(days=(7 - today.weekday()) % 7)


# --- The request -----------------------------------------------------------------------


def load_prefs(project):
    prefs = dict(DEFAULT_PREFS)
    saved = read_json(project, DIR + "/preferences.json", {})
    if isinstance(saved, dict):
        prefs.update({key: value for key, value in saved.items() if key in DEFAULT_PREFS})
    if not isinstance(prefs["area"], str) or not prices.area_slug(prefs["area"]):
        prefs["area"] = DEFAULT_PREFS["area"]
    prefs["store_pages"] = picked_stores(prefs["store_pages"])
    if isinstance(prefs["dinner_options"], bool) or prefs["dinner_options"] not in (1, 2, 3):
        prefs["dinner_options"] = DEFAULT_PREFS["dinner_options"]
    return prefs


def picked_stores(value):
    """The stores picked on the dashboard, as saved: only the well-formed ones."""
    found = [stores_module.clean_store(entry) for entry in value] if isinstance(value, list) else []
    return stores_module.ordered([store for store in found if store])[:stores_module.MAX_PICKED]


def chains_of(store_pages):
    return [chain for chain in prices.STORES if any(store["chain"] == chain for store in store_pages)]


def known_stores(project, prefs):
    """{address: store} of every store the form may pick: the saved list and the ones picked before."""
    return {store["url"]: store for store in stores_module.load(project)["stores"] + prefs["store_pages"]}


def whole(value, low, high, label):
    try:
        number = float(str(value).replace(",", "."))
    except ValueError:
        raise ValueError("%s must be a number" % label)
    if isinstance(value, bool) or number != number or not low <= number <= high:
        raise ValueError("%s must be between %s and %s" % (label, low, high))
    return int(round(number))


def text_field(form, key, limit):
    value = form.get(key, "")
    if not isinstance(value, str) or len(value) > limit:
        raise ValueError("%s must be text of up to %d characters" % (key.replace("_", " "), limit))
    return value.strip()


def clean_settings(form):
    """The store settings of a request or of the shopping page."""
    stores = form.get("stores")
    if not isinstance(stores, list) or not stores or any(store not in prices.STORES for store in stores):
        raise ValueError("choose at least one store (ICA, Willys, Coop, Hemköp or Lidl)")
    return {"stores": [store for store in prices.STORES if store in stores],
            "max_stores": whole(form.get("max_stores", 2), 1, 5, "max stores"),
            "min_saving": whole(form.get("min_saving", 25), 0, 500, "the saving an extra store must give")}


def normalize_request(form, prefs, today, action, now=None, known=None, to_try=()):
    """The saved request for a form from the page. Raises ValueError with what to fix.

    known is {address: store} of the stores that may be picked, to_try the saved recipes to test (saved.py).
    """
    if not isinstance(form, dict):
        raise ValueError("the form is missing")
    try:
        week = date.fromisoformat(str(form.get("week_of") or ""))
    except ValueError:
        week = next_monday(today)
    budget = form.get("budget_sek")
    budget = None if budget in (None, "") else whole(budget, 100, 20000, "the budget")
    if action == "request" and budget is None:
        raise ValueError("enter this week's budget in SEK")
    tags = form.get("tags", [])
    if not isinstance(tags, list) or any(tag not in CHIPS for tag in tags):
        raise ValueError("unknown preference chip")
    known = known or {}
    addresses = form.get("store_pages", [])
    if not isinstance(addresses, list) or any(address not in known for address in addresses):
        raise ValueError("pick the stores from the list")
    if len(addresses) > stores_module.MAX_PICKED:
        raise ValueError("pick at most %d stores" % stores_module.MAX_PICKED)
    store_pages = stores_module.ordered([known[address] for address in addresses])
    if action == "request" and not store_pages:
        raise ValueError("pick the stores you shop at")
    wanted = form.get("try", [])
    by_key = {entry["key"]: entry for entry in to_try}
    if not isinstance(wanted, list) or any(key not in by_key for key in wanted):
        raise ValueError("that recipe is no longer saved to try; reload the page")
    settings = clean_settings({"stores": chains_of(store_pages) or prefs["stores"],
                               "max_stores": form.get("max_stores"), "min_saving": form.get("min_saving")})
    stamp = (now or datetime.now()).replace(microsecond=0)
    request = {
        "id": "req-" + stamp.strftime("%Y%m%d-%H%M%S") if action == "request" else None,
        "status": "requested" if action == "request" else "draft",
        "saved_at": stamp.isoformat(), "requested_at": stamp.isoformat() if action == "request" else None,
        "week_of": week.isoformat(), "budget_sek": budget,
        "meals": whole(form.get("meals", DEFAULT_MEALS), 1, 100, "the number of meals"),
        "matlador": whole(form.get("matlador", prefs["matlador"]), 0, 40, "matlådor"),
        "max_cook_min": whole(form.get("max_cook_min", prefs["max_cook_min"]), 10, 180, "cooking time"),
        "tags": tags, "prefs_text": text_field(form, "prefs_text", 2000),
        "at_home_text": text_field(form, "at_home_text", 8000),
        "household_notes": text_field(form, "household_notes", 2000),
        "deals_text": text_field(form, "deals_text", 20000),
        "new_dishes": form.get("new_dishes") is True, "snacks": form.get("snacks") is True,
        "area": prefs["area"], "store_pages": store_pages,
        "dinner_options": whole(form.get("dinner_options", prefs["dinner_options"]), 1, 3, "the dinners to choose from"),
        "try_recipes": [by_key[key] for key in dict.fromkeys(wanted)],
    }
    request.update(settings)
    return request


def at_home_lines(request):
    """How many groceries the request lists as at home (one per line)."""
    return sum(1 for line in str((request or {}).get("at_home_text") or "").splitlines() if line.strip())


def request_warnings(request):
    warnings = []
    if not at_home_lines(request):
        warnings.append("No groceries typed in: the plan will assume nothing is at home except the pantry staples.")
    if request["budget_sek"] is None:
        warnings.append("No budget yet.")
    return warnings


def save_request(project, form, action, today, now=None):
    """Save the form as a draft or as a request for the planner. Returns what the page needs.

    Starting the planner is the caller's job (start_planner), so that saving never depends on it.
    """
    if action not in ("save", "request"):
        raise ValueError("unknown action")
    now = now or datetime.now()
    if action == "request" and runner.status(project)["state"] == "running":
        raise ValueError("a plan is being made already; wait for it, or press Stop first")
    prefs = load_prefs(project)
    request = normalize_request(form, prefs, today, "request" if action == "request" else "draft", now,
                                known_stores(project, prefs), saved.load(project)["to_try"])
    added = 0
    if action == "request" and request["deals_text"]:
        entries, _ = prices.parse_price_log(request["deals_text"])
        added = prices.append_new(project, entries)[0]
    write_json(project, DIR + "/request.json", request)
    kept = {key: request[key] for key in ("stores", "max_stores", "min_saving", "matlador", "max_cook_min",
                                          "household_notes", "budget_sek", "area", "store_pages", "dinner_options")}
    write_json(project, DIR + "/preferences.json", dict(prefs, **kept))
    return {"request": request, "warnings": request_warnings(request), "prices_added": added}


def start_planner(project, request, starter=runner.start):
    """Start the planner for a saved request. A failure is reported, not raised: /meals still works."""
    try:
        starter(project, request["id"])
    except (ValueError, OSError) as error:
        return {"started": False, "message": str(error)}
    return {"started": True}


# --- The plan and the shopping list ----------------------------------------------------------


def shop_settings(request, prefs):
    source = request if isinstance(request, dict) and request.get("stores") else prefs
    return {key: source.get(key, prefs[key]) for key in ("stores", "max_stores", "min_saving")}


def area_settings(request, prefs):
    """Where the planner reads prices: the city and the pages of the stores picked on the dashboard. A request
    made before stores could be picked uses the saved picks."""
    picks = picked_stores((request or {}).get("store_pages")) if isinstance(request, dict) else []
    area = (request or {}).get("area") if isinstance(request, dict) else None
    return {"area": area if isinstance(area, str) and prices.area_slug(area) else prefs["area"],
            "stores": picks or prefs["store_pages"]}


def ensure_shopping(project, plan):
    """The live shopping list, started from the plan when a new plan has arrived."""
    if not isinstance(plan, dict) or not isinstance(plan.get("shopping"), list):
        return None
    state = read_json(project, DIR + "/shopping.json", None)
    changed = False
    if not isinstance(state, dict) or state.get("plan_id") != plan.get("plan_id"):
        state, changed = shopping.seed(plan, state if isinstance(state, dict) else None), True
    else:
        if not isinstance(state.get("choices"), dict):
            state["choices"], changed = {}, True
        if shopping.sync(state, plan):  # a list from before the dinners could be chosen, or a plan that was changed
            changed = True
    path = os.path.join(project, DIR, "reprice.json")
    try:
        stamp = os.path.getmtime(path)
    except OSError:
        stamp = 0
    if stamp > state.get("reprice_at", 0):
        found = read_json(project, DIR + "/reprice.json", None)
        ids = {item["id"] for item in state["items"]}
        if found is not None and not plan_module.validate_reprice(found, ids):
            shopping.merge_reprice(state, found)
        state["reprice_at"], changed = stamp, True
    if changed:
        write_json(project, DIR + "/shopping.json", state)
    return state


def with_reprice_notes(project, plan):
    """The plan with the price notes a later reprice run wrote.

    When /meals reprice reads every price again (from the stores of the household's area) it also writes
    the plan's store strategy, price flags, notes and blocked sources afresh, under "_summary" in
    reprice.json. They replace the old ones for as long as reprice.json is newer than plan.json.
    """
    try:  # the plan on show may be the one put aside while the next is being made
        if os.path.getmtime(os.path.join(project, DIR, "reprice.json")) < os.path.getmtime(
                os.path.join(project, plan_module.shown_folder(project), "plan.json")):
            return plan
    except OSError:
        return plan
    found = read_json(project, DIR + "/reprice.json", None)
    notes = found.get(plan_module.SUMMARY_KEY) if isinstance(found, dict) else None
    if (not isinstance(notes, dict) or plan_module.validate_summary_notes(notes)
            or not isinstance(plan.get("summary"), dict)):
        return plan
    return dict(plan, summary=dict(plan["summary"], **notes))


def current(project):
    """(request, prefs, plan, plan problems, shopping state) as saved."""
    request = read_json(project, DIR + "/request.json", None)
    prefs = load_prefs(project)
    exists = os.path.exists(os.path.join(project, DIR, "plan.json"))
    plan, errors, warnings = plan_module.load_shown_plan(project)  # the last plan while the next is being made
    if exists and plan is None:
        errors = ["plan.json is not valid JSON; run /meals again"]
    elif plan is not None:
        # A plan for an older request is shown as such, not as a mistake.
        answers = isinstance(request, dict) and isinstance(plan, dict) and request.get("id") == plan.get("plan_id")
        try:
            found_errors, found_warnings = plan_module.validate(plan, request if answers else None)
            errors, warnings = errors + found_errors, warnings + found_warnings
        except (TypeError, AttributeError, KeyError) as error:
            errors = ["plan.json could not be checked (%s)" % error]
    state = ensure_shopping(project, plan) if plan is not None and not errors_fatal(errors) else None
    if isinstance(plan, dict) and not errors_fatal(errors):
        plan = with_reprice_notes(project, plan)
    return request, prefs, plan, (errors, warnings), state


def errors_fatal(errors):
    return any(message.endswith(": missing") or message.startswith("plan:") for message in errors)


def compute(project, plan, request, prefs, state):
    budget = (request or {}).get("budget_sek") or (plan or {}).get("budget_sek")
    computed = shopping.compute(state, shop_settings(request, prefs), budget)
    title = "Shopping list, week of %s" % (plan or {}).get("week_of", "")
    return {"shopping": computed, "text": shopping.format_text(computed, title),
            "picked": choices_module.picked(plan, state.get("choices")) if isinstance(plan, dict) else {}}


def status_of(request, plan, run=None):
    if isinstance(request, dict) and request.get("status") == "requested":
        if run and run.get("state") == "running" and run.get("request_id") == request.get("id"):
            return "making"  # plan.json may be there already, but it is not checked and priced yet
        return "ready" if isinstance(plan, dict) and plan.get("plan_id") == request.get("id") else "requested"
    return "draft" if isinstance(request, dict) else "none"


def store_names(request, prefs):
    """{chain: "Willys Elisedal"} of the picked stores, to say where to shop."""
    names = {}
    for store in picked_stores((request or {}).get("store_pages")) or prefs["store_pages"]:
        names.setdefault(store["chain"], []).append(store["name"])
    return {chain: " / ".join(found) for chain, found in names.items()}


def api_state(project, today):
    request, prefs, plan, (errors, warnings), state = current(project)
    run = runner.status(project)
    store_list = stores_module.load(project)
    out = {
        "today": today.isoformat(), "next_monday": next_monday(today).isoformat(),
        "status": status_of(request, plan, run), "run": run, "request": request, "prefs": prefs,
        "stores": prices.STORES, "store_list": store_list, "store_names": store_names(request, prefs),
        "default_meals": DEFAULT_MEALS, "saved": saved.summary(project), "chips": CHIPS,
        "recipe_states": saved.states(project, plan_module.recipes_by_id(plan)),
        "images": recipes.images_for_plan(project, plan),
        "plan": plan, "plan_errors": errors, "plan_warnings": warnings,
        "plan_stale": bool(plan) and isinstance(request, dict) and request.get("status") == "requested"
        and plan.get("plan_id") != request.get("id"),
        "shopping": None, "shopping_text": "", "aisles": plan_module.AISLES, "picked": {}, "meals": None,
    }
    if isinstance(plan, dict) and not errors_fatal(errors):  # how the meals to cook cover the meals that were asked for
        answers = isinstance(request, dict) and request.get("id") == plan.get("plan_id")
        count = plan_module.meal_count(plan, request if answers else None)
        out["meals"] = dict(count, text=plan_module.count_text(count), older=bool(plan.get("from_days")))
    if state is not None:
        found = compute(project, plan, request, prefs, state)
        out["shopping"], out["shopping_text"], out["picked"] = found["shopping"], found["text"], found["picked"]
    return out


def shopping_change(project, body, today):
    """One edit of the shopping list from the page. Returns the recalculated list."""
    request, prefs, plan, _, state = current(project)
    if state is None:
        raise ValueError("there is no plan yet")
    added = None
    if body.get("op") == "settings":
        settings = clean_settings(body)
        write_json(project, DIR + "/preferences.json", dict(prefs, **settings))
        if isinstance(request, dict):
            request.update(settings)
            write_json(project, DIR + "/request.json", request)
        prefs.update(settings)
    else:
        ident = shopping.apply_op(state, body, prices.load_log(project), today)
        added = ident if body.get("op") == "add" else None
        write_json(project, DIR + "/shopping.json", state)
    return dict(compute(project, plan, request, prefs, state), added=added)


def shop_query(project, ident):
    """(project, name, qty, chains) to ask a store's site about an item just added, or None when it has a price."""
    request, prefs, _, _, state = current(project)
    stores = shop_settings(request, prefs)["stores"]
    item = next((item for item in (state or {}).get("items", []) if item["id"] == ident), None)
    if item is None or not storeweb.needs_price(item, stores):
        return None
    return project, item["item"], item.get("qty", ""), stores


def keep_shop_price(project, ident, found):
    """Put the store's price on the item, if it is still there, and return the list."""
    request, prefs, plan, _, state = current(project)
    item = next((item for item in (state or {}).get("items", []) if item["id"] == ident), None)
    if item is None:
        return None
    storeweb.apply(item, found, shop_settings(request, prefs)["stores"])
    write_json(project, DIR + "/shopping.json", state)
    return dict(compute(project, plan, request, prefs, state), added=ident)


def choose_dinner(project, body, today):
    """The household picked a dinner for a meal to cook: save it and return the list, recalculated for it."""
    request, prefs, plan, _, state = current(project)
    if state is None:
        raise ValueError("there is no plan yet")
    shopping.choose(state, plan, body.get("meal"), body.get("recipe_id"))
    write_json(project, DIR + "/shopping.json", state)
    return compute(project, plan, request, prefs, state)


def export(project):
    """Write digests/meals-<week>.md from the plan and the list as it stands."""
    request, prefs, plan, (errors, _), state = current(project)
    if state is None or plan is None:
        raise ValueError("there is no plan yet")
    try:
        found = compute(project, plan, request, prefs, state)
        text = plan_module.to_markdown(plan, found["shopping"], request, found["picked"])
    except (KeyError, TypeError) as error:
        raise ValueError("plan.json has problems (%s); run python3 agents/meals/plan.py --check" % error)
    path = os.path.join("digests", "meals-%s.md" % plan["week_of"])
    write_bytes(project, path, text.encode("utf-8"))
    return path


def status_line(project, today):
    request, prefs, plan, (errors, _), state = current(project)
    run = runner.status(project)
    out = {"status": status_of(request, plan, run), "id": (request or {}).get("id"),
           "week_of": (request or {}).get("week_of"), "budget_sek": (request or {}).get("budget_sek"),
           "meals": (request or {}).get("meals"), "at_home_lines": at_home_lines(request),
           "plan_errors": len(errors), "run": run["state"],
           "picked_stores": [store["name"] for store in area_settings(request, prefs)["stores"]]}
    if state is not None:
        found = compute(project, plan, request, prefs, state)
        computed = found["shopping"]
        meals = choices_module.cook_meals(plan)
        out.update(total=computed["total"], total_tag=computed["total_tag"], stores=computed["stores"],
                   unsure_items=sum(row["state"] == "unsure" for row in computed["rows"]),
                   unsure_total=computed["unsure_total"], unpriced=computed["unpriced"], rough=computed["rough"],
                   meals_to_cook=len(meals), options=max([len(plan_module.options_of(meal)) for meal in meals] or [0]),
                   changed=sum(1 for meal in meals if found["picked"].get(meal["id"]) != meal.get("recipe_id")),
                   meals_planned=plan_module.meal_count(plan)["covered"])
    return out


# --- The server --------------------------------------------------------------------------------


def recipe_change(project, body, today):
    """Save a recipe of the plan as liked or to try, or take one off the list to try."""
    op = body.get("op")
    if op in ("like", "try"):
        plan = plan_module.load_shown_plan(project)[0]
        key = body.get("key")
        if key is not None:  # a recipe saved to try earlier
            found = saved.get(project, key)
            if found is None:
                raise ValueError("that recipe is not saved any more")
        else:
            found = plan_module.recipes_by_id(plan).get(body.get("recipe_id"))
            if found is None:
                raise ValueError("that recipe is not in the plan")
        result = (saved.like if op == "like" else saved.add_to_try)(project, found, today)
    elif op == "untry":
        result = saved.remove_to_try(project, body.get("key"))
    else:
        raise ValueError("unknown change %r" % op)
    plan = plan_module.load_shown_plan(project)[0]
    return {"saved": saved.summary(project), "result": result,
            "recipe_states": saved.states(project, plan_module.recipes_by_id(plan))}


def make_server(project, port, clock=None, starter=runner.start, stopper=runner.stop, lookup=storeweb.lookup,
                store_reader=stores_module.refresh):
    """A server for this computer only: it shows the page and saves what the page sends."""
    lock = threading.Lock()
    clock = clock or datetime.now

    class Handler(BaseHTTPRequestHandler):
        def own_page(self):
            """Guards against other web sites, including ones that point their name at this machine."""
            port = self.server.server_address[1]
            hosts = {"127.0.0.1:%d" % port, "localhost:%d" % port}
            origin = self.headers.get("Origin")
            return self.headers.get("Host") in hosts and (not origin or origin in {"http://" + h for h in hosts})

        def reply(self, status, body=b"", kind="application/json; charset=utf-8", cache="no-store"):
            self.send_response(status)
            self.send_header("Content-Type", kind)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", cache)
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Content-Security-Policy", CSP + "; frame-ancestors 'none'")
            self.end_headers()
            self.wfile.write(body)

        def reply_json(self, status, data):
            self.reply(status, json.dumps(data, ensure_ascii=False).encode("utf-8"))

        def do_GET(self):
            if not self.own_page():
                return self.reply(403)
            path = urlsplit(self.path).path
            today = clock().date()
            if path == "/":
                return self.reply(200, page().encode("utf-8"), "text/html; charset=utf-8")
            if path == "/api/state":
                with lock, runner.state_lock(project):
                    state = api_state(project, today)
                return self.reply_json(200, state)
            if path == "/api/run":  # what the page asks every few seconds while a plan is made: no plan, no list
                run = runner.status(project)
                return self.reply_json(200, {"run": run, "status": status_of(
                    read_json(project, DIR + "/request.json", None), read_json(project, DIR + "/plan.json", None), run)})
            if path.startswith("/recipe-image/"):  # a photo's name is made from its page: it does not change
                found = recipes.read_image(project, path[len("/recipe-image/"):])
                return (self.reply(200, found[0], found[1], cache="private, max-age=86400") if found
                        else self.reply(404))
            if path == "/export.md":
                try:
                    with lock, runner.state_lock(project):
                        text = plan_module.to_markdown(*export_inputs(project))
                except ValueError as error:
                    return self.reply_json(400, {"error": str(error)})
                return self.reply(200, text.encode("utf-8"), "text/markdown; charset=utf-8")
            self.reply(404)

        def do_POST(self):
            kind = self.headers.get("Content-Type")
            path = urlsplit(self.path).path
            routes = ("/api/request", "/api/shopping", "/api/choose", "/api/export", "/api/run", "/api/stores",
                      "/api/recipe")
            # Another site cannot send this content type without a permission we never give.
            if not self.own_page() or path not in routes or kind != "application/json":
                return self.reply(403)
            try:
                size = int(self.headers.get("Content-Length") or 0)
                if not 0 < size <= MAX_JSON:
                    raise ValueError("that is too large to send")
                data = self.rfile.read(size)
                now = clock()
                body = json.loads(data)
                if not isinstance(body, dict):
                    raise ValueError("expected an object")
                if path == "/api/stores":  # reads web pages, so not under the lock
                    area = load_prefs(project)["area"]
                    count, problems = store_reader(project, area)
                    result = {"count": count, "problems": problems, "store_list": stores_module.load(project)}
                    return self.reply_json(200, result)
                with lock, runner.state_lock(project):
                    if path == "/api/request":
                        result = save_request(project, body.get("form"), body.get("action"), now.date(), now)
                        if body.get("action") == "request":
                            result["run"] = start_planner(project, result["request"], starter)
                        result["status"] = api_state(project, now.date())["status"]
                    elif path == "/api/run":
                        request = read_json(project, DIR + "/request.json", None)
                        if body.get("op") == "stop":
                            result = {"stopped": stopper(project)}
                        elif body.get("op") == "start" and isinstance(request, dict) and request.get("id"):
                            result = start_planner(project, request, starter)
                        else:
                            raise ValueError("there is no request to plan; press Request plan")
                    elif path == "/api/recipe":
                        result = recipe_change(project, body, now.date())
                    elif path == "/api/shopping":
                        result = shopping_change(project, body, now.date())
                    elif path == "/api/choose":
                        result = choose_dinner(project, body, now.date())
                    else:
                        result = {"path": export(project)}
                if path == "/api/shopping" and result.get("added"):
                    result = self.with_shop_price(result, now.date())
            except (ValueError, KeyError, TypeError, AttributeError) as error:
                return self.reply_json(400, {"error": str(error).strip("'\"") or "that was not understood"})
            except Exception:
                traceback.print_exc()
                return self.reply_json(500, {"error": "something went wrong; see the dashboard's terminal"})
            self.reply_json(200, result)

        def with_shop_price(self, result, today):
            """The list after looking the added item up at a store's site; the list as it was when that fails."""
            try:
                with lock, runner.state_lock(project):
                    query = shop_query(project, result["added"])
                if query is None:
                    return result
                found = lookup(*query)  # outside the lock: it reads a web page
                if found is None:
                    return result
                with lock, runner.state_lock(project):
                    return keep_shop_price(project, result["added"], found) or result
            except Exception:
                traceback.print_exc()
                return result

        def log_message(self, *args):
            pass

    return ThreadingHTTPServer(("127.0.0.1", port), Handler)


def export_inputs(project):
    request, prefs, plan, _, state = current(project)
    if state is None or plan is None:
        raise ValueError("there is no plan yet")
    found = compute(project, plan, request, prefs, state)
    return plan, found["shopping"], request, found["picked"]


CSP = ("default-src 'none'; img-src 'self'; style-src 'unsafe-inline'; script-src 'unsafe-inline'; "
       "connect-src 'self'; base-uri 'none'; form-action 'none'")


def page():
    """The page itself: agents/meals/page.html, read afresh so a change shows on reload."""
    with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "page.html"), encoding="utf-8") as handle:
        return handle.read()


def main():
    parser = argparse.ArgumentParser(description="Meal Planner dashboard")
    parser.add_argument("--serve", action="store_true", help="show the page on this computer")
    parser.add_argument("--export", action="store_true", help="write digests/meals-<week>.md")
    parser.add_argument("--status", action="store_true", help="print where the request and plan stand")
    parser.add_argument("--unpriced", action="store_true",
                        help="print shopping items without a real price (none, or only a rough one)")
    parser.add_argument("--all", action="store_true",
                        help="with --unpriced: print every item on the list, to price it all again")
    parser.add_argument("--area", action="store_true",
                        help="print the city and the picked stores the offers are read from")
    parser.add_argument("--webprices", action="store_true",
                        help="look up a store website's price for every item without one (10 s between lookups)")
    parser.add_argument("--port", type=int, default=PORT)
    parser.add_argument("--project", default=ROOT, help=argparse.SUPPRESS)
    args = parser.parse_args()
    if args.status:
        with runner.state_lock(args.project):
            line = status_line(args.project, date.today())
        print(json.dumps(line, ensure_ascii=False))
    elif args.area:
        request, prefs = read_json(args.project, DIR + "/request.json", None), load_prefs(args.project)
        print(json.dumps(area_settings(request, prefs), ensure_ascii=False))
    elif args.unpriced:
        with runner.state_lock(args.project):
            request, prefs, plan, _, state = current(args.project)
        if state is not None:
            names = {item["id"]: item for item in state["items"]}
            stores = shop_settings(request, prefs)["stores"]
            for ident in (shopping.all_ids(state) if args.all else shopping.unpriced_ids(state, stores)):
                print("%s | %s | %s" % (ident, names[ident]["item"], names[ident].get("qty", "")))
    elif args.webprices:
        for line in storeweb.fill(args.project):
            print(line)
    elif args.export:
        try:
            with runner.state_lock(args.project):
                written = export(args.project)
            print("wrote " + os.path.join(args.project, written))
        except ValueError as error:
            sys.exit("could not export: %s" % error)
    elif args.serve:
        try:
            server = make_server(args.project, args.port)
        except OSError:
            sys.exit("Port %d is taken. The dashboard may be running already: http://localhost:%d/"
                     % (args.port, args.port))
        print("Meal Planner dashboard: http://localhost:%d/" % server.server_address[1], flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass
    else:
        parser.print_help()


if __name__ == "__main__":
    sys.exit(main())
