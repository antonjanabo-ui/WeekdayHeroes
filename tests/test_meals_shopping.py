"""The editable shopping list and the markdown copy of a plan. All data is made up."""

import copy
import os
import sys
import unittest
from datetime import date

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from agents.meals import plan as plan_module  # noqa: E402
from agents.meals import prices, shopping  # noqa: E402
from tests import fixtures_meals as fx  # noqa: E402

TODAY = date(2026, 12, 20)
SETTINGS = {"stores": ["ICA", "Willys", "Coop", "Hemköp"], "max_stores": 2, "min_saving": 25}
LOG = prices.parse_price_log(
    "2026-12-19 | Willys | Mjölk | 14 kr/l\n2026-12-19 | ICA | Mjölk | 16 kr/l\n2026-12-19 | Lidl | Mjölk | 12 kr/l\n")[0]


def fresh():
    return shopping.seed(fx.plan(), now=0)


def rows_by_id(computed):
    return {row["id"]: row for row in computed["rows"]}


class Seeding(unittest.TestCase):
    def test_the_list_starts_as_the_plans_list(self):
        state = fresh()
        self.assertEqual([item["id"] for item in state["items"]], ["s1", "s2", "s3", "s4", "s5"])
        self.assertEqual(state["plan_id"], fx.PLAN["plan_id"])
        self.assertTrue(all(item["source"] == "plan" for item in state["items"]))

    def test_the_plan_is_not_changed_by_edits_to_the_list(self):
        plan = fx.plan()
        state = shopping.seed(plan, now=0)
        state["items"][0]["prices"]["Willys"]["sek"] = 1
        state["items"][0]["qty"] = "changed"
        self.assertEqual(plan["shopping"][0]["prices"]["Willys"]["sek"], 69)

    def test_a_new_plan_keeps_only_the_users_unticked_additions(self):
        state = fresh()
        for name in ("Bananer", "Mjölk", "Kaffe"):
            shopping.apply_op(state, {"op": "add", "item": name})
        shopping.apply_op(state, {"op": "check", "id": "u2", "on": True})
        shopping.apply_op(state, {"op": "remove", "id": "u3"})
        again = shopping.seed(fx.plan(plan_id="req-next"), state, now=0)
        self.assertEqual([item["id"] for item in again["items"] if item["source"] == "user"], ["u1"])
        self.assertEqual((again["removed"], again["checked"]), ([], []))


class Editing(unittest.TestCase):
    def test_adding_an_item_finds_prices_in_the_price_log(self):
        state = fresh()
        ident = shopping.apply_op(state, {"op": "add", "item": "mjölk", "qty": "2 l"}, LOG, TODAY)
        self.assertEqual(ident, "u1")
        item = shopping.find(state, "u1")
        self.assertEqual((item["source"], item["aisle"]), ("user", "Mejeri & ägg"))
        self.assertEqual(item["prices"]["Willys"]["sek"], 28.0)
        computed = shopping.compute(state, SETTINGS, 1600)
        self.assertEqual(rows_by_id(computed)["u1"]["tag"], "VERIFIED")

    def test_an_item_with_a_typed_price_and_store_is_pinned_there(self):
        state = fresh()
        shopping.apply_op(state, {"op": "add", "item": "Kaffe", "qty": "1 förp", "sek": "49,5", "store": "Coop"})
        row = rows_by_id(shopping.compute(state, SETTINGS, 1600))["u1"]
        self.assertEqual((row["store"], row["sek"], row["tag"], row["kind"]), ("Coop", 49.5, "ESTIMATED", "override"))

    def test_an_item_you_add_gets_a_price_at_once_without_typing_one(self):
        state = fresh()
        shopping.apply_op(state, {"op": "add", "item": "Mjölk", "qty": "2 l"})  # nothing in the price log
        computed = shopping.compute(state, SETTINGS, 1600)
        row = rows_by_id(computed)["u1"]
        self.assertEqual((row["sek"], row["tag"], row["kind"], row["rough"]), (32, "ESTIMATED", "estimate", True))
        self.assertIn("typical price", row["source_note"])
        self.assertEqual((computed["total"], computed["rough"], computed["rough_total"], computed["unpriced"]),
                         (236 + 32, 1, 32, 0))
        self.assertEqual(row["store"], computed["primary"])

    def test_an_item_that_is_in_no_list_gets_a_flat_guess_for_its_aisle(self):
        state = fresh()
        shopping.apply_op(state, {"op": "add", "item": "Zzyzx"})
        shopping.apply_op(state, {"op": "add", "item": "Zzyzx äpple fryst", "aisle": "Fryst"})
        rows = rows_by_id(shopping.compute(state, SETTINGS, 1600))
        self.assertEqual((rows["u1"]["sek"], rows["u1"]["rough"]), (35, True))
        self.assertIn("rough guess", rows["u1"]["source_note"])
        self.assertEqual(rows["u2"]["sek"], 32)  # "äpple" is in the list, whatever else the name says

    def test_an_amount_typed_into_the_name_is_split_off_and_priced(self):
        state = fresh()
        shopping.apply_op(state, {"op": "add", "item": "Mjölk 3 l"})
        shopping.apply_op(state, {"op": "add", "item": "500 g pasta"})
        shopping.apply_op(state, {"op": "add", "item": "Mjölk 3%"})  # a percentage is not an amount
        names = [(item["item"], item["qty"]) for item in state["items"] if item["source"] == "user"]
        self.assertEqual(names, [("Mjölk", "3 l"), ("pasta", "500 g"), ("Mjölk 3%", "")])
        rows = rows_by_id(shopping.compute(state, SETTINGS, 1600))
        self.assertEqual((rows["u1"]["sek"], rows["u2"]["sek"], rows["u3"]["sek"]), (48, 16, 16))

    def test_a_price_from_the_log_beats_the_rough_one(self):
        state = fresh()
        shopping.apply_op(state, {"op": "add", "item": "mjölk", "qty": "2 l"}, LOG, TODAY)
        row = rows_by_id(shopping.compute(state, SETTINGS, 1600))["u1"]
        self.assertEqual((row["sek"], row["tag"], row["rough"]), (28, "VERIFIED", False))
        self.assertEqual(shopping.compute(state, SETTINGS, 1600)["rough"], 0)
        self.assertEqual(shopping.unpriced_ids(state, SETTINGS["stores"]), [])

    def test_a_price_you_type_beats_the_rough_one_and_clearing_it_brings_it_back(self):
        state = fresh()
        shopping.apply_op(state, {"op": "add", "item": "Mjölk", "qty": "2 l"})
        shopping.apply_op(state, {"op": "edit", "id": "u1", "sek": 45})
        row = rows_by_id(shopping.compute(state, SETTINGS, 1600))["u1"]
        self.assertEqual((row["sek"], row["kind"], row["rough"]), (45, "override", False))
        shopping.apply_op(state, {"op": "edit", "id": "u1", "sek": ""})
        row = rows_by_id(shopping.compute(state, SETTINGS, 1600))["u1"]
        self.assertEqual((row["sek"], row["kind"], row["rough"]), (32, "estimate", True))

    def test_changing_the_amount_of_an_added_item_changes_its_rough_price(self):
        state = fresh()
        shopping.apply_op(state, {"op": "add", "item": "Mjölk", "qty": "1 l"}, (), TODAY)
        shopping.apply_op(state, {"op": "edit", "id": "u1", "qty": "4 l"}, (), TODAY)
        self.assertEqual(rows_by_id(shopping.compute(state, SETTINGS, 1600))["u1"]["sek"], 64)
        shopping.apply_op(state, {"op": "edit", "id": "s1", "qty": "2 kg"}, (), TODAY)  # a plan item keeps its price
        self.assertEqual(rows_by_id(shopping.compute(state, SETTINGS, 1600))["s1"]["sek"], 69)

    def test_changing_the_amount_looks_the_price_log_up_again(self):
        state = fresh()
        shopping.apply_op(state, {"op": "add", "item": "mjölk", "qty": "2 l"}, LOG, TODAY)
        shopping.apply_op(state, {"op": "edit", "id": "u1", "qty": "5 l"}, LOG, TODAY)
        self.assertEqual(shopping.find(state, "u1")["prices"]["Willys"]["sek"], 70.0)

    def test_rough_items_are_listed_for_reprice_until_a_real_price_arrives(self):
        state = fresh()
        shopping.apply_op(state, {"op": "add", "item": "Surdegsbröd"})
        shopping.apply_op(state, {"op": "add", "item": "Kaffe", "sek": 50})  # typed by you: nothing to look up
        self.assertEqual(shopping.unpriced_ids(state, SETTINGS["stores"]), ["u1"])
        self.assertEqual(shopping.compute(state, SETTINGS, 1600)["rough"], 1)
        shopping.merge_reprice(state, {"u1": {"prices": {"ICA": fx.price(39)}, "estimate_sek": None}})
        self.assertEqual(shopping.unpriced_ids(state, SETTINGS["stores"]), [])
        row = rows_by_id(shopping.compute(state, SETTINGS, 1600))["u1"]
        self.assertEqual((row["sek"], row["tag"], row["rough"]), (39, "VERIFIED", False))

    def test_a_plan_item_with_no_price_at_all_still_says_so_and_is_counted(self):
        state = fresh()
        state["items"][4]["estimate_sek"] = None  # the eggs: no store price and no estimate
        computed = shopping.compute(state, SETTINGS, 1600)
        self.assertIsNone(rows_by_id(computed)["s5"]["sek"])
        self.assertEqual((computed["unpriced"], computed["rough"]), (1, 0))
        self.assertEqual(shopping.unpriced_ids(state, SETTINGS["stores"]), ["s5"])
        shopping.apply_op(state, {"op": "edit", "id": "s5", "sek": 45})
        self.assertEqual(shopping.compute(state, SETTINGS, 1600)["unpriced"], 0)
        self.assertEqual(shopping.unpriced_ids(state, SETTINGS["stores"]), [])

    def test_the_check_at_home_items_never_use_a_rough_price(self):
        computed = shopping.compute(fresh(), SETTINGS, 1600)
        self.assertEqual((computed["rough"], computed["unsure_total"]), (0, 22))

    def test_bad_input_is_refused(self):
        state = fresh()
        for op in ({"op": "add", "item": ""}, {"op": "add", "item": "x" * 61}, {"op": "add", "item": "Ost", "sek": "abc"},
                   {"op": "add", "item": "Ost", "sek": -5}, {"op": "add", "item": "Ost", "sek": 99999},
                   {"op": "add", "item": "Ost", "store": "Kiosken"}, {"op": "remove", "id": "nope"},
                   {"op": "resolve", "id": "s1", "value": "have"}, {"op": "resolve", "id": "s4", "value": "maybe"},
                   {"op": "wipe"}):
            with self.subTest(op=op):
                with self.assertRaises(ValueError):
                    shopping.apply_op(state, op)
        self.assertEqual(len(state["items"]), 5)

    def test_remove_restore_and_tick(self):
        state = fresh()
        base = shopping.compute(state, SETTINGS, 1600)["total"]
        shopping.apply_op(state, {"op": "remove", "id": "s5"})
        shopping.apply_op(state, {"op": "remove", "id": "s5"})
        computed = shopping.compute(state, SETTINGS, 1600)
        self.assertEqual(computed["total"], base - 38)
        self.assertTrue(rows_by_id(computed)["s5"]["removed"])
        shopping.apply_op(state, {"op": "restore", "id": "s5"})
        self.assertEqual(shopping.compute(state, SETTINGS, 1600)["total"], base)
        shopping.apply_op(state, {"op": "check", "id": "s1", "on": True})
        self.assertEqual(shopping.compute(state, SETTINGS, 1600)["bought"], 1)
        shopping.apply_op(state, {"op": "check", "id": "s1", "on": False})
        self.assertEqual(shopping.compute(state, SETTINGS, 1600)["bought"], 0)

    def test_aisles_are_guessed_from_the_name(self):
        for name, aisle in (("Frysta ärtor", "Fryst"), ("Laxfilé", "Fisk & skaldjur"), ("Kycklingfilé", "Fågel"),
                            ("Mjölk", "Mejeri & ägg"), ("Gul lök", "Frukt & grönt"), ("Pasta", "Torrvaror & konserver"),
                            ("Sojasås", "Kryddor & såser"), ("Tvättmedel", "Övrigt")):
            self.assertEqual(shopping.guess_aisle(name), aisle, name)

    def test_the_planners_new_prices_are_merged_by_id(self):
        state = fresh()
        shopping.apply_op(state, {"op": "add", "item": "Surdegsbröd"})
        self.assertEqual(shopping.compute(state, SETTINGS, 1600)["rough"], 1)
        changed = shopping.merge_reprice(state, {"u1": {"prices": {"ICA": fx.price(39)}, "estimate_sek": None},
                                                 "nope": {"estimate_sek": 5}, "s1": {"prices": {}, "estimate_sek": None}})
        self.assertEqual(changed, 1)
        computed = shopping.compute(state, SETTINGS, 1600)
        self.assertEqual((computed["unpriced"], computed["rough"]), (0, 0))


class Totals(unittest.TestCase):
    def test_the_cheapest_two_stores_are_chosen_and_each_item_goes_to_one(self):
        computed = shopping.compute(fresh(), SETTINGS, 1600)
        rows = rows_by_id(computed)
        # Willys has the chicken (69) and lentils (19), ICA the salmon (110); the eggs have no store price.
        self.assertEqual(computed["stores"], ["ICA", "Willys"])
        self.assertEqual((rows["s1"]["store"], rows["s2"]["store"], rows["s3"]["store"]), ("Willys", "Willys", "ICA"))
        self.assertEqual(rows["s5"]["kind"], "estimate")
        self.assertEqual(rows["s5"]["store"], computed["primary"])
        self.assertEqual(computed["total"], 69 + 19 + 110 + 38)
        self.assertEqual(sum(entry["total"] for entry in computed["by_store"]), computed["total"])
        self.assertEqual(rows["s1"]["alternatives"], {"Willys": 69, "ICA": 99, "Coop": 85})

    def test_savings_against_one_store_and_every_store(self):
        computed = shopping.compute(fresh(), SETTINGS, 1600)
        self.assertEqual(computed["single"], {"store": "Willys", "cost": 69 + 19 + 140 + 38})
        self.assertEqual(computed["saving"], (69 + 19 + 140 + 38) - (69 + 19 + 110 + 38))
        self.assertEqual(computed["all_stores_saving"], 0)

    def test_one_store_only_when_that_is_the_limit(self):
        computed = shopping.compute(fresh(), dict(SETTINGS, max_stores=1), 1600)
        self.assertEqual(len(computed["stores"]), 1)
        self.assertEqual({row["store"] for row in computed["rows"] if row["state"] == "buy"}, set(computed["stores"]))

    def test_unticked_stores_are_ignored_even_when_cheaper(self):
        computed = shopping.compute(fresh(), dict(SETTINGS, stores=["ICA", "Coop"]), 1600)
        self.assertNotIn("Willys", {row["store"] for row in computed["rows"]})

    def test_unsure_items_are_a_separate_subtotal_until_answered(self):
        state = fresh()
        computed = shopping.compute(state, SETTINGS, 1600)
        self.assertEqual((computed["unsure_total"], computed["total"]), (22, 69 + 19 + 110 + 38))
        self.assertTrue(rows_by_id(computed)["s4"]["unsure"])
        shopping.apply_op(state, {"op": "resolve", "id": "s4", "value": "have"})
        computed = shopping.compute(state, SETTINGS, 1600)
        self.assertEqual((computed["unsure_total"], computed["total"]), (0, 69 + 19 + 110 + 38))
        self.assertEqual(rows_by_id(computed)["s4"]["state"], "have")
        shopping.apply_op(state, {"op": "resolve", "id": "s4", "value": "buy"})
        computed = shopping.compute(state, SETTINGS, 1600)
        self.assertEqual((computed["unsure_total"], computed["total"]), (0, 69 + 19 + 110 + 38 + 22))
        self.assertFalse(rows_by_id(computed)["s4"]["unsure"])
        shopping.apply_op(state, {"op": "resolve", "id": "s4", "value": None})
        self.assertEqual(shopping.compute(state, SETTINGS, 1600)["unsure_total"], 22)

    def test_the_budget_and_the_tag_of_the_total(self):
        computed = shopping.compute(fresh(), SETTINGS, 200)
        self.assertEqual(computed["remaining"], 200 - computed["total"])
        self.assertEqual(computed["total_tag"], "ESTIMATED")  # the eggs are only an estimate
        state = fresh()
        shopping.apply_op(state, {"op": "remove", "id": "s5"})
        shopping.apply_op(state, {"op": "resolve", "id": "s4", "value": "have"})
        self.assertEqual(shopping.compute(state, SETTINGS, 1600)["total_tag"], "VERIFIED")

    def test_an_empty_list(self):
        computed = shopping.compute(shopping.empty(), SETTINGS, 1600)
        self.assertEqual((computed["total"], computed["rows"], computed["by_store"]), (0, [], []))

    def test_plain_text_for_pasting(self):
        state = fresh()
        shopping.apply_op(state, {"op": "check", "id": "s1", "on": True})
        text = shopping.format_text(shopping.compute(state, SETTINGS, 1600), "Week of 2026-12-21")
        self.assertIn("Willys (about", text)
        self.assertIn("[x] Kycklingfilé 1 kg - 69 kr", text)
        self.assertIn("Check at home first (about 22 kr", text)
        self.assertIn("- Crème fraîche 2 dl - no amount typed", text)
        self.assertNotIn("?", text)  # the text for pasting has no marker, only the heading


class Markdown(unittest.TestCase):
    def test_the_copy_has_the_six_parts_the_amber_rows_and_the_recipes(self):
        computed = shopping.compute(fresh(), SETTINGS, 1600)
        text = plan_module.to_markdown(fx.plan(), computed, fx.request())
        for heading in ("## 1. Budget, Inventory at Home & Store Strategy", "## 2. Weekly Menu & Matlåda Map",
                        "## 3. Favorite-Recipe Tie-Ins", "## 4. Shopping List (Aisle-Grouped)",
                        "## 5. Prep & Matlåda Logistics", "## 6. Recipes"):
            self.assertIn(heading, text)
        self.assertIn('<span style="color:#d97706;"><strong>Crème fraîche 2 dl — check at home '
                      '(no amount typed)</strong></span>', text)  # still amber, with no 🟧 ? in front
        self.assertIn("**If you need to buy the check-at-home items: +22 kr**", text)
        self.assertNotIn("🟧", text)
        self.assertIn("- Frysta ärtor ~half bag\n", text)  # no "where" in the typed list: no empty brackets
        self.assertIn("- Crème fraîche: no amount typed\n", text)  # no amount: no gap before the colon
        self.assertIn("- Spenat 1 opened bag (fridge), use in Meal 1", text)
        self.assertIn("Kycklingfilé 1 kg: Willys · ~69 kr [VERIFIED]", text)
        self.assertIn("(Willys · ~22 kr [ESTIMATED])", text)
        self.assertIn("ICA 110 kr (1 item)", text)
        self.assertIn("### Meal 1: Indian lentil dhal with spinach (favourite 2)", text)
        self.assertIn("- Cook time: 35 min. Dinner for two and 2 lunchboxes", text)
        self.assertIn("- Cook time: 25 min. Dinner for two and 2 lunchboxes", text)
        self.assertIn("Could not reach: matpriskollen.se had no offer for crème fraîche", text)
        self.assertIn("### Indian lentil dhal", text)
        self.assertIn("Serves: 2 adults, toddler, baby and 2 matlådor. Active time: 35 min. For Meal 1. "
                      "Based on: [ICA](https://www.ica.se/recept/dhal-indisk-linsgryta-614423/).", text)
        self.assertIn("- 300 g Röda linser (buy)", text)
        self.assertIn("- 200 g Spenat (at home)", text)
        self.assertIn("- 2 tsk Garam masala (pantry staple)", text)
        self.assertIn("1. Fry the chopped onion and the spices in oil for two minutes.", text)
        self.assertIn("**Tips**\n- Keep the chili for the table.", text)

    def test_a_removed_item_and_one_already_at_home_are_left_out(self):
        state = fresh()
        shopping.apply_op(state, {"op": "remove", "id": "s5"})
        shopping.apply_op(state, {"op": "resolve", "id": "s4", "value": "have"})
        text = plan_module.to_markdown(fx.plan(), shopping.compute(state, SETTINGS, 1600), fx.request())
        self.assertNotIn("Ägg 12 st", text)
        self.assertNotIn("color:#d97706", text)
        self.assertNotIn("If you need to buy", text)

    def test_the_copy_works_without_a_shopping_list(self):
        self.assertIn("open the dashboard", plan_module.to_markdown(fx.plan()))


if __name__ == "__main__":
    unittest.main()
