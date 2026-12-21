"""Made-up meal planner data for the tests."""

import copy

REQUEST = {
    "id": "req-20261220-100000", "status": "requested", "week_of": "2026-12-21", "budget_sek": 1600,
    "matlador": 4, "max_cook_min": 40, "stores": ["ICA", "Willys", "Coop", "Hemköp"], "max_stores": 2,
    "min_saving": 25,
    "at_home_text": "Spenat 1 påse (öppnad)\nCrème fraîche, öppnad förpackning\nFrysta ärtor ½ påse\nFrysta bär",
    "favorites": {"include": [2], "skip": []},
}


def price(sek, tag="VERIFIED", source="matpriskollen.se 2026-12-20"):
    found = {"sek": sek, "tag": tag}
    if tag != "ESTIMATED":
        found["source"] = source
    return found


PLAN = {
    "plan_id": "req-20261220-100000", "week_of": "2026-12-21", "generated": "2026-12-20", "budget_sek": 1600,
    "summary": {"estimated_total_sek": 410, "store_strategy": "Willys for chicken, ICA for salmon.",
                "price_flags": ["Laxfilé is 12 % above the logged average"], "notes": [],
                "blocked_sources": ["matpriskollen.se had no offer for crème fraîche"]},
    "inventory": {
        "confirmed": [
            {"item": "Spenat", "qty": "1 opened bag", "where": "fridge", "use_meal": "Meal 1"},
            {"item": "Frysta ärtor", "qty": "~half bag"}],  # no "where": the lines do not say it
        "unsure": [{"item": "Crème fraîche", "qty": "", "where": "fridge", "reason": "no amount typed"}],
        "unused": [{"item": "Frysta bär", "note": "keep for smoothies"}]},
    "meals_to_cook": [
        {"id": "m1", "dinner": "Indian lentil dhal with spinach", "recipe": 2, "recipe_id": "r1",
         "on_hand": ["Spenat", "Röd lök"], "portions_packed": 2, "cook_min": 35},
        {"id": "m2", "dinner": "Lemon-cream salmon with rice", "recipe": 10, "recipe_id": "r2", "on_hand": [],
         "portions_packed": 2, "cook_min": 30},
        {"id": "m3", "dinner": "Creamy tomato pasta with chicken", "recipe": 7, "recipe_id": "r3",
         "on_hand": ["Frysta ärtor"], "portions_packed": 2, "cook_min": 25}],
    "recipes": [
        {"id": "r1", "n": 2, "name": "Indian lentil dhal", "use": "direct", "note": "chili at the table",
         "source_name": "ICA", "source_url": "https://www.ica.se/recept/dhal-indisk-linsgryta-614423/",
         "photo_from": "https://www.koket.se/dhal-med-spenat", "serves": "2 adults, toddler, baby and 2 matlådor",
         "time_min": 35, "baby": "Mash the dhal and skip the chili.", "toddler": "Serve with rice and soft bread.",
         "ingredients": [
             {"item": "Röda linser", "amount": "300 g", "from": "buy"},
             {"item": "Spenat", "amount": "200 g", "from": "home"},
             {"item": "Röd lök", "amount": "1 st", "from": "staple"},
             {"item": "Krossade tomater", "amount": "400 g", "from": "staple"},
             {"item": "Garam masala", "amount": "2 tsk", "from": "staple"}],
         "steps": ["Fry the chopped onion and the spices in oil for two minutes.",
                   "Add the rinsed lentils, the tomatoes and 6 dl water, and simmer for 20 minutes.",
                   "Stir in the spinach, cook for two more minutes and serve with rice."],
         "tips": ["Keep the chili for the table."]},
        {"id": "r2", "n": 10, "name": "Lemon-cream salmon", "use": "adapted", "note": "shrimp added after reheating",
         "source_name": "Köket", "source_url": "https://www.koket.se/lax-i-kramig-citronsas-med-rakor-och-pressad-potatis",
         "photo_from": None, "serves": "2 adults, toddler, baby and 2 matlådor", "time_min": 30,
         "baby": "Flake the salmon, mash the potato.", "toddler": "Bite-sized pieces.",
         "ingredients": [
             {"item": "Laxfilé", "amount": "600 g", "from": "buy"},
             {"item": "Crème fraîche", "amount": "2 dl", "from": "home"},
             {"item": "Ris", "amount": "4 dl", "from": "staple"},
             {"item": "Smör", "amount": "1 msk", "from": "staple"}],
         "steps": ["Cook the rice as the packet says.", "Fry the salmon in butter for 3 minutes on each side.",
                   "Stir the crème fraîche with lemon juice and pour it over the fish."]},
        {"id": "r3", "n": 7, "name": "Creamy tomato pasta", "use": "adapted", "note": "with chicken",
         "source_name": "Zeinas kitchen",
         "source_url": "https://zeinaskitchen.se/kramig-pasta-i-tomatsas-middag-pa-30-min/", "photo_from": None,
         "serves": "2 adults, toddler and baby", "time_min": 25,
         "baby": "Shred the chicken.", "toddler": "Short pasta.",
         "ingredients": [
             {"item": "Kycklingfilé", "amount": "500 g", "from": "buy"},
             {"item": "Frysta ärtor", "amount": "1 dl", "from": "home"},
             {"item": "Pasta", "amount": "400 g", "from": "staple"},
             {"item": "Krossade tomater", "amount": "400 g", "from": "staple"},
             {"item": "Vitlök", "amount": "2 klyftor", "from": "staple"}],
         "steps": ["Boil the pasta.", "Fry the chicken in strips, add garlic and the tomatoes, and simmer for 10 minutes.",
                   "Stir in the peas and the pasta and serve."]}],
    "shopping": [
        {"id": "s1", "item": "Kycklingfilé", "qty": "1 kg", "aisle": "Fågel",
         "prices": {"Willys": price(69), "ICA": price(99), "Coop": price(85, "HISTORICAL", "receipt 2026-12-10")},
         "estimate_sek": None, "unsure": False, "reason": ""},
        {"id": "s2", "item": "Röda linser", "qty": "500 g", "aisle": "Torrvaror & konserver",
         "prices": {"ICA": price(22), "Willys": price(19)}, "estimate_sek": None, "unsure": False, "reason": ""},
        {"id": "s3", "item": "Laxfilé", "qty": "600 g", "aisle": "Fisk & skaldjur",
         "prices": {"Willys": price(140), "ICA": price(110), "Coop": price(130)},
         "estimate_sek": None, "unsure": False, "reason": ""},
        {"id": "s4", "item": "Crème fraîche", "qty": "2 dl", "aisle": "Mejeri & ägg", "prices": {},
         "estimate_sek": 22, "unsure": True, "reason": "no amount typed"},
        {"id": "s5", "item": "Ägg", "qty": "12 st", "aisle": "Mejeri & ägg", "prices": {},
         "estimate_sek": 38, "unsure": False, "reason": ""}],
    "logistics": {"order": ["Cook the dhal first."], "containers": ["4 x 500 ml"],
                  "storage": ["Fridge 3 days, freezer 3 months"], "reheating": ["Microwave 3 min, stir halfway"]},
}


def plan(**changes):
    result = copy.deepcopy(PLAN)
    result.update(changes)
    return result


def recipe(ident, name, ingredients, **changes):
    """A recipe on offer: it carries its own baby and toddler version."""
    result = {"id": ident, "n": None, "name": name, "use": "new", "source_name": "Köket",
              "source_url": "https://www.koket.se/" + ident, "photo_from": None,
              "serves": "2 adults, toddler, baby and 2 matlådor", "time_min": 30, "ingredients": ingredients,
              "steps": ["Prepare everything.", "Cook it and serve it."],
              "baby": "Mash it with a fork.", "toddler": "Bite-sized pieces."}
    result.update(changes)
    return result


def plan_with_options():
    """PLAN with three dinners to choose from for each meal to cook and the shopping rows for all of them.

    m1 r1 (recommended) / r4 chicken curry / r5 omelette; m2 r2 / r6 fish soup / r7 egg rice; m3 r3 / r8
    fajita bowl / r9 lentil soup. Every bought ingredient names its row (s1 chicken 1 kg, s2 lentils 500 g, s3
    salmon 600 g, s5 eggs 12 st, s6 coconut milk 400 ml, s7 potatoes 1 kg, s8 peppers 3 st, s4 crème fraîche to
    check at home); s9 is a row no dinner uses.
    """
    result = plan()
    for meal, options in zip(result["meals_to_cook"], (["r1", "r4", "r5"], ["r2", "r6", "r7"], ["r3", "r8", "r9"])):
        meal["options"] = options
    for ident in ("r1", "r2", "r3"):
        recipe_ = next(one for one in result["recipes"] if one["id"] == ident)
        for line in recipe_["ingredients"]:
            if line["from"] == "buy":
                line["row"] = {"Röda linser": "s2", "Laxfilé": "s3", "Kycklingfilé": "s1"}[line["item"]]
    result["recipes"] += [
        recipe("r4", "Chicken curry with rice", [
            {"item": "Kycklingfilé", "amount": "600 g", "from": "buy", "row": "s1"},
            {"item": "Kokosmjölk", "amount": "400 ml", "from": "buy", "row": "s6"},
            {"item": "Ris", "amount": "4 dl", "from": "staple"}], n=None),
        recipe("r5", "Spinach omelette", [
            {"item": "Ägg", "amount": "8 st", "from": "buy", "row": "s5"},
            {"item": "Spenat", "amount": "200 g", "from": "home"},
            {"item": "Smör", "amount": "1 msk", "from": "staple"}]),
        recipe("r6", "Creamy fish soup", [
            {"item": "Laxfilé", "amount": "400 g", "from": "buy", "row": "s3"},
            {"item": "Potatis", "amount": "500 g", "from": "buy", "row": "s7"},
            {"item": "Smör", "amount": "1 msk", "from": "staple"}]),
        recipe("r7", "Egg fried rice", [
            {"item": "Ägg", "amount": "6 st", "from": "buy", "row": "s5"},
            {"item": "Frysta ärtor", "amount": "1 dl", "from": "home"},
            {"item": "Ris", "amount": "4 dl", "from": "staple"}]),
        recipe("r8", "Chicken fajita bowl", [
            {"item": "Kycklingfilé", "amount": "400 g", "from": "buy", "row": "s1"},
            {"item": "Paprika", "amount": "2 st", "from": "buy", "row": "s8"},
            {"item": "Ris", "amount": "4 dl", "from": "staple"}]),
        recipe("r9", "Red lentil soup", [
            {"item": "Röda linser", "amount": "200 g", "from": "buy", "row": "s2"},
            {"item": "Crème fraîche", "amount": "1 dl", "from": "home"},
            {"item": "Vitlök", "amount": "2 klyftor", "from": "staple"}])]
    result["shopping"] += [
        {"id": "s6", "item": "Kokosmjölk", "qty": "400 ml", "aisle": "Torrvaror & konserver", "prices": {},
         "estimate_sek": 18, "unsure": False, "reason": ""},
        {"id": "s7", "item": "Potatis", "qty": "1 kg", "pack": "250 g", "aisle": "Frukt & grönt",
         "prices": {"ICA": price(20)}, "estimate_sek": None, "unsure": False, "reason": ""},
        {"id": "s8", "item": "Paprika", "qty": "3 st", "aisle": "Frukt & grönt", "prices": {},
         "estimate_sek": 21, "unsure": False, "reason": ""},
        {"id": "s9", "item": "Bröd", "qty": "1 st", "aisle": "Bröd", "prices": {}, "estimate_sek": 30,
         "unsure": False, "reason": ""}]
    return result


def store(chain, name, number):
    """A store as the dashboard keeps it, with a made-up Matpriskollen address."""
    slug = name.lower().replace(" ", "-").replace("ö", "o").replace("ä", "a").replace("å", "a")
    return {"chain": chain, "name": name,
            "url": "https://matpriskollen.se/butiker/%s--%08d-0000-4000-8000-000000000000" % (slug, number)}


ICA = store("ICA", "ICA Maxi Testgatan", 1)
WILLYS = store("Willys", "Willys Testtorget", 2)
COOP = store("Coop", "Coop Testplan", 3)
HEMKOP = store("Hemköp", "Hemköp Testhallen", 4)
STORES = [ICA, WILLYS, COOP, HEMKOP, store("Willys", "Willys Testhamnen", 5)]


def request(**changes):
    result = copy.deepcopy(REQUEST)
    result.update(changes)
    return result
