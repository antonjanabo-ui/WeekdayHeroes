"""Three dinners to choose from for each meal to cook: the plan checks, the recipe files, the pick and the list that follows it.

All data is made up (tests/fixtures_meals.py, plan_with_options): m1 r1 (recommended) / r4 chicken curry / r5
omelette; m2 r2 / r6 fish soup / r7 egg rice; m3 r3 / r8 fajita bowl / r9 lentil soup.
"""

import contextlib
import copy
import http.client
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import unittest
from datetime import datetime
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from agents.meals import choices, dashboard, plan as checks, shopping  # noqa: E402
from tests import fixtures_meals as fx  # noqa: E402

NOW = datetime(2026, 12, 20, 10, 0, 0)
TODAY = NOW.date()
M1, M2, M3 = "m1", "m2", "m3"
SETTINGS = {"stores": ["ICA", "Willys", "Coop", "Hemköp"], "max_stores": 2, "min_saving": 25}


def problems(plan, request=None):
    return checks.validate(plan, request)


def request(**changes):
    return fx.request(dinner_options=3, **changes)


def recipe_of(plan, ident):
    return next(one for one in plan["recipes"] if one["id"] == ident)


def row_of(computed, ident):
    return next(row for row in computed["rows"] if row["id"] == ident)


class Offers(unittest.TestCase):
    def test_the_recommended_dinner_comes_first_and_a_meal_without_options_offers_its_one(self):
        self.assertEqual(checks.options_of({"recipe_id": "r2", "options": ["r1", "r2", "r3", "r1"]}), ["r2", "r1", "r3"])
        self.assertEqual(checks.options_of({"recipe_id": "r1"}), ["r1"])
        self.assertEqual(checks.options_of({"options": ["r1"]}), ["r1"])
        self.assertEqual(checks.options_of("not a meal"), [])

    def test_a_plan_has_options_when_some_meal_offers_more_than_one_dinner(self):
        self.assertFalse(checks.has_options(fx.plan()))
        self.assertTrue(checks.has_options(fx.plan_with_options()))
        self.assertFalse(checks.has_options({"meals_to_cook": "none"}))

    def test_a_meal_reads_as_the_chosen_dinner_not_the_recommended_one(self):
        plan = fx.plan_with_options()
        meal, recipes = plan["meals_to_cook"][0], checks.recipes_by_id(plan)
        kept = checks.meal_view(meal, recipes["r1"])  # it keeps its own words for the recommended one
        self.assertTrue(all(kept[key] == value for key, value in meal.items()), kept)
        self.assertEqual((kept["baby"], kept["toddler"]), ("Mash the dhal and skip the chili.", "Serve with rice and soft bread."))
        view = checks.meal_view(meal, recipes["r5"])
        self.assertEqual((view["dinner"], view["recipe_id"], view["baby"], view["toddler"], view["on_hand"]),
                         ("Spinach omelette", "r5", "Mash it with a fork.", "Bite-sized pieces.", ["Spenat"]))
        self.assertEqual((view["cook_min"], view["portions_packed"], view["notes"]), (30, 2, ""))

    def test_a_meal_with_only_ids_reads_from_the_recipe_it_is_given(self):
        plan = fx.plan_with_options()
        meal = {"id": "m1", "recipe_id": "r1", "options": ["r1", "r4", "r5"], "portions_packed": 5, "notes": "Cook it first."}
        recipes = checks.recipes_by_id(plan)
        view = checks.meal_view(meal, recipes["r1"])
        self.assertEqual((view["dinner"], view["baby"], view["on_hand"], view["notes"], view["portions_packed"]),
                         ("Indian lentil dhal", "Mash the dhal and skip the chili.", ["Spenat"], "Cook it first.", 5))
        self.assertEqual(checks.meal_view(meal, recipes["r4"])["notes"], "")  # its notes are about the recommended one
        self.assertEqual(checks.meal_view(meal, None), meal)


class Checks(unittest.TestCase):
    def test_a_plan_with_three_dinners_for_each_meal_is_good(self):
        self.assertEqual(problems(fx.plan_with_options(), request()), ([], []))

    def test_options_are_a_short_list_of_different_recipes_that_include_the_recommended_one(self):
        for options in ("r1", [], ["r1", "r4", "r5", "r6"], ["r1", "r1"], ["r4", "r5"], ["r1", ""]):
            with self.subTest(options=options):
                plan = fx.plan_with_options()
                plan["meals_to_cook"][0]["options"] = options
                errors, _ = problems(plan)
                self.assertTrue(any("meals_to_cook[0].options" in message for message in errors), errors)

    def test_every_option_must_be_a_recipe_of_the_plan(self):
        plan = fx.plan_with_options()
        plan["meals_to_cook"][1]["options"] = ["r2", "r6", "r42"]
        errors, _ = problems(plan)
        self.assertEqual(errors, ["meals_to_cook[1].options: 'r42' is not in recipes"])

    def test_every_dinner_on_offer_needs_a_baby_and_a_toddler_version(self):
        plan = fx.plan_with_options()
        del recipe_of(plan, "r4")["baby"]
        recipe_of(plan, "r6")["toddler"] = " "
        errors, _ = problems(plan)
        self.assertEqual(len(errors), 2)
        self.assertTrue(all("baby and toddler" in message for message in errors))
        self.assertTrue(errors[0].startswith("recipes[r4].baby") and errors[1].startswith("recipes[r6].toddler"))

    def test_a_plan_with_one_dinner_for_each_meal_needs_none_of_it(self):
        plan = fx.plan()
        for meal in plan["meals_to_cook"]:
            meal["options"] = [meal["recipe_id"]]
        self.assertEqual(problems(plan, fx.request()), ([], []))

    def test_a_bought_ingredient_names_its_shopping_row_once_a_meal_has_options(self):
        plan = fx.plan_with_options()
        del recipe_of(plan, "r4")["ingredients"][0]["row"]
        recipe_of(plan, "r5")["ingredients"][0]["row"] = "s77"
        errors, _ = problems(plan)
        self.assertEqual(len(errors), 2)
        self.assertIn("recipes[r4].ingredients[0]", errors[0])
        self.assertIn("needs a row", errors[0])
        self.assertIn("recipes[r5].ingredients[0].row", errors[1])

    def test_a_plan_with_one_dinner_for_each_meal_may_still_name_the_row_and_must_name_a_real_one(self):
        plan = fx.plan()
        plan["recipes"][0]["ingredients"][0]["row"] = "s2"
        self.assertEqual(problems(plan)[0], [])
        plan["recipes"][0]["ingredients"][0]["row"] = "s9"
        self.assertEqual(len(problems(plan)[0]), 1)

    def test_a_row_that_is_another_grocery_is_a_warning(self):
        plan = fx.plan_with_options()
        recipe_of(plan, "r4")["ingredients"][1]["row"] = "s7"  # coconut milk linked to the potatoes
        errors, warnings = problems(plan)
        self.assertEqual(errors[0:0], [])
        self.assertTrue(any("linked to the row 'Potatis'" in message for message in warnings), warnings)

    def test_amounts_must_be_in_the_unit_of_their_row_so_they_can_be_added_up(self):
        plan = fx.plan_with_options()
        recipe_of(plan, "r4")["ingredients"][0]["amount"] = "3 st"       # chicken is counted in grams
        recipe_of(plan, "r6")["ingredients"][1]["amount"] = "5 dl"       # potatoes are counted in grams
        recipe_of(plan, "r8")["ingredients"][1]["amount"] = "2 st"       # fine: peppers are counted in pieces
        errors, _ = problems(plan)
        self.assertEqual(len(errors), 2)
        self.assertTrue(all("use the row's unit" in message for message in errors), errors)
        self.assertIn("recipes[r4].ingredients[0].amount", errors[0])

    def test_an_amount_that_cannot_be_read_is_a_warning(self):
        plan = fx.plan_with_options()
        recipe_of(plan, "r4")["ingredients"][0]["amount"] = "en bit"
        errors, warnings = problems(plan)
        self.assertEqual(errors, [])
        self.assertTrue(any("cannot be added up" in message for message in warnings), warnings)

    def test_a_pack_is_an_amount_in_the_unit_of_the_row(self):
        plan = fx.plan_with_options()
        plan["shopping"][6]["pack"] = "2 dl"
        errors, _ = problems(plan)
        self.assertEqual(errors, ["shopping[6].pack: must be an amount in the same unit as qty, like 100 g"])
        plan["shopping"][6]["pack"] = "100 g"
        self.assertEqual(problems(plan)[0], [])

    def test_a_dinner_offered_by_two_meals_or_by_none_is_a_warning(self):
        plan = fx.plan_with_options()
        plan["meals_to_cook"][2]["options"] = ["r3", "r8", "r4"]
        _, warnings = problems(plan)
        self.assertTrue(any("offered by more than one meal" in message for message in warnings), warnings)
        plan = fx.plan_with_options()
        plan["meals_to_cook"][2]["options"] = ["r3", "r8"]
        _, warnings = problems(plan)
        self.assertEqual(warnings, ["recipes: 'Red lentil soup' is not offered by any meal"])

    def test_the_diet_is_checked_in_every_option_not_only_the_recommended_one(self):
        plan = fx.plan_with_options()
        recipe_of(plan, "r7")["ingredients"][2] = {"item": "Fläskfilé", "amount": "400 g", "from": "buy", "row": "s1"}
        recipe_of(plan, "r8")["steps"] = ["Fry the nötfärs.", "Serve it."]
        recipe_of(plan, "r9")["why"] = "Goes well with skinka"
        recipe_of(plan, "r5")["toddler"] = "Swordfish is fine"
        errors, _ = problems(plan)
        paths = [message.split(":")[0] for message in errors]
        for path in ("recipes[r7].ingredients[2].item", "recipes[r8].steps[0]", "recipes[r9].why", "recipes[r5].toddler"):
            self.assertIn(path, paths)

    def test_the_request_asks_for_three_and_a_meal_with_fewer_is_a_warning(self):
        plan = fx.plan_with_options()
        plan["meals_to_cook"][0]["options"] = ["r1", "r4"]
        _, warnings = problems(plan, request())
        self.assertTrue(any("1 of the 3 meals offer fewer than the 3 recipes the request asks for" in message
                            for message in warnings), warnings)
        _, warnings = problems(plan, fx.request(dinner_options=2))
        self.assertEqual([message for message in warnings if "recipes the request asks for" in message], [])


class RecipeFiles(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.project = self.tmp.name
        os.makedirs(os.path.join(self.project, "state/meals"))
        self.plan = fx.plan_with_options()
        self.extra = [recipe_of(self.plan, ident) for ident in ("r4", "r5", "r6", "r7", "r8", "r9")]
        self.plan["recipes"] = [one for one in self.plan["recipes"] if one not in self.extra]

    def tearDown(self):
        self.tmp.cleanup()

    def put(self, name, data):
        with open(os.path.join(self.project, "state/meals", name), "w", encoding="utf-8") as handle:
            handle.write(data if isinstance(data, str) else json.dumps(data))

    def part(self, recipes, plan_id=None):
        return {"plan_id": plan_id or self.plan["plan_id"], "recipes": recipes}

    def test_the_recipes_of_the_files_come_after_the_plans_own_in_the_order_of_their_numbers(self):
        self.put("plan.json", self.plan)
        self.put("plan-recipes-10.json", self.part(self.extra[4:]))
        self.put("plan-recipes-2.json", self.part(self.extra[2:4]))
        self.put("plan-recipes-1.json", self.part(self.extra[:2]))
        plan, errors, warnings = checks.load_plan(self.project)
        self.assertEqual((errors, warnings), ([], []))
        self.assertEqual([one["id"] for one in plan["recipes"]], ["r1", "r2", "r3", "r4", "r5", "r6", "r7", "r8", "r9"])
        self.assertEqual(problems(plan, request()), ([], []))

    def test_a_file_of_another_plan_is_left_out_with_a_warning(self):
        self.put("plan.json", self.plan)
        self.put("plan-recipes-1.json", self.part(self.extra[:3]))
        self.put("plan-recipes-2.json", self.part(self.extra[3:], plan_id="req-last-week"))
        plan, errors, warnings = checks.load_plan(self.project)
        self.assertEqual(errors, [])
        self.assertEqual(warnings, ["plan-recipes-2.json belongs to plan req-last-week, not to req-20261220-100000, "
                                    "so it is not used"])
        self.assertEqual(len(plan["recipes"]), 6)
        self.assertTrue(any("'r7' is not in recipes" in message for message in problems(plan)[0]))

    def test_a_broken_file_is_an_error_and_other_names_are_not_recipe_files(self):
        self.put("plan.json", self.plan)
        self.put("plan-recipes-1.json", "{not json")
        self.put("plan-recipes-2.json", {"plan_id": self.plan["plan_id"], "recipes": "none"})
        self.put("plan-recipes-3.json", ["a list"])
        for name in ("plan-recipes-0.json", "plan-recipes-1.json.bak", "plan-recipes-001.json", "recipes-1.json",
                     "plan-recipes-x.json"):
            self.put(name, self.part(self.extra))
        plan, errors, warnings = checks.load_plan(self.project)
        self.assertEqual(len(errors), 3)
        self.assertTrue(all("must be a JSON object with a list 'recipes'" in message for message in errors))
        self.assertEqual((len(plan["recipes"]), warnings), (3, []))

    def test_a_plan_put_aside_is_loaded_from_its_own_folder_and_shown_only_while_there_is_no_live_plan(self):
        os.makedirs(os.path.join(self.project, checks.PREVIOUS))
        with open(os.path.join(self.project, checks.PREVIOUS, "plan.json"), "w", encoding="utf-8") as handle:
            json.dump(dict(self.plan, plan_id="req-last-week"), handle)
        with open(os.path.join(self.project, checks.PREVIOUS, "plan-recipes-1.json"), "w", encoding="utf-8") as handle:
            json.dump(self.part(self.extra[:2], plan_id="req-last-week"), handle)
        self.assertEqual(checks.load_plan(self.project), (None, [], []))  # the default folder is the live one
        aside = checks.load_plan(self.project, checks.PREVIOUS)
        self.assertEqual((aside[0]["plan_id"], len(aside[0]["recipes"]), aside[1:]), ("req-last-week", 5, ([], [])))
        self.assertEqual(checks.load_shown_plan(self.project)[0]["plan_id"], "req-last-week")
        self.put("plan.json", self.plan)  # the new plan has arrived: the old one is no longer shown
        self.assertEqual(checks.load_shown_plan(self.project)[0]["plan_id"], self.plan["plan_id"])
        self.put("plan.json", "[1, 2")  # a live file that cannot be read is not hidden behind the old plan
        self.assertEqual(checks.load_shown_plan(self.project), (None, [], []))

    def test_without_a_plan_there_is_nothing_to_load(self):
        self.assertEqual(checks.load_plan(self.project), (None, [], []))
        self.put("plan.json", "[1, 2")
        self.assertEqual(checks.load_plan(self.project), (None, [], []))

    def test_the_check_command_reads_the_files_together_and_names_a_recipe_by_its_id(self):
        self.put("plan.json", self.plan)
        self.put("plan-recipes-1.json", self.part(self.extra))
        self.put("request.json", request())
        run = lambda: subprocess.run([sys.executable, os.path.join(ROOT, "agents/meals/plan.py"), "--check",  # noqa: E731
                                      "--project", self.project], capture_output=True, text=True)
        self.assertEqual((run().returncode, run().stdout.strip()), (0, "ok: 0 warning(s)"))
        broken = copy.deepcopy(self.extra)
        broken[2]["time_min"] = 0
        self.put("plan-recipes-1.json", self.part(broken))
        result = run()
        self.assertEqual(result.returncode, 1)
        self.assertIn("ERROR recipes[r6].time_min", result.stdout)

    def test_the_photo_command_and_the_dashboard_see_the_recipes_of_the_files(self):
        self.put("plan.json", self.plan)
        self.put("plan-recipes-1.json", self.part(self.extra))
        self.put("request.json", request())
        self.assertEqual(len(dashboard.api_state(self.project, TODAY)["plan"]["recipes"]), 9)
        self.assertEqual(dashboard.api_state(self.project, TODAY)["plan_errors"], [])


class Picks(unittest.TestCase):
    def setUp(self):
        self.plan = fx.plan_with_options()

    def test_a_meal_nobody_chose_for_keeps_the_recommended_dinner(self):
        self.assertEqual(choices.picked(self.plan), {M1: "r1", M2: "r2", M3: "r3"})
        self.assertEqual(choices.picked(self.plan, {M1: "r4", M3: "r9"}), {M1: "r4", M2: "r2", M3: "r9"})

    def test_a_dinner_that_is_not_on_offer_for_the_meal_is_ignored(self):
        self.assertEqual(choices.picked(self.plan, {M1: "r6", M2: "nope", "m9": "r1", "2026-12-21": "r4"}),
                         {M1: "r1", M2: "r2", M3: "r3"})
        self.assertEqual(choices.picked(self.plan, "garbage"), {M1: "r1", M2: "r2", M3: "r3"})

    def test_only_a_meal_with_an_id_has_a_pick(self):
        del self.plan["meals_to_cook"][1]["id"]
        self.assertEqual(sorted(choices.picked(self.plan)), [M1, M3])

    def test_the_rows_a_recipe_uses_are_found_by_id_or_for_an_older_plan_by_name(self):
        links = choices.recipe_links(self.plan)
        self.assertEqual(links["r4"], [("s1", "600 g"), ("s6", "400 ml")])
        self.assertEqual(links["r2"], [("s3", "600 g"), ("s4", "2 dl")])  # the crème fraîche is a row to check at home
        self.assertEqual(links["r5"], [("s5", "8 st")])  # the spinach at home is not a row
        old = fx.plan()
        self.assertEqual(choices.recipe_links(old)["r3"], [("s1", "500 g")])
        self.assertEqual(choices.recipe_links(old)["r1"], [("s2", "300 g")])

    def test_a_row_is_used_by_the_picked_dinners_only(self):
        used = choices.usage(self.plan, {M1: "r4", M2: "r2", M3: "r8"})
        self.assertEqual([(use["meal"], use["recipe"], use["amount"]) for use in used["s1"]],
                         [("Meal 1", "Chicken curry with rice", "600 g"), ("Meal 3", "Chicken fajita bowl", "400 g")])
        self.assertEqual((used["s2"], used["s5"], used["s7"]), ([], [], []))  # offered, but not picked
        self.assertNotIn("s9", used)  # nothing uses the bread


class Amounts(unittest.TestCase):
    def use(self, *amounts):
        return [{"meal": "Meal 1", "recipe": "x", "amount": amount} for amount in amounts]

    def test_a_row_is_bought_in_whole_packs(self):
        row = {"qty": "1 kg", "item": "Kyckling"}
        self.assertEqual(choices.row_amount(row, self.use("500 g")), (1.0, None))
        self.assertEqual(choices.row_amount(row, self.use("600 g", "400 g")), (1.0, None))
        self.assertEqual(choices.row_amount(row, self.use("600 g", "500 g")), (2.0, "2 × 1 kg"))
        self.assertEqual(choices.row_amount({"qty": "900 g"}, self.use("1 kg")), (2.0, "2 × 900 g"))

    def test_a_smaller_pack_follows_the_need_closely(self):
        row = {"qty": "1 kg", "pack": "250 g", "item": "Potatis"}
        self.assertEqual(choices.row_amount(row, self.use("500 g")), (0.5, "500 g"))
        self.assertEqual(choices.row_amount(row, self.use("600 g", "200 g")), (1.0, "1 kg"))
        self.assertEqual(choices.row_amount(row, self.use("1100 g")), (1.25, "1.25 kg"))
        self.assertEqual(choices.row_amount(row, self.use("50 g")), (0.25, "250 g"))

    def test_volumes_and_pieces_add_up_in_their_own_units(self):
        self.assertEqual(choices.row_amount({"qty": "4 dl"}, self.use("1 dl", "2.5 dl")), (1.0, None))
        self.assertEqual(choices.row_amount({"qty": "400 ml"}, self.use("3 dl", "2 dl")), (2.0, "2 × 400 ml"))
        self.assertEqual(choices.row_amount({"qty": "12 st"}, self.use("8 st", "6 st")), (2.0, "2 × 12 st"))
        self.assertEqual(choices.row_amount({"qty": "3 st", "pack": "1 st"}, self.use("2 st")), (round(2 / 3, 6), "2 st"))

    def test_halves_add_up_as_halves(self):
        # The real plan of 21-27 Dec: two dinners with 1/2 leek each, four with 1 + 1 + 1/2 + 1/2 lemons.
        self.assertEqual(choices.row_amount({"qty": "1 st"}, self.use("1/2 st, thinly sliced", "1/2 st")), (1.0, None))
        lemons = self.use("1 st (grated zest and juice)", "1 st (grated zest and juice)", "1/2 st (juice)", "½ st (juice)")
        self.assertEqual(choices.row_amount({"qty": "3 st"}, lemons), (1.0, None))
        self.assertEqual(choices.row_amount({"qty": "3 st"}, lemons + self.use("1/2 st")), (2.0, "2 × 3 st"))
        self.assertEqual(choices.row_amount({"qty": "5 dl"}, self.use("1 1/2 dl", "2,5 dl", "1 dl")), (1.0, None))

    def test_an_amount_that_cannot_be_added_up_still_needs_one_pack(self):
        row = {"qty": "1 kg", "item": "Kyckling"}
        self.assertEqual(choices.row_amount(row, self.use("en bit")), (1.0, None))
        self.assertEqual(choices.row_amount(row, self.use("2 st")), (1.0, None))  # another unit than the row
        self.assertEqual(choices.row_amount(row, self.use("en bit", "1200 g")), (2.0, "2 × 1 kg"))
        self.assertEqual(choices.row_amount(row, []), (1.0, None))

    def test_a_row_whose_own_amount_cannot_be_read_stays_as_it_is(self):
        for row in ({"qty": "1 påse"}, {"qty": ""}, {"qty": "1 kg", "pack": "2 dl"}, {"qty": "0 g"}, {}):
            with self.subTest(row=row):
                self.assertEqual(choices.row_amount(row, self.use("500 g")), (1.0, None))

    def test_amounts_are_written_the_way_a_shopping_list_does(self):
        for value, family, text in ((750, "mass", "750 g"), (1500, "mass", "1.5 kg"), (1000, "mass", "1 kg"),
                                    (250, "volume", "2.5 dl"), (40, "volume", "40 ml"), (2000, "volume", "2 l"),
                                    (3, "count", "3 st")):
            self.assertEqual(choices.amount_text(value, family), text)


class ListFollowsPicks(unittest.TestCase):
    def setUp(self):
        self.plan = fx.plan_with_options()
        self.state = shopping.seed(self.plan, None, now=1)

    def rows(self):
        return {row["id"]: row for row in shopping.compute(self.state, SETTINGS, 1600)["rows"]}

    def on_list(self):
        return sorted(ident for ident, row in self.rows().items() if row["state"] in ("buy", "unsure"))

    def test_the_recommended_dinners_decide_the_list_to_start_with(self):
        self.assertEqual(self.on_list(), ["s1", "s2", "s3", "s4", "s9"])
        self.assertEqual(self.rows()["s5"]["state"], "off")
        self.assertEqual(self.rows()["s1"]["uses"], ["Meal 3: Creamy tomato pasta"])
        computed = shopping.compute(self.state, SETTINGS, 1600)
        self.assertEqual((computed["total"], computed["count"], computed["unsure_total"]), (228, 4, 22))

    def test_a_row_no_dinner_uses_stays_on_the_list(self):
        for pick in ({}, {M1: "r5", M2: "r7", M3: "r9"}):
            self.state["choices"] = pick
            shopping.sync(self.state, self.plan)
            self.assertIn("s9", self.on_list())

    def test_choosing_another_dinner_changes_what_is_bought_and_what_it_costs(self):
        shopping.choose(self.state, self.plan, M1, "r4")
        self.assertEqual(self.state["choices"], {M1: "r4"})
        self.assertEqual(self.on_list(), ["s1", "s3", "s4", "s6", "s9"])
        chicken = self.rows()["s1"]
        self.assertEqual((chicken["qty"], chicken["sek"], chicken["store"]), ("2 × 1 kg", 138, "Willys"))  # 600 + 500 g
        self.assertEqual(chicken["uses"], ["Meal 1: Chicken curry with rice", "Meal 3: Creamy tomato pasta"])
        self.assertEqual(shopping.compute(self.state, SETTINGS, 1600)["total"], 296)
        shopping.choose(self.state, self.plan, M3, "r9")  # lentil soup instead of the chicken pasta
        self.assertEqual(self.rows()["s1"]["qty"], "1 kg")
        self.assertEqual(self.on_list(), ["s1", "s2", "s3", "s4", "s6", "s9"])
        self.assertEqual(self.rows()["s4"]["uses"], ["Meal 2: Lemon-cream salmon", "Meal 3: Red lentil soup"])
        self.assertEqual(self.rows()["s2"]["qty"], "500 g")

    def test_choosing_the_recommended_dinner_again_forgets_the_choice(self):
        shopping.choose(self.state, self.plan, M1, "r5")
        shopping.choose(self.state, self.plan, M1, "r1")
        self.assertEqual(self.state["choices"], {})
        self.assertEqual(self.on_list(), ["s1", "s2", "s3", "s4", "s9"])

    def test_only_a_dinner_on_offer_for_a_meal_to_cook_can_be_chosen(self):
        for meal, ident in ((M1, "r6"), (M1, "nope"), ("m9", "r1"), ("2026-12-21", "r1"), (None, "r1"), (M1, None)):
            with self.subTest(meal=meal, ident=ident):
                with self.assertRaises(ValueError):
                    shopping.choose(self.state, self.plan, meal, ident)
        self.assertEqual(self.state["choices"], {})

    def test_a_pick_saved_for_a_date_by_an_older_plan_is_ignored(self):
        self.state["choices"] = {"2026-12-21": "r4", M2: "r7"}
        shopping.sync(self.state, self.plan)
        self.assertEqual(self.on_list(), ["s1", "s2", "s5", "s9"])  # only the pick of m2 counts: egg fried rice

    def test_a_smaller_pack_prices_what_is_needed(self):
        shopping.choose(self.state, self.plan, M2, "r6")  # 400 g salmon and 500 g potatoes (packs of 250 g, 20 kr a kg)
        potatoes = self.rows()["s7"]
        self.assertEqual((potatoes["state"], potatoes["qty"], potatoes["sek"], potatoes["store"]), ("buy", "500 g", 10, "ICA"))
        self.assertEqual(self.rows()["s3"]["qty"], "600 g")  # the salmon comes in one pack of 600 g
        self.assertEqual(self.rows()["s4"]["state"], "off")  # nobody needs the crème fraîche now

    def test_a_price_you_typed_moves_with_the_amount(self):
        shopping.apply_op(self.state, {"op": "edit", "id": "s1", "sek": 80})
        shopping.choose(self.state, self.plan, M1, "r4")  # the chicken doubles
        self.assertEqual(self.rows()["s1"]["sek"], 160)
        shopping.choose(self.state, self.plan, M1, "r1")
        self.assertEqual(self.rows()["s1"]["sek"], 80)

    def test_what_you_ticked_or_removed_stays_while_the_dinner_is_not_picked(self):
        shopping.choose(self.state, self.plan, M1, "r4")
        shopping.apply_op(self.state, {"op": "check", "id": "s6", "on": True})
        shopping.apply_op(self.state, {"op": "remove", "id": "s3"})
        shopping.choose(self.state, self.plan, M1, "r1")
        self.assertEqual(self.rows()["s6"]["state"], "off")
        shopping.choose(self.state, self.plan, M1, "r4")
        self.assertTrue(self.rows()["s6"]["checked"])
        self.assertEqual(self.rows()["s3"]["state"], "removed")

    def test_things_the_list_hides_are_left_out_of_prices_texts_and_the_digest(self):
        computed = shopping.compute(self.state, SETTINGS, 1600)
        self.assertNotIn("Ägg", shopping.format_text(computed))
        self.assertNotIn("Ägg", "\n".join(checks.shopping_markdown(computed)))
        self.assertEqual(shopping.all_ids(self.state), ["s1", "s2", "s3", "s4", "s9"])
        self.assertEqual(shopping.unpriced_ids(self.state, SETTINGS["stores"]), [])
        shopping.choose(self.state, self.plan, M1, "r5")
        self.assertEqual(shopping.all_ids(self.state), ["s1", "s3", "s4", "s5", "s9"])

    def test_a_row_the_planner_could_not_price_gets_a_rough_price_at_once(self):
        plan = fx.plan_with_options()
        plan["shopping"][5].update(prices={}, estimate_sek=None)  # the coconut milk
        state = shopping.seed(plan, None, now=1)
        item = next(one for one in state["items"] if one["id"] == "s6")
        self.assertIsNotNone(item.get("rough_sek"))
        shopping.choose(state, plan, M1, "r4")
        row = {row["id"]: row for row in shopping.compute(state, SETTINGS, 1600)["rows"]}["s6"]
        self.assertTrue(row["rough"] and row["sek"] == item["rough_sek"])
        self.assertIn("s6", shopping.unpriced_ids(state, SETTINGS["stores"]))  # /meals reprice looks up a real one

    def test_a_list_from_before_the_dinners_could_be_chosen_still_works(self):
        old = shopping.seed(fx.plan(), None, now=1)
        for key in ("choices",):
            del old[key]
        for item in old["items"]:
            for key in ("active", "scale", "shown", "uses"):
                item.pop(key, None)
        self.assertTrue(shopping.sync(old, fx.plan()) or old["choices"] == {})
        computed = shopping.compute(old, SETTINGS, 1600)
        self.assertEqual((computed["total"], computed["count"]), (236, 4))  # and one to check at home

    def test_a_plan_with_one_dinner_for_each_meal_is_listed_in_full(self):
        state = shopping.seed(fx.plan(), None, now=1)
        self.assertEqual(shopping.compute(state, SETTINGS, 1600)["total"], 236)
        self.assertTrue(all(item["active"] and item["scale"] == 1.0 for item in state["items"]))

    def test_a_new_plan_forgets_the_choices_and_keeps_what_you_added(self):
        shopping.choose(self.state, self.plan, M1, "r4")
        shopping.apply_op(self.state, {"op": "add", "item": "Bananer", "qty": "6 st"})
        fresh = shopping.seed(fx.plan_with_options(), self.state, now=2)
        self.assertEqual(fresh["choices"], {})
        self.assertEqual([item["id"] for item in fresh["items"] if item["source"] == "user"], ["u1"])


class Project(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.project = self.tmp.name
        os.makedirs(os.path.join(self.project, "agents/meals"))
        shutil.copy(os.path.join(ROOT, "agents/meals/README.md"), os.path.join(self.project, "agents/meals/README.md"))
        dashboard.write_json(self.project, "state/meals/request.json", request())
        dashboard.write_json(self.project, "state/meals/plan.json", fx.plan_with_options())

    def tearDown(self):
        self.tmp.cleanup()

    def state(self):
        return dashboard.api_state(self.project, TODAY)


class Dashboard(Project):
    def test_the_state_says_which_dinner_is_picked_for_each_meal(self):
        self.assertEqual(self.state()["picked"], {M1: "r1", M2: "r2", M3: "r3"})
        found = dashboard.choose_dinner(self.project, {"meal": M2, "recipe_id": "r7"}, TODAY)
        self.assertEqual(found["picked"], {M1: "r1", M2: "r7", M3: "r3"})
        self.assertEqual(self.state()["picked"], {M1: "r1", M2: "r7", M3: "r3"})  # kept between visits
        self.assertEqual(dashboard.read_json(self.project, "state/meals/shopping.json")["choices"], {M2: "r7"})

    def test_the_answer_is_the_list_for_that_choice(self):
        found = dashboard.choose_dinner(self.project, {"meal": M1, "recipe_id": "r4"}, TODAY)
        self.assertEqual(found["shopping"]["total"], 296)
        self.assertIn("Kycklingfilé 2 × 1 kg", found["text"])
        self.assertNotIn("Röda linser", found["text"])

    def test_a_dinner_that_is_not_on_offer_is_refused(self):
        with self.assertRaises(ValueError):
            dashboard.choose_dinner(self.project, {"meal": M1, "recipe_id": "r6"}, TODAY)
        with self.assertRaises(ValueError):
            dashboard.choose_dinner(self.project, {"recipe_id": "r4"}, TODAY)
        with self.assertRaises(ValueError):
            dashboard.choose_dinner(self.project, {"date": "2026-12-21", "recipe_id": "r4"}, TODAY)
        os.remove(os.path.join(self.project, "state/meals/plan.json"))
        with self.assertRaises(ValueError):
            dashboard.choose_dinner(self.project, {"meal": M1, "recipe_id": "r4"}, TODAY)

    def test_the_digest_is_written_for_the_dinners_picked(self):
        dashboard.choose_dinner(self.project, {"meal": M1, "recipe_id": "r5"}, TODAY)
        dashboard.export(self.project)
        with open(os.path.join(self.project, "digests/meals-2026-12-21.md"), encoding="utf-8") as handle:
            text = handle.read()
        self.assertIn("### Meal 1: Spinach omelette", text)
        self.assertIn("Cook 3 meals: 6 dinner portions and 6 lunchboxes, 12 in all.", text)
        self.assertIn("- Cook time: 30 min. Dinner for two and 2 lunchboxes", text)
        self.assertIn("- Other dinners on offer: Indian lentil dhal; Chicken curry with rice", text)
        self.assertIn("### Spinach omelette", text)       # its recipe is in section 6
        self.assertNotIn("### Chicken curry with rice", text)  # one that was not picked is not
        self.assertIn("8 st Ägg (buy)", text)
        self.assertIn("For Meal 1.", text)
        for weekday in ("Mon ", "Tue ", "Wed "):
            self.assertNotIn(weekday, text)

    def test_the_status_line_counts_the_meals_to_cook_their_recipes_and_the_meals_they_cover(self):
        status = dashboard.status_line(self.project, TODAY)
        self.assertEqual((status["meals_to_cook"], status["options"], status["changed"], status["meals_planned"]),
                         (3, 3, 0, 2 * 3 + 6))
        dashboard.choose_dinner(self.project, {"meal": M1, "recipe_id": "r5"}, TODAY)
        self.assertEqual(dashboard.status_line(self.project, TODAY)["changed"], 1)
        dashboard.choose_dinner(self.project, {"meal": M1, "recipe_id": "r1"}, TODAY)
        self.assertEqual(dashboard.status_line(self.project, TODAY)["changed"], 0)

    def test_the_skill_is_asked_to_price_only_what_the_dinners_picked_need(self):
        out = io.StringIO()
        with mock.patch.object(sys, "argv", ["dashboard.py", "--unpriced", "--all", "--project", self.project]):
            with contextlib.redirect_stdout(out):
                dashboard.main()
        self.assertEqual([line.split(" | ")[0] for line in out.getvalue().splitlines()], ["s1", "s2", "s3", "s4", "s9"])

    def test_a_new_plan_starts_with_the_recommended_dinners_again(self):
        dashboard.choose_dinner(self.project, {"meal": M1, "recipe_id": "r5"}, TODAY)
        plan = fx.plan_with_options()
        plan["plan_id"] = "req-20261227-100000"
        dashboard.write_json(self.project, "state/meals/plan.json", plan)
        self.assertEqual(self.state()["picked"], {M1: "r1", M2: "r2", M3: "r3"})


class Server(Project):
    def setUp(self):
        super().setUp()
        self.server = dashboard.make_server(self.project, 0, clock=lambda: NOW, starter=lambda *args: None,
                                            stopper=lambda *args: False, lookup=lambda *args: None,
                                            store_reader=lambda *args: (0, []))
        self.port = self.server.server_address[1]
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()
        super().tearDown()

    def call(self, method, path, body=None, headers=None):
        connection = http.client.HTTPConnection("127.0.0.1", self.port, timeout=5)
        try:
            connection.request(method, path, body=body, headers=headers or {})
            reply = connection.getresponse()
            return reply.status, reply.read()
        finally:
            connection.close()

    def post(self, data, kind="application/json", path="/api/choose"):
        return self.call("POST", path, json.dumps(data), {"Content-Type": kind})

    def test_a_dinner_is_chosen_over_http(self):
        status, body = self.post({"meal": M1, "recipe_id": "r4"})
        found = json.loads(body)
        self.assertEqual((status, found["picked"][M1], found["shopping"]["total"]), (200, "r4", 296))
        status, body = self.call("GET", "/api/state")
        self.assertEqual(json.loads(body)["picked"][M1], "r4")

    def test_a_wrong_choice_is_a_400_and_a_foreign_one_a_403(self):
        status, body = self.post({"meal": M1, "recipe_id": "r6"})
        self.assertEqual(status, 400)
        self.assertIn("not one of the options", json.loads(body)["error"])
        self.assertEqual(self.post({"meal": M1, "recipe_id": "r4"}, kind="text/plain")[0], 403)
        connection = http.client.HTTPConnection("127.0.0.1", self.port, timeout=5)
        connection.request("POST", "/api/choose", json.dumps({"meal": M1, "recipe_id": "r4"}),
                           {"Content-Type": "application/json", "Origin": "https://evil.example"})
        self.assertEqual(connection.getresponse().status, 403)
        connection.close()


def older_plan():
    """What a plan looked like when the week was seven dated days: days[] with a dinner for each cooking day (the dinners
    to choose from in options), the children's versions and the matlådor packed on the day, and the other days eating out."""
    plan = fx.plan_with_options()
    meals = plan.pop("meals_to_cook")
    days = []
    for meal, (name, date) in zip(meals, (("Mon", "2026-12-21"), ("Tue", "2026-12-22"), ("Wed", "2026-12-23"))):
        recipe = recipe_of(plan, meal["recipe_id"])
        days.append(dict(meal, day=name, date=date, mode="cook", baby=recipe.pop("baby"), toddler=recipe.pop("toddler"),
                         matlada_source="packs 2 portions"))
        del days[-1]["id"]
    days += [{"day": name, "date": "2026-12-%d" % date, "mode": "eat_out"}
             for name, date in (("Thu", 24), ("Fri", 25), ("Sat", 26), ("Sun", 27))]
    plan["days"] = days
    del plan["inventory"]["confirmed"][0]["use_meal"]
    plan["inventory"]["confirmed"][0]["use_day"] = "Tue"
    return plan


class OlderPlans(unittest.TestCase):
    def test_a_plan_made_of_dated_days_becomes_the_meals_to_cook_of_its_cooking_days(self):
        plan = checks.upgraded(older_plan())
        self.assertNotIn("days", plan)
        self.assertEqual([(meal["id"], meal["recipe_id"], meal["options"], meal["portions_packed"])
                          for meal in plan["meals_to_cook"]],
                         [("m1", "r1", ["r1", "r4", "r5"], 2), ("m2", "r2", ["r2", "r6", "r7"], 2),
                          ("m3", "r3", ["r3", "r8", "r9"], 2)])
        for gone in ("day", "date", "mode", "matlada_source"):
            self.assertTrue(all(gone not in meal for meal in plan["meals_to_cook"]), gone)

    def test_it_is_marked_and_judged_by_the_older_rules(self):
        plan = checks.upgraded(older_plan())
        self.assertIs(plan["from_days"], True)
        self.assertNotIn("from_days", fx.plan_with_options())
        plan["meals_to_cook"][2]["portions_packed"] = 0  # a dinner with no lunchboxes: allowed then, not now
        errors, warnings = problems(plan, request())
        self.assertEqual(errors, [])
        self.assertTrue(any("every meal must give 2 to 6 lunchboxes" in warning for warning in warnings), warnings)
        self.assertIn("Dinner for two, no lunchboxes", checks.to_markdown(plan, None, request()))
        del plan["from_days"]
        self.assertTrue(any("every meal must give 2 to 6 lunchboxes" in error for error in problems(plan, request())[0]))

    def test_what_the_days_said_about_the_children_moves_to_their_recipes(self):
        plan = checks.upgraded(older_plan())
        self.assertEqual((recipe_of(plan, "r1")["baby"], recipe_of(plan, "r3")["toddler"]),
                         ("Mash the dhal and skip the chili.", "Short pasta."))
        self.assertEqual(problems(plan, request()), ([], []))

    def test_use_a_day_becomes_use_a_meal(self):
        confirmed = checks.upgraded(older_plan())["inventory"]["confirmed"]
        self.assertEqual((confirmed[0]["use_meal"], "use_day" in confirmed[0]), ("Meal 2", False))

    def test_a_plan_with_meals_is_left_alone_and_a_broken_one_survives(self):
        plan = fx.plan_with_options()
        self.assertIs(checks.upgraded(plan), plan)
        for broken in ({"days": "none"}, {"days": [1, "x", {"mode": "cook"}]}, "not a plan", None):
            with self.subTest(broken=broken):
                checks.upgraded(broken)
        self.assertEqual(len(checks.upgraded({"days": [1, "x", {"mode": "cook"}]})["meals_to_cook"]), 1)

    def test_it_loads_as_meals_both_where_it_is_made_and_where_it_is_put_aside(self):
        with tempfile.TemporaryDirectory() as project:
            for folder in ("state/meals", checks.PREVIOUS):
                os.makedirs(os.path.join(project, folder))
                with open(os.path.join(project, folder, "plan.json"), "w", encoding="utf-8") as handle:
                    json.dump(older_plan(), handle)
            for folder in (None, checks.PREVIOUS):
                plan, errors, warnings = checks.load_plan(project, folder)
                self.assertEqual((len(plan["meals_to_cook"]), errors), (3, []))
            self.assertEqual(choices.picked(plan), {M1: "r1", M2: "r2", M3: "r3"})

    def test_its_list_and_the_dashboard_follow_it_like_any_other_plan(self):
        with tempfile.TemporaryDirectory() as project:
            os.makedirs(os.path.join(project, "agents/meals"))
            shutil.copy(os.path.join(ROOT, "agents/meals/README.md"), os.path.join(project, "agents/meals/README.md"))
            dashboard.write_json(project, "state/meals/request.json", request())
            dashboard.write_json(project, "state/meals/plan.json", older_plan())
            state = dashboard.api_state(project, TODAY)
            self.assertEqual((state["plan_errors"], [meal["id"] for meal in state["plan"]["meals_to_cook"]],
                              state["picked"]), ([], ["m1", "m2", "m3"], {M1: "r1", M2: "r2", M3: "r3"}))
            self.assertNotIn("days", state["plan"])
            self.assertEqual(state["shopping"]["total"], 228)
            self.assertIs(state["meals"]["older"], True)  # the page says it is an older plan
            found = dashboard.choose_dinner(project, {"meal": M1, "recipe_id": "r4"}, TODAY)
            self.assertEqual(found["shopping"]["total"], 296)


class PageAndBriefs(unittest.TestCase):
    def test_the_page_has_the_request_the_plan_with_its_recipes_and_the_shopping_list(self):
        html = dashboard.page()
        for tab in ('data-tab="request"', 'data-tab="plan"', 'data-tab="shopping"', "2 · Plan with recipes",
                    "3 · Shopping list", "Show recipe", "Meals to cook", "Meals this week", "Stores you shop at",
                    "store_pages:", "hashchange",
                    # three recipes for each meal to cook, and the pick that the list follows
                    "/api/choose", "Choose this", "Recommended", "Dinners you changed", "Your meals", '"meal-"',
                    "Recipes to choose from for each meal", "dinner_options:", "Try later",
                    # an older plan, with seven meals, says so; each meal gives 2 to 6 lunchboxes
                    "S.meals.older", "This is an older plan", "that give 2 to 6 lunchboxes each", "(each meal gives 2 to 6)"):
            self.assertIn(tab, html, tab)
        for gone in ('data-tab="recipes"', 'id="recipes"', "renderRecipes", "openRecipe", "3 · Recipes", "4 · Shopping",
                     "Your postcode",
                     # no weekdays, and no notes about the plan's checks
                     "dayName", "weekday", "Dinners to cook", "Dinners to choose from each day", "Your dinners",
                     "Worth a look", "plan_warnings", "day-"):
            self.assertNotIn(gone, html, gone)

    def test_the_planner_is_told_about_the_meals_to_cook_the_recipe_files_and_the_stores(self):
        with open(os.path.join(ROOT, ".claude/agents/meal-planner.md"), encoding="utf-8") as handle:
            brief = handle.read()
        for needed in ("plan-recipes-1.json", "the `row`", "store_pages", "request.meals", "other_meals", "try_recipes",
                       "liked.json", "`pack`", "`dinner_options`", "`meals_to_cook`", "`portions_packed`", "`options`",
                       "There are no days", "state/meals/plan.json` last", "`use_meal`",
                       "between 2 and 6 of them", "about four times a week and never every day",
                       "never spread the week over many small meals", "which to freeze"):
            self.assertIn(needed, brief, needed)
        for gone in ("`days`", "one dinner and no alternatives", "cooking day", "Mon-Wed", "`use_day`", "matlada_source",
                     "one per cooking day"):
            self.assertNotIn(gone, brief, gone)
        with open(os.path.join(ROOT, ".claude/skills/meals/SKILL.md"), encoding="utf-8") as handle:
            skill = handle.read()
        for needed in ("plan-recipes-<n>.json", "picked_stores", "--webprices", "Plan tab", "meals_to_cook", "meals_planned",
                       "`changed`", "`options`"):
            self.assertIn(needed, skill, needed)
        for gone in ("cook_days", "cooking day", "each day"):
            self.assertNotIn(gone, skill, gone)
        self.assertNotIn("Recipes tab", skill)


if __name__ == "__main__":
    unittest.main()
