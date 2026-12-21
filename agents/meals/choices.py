"""Which dinner is chosen for each meal to cook, and what that does to the shopping list.

A plan has a few meals to cook (meals_to_cook), each offering up to three dinners (options). The household
picks one for each meal on the dashboard: state/meals/shopping.json keeps the picks as "choices":
{meal id: recipe id}, and a meal nobody has chosen for keeps the recommended dinner (the meal's
recipe_id). Everything on the list that comes from the plan follows from the dinners:

  * a shopping row that some recipe uses is on the list only while a chosen recipe uses it;
  * its amount is what the chosen recipes need together, rounded up to whole packs, and its price
    grows or shrinks with it;
  * a row no recipe uses (something the planner added on its own) is always on the list.

A recipe uses a row through its "buy" ingredients (the ingredient's "row" is the row's id; an older
plan is matched by name) and, for a row the user has to check at home, through its "home" ingredients.
Amounts are read with prices.parse_qty, so "600 g", "2 dl" and "3 st" add up; an amount that does not
(or is in another unit than the row) still counts as one pack. Standard library only.
"""

import math
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from agents.meals import plan as plan_module  # noqa: E402
from agents.meals import prices  # noqa: E402


def cook_meals(plan):
    """The meals to cook that can be told apart (they have an id), in the order to cook them."""
    return [meal for meal in plan_module.meals_of(plan) if isinstance(meal.get("id"), str)]


def picked(plan, choices=None):
    """{meal id: recipe id}: the dinner chosen for each meal, the recommended one unless a valid other is chosen."""
    choices = choices if isinstance(choices, dict) else {}
    out = {}
    for meal in cook_meals(plan):
        options = plan_module.options_of(meal)
        wanted = choices.get(meal["id"])
        out[meal["id"]] = wanted if wanted in options else (options[0] if options else None)
    return out


def recipe_links(plan):
    """{recipe id: [(row id, amount text)]}: the shopping rows each recipe's ingredients come from."""
    shop = plan.get("shopping") if isinstance(plan, dict) else None
    rows = [row for row in shop or [] if isinstance(row, dict) and isinstance(row.get("id"), str)
            and plan_module.is_text(row.get("item"))]
    by_id = {}
    for row in rows:
        by_id.setdefault(row["id"], row)
    out = {}
    for recipe in plan.get("recipes", []) if isinstance(plan.get("recipes"), list) else []:
        if not isinstance(recipe, dict) or not isinstance(recipe.get("id"), str):
            continue
        found = []
        for line in recipe.get("ingredients") if isinstance(recipe.get("ingredients"), list) else []:
            if not isinstance(line, dict) or not plan_module.is_text(line.get("item")):
                continue
            row = None
            if line.get("from") == "buy":
                row = by_id.get(line.get("row")) if isinstance(line.get("row"), str) else None
                row = row or next((other for other in rows if plan_module.same_food(line["item"], other["item"])), None)
            elif line.get("from") == "home":  # only a row the user has to check at home stands for something at home
                row = next((other for other in rows if other.get("unsure")
                            and plan_module.same_food(line["item"], other["item"])), None)
            if row is not None:
                found.append((row["id"], line.get("amount")))
        out[recipe["id"]] = found
    return out


def usage(plan, pick):
    """{row id: [what the picked dinners need]} for every row some recipe uses; [] when none of them is picked.

    A use is {"meal", "recipe", "amount"}: the meal's name (Meal 2), the dinner and the amount text of the ingredient.
    """
    links = recipe_links(plan)
    used = {row_id: [] for found in links.values() for row_id, _ in found}
    recipes = plan_module.recipes_by_id(plan)
    for number, meal in enumerate(cook_meals(plan), 1):
        recipe_id = pick.get(meal["id"])
        for row_id, amount in links.get(recipe_id, []):
            used[row_id].append({"meal": "Meal %d" % number,
                                 "recipe": recipes.get(recipe_id, {}).get("name", recipe_id), "amount": amount})
    return used


def trim(value):
    return ("%.2f" % value).rstrip("0").rstrip(".")


def amount_text(value, family):
    """750 mass -> '750 g'; 1500 mass -> '1.5 kg'; 250 volume -> '2.5 dl'; 3 count -> '3 st'."""
    if family == "mass":
        return "%s kg" % trim(value / 1000) if value >= 1000 else "%s g" % trim(value)
    if family == "volume":
        if value >= 1000:
            return "%s l" % trim(value / 1000)
        return "%s dl" % trim(value / 100) if value >= 100 else "%s ml" % trim(value)
    return "%s st" % trim(value)


def row_amount(row, uses):
    """(scale, shown): how many times the row's qty to buy for these uses, and how to write the amount.

    The smallest amount that can be bought is the row's pack (its qty unless it names a smaller pack, like
    100 g for something sold by weight). shown is None while the row's own qty reads right.
    """
    reference = prices.parse_qty(row.get("qty"))
    size = prices.parse_qty(row.get("pack")) if row.get("pack") else reference
    if reference is None or size is None or size[1] != reference[1] or size[0] <= 0 or reference[0] <= 0:
        return 1.0, None
    total = 0.0
    for use in uses:
        amount = prices.parse_qty(use.get("amount"))
        if amount is not None and amount[1] == reference[1]:
            total += amount[0]
    packs = max(math.ceil(total / size[0] - 1e-9), 1)  # an amount that cannot be added up still needs a pack
    scale = round(packs * size[0] / reference[0], 6)
    if abs(size[0] - reference[0]) < 1e-9:
        return scale, (None if packs == 1 else "%d × %s" % (packs, row["qty"]))
    return scale, amount_text(packs * size[0], reference[1])
