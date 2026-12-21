"""The shopping list: the plan's list, plus what the user adds, removes and ticks.

state/meals/shopping.json belongs to the dashboard; the meal planner never writes it. It is
seeded from plan.json when a new plan arrives. The user's own unticked additions carry over.

  items      the list: {id, item, qty, aisle, prices, estimate_sek, unsure, reason, source}
             source is plan or user. A user item gets a price when it is added: from the price
             log (prices), else a rough one from typical.py (rough_sek, rough_note, rough_source)
             that a store website's price (storeweb.py: prices, or web_sek and web_note) or
             /meals reprice later replaces with a real one; so does a plan item that came
             without any price. It may also have override_sek (a price the user corrected by hand)
             and pin (a store the user wants it from). prices and qty are for the qty written.
             A plan item also has what the chosen dinners make of it (sync): active (False while no
             chosen dinner uses it), scale (how many times qty to buy), shown (the amount to write,
             when it is not qty) and uses (which dinners need it)
  choices    {meal id: recipe id} the dinner chosen for a meal to cook when it is not the recommended one
  removed    ids taken off the list (kept so it can be undone)
  checked    ids ticked as bought
  resolved   {id: have | buy} for items that could not be confirmed at home
  reprice_at when reprice.json was last merged

compute() turns that into rows and totals, choosing the stores with prices.choose_stores().
Standard library only.
"""

import copy
import os
import re
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from agents.meals import choices as choices_module  # noqa: E402
from agents.meals import plan as plan_module  # noqa: E402
from agents.meals import prices  # noqa: E402
from agents.meals import typical  # noqa: E402

KEYWORDS = (
    ("Fryst", r"frysta?\b|glass"),
    ("Fisk & skaldjur", r"lax|torsk|sill|räk|fisk|makrill|sej|pollock|musslor|krabb|skaldjur"),
    ("Fågel", r"kyckling|kalkon"),
    ("Mejeri & ägg", r"mjölk|ost\b|yoghurt|filmjölk|ägg|smör|grädde|crème|creme|fraiche|fraîche|kvarg|paneer|halloumi"),
    ("Bröd", r"bröd|tortilla|bulle|pitabröd"),
    ("Frukt & grönt", r"tomat|gurka|lök|morot|morötter|paprika|sallad|spenat|banan|äpple|citron|lime|potatis|svamp"
                      r"|champinjon|broccoli|blomkål|sparris|mango|dill|persilja|basilika|koriander|ingefära|squash"),
    ("Kryddor & såser", r"krydd|soja|sås|buljong|fond|salt\b|peppar|curry|chili|oregano|timjan"),
    ("Torrvaror & konserver", r"pasta|spaghetti|ris\b|linser|bönor|kikärt|konserv|krossade|mjöl|socker|havregryn"
                              r"|nötter|mandel|olja|burk|nudlar"),
)


def guess_aisle(name):
    low = str(name).lower()
    for aisle, pattern in KEYWORDS:
        if re.search(pattern, low):
            return aisle
    return "Övrigt"


def empty():
    return {"plan_id": None, "items": [], "removed": [], "checked": [], "resolved": {}, "reprice_at": 0,
            "choices": {}}


def seed(plan, previous=None, now=None):
    """A fresh list for this plan, carrying over the user's own unticked additions."""
    state = empty()
    state["plan_id"] = plan.get("plan_id")
    state["reprice_at"] = time.time() if now is None else now
    for item in plan.get("shopping", []):
        entry = {
            "id": item["id"], "item": item["item"], "qty": item.get("qty", ""),
            "aisle": item.get("aisle") or "Övrigt", "prices": copy.deepcopy(item.get("prices") or {}),
            "estimate_sek": item.get("estimate_sek"), "unsure": bool(item.get("unsure")),
            "reason": item.get("reason", ""), "source": "plan"}
        if not entry["prices"] and entry["estimate_sek"] is None:
            rough_price(entry)  # a row the planner could not price still gets a rough price at once
        state["items"].append(entry)
    for item in (previous or {}).get("items", []):
        gone = set(previous.get("removed", [])) | set(previous.get("checked", []))
        if item.get("source") == "user" and item["id"] not in gone:
            state["items"].append(copy.deepcopy(item))
    sync(state, plan)
    return state


def sync(state, plan):
    """Bring the plan's items in line with the dinners chosen: which are on the list, how much, and for what.

    Returns True when something changed. A price the user typed was for the amount shown then, so it moves
    with the amount.
    """
    state.setdefault("choices", {})
    pick = choices_module.picked(plan, state["choices"])
    used = choices_module.usage(plan, pick)
    rows = {row["id"]: row for row in plan.get("shopping", []) if isinstance(row, dict) and "id" in row}
    changed = False
    for item in state["items"]:
        row = rows.get(item["id"])
        if item.get("source") != "plan" or row is None:
            continue
        uses = used.get(item["id"])
        if uses is None:  # no dinner of the plan uses it: it stays on the list
            fresh = {"active": True, "scale": 1.0, "shown": None, "uses": []}
        elif not uses:
            fresh = {"active": False, "scale": 1.0, "shown": None, "uses": []}
        else:
            scale, shown = choices_module.row_amount(row, uses)
            fresh = {"active": True, "scale": scale, "shown": shown,
                     "uses": ["%s: %s" % (use["meal"], use["recipe"]) for use in uses]}
        before = item.get("scale", 1.0) or 1.0
        if "override_sek" in item and fresh["active"] and fresh["scale"] != before:
            item["override_sek"] = round(item["override_sek"] * fresh["scale"] / before, 2)
            changed = True
        for key, value in fresh.items():
            if item.get(key) != value:
                item[key], changed = value, True
    return changed


def choose(state, plan, meal_id, recipe_id):
    """Pick the dinner for a meal to cook, and bring the list in line with it."""
    meal = next((meal for meal in choices_module.cook_meals(plan) if meal["id"] == meal_id), None)
    if meal is None:
        raise ValueError("%s is not a meal to cook in this plan" % meal_id)
    options = plan_module.options_of(meal)
    if recipe_id not in options:
        raise ValueError("that dinner is not one of the options for %s" % meal_id)
    state.setdefault("choices", {})
    if recipe_id == options[0]:
        state["choices"].pop(meal_id, None)
    else:
        state["choices"][meal_id] = recipe_id
    sync(state, plan)


def next_id(state):
    numbers = [int(item["id"][1:]) for item in state["items"] if re.match(r"^u\d+$", item["id"])]
    return "u%d" % (max(numbers, default=0) + 1)


def find(state, ident):
    for item in state["items"]:
        if item["id"] == ident:
            return item
    raise ValueError("there is no item %r on the list" % ident)


def money(value, label="price"):
    """A rough price from the user: None for empty, else a number of kronor from 0 to 10 000."""
    if value in (None, ""):
        return None
    try:
        number = float(str(value).replace(",", ".")) if not isinstance(value, (int, float)) else float(value)
    except ValueError:
        raise ValueError("the %s must be a number of kronor" % label)
    if isinstance(value, bool) or not 0 <= number <= 10000 or number != number:
        raise ValueError("the %s must be between 0 and 10000 kr" % label)
    return round(number, 2)


def rough_price(item, entries=(), today=None, refresh=False):
    """Give a user item a price at once: the price log has it, or typical.py guesses one.

    The guess is kept apart from the prices (rough_*), so a real price that arrives later, from
    the log or from /meals reprice, always wins. With refresh the amount has changed: the prices
    that came from the log are looked up again for it.
    """
    if refresh:
        looked_up = ("price log", "hemkop.se", "willys.se")  # prices that were for the old amount
        kept = {store: found for store, found in (item.get("prices") or {}).items()
                if not (isinstance(found, dict) and str(found.get("source", "")).startswith(looked_up))}
        kept.update(prices.lookup(item["item"], item.get("qty", ""), entries, today))
        item["prices"] = kept
        item.pop("web_sek", None)
        item.pop("web_note", None)
    rough = typical.estimate(item["item"], item.get("qty", ""), item.get("aisle"))
    item.update(rough_sek=rough["sek"], rough_note=rough["note"], rough_source=rough["source"])


def apply_op(state, op, entries=(), today=None):
    """Change the list as the page asked: add, remove, restore, check, resolve or edit."""
    kind = op.get("op")
    if kind == "add":
        name = " ".join(str(op.get("item") or "").split())
        if not 1 <= len(name) <= 60:
            raise ValueError("give the item a name of up to 60 characters")
        qty = " ".join(str(op.get("qty") or "").split())[:30]
        name, qty = typical.split_amount(name, qty)  # "Mjölk 2 l" typed as one text
        store = op.get("store") or None
        if store is not None and store not in prices.STORES:
            raise ValueError("unknown store %r" % store)
        aisle = op.get("aisle") if op.get("aisle") in plan_module.AISLES else guess_aisle(name)
        item = {"id": next_id(state), "item": name, "qty": qty, "aisle": aisle,
                "prices": prices.lookup(name, qty, entries, today), "estimate_sek": None, "unsure": False,
                "reason": "", "source": "user"}
        rough_price(item, entries, today)
        sek = money(op.get("sek"))
        if sek is not None:
            item["override_sek"] = sek
        if store:
            item["pin"] = store
        state["items"].append(item)
        return item["id"]
    ident = str(op.get("id") or "")
    item = find(state, ident)
    if kind == "remove":
        if ident not in state["removed"]:
            state["removed"].append(ident)
    elif kind == "restore":
        state["removed"] = [other for other in state["removed"] if other != ident]
    elif kind == "check":
        state["checked"] = [other for other in state["checked"] if other != ident]
        if op.get("on") is True:
            state["checked"].append(ident)
    elif kind == "resolve":
        if not item.get("unsure"):
            raise ValueError("only items marked unsure can be answered with have it / buy it")
        if op.get("value") in ("have", "buy"):
            state["resolved"][ident] = op["value"]
        elif op.get("value") in (None, ""):
            state["resolved"].pop(ident, None)
        else:
            raise ValueError("answer have or buy")
    elif kind == "edit":
        if "qty" in op:
            item["qty"] = " ".join(str(op["qty"] or "").split())[:30]
            if item.get("source") == "user":
                rough_price(item, entries, today, refresh=True)
        if "sek" in op:
            sek = money(op["sek"])
            if sek is None:
                item.pop("override_sek", None)
            else:
                item["override_sek"] = sek
        if "store" in op:
            if op["store"] in (None, ""):
                item.pop("pin", None)
            elif op["store"] in prices.STORES:
                item["pin"] = op["store"]
            else:
                raise ValueError("unknown store %r" % op["store"])
    else:
        raise ValueError("unknown change %r" % kind)
    return ident


def merge_reprice(state, reprice):
    """Take the prices the meal planner found for items that had none."""
    changed = 0
    for ident, entry in (reprice or {}).items():
        for item in state["items"]:
            if item["id"] == ident and isinstance(entry, dict) and (entry.get("prices") or entry.get("estimate_sek") is not None):
                item["prices"] = copy.deepcopy(entry.get("prices") or {})
                item["estimate_sek"] = entry.get("estimate_sek")
                item.pop("web_sek", None)  # the newer reading of the offers replaces what a website said
                item.pop("web_note", None)
                changed += 1
    return changed


def number(value):
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def factor(item):
    """How many times the item's qty is to be bought (see sync)."""
    value = item.get("scale")
    return float(value) if number(value) and value > 0 else 1.0


def usable_prices(item, stores):
    """The item's prices per store, for the amount to buy (the price of qty times its scale)."""
    times = factor(item)
    return {store: round(found["sek"] * times, 2) for store, found in (item.get("prices") or {}).items()
            if (store in stores or store == item.get("pin")) and isinstance(found, dict) and number(found.get("sek"))}


def is_rough(item, stores):
    """True when the only price an item has is the rough one from typical.py."""
    return (number(item.get("rough_sek")) and not usable_prices(item, stores) and not number(item.get("web_sek"))
            and not number(item.get("estimate_sek")) and "override_sek" not in item)


def is_unpriced(item, stores):
    return (not usable_prices(item, stores) and not number(item.get("estimate_sek"))
            and not number(item.get("web_sek")) and not number(item.get("rough_sek")) and "override_sek" not in item)


def wanted(state, item):
    """True for an item that is still to buy: on the list for the dinners chosen, not removed, not "have it"."""
    return (item.get("active") is not False and item["id"] not in set(state["removed"])
            and state["resolved"].get(item["id"]) != "have")


def all_ids(state):
    """Every item still to buy: what /meals reprice all prices again."""
    return [item["id"] for item in state["items"] if wanted(state, item)]


def unpriced_ids(state, stores):
    """The items /meals reprice should look up: no price at all, or only the dashboard's rough one."""
    return [item["id"] for item in state["items"]
            if wanted(state, item) and (is_unpriced(item, stores) or is_rough(item, stores))]


def to_choice(item, stores):
    """The item for choose_stores: a compared store's price, else the best estimate there is: a website's price
    (storeweb.py), the planner's estimate, then the rough one of typical.py."""
    found = usable_prices(item, stores)
    estimate = item.get("web_sek")
    if not number(estimate):
        estimate = item.get("estimate_sek")
    if not number(estimate):
        estimate = item["rough_sek"] if is_rough(item, stores) else None
    if number(estimate):
        estimate = round(estimate * factor(item), 2)
    return {"id": item["id"], "prices": found, "estimate": estimate, "pin": item.get("pin")}


def compute(state, settings, budget=None):
    """Rows and totals for the list: where to buy each item, what it costs, and what the stops save."""
    stores = [store for store in settings.get("stores") or [] if store in prices.STORES] or prices.STORES[:4]
    max_stores = int(settings.get("max_stores") or 2)
    min_saving = float(settings.get("min_saving") if settings.get("min_saving") is not None else 25)
    removed, checked, resolved = set(state["removed"]), set(state["checked"]), state["resolved"]

    def status(item):
        if item.get("active") is False:
            return "off"  # none of the dinners chosen uses it
        if item["id"] in removed:
            return "removed"
        if item.get("unsure"):
            return {"have": "have", "buy": "buy"}.get(resolved.get(item["id"]), "unsure")
        return "buy"

    live = [item for item in state["items"] if status(item) == "buy"]
    chosen = prices.choose_stores([to_choice(item, stores) for item in live], stores, max_stores, min_saving)
    assigned = dict(chosen["assign"])
    for item in state["items"]:
        if status(item) == "unsure":
            assigned[item["id"]] = prices.assign_item(to_choice(item, stores), chosen["stores"], chosen["primary"])

    rows = []
    for item in state["items"]:
        mode, found = status(item), assigned.get(item["id"])
        row = {"id": item["id"], "item": item["item"], "qty": item.get("shown") or item.get("qty", ""),
               "aisle": item.get("aisle") or "Övrigt", "uses": list(item.get("uses") or []),
               "source": item.get("source", "plan"), "state": mode, "removed": mode == "removed",
               "resolved": resolved.get(item["id"]), "unsure": mode == "unsure", "reason": item.get("reason", ""),
               "checked": item["id"] in checked, "pinned": item.get("pin"), "store": None, "sek": None,
               "tag": "ESTIMATED", "kind": "none", "compared": False, "alternatives": {}, "source_note": "",
               "override": "override_sek" in item, "rough": False, "web": False}
        if found and mode in ("buy", "unsure"):
            row.update(store=found["store"], sek=found["sek"], kind=found["kind"])
            if found["kind"] == "estimate" and is_rough(item, stores):
                row.update(rough=True, source_note=item.get("rough_note", ""))
            elif found["kind"] == "estimate" and number(item.get("web_sek")):
                row.update(web=True, source_note=item.get("web_note", ""))
            known = (item.get("prices") or {}).get(found["store"])
            if found["kind"] == "price" and isinstance(known, dict) and known.get("tag") in prices.TAGS:
                row["tag"], row["source_note"] = known["tag"], known.get("source", "")
                row["web"] = str(row["source_note"]).split(" ")[0] in ("hemkop.se", "willys.se")
            row["compared"] = found["kind"] == "price" and len(usable_prices(item, stores)) > 1
            row["alternatives"] = dict(sorted(usable_prices(item, stores).items(), key=lambda pair: pair[1]))
        if "override_sek" in item and mode in ("buy", "unsure"):
            row.update(sek=item["override_sek"], tag="ESTIMATED", kind="override", source_note="typed by you")
            row["store"] = row["store"] or chosen["primary"]
        rows.append(row)

    counted = [row for row in rows if row["state"] == "buy"]
    order = list(chosen["stores"]) + [row["store"] for row in counted if row["store"] not in chosen["stores"]]
    by_store = []
    for store in dict.fromkeys(name for name in order if name):
        mine = [row for row in counted if row["store"] == store]
        if mine:
            by_store.append({"store": store, "count": len(mine),
                             "total": round(sum(row["sek"] or 0 for row in mine), 2),
                             "uncompared": sum(row["kind"] in ("estimate", "outside", "none") for row in mine)})
    total = round(sum(row["sek"] or 0 for row in counted), 2)
    unpriced = sum(row["sek"] is None for row in counted)
    rough = [row for row in counted if row["rough"] and row["kind"] != "override"]
    exact = bool(counted) and not unpriced and all(row["tag"] == "VERIFIED" for row in counted)
    saving = max(round(chosen["single"]["cost"] - chosen["cost"], 2), 0)
    return {
        "rows": rows, "by_store": by_store, "stores": chosen["stores"], "primary": chosen["primary"],
        "total": total, "total_tag": "VERIFIED" if exact else "ESTIMATED",
        "unsure_total": round(sum(row["sek"] or 0 for row in rows if row["state"] == "unsure"), 2),
        "unpriced": unpriced, "rough": len(rough), "rough_total": round(sum(row["sek"] or 0 for row in rough), 2),
        "budget": budget,
        "remaining": None if budget is None else round(budget - total, 2),
        "single": chosen["single"], "saving": saving,
        "all_stores_saving": max(round(chosen["cost"] - chosen["all_cost"], 2), 0),
        "bought": sum(row["checked"] for row in counted), "count": len(counted),
        "settings": {"stores": stores, "max_stores": max_stores, "min_saving": min_saving},
    }


def format_text(computed, title="Shopping list"):
    """The list as plain text, per store, to paste into Notes."""
    out = [title]
    rows = [row for row in computed["rows"] if row["state"] == "buy"]
    for entry in computed["by_store"]:
        mine = sorted((row for row in rows if row["store"] == entry["store"]),
                      key=lambda row: (plan_module.aisle_order(row["aisle"]), row["item"].lower()))
        out += ["", "%s (about %d kr)" % (entry["store"], round(entry["total"]))]
        for row in mine:
            cost = "no price yet" if row["sek"] is None else "%d kr" % round(row["sek"])
            out.append("[%s] %s - %s" % ("x" if row["checked"] else " ", ("%s %s" % (row["item"], row["qty"])).strip(), cost))
    leftovers = [row for row in rows if not row["store"]]
    if leftovers:
        out += ["", "No store chosen"] + ["[ ] %s" % ("%s %s" % (row["item"], row["qty"])).strip() for row in leftovers]
    unsure = [row for row in computed["rows"] if row["state"] == "unsure"]
    if unsure:
        out += ["", "Check at home first (about %d kr if you need them)" % round(computed["unsure_total"])]
        out += ["- %s - %s" % (("%s %s" % (row["item"], row["qty"])).strip(), row["reason"] or "not sure") for row in unsure]
    out += ["", "Total about %d kr" % round(computed["total"])]
    return "\n".join(out) + "\n"
