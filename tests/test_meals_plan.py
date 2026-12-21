"""The plan checks: structure, honest prices and the family's diet. All data is made up."""

import copy
import json
import os
import subprocess
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from agents.meals import plan as checks  # noqa: E402
from tests import fixtures_meals as fx  # noqa: E402


def problems(plan=None, request=None):
    return checks.validate(plan if plan is not None else fx.plan(), request)


class Structure(unittest.TestCase):
    def test_a_good_plan_has_no_errors(self):
        errors, warnings = problems(request=fx.request())
        self.assertEqual((errors, warnings), ([], []))

    def test_missing_parts_are_named(self):
        broken = fx.plan()
        del broken["meals_to_cook"], broken["logistics"]
        errors, _ = problems(broken)
        self.assertEqual(errors, ["meals_to_cook: missing", "logistics: missing"])

    def test_every_cooked_dinner_needs_a_baby_and_toddler_version(self):
        broken = fx.plan()
        broken["recipes"][0]["baby"] = ""
        del broken["recipes"][1]["toddler"]
        errors, _ = problems(broken)
        self.assertEqual(len(errors), 2)
        self.assertTrue(all("baby and toddler" in message for message in errors))

    def test_an_unsure_item_needs_its_reason(self):
        broken = fx.plan()
        broken["shopping"][3]["reason"] = ""
        broken["inventory"]["unsure"][0]["reason"] = " "
        errors, _ = problems(broken)
        self.assertEqual(len(errors), 2)

    def test_where_an_item_is_kept_is_optional_but_must_be_a_known_place_when_given(self):
        plan = fx.plan()
        self.assertNotIn("where", plan["inventory"]["confirmed"][1])  # the typed list does not say where things are
        self.assertEqual(problems(plan)[0], [])
        for place in ("", None):
            plan["inventory"]["confirmed"][1]["where"] = place
            self.assertEqual(problems(plan)[0], [], place)
        plan["inventory"]["confirmed"][1]["where"] = "freezer"
        plan["inventory"]["unsure"][0]["where"] = "garage"
        errors, _ = problems(plan)
        self.assertEqual(len(errors), 1)
        self.assertIn("inventory.unsure[0]", errors[0])

    def test_prices_must_be_labelled_and_sourced(self):
        broken = fx.plan()
        broken["shopping"][0]["prices"]["Willys"] = {"sek": 69}
        broken["shopping"][1]["prices"]["ICA"] = {"sek": 22, "tag": "VERIFIED"}
        broken["shopping"][2]["prices"]["Willys"] = {"sek": 120, "tag": "GUESS"}
        errors, _ = problems(broken)
        self.assertEqual(len(errors), 3)
        broken = fx.plan()
        broken["shopping"][1]["prices"]["ICA"] = {"sek": 22, "tag": "ESTIMATED"}  # an estimate needs no source
        self.assertEqual(problems(broken)[0], [])

    def test_ids_are_unique_and_leave_u_for_the_user(self):
        broken = fx.plan()
        broken["shopping"][1]["id"] = "s1"
        broken["shopping"][2]["id"] = "u3"
        errors, _ = problems(broken)
        self.assertEqual(len(errors), 2)

    def test_an_item_without_any_price_is_a_warning(self):
        plan = fx.plan()
        plan["shopping"][4]["estimate_sek"] = None
        errors, warnings = problems(plan)
        self.assertEqual(errors, [])
        self.assertEqual(len(warnings), 1)
        self.assertIn("no price", warnings[0])

    def test_the_plan_must_answer_the_request(self):
        errors, warnings = problems(fx.plan(plan_id="req-other"), fx.request())
        self.assertEqual(len(errors), 1)
        request = fx.request(matlador=10, budget_sek=1200, dinner_options=3)
        errors, warnings = problems(request=request)
        self.assertEqual(errors, [])
        self.assertEqual(len(warnings), 3)  # one recipe a meal, not three; only 4 of 10 lunchboxes; the budget differs

    def test_over_budget_is_a_warning(self):
        plan = fx.plan()
        plan["summary"]["estimated_total_sek"] = 1700
        self.assertEqual(problems(plan)[0], [])
        self.assertIn("above the budget", problems(plan)[1][0])

    def test_reprice_answers_are_checked(self):
        good = {"u1": {"prices": {"ICA": fx.price(30)}, "estimate_sek": None}}
        self.assertEqual(checks.validate_reprice(good, {"u1"}), [])
        self.assertEqual(len(checks.validate_reprice(good, {"s1"})), 1)
        self.assertEqual(len(checks.validate_reprice({"u1": {"prices": {"ICA": {"sek": 3}}}}, {"u1"})), 1)
        self.assertEqual(len(checks.validate_reprice([])), 1)


class Diet(unittest.TestCase):
    def test_red_meat_is_found_in_swedish_and_english(self):
        for text in ("Fläskfilé med potatis", "Spaghetti med bacon", "Falukorv stroganoff", "Köttbullar och potatismos",
                     "Nötfärs", "Lammgryta", "Kalvfilé", "Älgburgare", "Pulled pork", "Julskinka", "Chorizo",
                     "Hot dog", "Leverpastej", "Svinfilé"):
            with self.subTest(text=text):
                self.assertTrue(checks.red_meat_hits(text), text)

    def test_the_substitutes_and_look_alikes_are_fine(self):
        for text in ("Turkey-bacon carbonara", "Kalkonbacon", "Turkey bacon", "Vegokorv", "Kycklingkorv",
                     "Kalkonköttbullar", "Kycklingfärs", "Sojafärs", "Hjortronsylt", "Hasselnötter", "Valnöt",
                     "Hamburgerbröd", "Champinjoner", "Lax i ugn", "Vegetarisk lasagne", "Quornbitar"):
            with self.subTest(text=text):
                self.assertEqual(checks.red_meat_hits(text), [], text)

    def test_high_mercury_fish_is_found(self):
        for text in ("Grillad svärdfisk", "Gädda i ugn", "Stekt abborre", "Färsk tonfisk", "Tonfiskbiff", "Tuna steak"):
            with self.subTest(text=text):
                self.assertTrue(checks.mercury_hits(text), text)
        for text in ("Lax", "Torsk", "Sill", "Makrill", "Tonfisk på burk", "Sej"):
            self.assertEqual(checks.mercury_hits(text), [], text)

    def test_dinners_matlådor_leftovers_and_shopping_are_all_checked(self):
        plan = fx.plan()
        plan["meals_to_cook"][0]["dinner"] = "Fläskfilé med potatis"
        plan["meals_to_cook"][1]["on_hand"] = ["Nötfärs"]
        plan["recipes"][2]["matlada"] = "Köttbullar"
        plan["shopping"][0]["item"] = "Bacon"
        plan["recipes"][0]["name"] = "Lammgryta"
        errors, _ = problems(plan)
        self.assertEqual(len([message for message in errors if "red meat" in message]), 5)

    def test_ingredients_steps_and_tips_are_checked_too(self):
        plan = fx.plan()
        plan["recipes"][0]["ingredients"].append({"item": "Fläskfilé", "amount": "300 g", "from": "buy"})
        plan["recipes"][1]["steps"][0] = "Fry the bacon until crisp."
        plan["recipes"][2]["tips"] = ["Serve with Köttbullar."]
        plan["recipes"][1]["ingredients"][0]["item"] = "Svärdfisk"
        errors, _ = problems(plan)
        self.assertTrue(any("ingredients[5].item" in m and "red meat" in m for m in errors), errors)
        self.assertTrue(any("steps[0]" in m and "red meat" in m for m in errors), errors)
        self.assertTrue(any("tips[0]" in m and "red meat" in m for m in errors), errors)
        self.assertTrue(any("high-mercury" in m for m in errors), errors)

    def test_notes_may_mention_what_is_left_out(self):
        plan = fx.plan()
        plan["summary"]["notes"] = ["No pork or beef this week."]
        plan["meals_to_cook"][0]["notes"] = "Skips the bacon from the recipe."
        self.assertEqual(problems(plan)[0], [])

    def test_fresh_tuna_is_an_error_and_canned_tuna_a_warning(self):
        plan = fx.plan()
        plan["shopping"][4]["item"] = "Färsk tonfisk"  # the eggs: no recipe uses them
        self.assertEqual(len(problems(plan)[0]), 1)
        plan["shopping"][4]["item"] = "Tonfisk på burk"
        errors, warnings = problems(plan)
        self.assertEqual((errors, len(warnings)), ([], 1))


def recipe_errors(change, request=None):
    plan = fx.plan()
    change(plan)
    return problems(plan, request)


class Recipes(unittest.TestCase):
    def test_a_recipe_needs_its_amounts_steps_serving_and_time(self):
        def strip(plan):
            recipe = plan["recipes"][0]
            del recipe["steps"], recipe["serves"]
            recipe["time_min"] = 0
            recipe["ingredients"] = [{"item": "Röda linser", "from": "buy"}]
        errors, _ = recipe_errors(strip)
        for part in ("steps", "serves", "time_min", "ingredients"):
            self.assertTrue(any("recipes[r1]." + part in message for message in errors), (part, errors))

    def test_every_ingredient_needs_an_amount_and_a_known_origin(self):
        def change(plan):
            lines = plan["recipes"][0]["ingredients"]
            lines[0]["amount"] = " "
            lines[1]["from"] = "garden"
            del lines[2]["from"]
            lines[3]["item"] = ""
        errors, _ = recipe_errors(change)
        self.assertEqual(len(errors), 4, errors)

    def test_an_amount_with_no_number_is_a_warning_unless_it_is_a_pinch(self):
        def vague(plan):
            plan["recipes"][0]["ingredients"][2]["amount"] = "some"
            plan["recipes"][0]["ingredients"][4]["amount"] = "en nypa"
        errors, warnings = recipe_errors(vague)
        self.assertEqual(errors, [])
        self.assertEqual(len(warnings), 1)
        self.assertIn("Röd lök", warnings[0])

    def test_something_to_buy_must_be_on_the_shopping_list(self):
        errors, _ = recipe_errors(lambda plan: plan["recipes"][0]["ingredients"].append(
            {"item": "Kokosmjölk", "amount": "4 dl", "from": "buy"}))
        self.assertEqual(len(errors), 1)
        self.assertIn("Kokosmjölk", errors[0])
        self.assertIn("shopping list", errors[0])

    def test_compound_and_plural_names_still_match_the_shopping_list(self):
        def rename(plan):
            plan["shopping"][0]["item"] = "Kycklingfilé, färsk"
            plan["shopping"][1]["item"] = "Linser röda"
            plan["recipes"][1]["ingredients"][0]["item"] = "Lax"
        self.assertEqual(recipe_errors(rename)[0], [])

    def test_something_from_home_must_be_in_the_inventory(self):
        errors, _ = recipe_errors(lambda plan: plan["recipes"][0]["ingredients"].append(
            {"item": "Kokosmjölk", "amount": "4 dl", "from": "home"}))
        self.assertEqual(len(errors), 1)
        self.assertIn("did not type it", errors[0])

    def test_an_unsure_inventory_item_counts_as_at_home(self):
        self.assertEqual(recipe_errors(lambda plan: None)[0], [])  # the crème fraîche of the salmon is unsure

    def test_only_pantry_staples_may_be_marked_staple(self):
        errors, _ = recipe_errors(lambda plan: plan["recipes"][0]["ingredients"].append(
            {"item": "Saffran", "amount": "1 g", "from": "staple"}))
        self.assertEqual(len(errors), 1)
        self.assertIn("pantry staples", errors[0])

    def test_a_meal_must_name_a_recipe_that_exists(self):
        def change(plan):
            del plan["meals_to_cook"][0]["recipe_id"]
            plan["meals_to_cook"][1]["recipe_id"] = "r9"
        errors, _ = recipe_errors(change)
        self.assertEqual(len(errors), 2)

    def test_a_recipe_nobody_cooks_is_a_warning(self):
        plan = fx.plan()
        extra = copy.deepcopy(plan["recipes"][0])
        extra["id"] = "r4"
        plan["recipes"].append(extra)
        errors, warnings = problems(plan)
        self.assertEqual(errors, [])
        self.assertIn("is not offered by any meal", warnings[0])

    def test_ids_are_unique(self):
        plan = fx.plan()
        plan["recipes"][1]["id"] = "r1"
        self.assertEqual(len(problems(plan)[0]), 2)  # the duplicate, and the salmon day's r2 is gone

    def test_links_must_be_https_addresses(self):
        for link in ("http://www.koket.se/x", "javascript:alert(1)", "https://user@koket.se/x", "koket.se/x", "",
                     "https://koket.se:8443/x", 5):
            with self.subTest(link=link):
                errors, _ = recipe_errors(lambda plan: plan["recipes"][0].update(source_url=link))
                self.assertTrue(any("source_url" in message for message in errors), (link, errors))
        errors, _ = recipe_errors(lambda plan: plan["recipes"][1].update(source_url=None, photo_from=None))
        self.assertEqual(errors, [])

    def test_a_dish_with_no_page_is_warned_about_because_it_gets_no_photo(self):
        _, warnings = recipe_errors(lambda plan: plan["recipes"][1].update(source_url=None, photo_from=None))
        self.assertTrue(any("no photo" in message for message in warnings))

    def test_the_favourites_the_request_asked_for_or_skipped_are_compared(self):
        request = fx.request()
        request["favorites"] = {"include": [2, 5], "skip": [7]}
        _, warnings = problems(request=request)
        self.assertTrue(any("favourite 5" in message and "include" in message for message in warnings), warnings)
        self.assertTrue(any("favourite 7" in message and "skip" in message for message in warnings), warnings)

    def test_confirmed_items_must_come_from_what_the_user_typed(self):
        request = fx.request(at_home_text="Mjölk")
        _, warnings = problems(request=request)
        self.assertTrue(any("Spenat" in message and "typed" in message for message in warnings), warnings)
        self.assertEqual([m for m in problems(request=fx.request())[1]], [])


def week_plan(**changes):
    """The fixture's three meals to cook: 6 dinner portions and 6 lunchboxes."""
    plan = fx.plan()
    plan.update(changes)
    return plan


def week_request(**changes):
    """A request as the dashboard saves it now: how many meals, not which days."""
    request = fx.request(meals=42)
    del request["favorites"]
    request.update(changes)
    return request


class MealsOfTheWeek(unittest.TestCase):
    OTHER = [{"meal": "breakfast", "name": "Oat porridge with banana", "portions": 14},
             {"meal": "lunch", "name": "Egg sandwiches", "portions": 16}]

    def test_the_meals_the_lunchboxes_and_the_other_meals_add_up_to_the_meals_asked_for(self):
        # 3 meals to cook give 6 dinner portions and 6 lunchboxes, and 30 other portions make 42.
        errors, warnings = problems(week_plan(other_meals=self.OTHER), week_request())
        self.assertEqual((errors, warnings), ([], []))
        errors, warnings = problems(week_plan(), week_request())
        self.assertEqual(errors, [])
        self.assertEqual([w for w in warnings if w.startswith("meals")],
                         ["meals: 12 of the 42 meals asked for are planned (6 dinner portions, 6 lunchboxes, 0 other)"])

    def test_every_meal_must_give_two_to_six_lunchboxes(self):
        def packed(number):
            plan = week_plan(other_meals=self.OTHER)
            plan["meals_to_cook"][0]["portions_packed"] = number
            return problems(plan, week_request())[0]
        for fine in (2, 3, 5, 6):
            self.assertEqual(packed(fine), [], fine)
        for number in (0, 1, 7, 20):
            errors = packed(number)
            self.assertEqual(len(errors), 1, (number, errors))
            self.assertIn("meals_to_cook[0].portions_packed", errors[0])
            self.assertIn("every meal must give 2 to 6 lunchboxes besides dinner for two", errors[0])
        self.assertIn("1 lunchbox: ", packed(1)[0])
        self.assertIn("cook a bigger batch", packed(1)[0])
        self.assertIn("split it into two meals", packed(7)[0])
        self.assertTrue(packed("5") and "must be the number of lunchboxes" in packed("5")[0])  # text is not a number

    def test_the_week_is_about_four_meals_never_one_a_day(self):
        breakfasts = [{"meal": "breakfast", "name": "Oat porridge with banana", "portions": 14}]

        def week(count, packed, **changes):
            plan = week_plan(other_meals=breakfasts, **changes)
            base = plan["meals_to_cook"]
            plan["meals_to_cook"] = [dict(base[number % 3], id="m%d" % (number + 1), portions_packed=packed)
                                     for number in range(count)]
            return problems(plan, week_request())
        errors, warnings = week(4, 5)  # 4 x (2 + 5) = 28, and 14 breakfasts: the 42 asked for
        self.assertEqual((errors, [w for w in warnings if w.startswith("meals")]), ([], []))
        self.assertEqual(week(5, 4)[0], [])  # one more than the fewest is allowed
        for count in (6, 7):
            errors, _ = week(count, 2)
            self.assertEqual(len(errors), 1, errors)
            self.assertIn("meals_to_cook: %d meals to cook is too many" % count, errors[0])
            self.assertIn("they have to give 28 portions (42 asked for, 14 from other meals)", errors[0])
            self.assertIn("one meal gives at most 8, so 4 meals do and 5 is the most", errors[0])
            self.assertIn("give each meal more lunchboxes (up to 6)", errors[0])

    def test_a_plan_made_of_days_is_only_warned_about_its_meals_and_lunchboxes(self):
        errors, warnings = None, None
        plan = week_plan(other_meals=[{"meal": "breakfast", "name": "Porridge", "portions": 14}], from_days=True)
        base = plan["meals_to_cook"]
        plan["meals_to_cook"] = [dict(base[number % 3], id="m%d" % (number + 1), portions_packed=number % 2)
                                 for number in range(7)]
        errors, warnings = problems(plan, week_request())
        self.assertEqual(errors, [])
        self.assertEqual(len([w for w in warnings if "every meal must give 2 to 6 lunchboxes" in w]), 7)
        plan.pop("from_days")  # made now, the same plan is refused
        errors, _ = problems(plan, week_request())
        self.assertEqual(len(errors), 8, errors)  # seven meals outside 2 to 6, and too many meals

    def test_a_plan_with_far_more_meals_than_asked_for_is_warned_about(self):
        _, warnings = problems(week_plan(other_meals=self.OTHER), week_request(meals=20))
        self.assertEqual([w for w in warnings if w.startswith("meals")],
                         ["meals: 42 meals are planned, 22 more than the 20 asked for: fewer meals to cook would do"])
        _, warnings = problems(week_plan(other_meals=self.OTHER), week_request(meals=36))  # six over: one batch is fine
        self.assertEqual([w for w in warnings if w.startswith("meals")], [])

    def test_the_meal_count_says_how_the_meals_cover_the_meals_asked_for(self):
        full = checks.meal_count(week_plan(other_meals=self.OTHER), week_request())
        self.assertEqual(full, {"needed": 42, "meals": 3, "dinner_meals": 6, "matlador": 6, "cooked": 12, "other": 30,
                                "covered": 42})
        short = checks.meal_count(week_plan(), week_request(meals=30))
        self.assertEqual((short["needed"], short["covered"]), (30, 12))
        self.assertIsNone(checks.meal_count(week_plan())["needed"])  # no request that this plan answers: nothing asked for
        self.assertEqual(checks.meal_count(week_plan(), {"meals": True})["needed"], None)

    def test_the_meal_count_counts_each_meal_once_whatever_the_plan_offered(self):
        count = checks.meal_count(fx.plan_with_options())
        self.assertEqual((count["meals"], count["dinner_meals"], count["matlador"], count["covered"]), (3, 6, 6, 12))

    def test_the_meal_count_survives_a_broken_plan(self):
        broken = week_plan(other_meals="porridge", meals_to_cook=[{"portions_packed": "x"}, "not a meal"])
        self.assertEqual(checks.meal_count(broken), {"needed": None, "meals": 1, "dinner_meals": 2, "matlador": 0,
                                                     "cooked": 2, "other": 0, "covered": 2})
        self.assertEqual(checks.meal_count({})["covered"], 0)

    def test_the_count_is_put_in_a_sentence_for_the_page_and_the_digest(self):
        full = {"needed": 42, "meals": 4, "dinner_meals": 8, "matlador": 20, "cooked": 28, "other": 14, "covered": 42}
        self.assertEqual(checks.count_text(full), "Cook 4 meals: 8 dinner portions and 20 lunchboxes, 28 in all, "
                         "plus 14 breakfasts and other meals. That is the 42 meals you asked for.")
        self.assertIn("That plans 40 of the 42 meals you asked for.", checks.count_text(dict(full, covered=40)))
        self.assertIn("That plans 45 meals, 3 more than the 42 you asked for.", checks.count_text(dict(full, covered=45)))
        self.assertEqual(checks.count_text(dict(full, needed=None, meals=1, dinner_meals=2, matlador=1, cooked=3, other=1)),
                         "Cook 1 meal: 2 dinner portions and 1 lunchbox, 3 in all, plus 1 breakfast or other meal.")
        for word in ("Mon", "Tue", "day"):  # no weekdays anywhere
            self.assertNotIn(word, checks.count_text(full))

    def test_the_plan_needs_meals_to_cook(self):
        errors, _ = problems(week_plan(meals_to_cook=[]), week_request())
        self.assertEqual(errors, ["meals_to_cook: must be a list with the meals to cook this week"])
        errors, _ = problems(week_plan(meals_to_cook="m1"), week_request())
        self.assertEqual(errors, ["meals_to_cook: must be a list with the meals to cook this week"])

    def test_a_meal_to_cook_is_checked_for_its_id_recipe_lunchboxes_and_options(self):
        def broken(change):
            plan = fx.plan_with_options()
            change(plan["meals_to_cook"])
            return problems(plan)[0]

        def ids(meals):
            meals[1]["id"] = "m1"
            meals[2]["id"] = "Meal 3"
        self.assertEqual(len(broken(ids)), 2)
        self.assertTrue(any("'m1' is used twice" in message for message in broken(ids)))

        def lunchboxes(meals):
            del meals[0]["portions_packed"]
            meals[1]["portions_packed"] = -1
            meals[2]["portions_packed"] = 21
        errors = broken(lunchboxes)
        self.assertEqual(len([m for m in errors if "portions_packed" in m]), 3, errors)

        def options(meals):
            meals[0]["options"] = ["r1", "r4", "r5", "r6"]
            meals[1]["options"] = ["r2", "r2"]
            meals[2]["options"] = ["r8", "r9"]
        errors = broken(options)
        self.assertEqual(len([m for m in errors if "options" in m]), 3, errors)

        def unknown(meals):
            meals[0]["options"] = ["r1", "r4", "r77"]
        self.assertTrue(any("'r77' is not in recipes" in message for message in broken(unknown)))

    def test_every_dinner_on_offer_needs_the_childrens_versions(self):
        plan = fx.plan_with_options()
        del plan["recipes"][4]["baby"]
        errors, _ = problems(plan)
        self.assertEqual(len(errors), 1)
        self.assertIn("baby and toddler", errors[0])

    def test_a_request_made_when_the_week_was_days_is_still_accepted(self):
        request = fx.request()
        request["days"] = [{"date": "2026-12-21", "day": "Mon", "mode": "cook", "guests": 0}]
        self.assertEqual(problems(request=request), ([], []))

    def test_other_meals_must_be_well_formed_and_follow_the_diet(self):
        for other, said in (("porridge", "must be a list"), ([{"meal": "lunch", "portions": 2}], "needs a name"),
                            ([{"meal": "brunch", "name": "Eggs", "portions": 2}], "must be one of"),
                            ([{"meal": "lunch", "name": "Eggs", "portions": -1}], "0 or more"),
                            ([{"meal": "lunch", "name": "Skinkmacka", "portions": 2}], "red meat")):
            with self.subTest(other=other):
                errors, _ = problems(week_plan(other_meals=other), week_request())
                self.assertTrue(any(said in message for message in errors), errors)

    def test_ham_is_seen_inside_a_longer_word_and_turkey_ham_is_not_ham(self):
        for name in ("Skinka", "Skinkmacka", "Skinkor", "Rökt skinksås"):
            self.assertTrue(checks.red_meat_hits(name), name)
        for name in ("Kalkonskinka", "Kalkonskinkmacka", "Vegansk skinka"):
            self.assertEqual(checks.red_meat_hits(name), [], name)

    def test_the_digest_lists_the_other_meals(self):
        text = checks.to_markdown(week_plan(other_meals=self.OTHER), None, week_request())
        self.assertIn("**Breakfasts and other meals**", text)
        self.assertIn("- Egg sandwiches (lunch, 16 portions)", text)

    def test_a_favourite_added_to_the_readme_is_a_valid_number(self):
        plan = fx.plan()
        plan["recipes"][0]["n"] = 14
        self.assertEqual(problems(plan)[0], [])
        plan["recipes"][0]["n"] = 100
        self.assertTrue(any("favourite's number" in message for message in problems(plan)[0]))


class NoMarker(unittest.TestCase):
    FILES = ("CLAUDE.md", "README.md", ".claude/agents/meal-planner.md", ".claude/skills/meals/SKILL.md",
             "agents/meals/README.md", "agents/meals/plan.py", "agents/meals/shopping.py",
             "agents/meals/dashboard.py", "agents/meals/page.html")

    def test_the_amber_question_mark_marker_is_gone_from_the_code_the_page_and_the_briefs(self):
        for path in self.FILES:
            with open(os.path.join(ROOT, path), encoding="utf-8") as handle:
                self.assertNotIn("🟧", handle.read(), path)


class PriceSources(unittest.TestCase):
    def test_matspar_is_not_a_price_source(self):
        plan = fx.plan()
        plan["shopping"][0]["prices"]["Willys"] = fx.price(69, source="matspar.se 2026-12-20")
        plan["shopping"][1]["prices"]["ICA"] = fx.price(22, "HISTORICAL", "Matspar basket")
        errors, _ = problems(plan)
        self.assertEqual(len(errors), 2)
        self.assertTrue(all("Matspar" in message for message in errors))

    def test_a_verified_price_comes_from_matpriskollen_or_from_what_the_user_pasted(self):
        for source in ("matpriskollen.se/kategorier/kott 2026-12-20 (Willys Falkenberg)", "Matpriskollen",
                       "pasted by the user 2026-12-20", "receipt pasted 2026-12-19", "price log 2026-12-18"):
            with self.subTest(source=source):
                plan = fx.plan()
                plan["shopping"][0]["prices"]["Willys"] = fx.price(69, source=source)
                self.assertEqual(problems(plan)[0], [])
        for source in ("ica.se", "a search result", "the flyer"):
            with self.subTest(source=source):
                plan = fx.plan()
                plan["shopping"][0]["prices"]["Willys"] = fx.price(69, source=source)
                errors, _ = problems(plan)
                self.assertEqual(len(errors), 1)
                self.assertIn("VERIFIED", errors[0])

    def test_a_historical_price_only_needs_a_source(self):
        plan = fx.plan()
        plan["shopping"][0]["prices"]["Coop"] = fx.price(85, "HISTORICAL", "the log, 3 weeks ago")
        self.assertEqual(problems(plan)[0], [])

    def test_reprice_answers_follow_the_same_rules(self):
        bad = {"u1": {"prices": {"ICA": fx.price(30, source="matspar.se")}, "estimate_sek": None}}
        self.assertEqual(len(checks.validate_reprice(bad, {"u1"})), 1)


class Command(unittest.TestCase):
    def run_check(self, project):
        return subprocess.run([sys.executable, os.path.join(ROOT, "agents/meals/plan.py"), "--check",
                               "--project", project], capture_output=True, text=True)

    def write(self, project, name, data):
        os.makedirs(os.path.join(project, "state/meals"), exist_ok=True)
        with open(os.path.join(project, "state/meals", name), "w", encoding="utf-8") as handle:
            json.dump(data, handle)

    def test_exit_code_follows_the_errors(self):
        with tempfile.TemporaryDirectory() as project:
            self.assertEqual(self.run_check(project).returncode, 1)  # no plan yet
            self.write(project, "request.json", fx.request())
            self.write(project, "plan.json", fx.plan())
            result = self.run_check(project)
            self.assertEqual((result.returncode, result.stdout), (0, "ok: 0 warning(s)\n"))
            bad = copy.deepcopy(fx.plan())
            bad["meals_to_cook"][0]["dinner"] = "Fläskkotlett"
            self.write(project, "plan.json", bad)
            result = self.run_check(project)
            self.assertEqual(result.returncode, 1)
            self.assertIn("ERROR meals_to_cook[0].dinner", result.stdout)


if __name__ == "__main__":
    unittest.main()
