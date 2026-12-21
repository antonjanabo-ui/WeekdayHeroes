#!/usr/bin/env python3
"""The weekly plan the meal planner writes (state/meals/plan.json): checks and the markdown copy.

  --check          check state/meals/plan.json against state/meals/request.json; exit 1 on errors
  --check-reprice  check state/meals/reprice.json

plan.json, every key required unless marked optional:

  plan_id, week_of, generated     the request's id, its first day, the day it was made
  budget_sek                      number
  summary   {estimated_total_sek, store_strategy, price_flags[], notes[], blocked_sources[]}
  inventory {confirmed[], unsure[], unused[]}     what the user typed in as being at home
     confirmed {item, qty, where (optional: fridge|freezer|pantry, only if the line says so), use_meal (optional)}
     unsure    {item, qty, where (optional), reason}
     unused    {item, note}
  meals_to_cook[]  {id (m1, m2, ...), recipe_id (the recommended dinner: its entry in recipes), options[] (the
             ids of the dinners to choose between, recipe_id first: as many as the request's dinner_options,
             up to three), portions_packed (the lunchboxes it gives besides dinner for two: 2 to 6),
             notes (optional)}
             In the order to cook them; no days. Each meal is a batch: dinner for the two adults (2 portions)
             and its 2 to 6 lunchboxes, so 4 to 8 portions. Every option of a meal is scaled to the same
             portions. As few meals as the portions need: the request's meals less the other meals, divided
             by 8 and rounded up (4 for 42), or one more, never more.
  recipes[] {id, n (favourite's number in the README or null), name, use: direct|adapted|new, note (optional),
             source_name (optional), source_url (the page the dish is based on, https),
             photo_from (https page on an allowed site whose main photo is shown; source_url if
             missing), serves (what the amounts cover), time_min (active minutes),
             why (optional, one line: why it is on the menu), baby and toddler (how to serve it to
             the children), matlada (optional),
             ingredients[] {item, amount, from: buy|home|staple, row (the id of its shopping row,
                 on every "buy" ingredient)},
             steps[] (sentences in the planner's own words), tips[] (optional)}
             Every "buy" ingredient is a row of the shopping list, every "home" ingredient is in
             the inventory (confirmed or unsure) and every "staple" is a pantry staple.
             The recipes may also be written a few at a time in state/meals/plan-recipes-<n>.json
             ({"plan_id": ..., "recipes": [...]}), which load_plan() adds to plan.json's own.
  shopping[] {id, item, qty, pack (optional), aisle, prices {store: {sek, tag, source}}, estimate_sek,
             unsure, reason}
             sek is the price of the amount in qty; tag is VERIFIED, HISTORICAL or ESTIMATED;
             a VERIFIED price comes from matpriskollen.se or from something the user pasted; a
             HISTORICAL price needs a source too; estimate_sek is a rough price when no store's
             price is known; unsure items need a reason. The rows cover every recipe on offer; the dashboard
             puts on the list only the rows the chosen dinners use, with the amount they add up to (a
             pack is the smallest amount bought: qty, or pack when it is given, like 100 g for
             something sold by weight).
  logistics {order[], containers[], storage[], reheating[]}
  other_meals[] (optional) {meal: breakfast|lunch|dinner|snack, name, portions}  the adult meals the meals to cook
             do not cover (breakfasts), so that 2 per meal + all lunchboxes + these = the request's "meals"

reprice.json: {"<shopping id>": {"prices": {store: {sek, tag, source}}, "estimate_sek": number or null}}
  and, when every price was read again (/meals reprice all), optionally
  "_summary": {store_strategy, price_flags[], notes[], blocked_sources[]}: the plan's price notes written
  afresh; the dashboard shows them instead of the plan's own while reprice.json is the newer file.

Every dinner, item, ingredient and step is checked against the family's diet (no red meat, no
high-mercury fish for the children). Standard library only.
"""

import argparse
import json
import os
import re
import sys
from datetime import date

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from agents.meals import prices  # noqa: E402

PLAN = "state/meals/plan.json"
PREVIOUS = "state/meals/previous"  # the last plan's files, put aside while the next plan is made
REQUEST = "state/meals/request.json"
REPRICE = "state/meals/reprice.json"
SUMMARY_KEY = "_summary"  # in reprice.json: price notes that replace the plan's
RECIPE_FILE = re.compile(r"^plan-recipes-([1-9][0-9]?)\.json$")
MAX_OPTIONS = 3

TAGS = ("VERIFIED", "HISTORICAL", "ESTIMATED")
MEALS = ("breakfast", "lunch", "dinner", "snack")
ADULTS = 2  # the adult portions of the dinner a cooked meal gives, besides its lunchboxes
RECIPE_USE = ("direct", "adapted", "new")
SOURCES = ("buy", "home", "staple")
AREAS = ("fridge", "freezer", "pantry")
AISLES = ["Frukt & grönt", "Fisk & skaldjur", "Fågel", "Mejeri & ägg", "Bröd", "Torrvaror & konserver",
          "Kryddor & såser", "Fryst", "Övrigt"]
REQUIRED = ("plan_id", "week_of", "generated", "budget_sek", "summary", "inventory", "meals_to_cook", "recipes",
            "shopping", "logistics")
MIN_LUNCHBOXES = 2  # the household's rule: every meal to cook gives 2 to 6 lunchboxes besides dinner for two
MAX_LUNCHBOXES = 6
BATCH = ADULTS + MAX_LUNCHBOXES  # the most portions one meal gives
SPARE = BATCH  # more meals than asked for by over a whole batch means too many meals to cook
UNSURE_STYLE = '<span style="color:#d97706;"><strong>%s</strong></span>'
# Where a VERIFIED price may come from: Matpriskollen, or what the user pasted or logged.
VERIFIED_FROM = re.compile(r"matpriskollen|pasted|paste|receipt|kvitto|price log|prislogg", re.I)
# The pantry staples of agents/meals/README.md, in Swedish and English, and what always is at home.
STAPLES = re.compile(
    r"\bris\b|rice|pasta|spaghetti|penne|makaroner|linser|lentil|krossade tomater|crushed tomato|tomatkross"
    r"|buljong|fond\b|stock|rapsolja|rapeseed|olja|\boil\b|smör|butter|vitlök|garlic|\blök|onion|\bsalt\b|peppar"
    r"|pepper|vatten|water|oregano|timjan|thyme|torkad|dried|kryddor|spice|garam masala|gurkmeja|turmeric"
    r"|spiskummin|cumin|koriander|coriander|kanel|cinnamon|lagerblad|bay leaf|chilipulver|chili powder"
    r"|paprikapulver|paprika powder", re.I)
VAGUE_OK = re.compile(r"nypa|knippe|handfull|efter smak|pinch|handful|to taste|a few|någon|lite|en |ett ", re.I)

# --- The family's diet ------------------------------------------------------------

# Meat the family does not eat, matched against single words.
RED_MEAT = re.compile(
    r"nötfärs|nötkött|nötfilé|nötstek|nötgryta|nötbiff|nötbuljong|blandfärs|köttfärs|köttsås|köttbuljong"
    r"|köttfond|^ox(?:filé|kött|bringa|fond|stek|svans)|entrec[oô]te|biff|högrev|fläsk|leverpastej"
    r"|blodpudding|^kalv|^lamm|^älg|^hjort(?!ron)|^rådjur|^vildsvin|renkött|renskav|renstek|viltkött"
    r"|^svin(?:kött|färs|filé|kotlett|karré)|^karré|revben|^(?:beef|pork|lamb|veal|venison)")
# Meat products that are fine when made of something else: kalkonbacon, vegokorv, turkey bacon.
OFTEN_MEAT = re.compile(
    r"bacon|skink|korv|köttbull|salami|chorizo|prosciutto|pancetta|pepperoni|mortadella"
    r"|^sausages?$|^meatballs?$|^ham$|^hot-?dogs?$")
PHRASES = re.compile(r"\bhot dogs?\b|\bpulled pork\b")
SUBSTITUTES = ("kalkon", "kyckling", "turkey", "chicken", "veg", "vegan", "växt", "soja", "soy", "quorn",
               "fisk", "lax", "lins", "plant")
# Fish to avoid for young children.
HIGH_MERCURY = re.compile(
    r"svärdfisk|swordfish|gädd|^pike$|abborre|^perch$|^haj|^shark|marlin|hälleflundra")
FRESH_TUNA = re.compile(r"färsk\s+tonfisk|tonfisk(?:biff|filé|stek)|tuna\s+steak|fresh\s+tuna")


def words(text):
    return re.findall(r"[\w\-åäöÅÄÖ]+", str(text).lower())


def options_of(meal):
    """The recipe ids offered for a meal to cook: the recommended dinner (recipe_id) first, then the others."""
    if not isinstance(meal, dict):
        return []
    listed = meal.get("options") if isinstance(meal.get("options"), list) else []
    first = meal.get("recipe_id")
    ids = ([first] if isinstance(first, str) and first else []) + [one for one in listed if isinstance(one, str) and one]
    return list(dict.fromkeys(ids))


def meals_of(plan):
    """The meals to cook (the dicts of meals_to_cook), in the order to cook them."""
    meals = plan.get("meals_to_cook") if isinstance(plan, dict) else None
    return [meal for meal in meals if isinstance(meal, dict)] if isinstance(meals, list) else []


def has_options(plan):
    """True when some meal offers more than one dinner."""
    return any(len(options_of(meal)) > 1 for meal in meals_of(plan))


def upgraded(plan):
    """A plan made when the week was seven dated days (days[]) as one with meals to cook: its cooked days, in
    order, each keeping what it had (the dinners on offer, the lunchboxes packed, the children's versions).
    The recipe of such a day gets the day's baby and toddler texts when it has none of its own. The plan is marked
    from_days: it is judged by the older rules (the meals and lunchboxes it has are only warned about)."""
    if not isinstance(plan, dict) or "meals_to_cook" in plan or not isinstance(plan.get("days"), list):
        return plan
    meals, named = [], {}  # named: a cooked day's name or date -> "Meal 3"
    for day in plan["days"]:
        if isinstance(day, dict) and day.get("mode") == "cook":
            meal = {key: value for key, value in day.items() if key not in ("day", "date", "mode", "matlada_source")}
            meal["id"] = "m%d" % (len(meals) + 1)
            meals.append(meal)
            for key in ("day", "date"):
                if is_text(day.get(key)):
                    named[day[key]] = "Meal %d" % len(meals)
    found = recipes_by_id(plan)
    for meal in meals:
        recipe = found.get(meal.get("recipe_id"))
        for key in ("baby", "toddler"):
            if recipe is not None and not is_text(recipe.get(key)) and is_text(meal.get(key)):
                recipe[key] = meal[key]
    out = dict({key: value for key, value in plan.items() if key != "days"}, meals_to_cook=meals, from_days=True)
    inventory = plan.get("inventory")
    if isinstance(inventory, dict) and isinstance(inventory.get("confirmed"), list):  # "use Mon" becomes "use Meal 1"
        confirmed = []
        for entry in inventory["confirmed"]:
            if isinstance(entry, dict) and "use_day" in entry:
                old = entry["use_day"]
                entry = {key: value for key, value in entry.items() if key != "use_day"}
                if is_text(old) and old in named:
                    entry["use_meal"] = named[old]
            confirmed.append(entry)
        out["inventory"] = dict(inventory, confirmed=confirmed)
    return out


def recipes_by_id(plan):
    recipes = plan.get("recipes") if isinstance(plan, dict) else None
    return {recipe["id"]: recipe for recipe in recipes or [] if isinstance(recipe, dict)
            and isinstance(recipe.get("id"), str)}


def meal_view(meal, recipe):
    """A meal to cook as it reads for the dinner chosen for it.

    The recommended dinner keeps the meal's own words where the meal has some (a plan made of dated days has them);
    any other dinner reads from its recipe alone, and so does whatever the meal does not say.
    """
    view = dict(meal)
    if not isinstance(recipe, dict):
        return view
    derived = {"dinner": recipe.get("name", ""), "recipe": recipe.get("n"), "recipe_id": recipe.get("id"),
               "baby": recipe.get("baby") or "", "toddler": recipe.get("toddler") or "",
               "on_hand": [line.get("item") for line in recipe.get("ingredients", [])
                           if isinstance(line, dict) and line.get("from") == "home" and is_text(line.get("item"))],
               "cook_min": recipe.get("time_min"), "notes": recipe.get("why") or "",
               "matlada": recipe.get("matlada") or ""}
    if recipe.get("id") == meal.get("recipe_id"):
        derived = {key: value for key, value in derived.items() if not view.get(key)}
    view.update(derived)
    return view


def red_meat_hits(text):
    """Words in a food name that mean red meat, leaving out kalkonbacon, vegokorv and the like."""
    found, listed = [match.group(0) for match in PHRASES.finditer(str(text).lower())], words(text)
    for number, word in enumerate(listed):
        if RED_MEAT.search(word):
            found.append(word)
        elif OFTEN_MEAT.search(word):
            near = word + " " + (listed[number - 1] if number else "")
            if not any(name in near for name in SUBSTITUTES):
                found.append(word)
    return found


def mercury_hits(text):
    low = str(text).lower()
    found = [word for word in words(low) if HIGH_MERCURY.search(word)]
    return found + [match.group(0) for match in FRESH_TUNA.finditer(low)]


# --- Checking a plan ----------------------------------------------------------------


def is_text(value):
    return isinstance(value, str) and bool(value.strip())


def is_number(value):
    return isinstance(value, (int, float)) and not isinstance(value, bool) and value == value


def when(value):
    try:
        return date.fromisoformat(value)
    except (TypeError, ValueError):
        return None


def check_prices(prices, path, bad):
    if not isinstance(prices, dict):
        return bad(path, "must be an object of store -> {sek, tag, source}")
    for store, price in prices.items():
        here = "%s.%s" % (path, store)
        if not isinstance(price, dict) or not is_number(price.get("sek")) or price["sek"] < 0:
            bad(here, "needs a number 'sek'")
        elif price.get("tag") not in TAGS:
            bad(here, "tag must be VERIFIED, HISTORICAL or ESTIMATED (never leave a price unlabelled)")
        elif price["tag"] != "ESTIMATED" and not is_text(price.get("source")):
            bad(here, "a %s price needs a source (matpriskollen.se, a receipt, what the user pasted ...)" % price["tag"])
        elif re.search(r"matspar", str(price.get("source", "")), re.I):
            bad(here, "Matspar is not used; take prices from Matpriskollen, the price log or what the user pasted")
        elif price["tag"] == "VERIFIED" and not VERIFIED_FROM.search(price["source"]):
            bad(here, "a VERIFIED price must come from matpriskollen.se or from something the user pasted, not '%s'"
                % price["source"])


def validate(plan, request=None):
    """(errors, warnings) for a plan: lists of text that say where the problem is."""
    errors, warnings = [], []

    def bad(path, message):
        errors.append("%s: %s" % (path, message))

    def note(path, message):
        warnings.append("%s: %s" % (path, message))

    if not isinstance(plan, dict):
        return ["plan: must be a JSON object"], []
    for key in REQUIRED:
        if key not in plan:
            bad(key, "missing")
    if errors:
        return errors, warnings
    if not is_text(plan["plan_id"]):
        bad("plan_id", "must be the request's id")
    if when(plan["week_of"]) is None or when(plan["generated"]) is None:
        bad("week_of / generated", "must be dates like 2026-12-21")
    if not is_number(plan["budget_sek"]) or plan["budget_sek"] <= 0:
        bad("budget_sek", "must be a positive number")

    summary = plan["summary"]
    if not isinstance(summary, dict) or not is_number(summary.get("estimated_total_sek")):
        bad("summary.estimated_total_sek", "must be a number")
    else:
        for key in ("price_flags", "notes", "blocked_sources"):
            if not isinstance(summary.get(key, []), list):
                bad("summary." + key, "must be a list")
        if is_number(plan["budget_sek"]) and summary["estimated_total_sek"] > plan["budget_sek"]:
            note("summary", "the estimated total is above the budget")

    check_inventory(plan["inventory"], bad)
    check_meals(plan["meals_to_cook"], bad, note, not plan.get("from_days"))
    check_shopping(plan["shopping"], bad, note)
    check_recipes(plan, bad, note)
    if "other_meals" in plan:
        check_other_meals(plan["other_meals"], bad, note)
    logistics = plan["logistics"]
    if not isinstance(logistics, dict) or not all(isinstance(logistics.get(key), list) for key in
                                                  ("order", "containers", "storage", "reheating")):
        bad("logistics", "needs the lists order, containers, storage and reheating")

    if isinstance(request, dict) and request:
        compare_request(plan, request, bad, note)
    return errors, warnings


def check_other_meals(meals, bad, note):
    if not isinstance(meals, list):
        return bad("other_meals", "must be a list")
    for number, meal in enumerate(meals):
        here = "other_meals[%d]" % number
        if not isinstance(meal, dict) or not is_text(meal.get("name")):
            bad(here, "needs a name")
            continue
        if meal.get("meal") not in MEALS:
            bad(here + ".meal", "must be one of %s" % ", ".join(MEALS))
        if not is_number(meal.get("portions")) or meal["portions"] < 0:
            bad(here + ".portions", "must be a number of adult portions, 0 or more")
        check_food(meal["name"], here + ".name", bad, note)


def check_inventory(inventory, bad):
    if not isinstance(inventory, dict):
        return bad("inventory", "must be an object with confirmed, unsure and unused")
    for group in ("confirmed", "unsure", "unused"):
        entries = inventory.get(group)
        if not isinstance(entries, list):
            bad("inventory." + group, "must be a list")
            continue
        for number, entry in enumerate(entries):
            here = "inventory.%s[%d]" % (group, number)
            if not isinstance(entry, dict) or not is_text(entry.get("item")):
                bad(here, "needs an item")
            elif group == "unsure" and not is_text(entry.get("reason")):
                bad(here, "an unsure item needs the reason it is unsure")
            elif entry.get("where") not in (None, "") + AREAS:
                bad(here, "where can be left out; if it is given it must be one of %s" % ", ".join(AREAS))


def check_meals(meals, bad, note, strict=True):
    """strict: a meal outside 2 to 6 lunchboxes is an error (else, for a plan made before the rule, a warning)."""
    if not isinstance(meals, list) or not meals:
        return bad("meals_to_cook", "must be a list with the meals to cook this week")
    seen = set()
    for number, meal in enumerate(meals):
        here = "meals_to_cook[%d]" % number
        if not isinstance(meal, dict):
            bad(here, "must be an object")
            continue
        ident = meal.get("id")
        if not isinstance(ident, str) or not re.match(r"^[a-z][a-z0-9_-]{0,19}$", ident):
            bad(here + ".id", "must be a short id such as m1")
        elif ident in seen:
            bad(here + ".id", "'%s' is used twice" % ident)
        seen.add(ident)
        if not is_text(meal.get("recipe_id")):
            bad(here + ".recipe_id", "missing (every meal needs its recommended dinner in recipes)")
        packed = meal.get("portions_packed")
        if not is_number(packed):
            bad(here + ".portions_packed", "must be the number of lunchboxes the meal gives besides dinner for two")
        elif not MIN_LUNCHBOXES <= packed <= MAX_LUNCHBOXES:
            (bad if strict else note)(here + ".portions_packed", "%s: every meal must give %d to %d lunchboxes besides dinner for two (%s)" % (
                lunchboxes(packed), MIN_LUNCHBOXES, MAX_LUNCHBOXES,
                "cook a bigger batch of it, or leave it out and give the other meals more" if packed < MIN_LUNCHBOXES
                else "keep it to %d, or split it into two meals" % MAX_LUNCHBOXES))
        options = meal.get("options")
        if options is not None:
            if (not isinstance(options, list) or not 1 <= len(options) <= MAX_OPTIONS
                    or not all(is_text(one) for one in options) or len(set(options)) != len(options)):
                bad(here + ".options", "must be a list of 1 to %d different recipe ids" % MAX_OPTIONS)
            elif is_text(meal.get("recipe_id")) and meal["recipe_id"] not in options:
                bad(here + ".options", "must include the meal's recipe_id, the recommended dinner")
        foods = [(field, meal.get(field)) for field in ("dinner", "baby", "toddler")]
        if isinstance(meal.get("on_hand", []), list):
            foods += [("on_hand", text) for text in meal.get("on_hand", [])]
        else:
            bad(here + ".on_hand", "must be a list")
        for field, text in foods:
            check_food(text, "%s.%s" % (here, field), bad, note)


def check_food(text, path, bad, note):
    if not isinstance(text, str):
        return
    hits = red_meat_hits(text)
    if hits:
        bad(path, "'%s' is red meat; the family eats pescatarian + chicken" % ", ".join(hits))
    hits = mercury_hits(text)
    if hits:
        bad(path, "'%s' is high-mercury fish, not for young children" % ", ".join(hits))
    if "tonfisk" in text.lower() and not hits:
        note(path, "tuna: keep canned tuna rare for the children")


def loose_word(first, second):
    if first == second:
        return True
    small, big = sorted((first, second), key=len)
    # lax ~ laxfilé, grädde ~ matlagningsgrädde
    return (len(small) >= 3 and big.startswith(small)) or (len(small) >= 4 and big.endswith(small))


def same_food(name, other):
    """True when every word of the shorter name is in the other (Swedish compound words count)."""
    first, second = prices.tokens(name), prices.tokens(other)
    if not first or not second:
        return False
    short, long_ = (first, second) if len(first) <= len(second) else (second, first)
    return all(any(loose_word(word, item) for item in long_) for word in short)


def is_link(value):
    return isinstance(value, str) and re.match(r"^https://[^\s/@:]+(?::443)?(?:/\S*)?$", value) is not None


def check_recipes(plan, bad, note):
    recipes, shopping = plan["recipes"], plan["shopping"]
    if not isinstance(recipes, list):
        return bad("recipes", "must be a list")
    inventory = plan["inventory"] if isinstance(plan["inventory"], dict) else {}
    on_hand = [entry["item"] for group in ("confirmed", "unsure") for entry in inventory.get(group, [])
               if isinstance(entry, dict) and is_text(entry.get("item"))] if isinstance(inventory, dict) else []
    listed = [row for row in shopping if isinstance(row, dict) and is_text(row.get("item"))] \
        if isinstance(shopping, list) else []
    rows = {"rows": listed, "by_id": {}}
    for row in listed:
        if isinstance(row.get("id"), str):
            rows["by_id"].setdefault(row["id"], row)
    strict = has_options(plan)
    offered = {}  # recipe id -> the meals that offer it
    for number, meal in enumerate(plan["meals_to_cook"] if isinstance(plan["meals_to_cook"], list) else []):
        if isinstance(meal, dict):
            for one in options_of(meal):
                offered.setdefault(one, []).append(number)
    ids = {}
    for number, recipe in enumerate(recipes):
        ident = recipe.get("id") if isinstance(recipe, dict) else None
        here = "recipes[%s]" % (ident if isinstance(ident, str) and re.match(r"^[a-z][a-z0-9_-]{0,19}$", ident) else number)
        if not isinstance(recipe, dict) or not is_text(recipe.get("name")):
            bad(here, "needs a name")
            continue
        if not isinstance(ident, str) or not re.match(r"^[a-z][a-z0-9_-]{0,19}$", ident):
            bad(here + ".id", "must be a short id such as r1")
        elif ident in ids:
            bad(here + ".id", "'%s' is used twice" % ident)
        else:
            ids[ident] = recipe
        if recipe.get("n") is not None and recipe["n"] not in range(1, 100):
            bad(here + ".n", "must be the favourite's number in the README, or null for a new dish")
        if recipe.get("use") not in RECIPE_USE:
            bad(here + ".use", "must be one of %s" % ", ".join(RECIPE_USE))
        check_food(recipe["name"], here + ".name", bad, note)
        for key in ("source_url", "photo_from"):
            if recipe.get(key) is not None and not is_link(recipe[key]):
                bad("%s.%s" % (here, key), "must be an https address or null")
        if not recipe.get("source_url") and not recipe.get("photo_from"):
            note(here, "'%s' has no source page, so it will have no photo" % recipe["name"])
        if not is_text(recipe.get("serves")):
            bad(here + ".serves", "missing (say what the amounts cover, e.g. 2 adults, toddler, baby and 2 matlådor)")
        if not is_number(recipe.get("time_min")) or not 5 <= recipe["time_min"] <= 300:
            bad(here + ".time_min", "must be the active minutes, 5 to 300")
        if ident in offered and len(offered[ident]) > 1:
            note(here, "'%s' is offered by more than one meal; give each meal its own recipe, with that meal's amounts"
                 % recipe["name"])
        if ident in offered:
            for key in ("baby", "toddler"):
                if not is_text(recipe.get(key)):
                    bad("%s.%s" % (here, key), "missing (every dinner needs a baby and toddler version)")
        for key in ("why", "matlada", "baby", "toddler"):
            if recipe.get(key) is not None and not isinstance(recipe[key], str):
                bad("%s.%s" % (here, key), "must be text")
            else:
                check_food(recipe.get(key), "%s.%s" % (here, key), bad, note)
        check_ingredients(recipe.get("ingredients"), here, on_hand, rows, strict, bad, note)
        check_steps(recipe.get("steps"), recipe.get("tips", []), here, bad, note)
    used = set()
    for number, meal in enumerate(plan["meals_to_cook"] if isinstance(plan["meals_to_cook"], list) else []):
        if isinstance(meal, dict) and is_text(meal.get("recipe_id")):
            for one in options_of(meal):
                if one not in ids:
                    bad("meals_to_cook[%d].%s" % (number, "recipe_id" if one == meal["recipe_id"] else "options"),
                        "'%s' is not in recipes" % one)
                used.add(one)
    for ident, recipe in ids.items():
        if ident not in used:
            note("recipes", "'%s' is not offered by any meal" % recipe["name"])


def check_ingredients(ingredients, here, on_hand, rows, strict, bad, note):
    """rows: the shopping rows, as a list and by id. strict: some meal has options, so a bought ingredient must name its row."""
    if not isinstance(ingredients, list) or len(ingredients) < 2:
        return bad(here + ".ingredients", "needs the list of ingredients, each with the amount to use")
    for number, line in enumerate(ingredients):
        path = "%s.ingredients[%d]" % (here, number)
        if not isinstance(line, dict) or not is_text(line.get("item")):
            bad(path, "needs an item")
            continue
        item, amount, source = line["item"], line.get("amount"), line.get("from")
        if not is_text(amount):
            bad(path + ".amount", "'%s' needs an amount (how much to use)" % item)
        elif not re.search(r"\d", amount) and not VAGUE_OK.search(amount + " "):
            note(path + ".amount", "'%s' has no number in '%s'" % (item, amount))
        check_food(item, path + ".item", bad, note)
        if source not in SOURCES:
            bad(path + ".from", "must be one of %s (buy = on the shopping list, home = in the inventory, "
                "staple = a pantry staple)" % ", ".join(SOURCES))
        elif source == "buy":
            check_bought(line, path, rows, strict, bad, note)
        elif source == "home" and not any(same_food(item, name) for name in on_hand):
            bad(path, "'%s' is marked home but is not in the inventory (confirmed or unsure); the user did not "
                "type it, so buy it or list it as unsure" % item)
        elif source == "staple" and not STAPLES.search(item):
            bad(path, "'%s' is not one of the pantry staples; mark it buy or home" % item)


def check_bought(line, path, rows, strict, bad, note):
    """A "buy" ingredient: its shopping row, and that its amount can be added up in the row's unit."""
    item, link = line["item"], line.get("row")
    if link is not None:
        row = rows["by_id"].get(link) if isinstance(link, str) else None
        if row is None:
            return bad(path + ".row", "'%s' is not the id of a shopping row" % link)
        if not same_food(item, row["item"]):
            note(path + ".row", "'%s' is linked to the row '%s'; check that it is the same grocery" % (item, row["item"]))
    elif strict:
        return bad(path, "'%s' is marked buy and needs a row: the id of its shopping row" % item)
    else:
        row = next((other for other in rows["rows"] if same_food(item, other["item"])), None)
        if row is None:
            return bad(path, "'%s' is marked buy but is not on the shopping list" % item)
    if not strict:
        return
    want, have = prices.parse_qty(line.get("amount")), prices.parse_qty(row.get("qty"))
    if want is None:
        note(path + ".amount", "'%s' (%s) starts with no number and unit, so it cannot be added up on the "
             "shopping list; write it like 300 g or 2 dl" % (item, line.get("amount")))
    elif have is not None and want[1] != have[1]:
        bad(path + ".amount", "'%s' is counted in %s but its row '%s' (%s) in %s: use the row's unit" % (
            item, UNITS[want[1]], row["item"], row.get("qty"), UNITS[have[1]]))


UNITS = {"mass": "grams (g, kg)", "volume": "litres (ml, dl, l)", "count": "pieces (st)"}


def check_steps(steps, tips, here, bad, note):
    if not isinstance(steps, list) or len(steps) < 2 or not all(is_text(step) for step in steps):
        return bad(here + ".steps", "needs the cooking steps: a list of at least two sentences")
    if not isinstance(tips, list) or not all(is_text(tip) for tip in tips):
        bad(here + ".tips", "must be a list of sentences")
        tips = []
    for label, texts in (("steps", steps), ("tips", tips)):
        for number, text in enumerate(texts):
            path = "%s.%s[%d]" % (here, label, number)
            if len(text) > 900:
                bad(path, "is too long; split it into shorter sentences")
            check_food(text, path, bad, note)


def check_shopping(shopping, bad, note):
    if not isinstance(shopping, list):
        return bad("shopping", "must be a list")
    seen = set()
    for number, item in enumerate(shopping):
        here = "shopping[%d]" % number
        if not isinstance(item, dict) or not is_text(item.get("item")):
            bad(here, "needs an item")
            continue
        ident = item.get("id")
        if not isinstance(ident, str) or not re.match(r"^[a-tv-z][a-z0-9_-]{0,19}$", ident):
            bad(here + ".id", "must be a short id such as s1 (ids starting with u are the user's own)")
        elif ident in seen:
            bad(here + ".id", "'%s' is used twice" % ident)
        seen.add(ident)
        check_prices(item.get("prices", {}), here + ".prices", bad)
        estimate = item.get("estimate_sek")
        if estimate is not None and (not is_number(estimate) or estimate < 0):
            bad(here + ".estimate_sek", "must be a number or null")
        if not item.get("prices") and estimate is None:
            note(here, "'%s' has no price at all" % item["item"])
        if item.get("pack") is not None:
            pack, qty = prices.parse_qty(item["pack"]), prices.parse_qty(item.get("qty"))
            if pack is None or pack[0] <= 0 or (qty is not None and qty[1] != pack[1]):
                bad(here + ".pack", "must be an amount in the same unit as qty, like 100 g")
        if not isinstance(item.get("unsure", False), bool):
            bad(here + ".unsure", "must be true or false")
        elif item.get("unsure") and not is_text(item.get("reason")):
            bad(here + ".reason", "an unsure item needs the reason it is unsure")
        check_food(item["item"], here + ".item", bad, note)


def meal_count(plan, request=None):
    """How the plan covers the week's meals: the meals to cook (each gives ADULTS dinner portions), the lunchboxes
    they pack, the portions of the other meals and what they come to. needed is what the request asks for, when
    the request the plan answers is given."""
    meals = meals_of(plan) if isinstance(plan, dict) else []
    others = plan.get("other_meals") if isinstance(plan, dict) and isinstance(plan.get("other_meals"), list) else []
    packed = sum(meal["portions_packed"] for meal in meals if is_number(meal.get("portions_packed")))
    other = sum(meal["portions"] for meal in others if isinstance(meal, dict) and is_number(meal.get("portions")))
    asked = request.get("meals") if isinstance(request, dict) and is_number(request.get("meals")) else None
    return {"needed": asked, "meals": len(meals), "dinner_meals": ADULTS * len(meals), "matlador": packed,
            "cooked": ADULTS * len(meals) + packed, "other": other, "covered": ADULTS * len(meals) + packed + other}


def lunchboxes(number):
    """"no lunchboxes", "1 lunchbox" or "5 lunchboxes"."""
    return "no lunchboxes" if not number else "%g lunchbox%s" % (number, "" if number == 1 else "es")


def count_text(count):
    """One sentence on how the meals to cook add up to the meals asked for, from meal_count()."""
    def many(number, word, plural=None):
        return "%d %s" % (number, word if number == 1 else plural or word + "s")

    asked = count["needed"]
    text = "Cook %s: %s and %s, %d in all" % (many(count["meals"], "meal"), many(count["dinner_meals"], "dinner portion"),
                                              many(count["matlador"], "lunchbox", "lunchboxes"), count["cooked"])
    if count["other"]:
        text += ", plus %s" % many(count["other"], "breakfast or other meal", "breakfasts and other meals")
    text += "."
    if not asked:
        return text
    if count["covered"] == asked:
        return text + " That is the %s you asked for." % many(asked, "meal")
    if count["covered"] < asked:
        return text + " That plans %d of the %d meals you asked for." % (count["covered"], asked)
    return text + " That plans %d meals, %d more than the %d you asked for." % (
        count["covered"], count["covered"] - asked, asked)


def compare_request(plan, request, bad, note):
    if request.get("id") and plan["plan_id"] != request["id"]:
        bad("plan_id", "is %s but the request is %s" % (plan["plan_id"], request["id"]))
    wanted = request.get("dinner_options")  # how many dinners each meal offers
    if is_number(wanted) and wanted > 1:
        meals = meals_of(plan)
        short = sum(1 for meal in meals if len(options_of(meal)) < wanted)
        if short:
            note("meals_to_cook", "%d of the %d meals offer fewer than the %d recipes the request asks for"
                 % (short, len(meals), wanted))
    count = meal_count(plan, request)
    if is_number(request.get("meals")) and not plan.get("from_days"):  # about four meals a week, not one a day
        cooked = max(0, request["meals"] - count["other"])  # the portions the meals to cook have to give
        fewest = int(-(-cooked // BATCH))  # whole batches of the biggest size
        if count["meals"] > max(fewest + 1, 2):
            bad("meals_to_cook", "%d meals to cook is too many: they have to give %d portions (%d asked for, %d from "
                "other meals) and one meal gives at most %d, so %d meals do and %d is the most; give each meal more "
                "lunchboxes (up to %d) and plan fewer meals" % (
                    count["meals"], cooked, request["meals"], count["other"], BATCH, fewest, fewest + 1, MAX_LUNCHBOXES))
    if is_number(request.get("matlador")) and count["matlador"] < request["matlador"]:
        note("meals_to_cook", "only %d lunchboxes are packed; the request asks for %d" % (
            count["matlador"], request["matlador"]))
    if is_number(request.get("meals")) and count["covered"] < request["meals"]:
        note("meals", "%d of the %d meals asked for are planned (%d dinner portions, %d lunchboxes, %d other)"
             % (count["covered"], request["meals"], count["dinner_meals"], count["matlador"], count["other"]))
    elif is_number(request.get("meals")) and count["covered"] - request["meals"] > SPARE:
        note("meals", "%d meals are planned, %d more than the %d asked for: fewer meals to cook would do"
             % (count["covered"], count["covered"] - request["meals"], request["meals"]))
    if is_number(request.get("budget_sek")) and plan["budget_sek"] != request["budget_sek"]:
        note("budget_sek", "differs from the request (%s)" % request["budget_sek"])
    typed = str(request.get("at_home_text") or "")
    inventory = plan["inventory"] if isinstance(plan["inventory"], dict) else {}
    for entry in inventory.get("confirmed", []) if isinstance(inventory.get("confirmed"), list) else []:
        if isinstance(entry, dict) and is_text(entry.get("item")) and not same_food(entry["item"], typed):
            note("inventory.confirmed", "'%s' is listed as on hand but is not in the groceries the user typed" % entry["item"])
    numbers = {recipe.get("n") for recipe in plan["recipes"] if isinstance(recipe, dict)} \
        if isinstance(plan["recipes"], list) else set()
    favourites = request.get("favorites") if isinstance(request.get("favorites"), dict) else {}
    for number in favourites.get("include", []):
        if number not in numbers:
            note("recipes", "favourite %s was marked include in the request but is not in the plan" % number)
    for number in favourites.get("skip", []):
        if number in numbers:
            note("recipes", "favourite %s was marked skip in the request but is in the plan" % number)


def validate_summary_notes(notes):
    """Problems with the "_summary" of reprice.json: text for store_strategy, lists of text for the rest."""
    if not isinstance(notes, dict):
        return ["reprice.%s: must be an object" % SUMMARY_KEY]
    errors = []
    for key, value in notes.items():
        here = "reprice.%s.%s" % (SUMMARY_KEY, key)
        if key == "store_strategy":
            if not isinstance(value, str):
                errors.append(here + ": must be text")
        elif key in ("price_flags", "notes", "blocked_sources"):
            if not isinstance(value, list) or any(not isinstance(text, str) for text in value):
                errors.append(here + ": must be a list of text")
        else:
            errors.append(here + ": unknown key")
    return errors


def validate_reprice(data, known_ids=None):
    errors = []
    if not isinstance(data, dict):
        return ["reprice: must be an object keyed by shopping id"]
    for ident, entry in data.items():
        if ident == SUMMARY_KEY:
            errors += validate_summary_notes(entry)
            continue
        here = "reprice.%s" % ident
        if known_ids is not None and ident not in known_ids:
            errors.append("%s: no such shopping item" % here)
        if not isinstance(entry, dict):
            errors.append("%s: must be an object" % here)
            continue
        check_prices(entry.get("prices", {}), here + ".prices", lambda path, message: errors.append(
            "%s: %s" % (path, message)))
        estimate = entry.get("estimate_sek")
        if estimate is not None and (not is_number(estimate) or estimate < 0):
            errors.append(here + ".estimate_sek: must be a number or null")
    return errors


# --- The markdown copy -----------------------------------------------------------------


def kr(value):
    return "%d kr" % round(value)


def aisle_order(name):
    return (AISLES.index(name) if name in AISLES else len(AISLES), name)


def name_and_amount(entry):
    return ("%s %s" % (entry["item"], entry.get("qty") or "")).strip()


def to_markdown(plan, computed=None, request=None, picked=None):
    """The plan in the parts of agents/meals/README.md, then the recipes. computed is shopping.compute().

    picked is {meal id: recipe id}, the dinner chosen for each meal to cook; a meal without one has the recommended
    dinner. The meals and the recipes are those of the chosen dinners, with the other options named.
    """
    summary, inventory = plan["summary"], plan["inventory"]
    found = recipes_by_id(plan)
    picked = picked if isinstance(picked, dict) else {}
    meals = meals_of(plan)
    views = []
    for meal in meals:
        chosen = picked.get(meal.get("id")) if picked.get(meal.get("id")) in options_of(meal) else meal.get("recipe_id")
        views.append(meal_view(meal, found.get(chosen)))
    out = ["# Meal plan, week of %s" % plan["week_of"], "",
           "Made %s. Nothing has been bought or ordered." % plan["generated"], "",
           "## 1. Budget, Inventory at Home & Store Strategy", ""]
    total = computed["total"] if computed else summary["estimated_total_sek"]
    tag = computed.get("total_tag", "ESTIMATED") if computed else "ESTIMATED"
    out.append("- Budget: %s. Estimated total: %s [%s]." % (kr(plan["budget_sek"]), kr(total), tag))
    if computed and computed["stores"]:
        out.append("- Shop at: " + "; ".join("%s %s (%s)" % (s["store"], kr(s["total"]), items(s["count"]))
                                              for s in computed["by_store"]) + ".")
    if summary.get("store_strategy"):
        out.append("- Store strategy: " + summary["store_strategy"])
    for key, label in (("price_flags", "Price flag"), ("blocked_sources", "Could not reach")):
        out += ["- %s: %s" % (label, text) for text in summary.get(key, [])]
    out += ["- " + text for text in summary.get("notes", [])]
    out += ["", "**Confirmed from the groceries you typed in**"]
    out += ["- %s%s%s" % (name_and_amount(e), " (%s)" % e["where"] if e.get("where") else "",
                          ", use in %s" % e["use_meal"] if e.get("use_meal") else "")
            for e in inventory["confirmed"]] or ["- nothing"]
    out += ["", "**Unsure, check at home**"]
    out += ["- %s: %s" % (name_and_amount(e), e["reason"]) for e in inventory["unsure"]] or ["- nothing"]
    if inventory["unused"]:
        out += ["", "**On hand but not used this week**"] + ["- %s %s" % (e["item"], e.get("note", ""))
                                                              for e in inventory["unused"]]
    out += ["", "## 2. Weekly Menu & Matlåda Map", "", count_text(meal_count(plan, request)), ""]
    for number, (view, original) in enumerate(zip(views, meals), 1):
        favourite = " (favourite %s)" % view["recipe"] if view.get("recipe") else ""
        out += ["### Meal %d: %s%s" % (number, view.get("dinner") or "?", favourite),
                "- Cook time: %s min. Dinner for two%s" % (
                    view.get("cook_min", "?"), (" and " + lunchboxes(view["portions_packed"]))
                    if view.get("portions_packed") else ", no lunchboxes"),
                "- On hand used: %s" % (", ".join(view.get("on_hand", [])) or "nothing"),
                "- Baby: %s" % (view.get("baby") or "see the recipe"),
                "- Toddler: %s" % (view.get("toddler") or "see the recipe")]
        out += ["- " + view["notes"]] if view.get("notes") else []
        others = [found[one]["name"] for one in options_of(original) if one != view.get("recipe_id") and one in found]
        out += ["- Other dinners on offer: " + "; ".join(others)] if others else []
        out.append("")
    if plan.get("other_meals"):
        out += ["**Breakfasts and other meals**"]
        out += ["- %s (%s, %g portions)" % (m.get("name", ""), m.get("meal", ""), m.get("portions", 0))
                for m in plan["other_meals"] if isinstance(m, dict)]
        out.append("")
    chosen_recipes = [found[view["recipe_id"]] for view in views if view.get("recipe_id") in found]
    chosen_recipes = list({r["id"]: r for r in chosen_recipes}.values()) if views else plan["recipes"]
    out += ["## 3. Favorite-Recipe Tie-Ins", ""]
    out += ["- %s %s: %s. %s" % ("#%d" % r["n"] if r.get("n") else "New:", r["name"], r["use"], r.get("note", ""))
            for r in chosen_recipes]
    out += ["", "## 4. Shopping List (Aisle-Grouped)", ""]
    out += shopping_markdown(computed) if computed else ["(open the dashboard for the editable list)"]
    out += ["", "## 5. Prep & Matlåda Logistics", ""]
    for key, label in (("order", "Order of work"), ("containers", "Containers"),
                       ("storage", "Storage"), ("reheating", "Reheating")):
        out += ["**%s**" % label] + ["- " + text for text in plan["logistics"].get(key, [])] + [""]
    out += ["## 6. Recipes", "", "Amounts are for this week's portions. Photos are on the dashboard.", ""]
    for recipe in chosen_recipes:
        out += recipe_markdown(recipe, views)
    return "\n".join(out).rstrip() + "\n"


WHERE = {"buy": "buy", "home": "at home", "staple": "pantry staple"}


def recipe_markdown(recipe, meals):
    meals_used = ["Meal %d" % number for number, meal in enumerate(meals, 1) if meal.get("recipe_id") == recipe.get("id")]
    link = recipe.get("source_url")
    source = "[%s](%s)" % (recipe.get("source_name") or "original recipe", link) if link else ""
    out = ["### %s" % recipe["name"],
           "Serves: %s. Active time: %s min.%s%s" % (recipe.get("serves", "?"), recipe.get("time_min", "?"),
                                                    " For %s." % ", ".join(meals_used) if meals_used else "",
                                                    " Based on: %s." % source if source else ""),
           "", "**Ingredients**"]
    out += ["- %s %s (%s)" % (line.get("amount", ""), line.get("item", ""), WHERE.get(line.get("from"), "?"))
            for line in recipe.get("ingredients", [])]
    out += ["", "**How to cook**"] + ["%d. %s" % (number, step) for number, step in enumerate(recipe.get("steps", []), 1)]
    if recipe.get("tips"):
        out += ["", "**Tips**"] + ["- " + tip for tip in recipe["tips"]]
    return out + [""]


def items(count):
    return "%d item%s" % (count, "" if count == 1 else "s")


def row_line(row):
    """Store and rough price of one row, every figure with its label."""
    price = "no price yet" if row["sek"] is None else "~%s [%s]" % (kr(row["sek"]), row["tag"])
    return "%s · %s" % (row["store"], price) if row.get("store") else price


def shopping_markdown(computed):
    rows = [row for row in computed["rows"]
            if not row["removed"] and row.get("resolved") != "have" and row.get("state") != "off"]
    if not rows:
        return ["Nothing to buy."]
    out, by_aisle = [], {}
    for row in rows:
        by_aisle.setdefault(row["aisle"] or "Övrigt", []).append(row)
    for aisle in sorted(by_aisle, key=aisle_order):
        out += ["### " + aisle, ""]
        for row in sorted(by_aisle[aisle], key=lambda r: r["item"].lower()):
            name = ("%s %s" % (row["item"], row["qty"])).strip()
            if row["unsure"]:
                reason = row.get("reason") or "not sure"
                out.append("- " + UNSURE_STYLE % ("%s — check at home (%s)" % (name, reason))
                           + " (%s)" % row_line(row))
            else:
                out.append("- %s: %s" % (name, row_line(row)))
        out.append("")
    out.append("**Estimated total: %s [%s]** of %s budget" % (
        kr(computed["total"]), computed.get("total_tag", "ESTIMATED"), kr(computed["budget"] or 0)))
    out += ["- %s: %s (%s)" % (s["store"], kr(s["total"]), items(s["count"])) for s in computed["by_store"]]
    if computed["unsure_total"]:
        out.append("**If you need to buy the check-at-home items: +%s**" % kr(computed["unsure_total"]))
    if computed["unpriced"]:
        out.append("%d item(s) have no price yet." % computed["unpriced"])
    return out


# --- Command line ---------------------------------------------------------------------------


def load_json(project, path, default=None):
    try:
        with open(os.path.join(project, path), encoding="utf-8") as handle:
            return json.load(handle)
    except (OSError, ValueError):
        return default


def load_plan(project, folder=None):
    """(plan, errors, warnings): plan.json with the recipes of plan-recipes-<n>.json added after its own.

    A plan made when the week was seven days (days[]) is returned as meals to cook (see upgraded()).
    plan is None when plan.json is missing or not valid JSON. A recipe file of another plan (its plan_id
    differs, as one left over from last week's does) is skipped with a warning; a file that cannot be read
    is an error. The files are read in the order of their numbers. folder is where they are: state/meals,
    or PREVIOUS for the plan that was put aside.
    """
    folder = folder or os.path.dirname(PLAN)
    plan = load_json(project, os.path.join(folder, "plan.json"))
    if not isinstance(plan, dict):
        return plan, [], []
    errors, warnings, found = [], [], []
    try:
        names = sorted((name for name in os.listdir(os.path.join(project, folder)) if RECIPE_FILE.match(name)),
                       key=lambda name: int(RECIPE_FILE.match(name).group(1)))
    except OSError:
        names = []
    for name in names:
        part = load_json(project, os.path.join(folder, name))
        if not isinstance(part, dict) or not isinstance(part.get("recipes"), list):
            errors.append("%s: must be a JSON object with a list 'recipes'" % name)
        elif part.get("plan_id") != plan.get("plan_id"):
            warnings.append("%s belongs to plan %s, not to %s, so it is not used"
                            % (name, part.get("plan_id"), plan.get("plan_id")))
        else:
            found += part["recipes"]
    if found:
        own = plan.get("recipes")
        plan = dict(plan, recipes=(own if isinstance(own, list) else []) + found)
    return upgraded(plan), errors, warnings


def shown_folder(project):
    """The folder of the plan the dashboard shows: the live one or, while a new plan is being made and has not
    written its plan.json yet, the one that was put aside (see runner.stash_plan)."""
    if not os.path.exists(os.path.join(project, PLAN)) and os.path.exists(os.path.join(project, PREVIOUS, "plan.json")):
        return PREVIOUS
    return os.path.dirname(PLAN)


def load_shown_plan(project):
    """load_plan() of the plan the dashboard shows."""
    return load_plan(project, shown_folder(project))


def main():
    parser = argparse.ArgumentParser(description="Check the meal planner's output")
    parser.add_argument("--check", action="store_true")
    parser.add_argument("--check-reprice", action="store_true")
    parser.add_argument("--project", default=ROOT, help=argparse.SUPPRESS)
    args = parser.parse_args()
    if args.check_reprice:
        shopping = load_json(args.project, "state/meals/shopping.json", {})
        known = {item["id"] for item in shopping.get("items", []) if isinstance(item, dict) and "id" in item}
        errors, warnings = validate_reprice(load_json(args.project, REPRICE)), []
        if not errors and known:
            errors = validate_reprice(load_json(args.project, REPRICE), known)
    else:
        plan, errors, warnings = load_plan(args.project)
        if plan is None:
            errors, warnings = ["%s is missing or is not valid JSON" % PLAN], []
        else:
            more_errors, more_warnings = validate(plan, load_json(args.project, REQUEST))
            errors, warnings = errors + more_errors, warnings + more_warnings
    for message in errors:
        print("ERROR " + message)
    for message in warnings:
        print("WARNING " + message)
    if not errors:
        print("ok: %d warning(s)" % len(warnings))
    return 1 if errors else 0


if __name__ == "__main__":
    sys.exit(main())
