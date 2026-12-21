"""The meal planner dashboard: requests, recipe photos, the shopping list and the local server. All data is made up."""

import contextlib
import http.client
import io
import json
import os
import shutil
import sys
import tempfile
import threading
import unittest
from datetime import date, datetime
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from agents.meals import dashboard, prices, recipes, runner, saved  # noqa: E402
from tests import fixtures_meals as fx  # noqa: E402

NOW = datetime(2026, 12, 20, 10, 0, 0)
TODAY = NOW.date()
JPEG = b"\xff\xd8\xff\xe0" + b"made-up image bytes" + b"\xff\xd9"
DISH = recipes.key_of("https://www.koket.se/dhal-med-spenat") + ".jpg"  # the photo of the fixture's first recipe


def form(**changes):
    base = {"week_of": "2026-12-21", "budget_sek": "1600", "meals": "42", "matlador": "10", "max_cook_min": "40",
            "tags": [], "prefs_text": "", "at_home_text": "", "household_notes": "",
            "store_pages": [fx.WILLYS["url"], fx.ICA["url"]], "max_stores": "2", "min_saving": "25",
            "deals_text": "", "new_dishes": False, "snacks": False, "try": []}
    base.update(changes)
    return base


class Project(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.project = self.tmp.name
        os.makedirs(os.path.join(self.project, "agents/meals"))
        shutil.copy(os.path.join(ROOT, "agents/meals/README.md"), os.path.join(self.project, "agents/meals/README.md"))
        self.put("state/meals/stores.json", {"area": "Göteborg", "fetched": "2026-12-20", "stores": fx.STORES})

    def tearDown(self):
        self.tmp.cleanup()

    def put(self, path, data):
        dashboard.write_json(self.project, path, data)

    def seed_plan(self, request=None, plan=None):
        self.put("state/meals/request.json", request or fx.request())
        self.put("state/meals/plan.json", plan or fx.plan())


class Requests(Project):
    def test_the_week_starts_on_the_next_monday(self):
        for today, monday in ((date(2026, 12, 20), date(2026, 12, 21)), (date(2026, 12, 21), date(2026, 12, 21)),
                              (date(2026, 12, 22), date(2026, 12, 28))):
            self.assertEqual(dashboard.next_monday(today), monday)

    def test_a_request_is_saved_for_the_planner_and_remembers_the_defaults(self):
        found = dashboard.save_request(self.project, form(tags=["More fish"], prefs_text="julbord on the 24th",
                                                          deals_text=""), "request", TODAY, NOW)
        request = found["request"]
        self.assertEqual((request["status"], request["id"], request["budget_sek"]), ("requested", "req-20261220-100000", 1600))
        self.assertEqual((request["week_of"], request["meals"], request["area"]), ("2026-12-21", 42, "Göteborg"))
        # The picked stores, in the order of the chains, and the chains the list compares.
        self.assertEqual((request["store_pages"], request["stores"]), ([fx.ICA, fx.WILLYS], ["ICA", "Willys"]))
        for gone in ("days", "favorites", "breakfasts", "postcode"):
            self.assertNotIn(gone, request)
        self.assertEqual(dashboard.read_json(self.project, "state/meals/request.json"), request)
        prefs = dashboard.load_prefs(self.project)
        self.assertEqual((prefs["budget_sek"], prefs["stores"], prefs["matlador"]), (1600, ["ICA", "Willys"], 10))
        self.assertEqual(prefs["store_pages"], [fx.ICA, fx.WILLYS])

    def test_the_number_of_meals_starts_at_42_every_week(self):
        def save(data):
            return dashboard.save_request(self.project, data, "request", TODAY, NOW)["request"]

        self.assertEqual(save(form(meals="30"))["meals"], 30)
        self.assertNotIn("meals", dashboard.load_prefs(self.project))  # one week's number is not the next week's
        without = form()
        del without["meals"]
        self.assertEqual(save(without)["meals"], 42)

    def test_the_request_says_how_many_recipes_each_meal_offers(self):
        def save(data):
            return dashboard.save_request(self.project, data, "request", TODAY, NOW)["request"]

        self.assertEqual(save(form())["dinner_options"], 3)  # three unless the form says otherwise
        self.assertEqual(save(form(dinner_options="2"))["dinner_options"], 2)
        self.assertEqual(dashboard.load_prefs(self.project)["dinner_options"], 2)  # remembered for the next request
        self.assertEqual(dashboard.read_json(self.project, "state/meals/preferences.json")["dinner_options"], 2)
        self.assertEqual(save(form())["dinner_options"], 2)  # a form that does not say keeps the remembered number
        for wrong in ("0", "4", "many", None, True):
            with self.subTest(wrong=wrong):
                with self.assertRaises(ValueError):
                    save(form(dinner_options=wrong))

    def test_a_recipe_saved_to_try_goes_with_the_request_only_when_ticked(self):
        saved.add_to_try(self.project, {"name": "Green shakshuka", "ingredients": [], "steps": ["Cook."]}, TODAY)
        request = dashboard.save_request(self.project, form(), "request", TODAY, NOW)["request"]
        self.assertEqual(request["try_recipes"], [])
        request = dashboard.save_request(self.project, form(**{"try": ["green-shakshuka"] * 2}), "request", TODAY, NOW)
        self.assertEqual([entry["name"] for entry in request["request"]["try_recipes"]], ["Green shakshuka"])

    def test_no_new_request_while_a_plan_is_being_made(self):
        lock = runner.take_run_lock(self.project)  # as the running job holds it
        try:
            runner.write_run(self.project, state="running", request_id="req-x")
            with self.assertRaisesRegex(ValueError, "being made"):
                dashboard.save_request(self.project, form(), "request", TODAY, NOW)
            dashboard.save_request(self.project, form(), "save", TODAY, NOW)  # a draft disturbs nothing
        finally:
            os.close(lock)

    def test_a_draft_may_miss_the_budget_but_a_request_may_not(self):
        draft = dashboard.save_request(self.project, form(budget_sek=""), "save", TODAY, NOW)
        self.assertEqual((draft["request"]["status"], draft["request"]["id"]), ("draft", None))
        self.assertIn("No budget yet.", draft["warnings"])
        with self.assertRaisesRegex(ValueError, "budget"):
            dashboard.save_request(self.project, form(budget_sek=""), "request", TODAY, NOW)

    def test_bad_values_are_refused_with_what_to_fix(self):
        stranger = fx.store("Willys", "Willys Elsewhere", 9)["url"]
        bad = [{"budget_sek": "5"}, {"matlador": "99"}, {"meals": "0"}, {"meals": "101"}, {"meals": "some"},
               {"meals": True}, {"store_pages": []}, {"store_pages": [stranger]}, {"store_pages": "ICA"},
               {"tags": ["Free money"]}, {"try": ["gone"]}, {"try": "gone"}, {"prefs_text": "x" * 3000},
               {"max_stores": "9"}]
        for changes in bad:
            with self.subTest(changes=changes):
                with self.assertRaises(ValueError):
                    dashboard.save_request(self.project, form(**changes), "request", TODAY, NOW)
        with self.assertRaises(ValueError):
            dashboard.save_request(self.project, form(), "launch", TODAY, NOW)
        self.assertFalse(os.path.exists(os.path.join(self.project, "state/meals/request.json")))

    def test_pasted_price_lines_join_the_price_log_when_requesting(self):
        deals = "2026-12-20 | Willys | Kycklingfilé | 69 kr/kg (kampanj)\nlax är billig på ICA\n2026-12-20 | Kiosken | Smör | 5 kr"
        found = dashboard.save_request(self.project, form(deals_text=deals), "request", TODAY, NOW)
        self.assertEqual(found["prices_added"], 1)
        self.assertEqual([entry["item"] for entry in prices.load_log(self.project)], ["Kycklingfilé"])
        self.assertEqual(found["request"]["deals_text"], deals)  # the planner still reads the whole note
        again = dashboard.save_request(self.project, form(deals_text=deals), "request", TODAY, NOW)
        self.assertEqual(again["prices_added"], 0)

    def test_the_groceries_at_home_are_one_list_saved_with_the_request(self):
        found = dashboard.save_request(self.project, form(
            at_home_text="Spenat 1 påse\nCrème fraîche 2 dl\n\nFrysta ärtor 500 g\nPasta 500 g"), "request", TODAY, NOW)
        request = found["request"]
        self.assertEqual(request["at_home_text"], "Spenat 1 påse\nCrème fraîche 2 dl\n\nFrysta ärtor 500 g\nPasta 500 g")
        self.assertEqual(dashboard.at_home_lines(request), 4)  # the blank line is not a grocery
        self.assertEqual(found["warnings"], [])
        for gone in ("photos", "flyers", "fridge_text", "freezer_text", "pantry_text", "use_first"):
            self.assertNotIn(gone, request)

    def test_the_old_lists_and_use_first_in_a_form_are_ignored(self):
        old = form(fridge_text="Mjölk", freezer_text="Fisk", pantry_text="Ris", use_first="mjölk")
        request = dashboard.save_request(self.project, old, "request", TODAY, NOW)["request"]
        self.assertEqual(request["at_home_text"], "")
        for gone in ("fridge_text", "freezer_text", "pantry_text", "use_first"):
            self.assertNotIn(gone, request)

    def test_a_request_with_nothing_at_home_is_warned_about(self):
        found = dashboard.save_request(self.project, form(), "request", TODAY, NOW)
        self.assertTrue(any("No groceries typed in" in text for text in found["warnings"]), found["warnings"])
        blank = dashboard.save_request(self.project, form(at_home_text="  \n \n"), "request", TODAY, NOW)
        self.assertTrue(any("No groceries typed in" in text for text in blank["warnings"]))

    def test_the_list_must_be_text_of_a_sensible_length(self):
        with self.assertRaises(ValueError):
            dashboard.save_request(self.project, form(at_home_text="x" * 8001), "request", TODAY, NOW)
        with self.assertRaises(ValueError):
            dashboard.save_request(self.project, form(at_home_text=["Spenat"]), "request", TODAY, NOW)
        dashboard.save_request(self.project, form(at_home_text="x" * 8000), "request", TODAY, NOW)


class Images(Project):
    def cache(self, name=DISH, data=JPEG, **entry):
        os.makedirs(os.path.join(self.project, recipes.IMAGES), exist_ok=True)
        with open(os.path.join(self.project, recipes.IMAGES, name), "wb") as handle:
            handle.write(data)
        found = {"file": name, "credit": "koket.se", "page": "https://www.koket.se/dhal-med-spenat"}
        found.update(entry)
        self.put(recipes.INDEX, {recipes.key_of("https://www.koket.se/dhal-med-spenat"): found})

    def test_a_recipe_shows_the_photo_that_was_fetched_for_its_page(self):
        self.seed_plan()
        self.cache()
        images = dashboard.api_state(self.project, TODAY)["images"]
        self.assertEqual(images["r1"]["file"], DISH)
        self.assertEqual(images["r1"]["credit"], "koket.se")
        self.assertIsNone(images["r2"]["file"])  # its page has not been fetched
        self.assertIn("fetched yet", images["r2"]["note"])

    def test_a_missing_photo_says_why(self):
        self.seed_plan()
        images = dashboard.api_state(self.project, TODAY)["images"]
        self.assertIn("fetched yet", images["r1"]["note"])
        self.put(recipes.INDEX, {recipes.key_of("https://www.koket.se/dhal-med-spenat"):
                                 {"page": "x", "error": "No photo: www.ica.se answered 403 (it blocks automated readers)."}})
        self.assertIn("403", dashboard.api_state(self.project, TODAY)["images"]["r1"]["note"])

    def test_there_are_no_images_before_a_plan(self):
        self.assertEqual(dashboard.api_state(self.project, TODAY)["images"], {})


class State(Project):
    def test_before_any_plan_there_is_nothing_to_shop_for(self):
        state = dashboard.api_state(self.project, TODAY)
        self.assertEqual((state["status"], state["plan"], state["shopping"]), ("none", None, None))
        self.assertEqual(state["next_monday"], "2026-12-21")
        self.assertEqual((len(state["saved"]["favourites"]), state["saved"]["to_try"]), (12, []))
        self.assertEqual((state["default_meals"], state["run"]["state"]), (42, "idle"))
        self.assertEqual(len(state["store_list"]["stores"]), len(fx.STORES))
        with self.assertRaisesRegex(ValueError, "no plan"):
            dashboard.shopping_change(self.project, {"op": "add", "item": "x"}, TODAY)
        with self.assertRaises(ValueError):
            dashboard.export(self.project)

    def test_a_requested_plan_becomes_ready_when_the_plan_answers_it(self):
        self.put("state/meals/request.json", fx.request())
        self.assertEqual(dashboard.api_state(self.project, TODAY)["status"], "requested")
        self.put("state/meals/plan.json", fx.plan())
        state = dashboard.api_state(self.project, TODAY)
        self.assertEqual((state["status"], state["plan_errors"], state["plan_stale"]), ("ready", [], False))
        self.assertEqual(state["shopping"]["total"], 236)
        self.assertIn("Willys", state["shopping_text"])

    def test_the_state_says_how_the_meals_to_cook_cover_the_meals_asked_for(self):
        self.put("state/meals/request.json", fx.request(meals=42))
        self.put("state/meals/plan.json", fx.plan())
        meals = dashboard.api_state(self.project, TODAY)["meals"]
        self.assertEqual(meals, {"needed": 42, "meals": 3, "dinner_meals": 6, "matlador": 6, "cooked": 12, "other": 0,
                                 "covered": 12, "older": False,
                                 "text": "Cook 3 meals: 6 dinner portions and 6 lunchboxes, 12 in all. "
                                         "That plans 12 of the 42 meals you asked for."})
        # A plan that answers an older request does not say what the new request asks for.
        self.put("state/meals/request.json", fx.request(id="req-newer", meals=30))
        meals = dashboard.api_state(self.project, TODAY)["meals"]
        self.assertEqual((meals["needed"], meals["covered"]), (None, 12))
        os.remove(os.path.join(self.project, "state/meals/plan.json"))
        self.assertIsNone(dashboard.api_state(self.project, TODAY)["meals"])

    def test_an_older_plan_is_shown_but_marked_stale(self):
        self.seed_plan(request=fx.request(id="req-newer"))
        state = dashboard.api_state(self.project, TODAY)
        self.assertEqual((state["status"], state["plan_stale"]), ("requested", True))
        self.assertEqual(state["plan_errors"], [])  # an old plan is not a broken plan

    def test_the_plan_that_was_put_aside_is_shown_until_the_new_one_is_written(self):
        self.put("state/meals/request.json", fx.request(id="req-newer"))
        for name, data in (("plan.json", fx.plan()), ("plan-recipes-1.json", {"plan_id": fx.plan()["plan_id"], "recipes": []})):
            self.put("state/meals/previous/" + name, data)
        state = dashboard.api_state(self.project, TODAY)  # the planner is working: the live plan.json is not there
        self.assertEqual((state["plan"]["plan_id"], state["plan_stale"], state["plan_errors"]),
                         (fx.plan()["plan_id"], True, []))
        self.assertEqual(state["shopping"]["total"], 236)  # the old list still works while the new plan is made
        self.put("state/meals/plan.json", fx.plan(plan_id="req-newer"))  # the new plan arrives
        self.assertEqual(dashboard.api_state(self.project, TODAY)["plan"]["plan_id"], "req-newer")

    def test_nothing_is_shown_when_there_is_no_plan_anywhere(self):
        self.put("state/meals/request.json", fx.request())
        state = dashboard.api_state(self.project, TODAY)
        self.assertEqual((state["plan"], state["shopping"], state["status"]), (None, None, "requested"))

    def test_a_plan_with_red_meat_is_flagged_but_the_list_still_works(self):
        bad = fx.plan()
        bad["meals_to_cook"][0]["dinner"] = "Fläskfilé"
        self.seed_plan(plan=bad)
        state = dashboard.api_state(self.project, TODAY)
        self.assertTrue(any("red meat" in text for text in state["plan_errors"]))
        self.assertIsNotNone(state["shopping"])

    def test_a_broken_plan_file_is_reported_not_crashed_on(self):
        os.makedirs(os.path.join(self.project, "state/meals"), exist_ok=True)
        with open(os.path.join(self.project, "state/meals/plan.json"), "w") as handle:
            handle.write("{not json")
        state = dashboard.api_state(self.project, TODAY)
        self.assertEqual((state["plan"], state["shopping"]), (None, None))
        self.assertIn("not valid JSON", state["plan_errors"][0])
        self.put("state/meals/plan.json", {"plan_id": "x"})
        state = dashboard.api_state(self.project, TODAY)
        self.assertIsNone(state["shopping"])
        self.assertTrue(state["plan_errors"])

    def test_the_list_is_edited_and_kept_between_visits(self):
        self.seed_plan()
        found = dashboard.shopping_change(self.project, {"op": "add", "item": "Bananer", "qty": "6 st", "sek": 25}, TODAY)
        self.assertEqual(found["shopping"]["total"], 236 + 25)
        dashboard.shopping_change(self.project, {"op": "remove", "id": "s5"}, TODAY)
        again = dashboard.api_state(self.project, TODAY)["shopping"]
        self.assertEqual(again["total"], 236 + 25 - 38)
        self.assertEqual([row["id"] for row in again["rows"] if row["removed"]], ["s5"])
        with self.assertRaises(ValueError):
            dashboard.shopping_change(self.project, {"op": "remove", "id": "nope"}, TODAY)

    def test_the_store_limits_are_changed_from_the_list_and_remembered(self):
        self.seed_plan()
        found = dashboard.shopping_change(self.project, {"op": "settings", "stores": ["ICA", "Coop"],
                                                        "max_stores": 1, "min_saving": 0}, TODAY)
        self.assertEqual(len(found["shopping"]["stores"]), 1)
        self.assertEqual(found["shopping"]["settings"]["stores"], ["ICA", "Coop"])
        self.assertEqual(dashboard.read_json(self.project, "state/meals/request.json")["max_stores"], 1)
        self.assertEqual(dashboard.load_prefs(self.project)["stores"], ["ICA", "Coop"])
        with self.assertRaises(ValueError):
            dashboard.shopping_change(self.project, {"op": "settings", "stores": [], "max_stores": 1}, TODAY)

    def test_a_new_plan_starts_a_new_list_and_keeps_unticked_additions(self):
        self.seed_plan()
        dashboard.shopping_change(self.project, {"op": "add", "item": "Kaffe", "sek": 50}, TODAY)
        dashboard.shopping_change(self.project, {"op": "remove", "id": "s1"}, TODAY)
        self.put("state/meals/request.json", fx.request(id="req-next"))
        self.put("state/meals/plan.json", fx.plan(plan_id="req-next"))
        rows = dashboard.api_state(self.project, TODAY)["shopping"]["rows"]
        self.assertEqual([row["id"] for row in rows], ["s1", "s2", "s3", "s4", "s5", "u1"])
        self.assertFalse(any(row["removed"] for row in rows))

    def test_prices_the_planner_found_later_are_merged_once(self):
        self.seed_plan()
        dashboard.shopping_change(self.project, {"op": "add", "item": "Surdegsbröd"}, TODAY)
        self.assertEqual(dashboard.api_state(self.project, TODAY)["shopping"]["rough"], 1)
        self.put("state/meals/reprice.json", {"u1": {"prices": {"ICA": fx.price(39)}, "estimate_sek": None}})
        state = dashboard.api_state(self.project, TODAY)["shopping"]
        self.assertEqual((state["rough"], state["unpriced"]), (0, 0))
        dashboard.shopping_change(self.project, {"op": "edit", "id": "u1", "sek": 45}, TODAY)
        self.assertEqual(dashboard.api_state(self.project, TODAY)["shopping"]["total"], 236 + 45)  # not reapplied

    def test_a_bad_reprice_file_is_ignored(self):
        self.seed_plan()
        dashboard.shopping_change(self.project, {"op": "add", "item": "Surdegsbröd"}, TODAY)
        self.put("state/meals/reprice.json", {"u1": {"prices": {"ICA": {"sek": 39}}}})  # no tag
        self.assertEqual(dashboard.api_state(self.project, TODAY)["shopping"]["rough"], 1)

    def test_the_export_is_written_for_the_week(self):
        self.seed_plan()
        path = dashboard.export(self.project)
        self.assertEqual(path, os.path.join("digests", "meals-2026-12-21.md"))
        with open(os.path.join(self.project, path), encoding="utf-8") as handle:
            text = handle.read()
        self.assertIn("## 4. Shopping List (Aisle-Grouped)", text)
        self.assertIn("Crème fraîche 2 dl — check at home (no amount typed)", text)
        self.assertNotIn("🟧", text)
        self.assertIn("## 6. Recipes", text)
        self.assertIn("300 g Röda linser (buy)", text)

    def test_status_line_and_unpriced_for_the_skill(self):
        self.put("state/meals/request.json", fx.request())
        self.assertEqual(dashboard.status_line(self.project, TODAY)["status"], "requested")
        self.put("state/meals/plan.json", fx.plan())
        status = dashboard.status_line(self.project, TODAY)
        self.assertEqual((status["status"], status["total"], status["unsure_items"], status["unsure_total"]),
                         ("ready", 236, 1, 22))
        self.assertEqual(status["at_home_lines"], 4)
        self.assertEqual((status["unpriced"], status["rough"]), (0, 0))
        self.assertEqual(json.loads(json.dumps(status))["stores"], ["ICA", "Willys"])

    def test_the_skill_is_told_which_items_still_need_a_real_price(self):
        self.seed_plan()
        dashboard.shopping_change(self.project, {"op": "add", "item": "Surdegsbröd", "qty": "1 st"}, TODAY)
        dashboard.shopping_change(self.project, {"op": "add", "item": "Kaffe", "sek": 50}, TODAY)  # you priced it
        self.assertEqual(dashboard.status_line(self.project, TODAY)["rough"], 1)
        out = io.StringIO()
        with mock.patch.object(sys, "argv", ["dashboard.py", "--unpriced", "--project", self.project]):
            with contextlib.redirect_stdout(out):
                dashboard.main()
        self.assertEqual(out.getvalue().strip().splitlines(), ["u1 | Surdegsbröd | 1 st"])


class Server(Project):
    def setUp(self):
        super().setUp()
        self.started, self.stopped, self.looked, self.website, self.cannot_start = [], [], [], None, ""
        self.server = dashboard.make_server(self.project, 0, clock=lambda: NOW, starter=self.start,
                                            stopper=lambda project: self.stopped.append(project) or True,
                                            lookup=self.lookup, store_reader=lambda project, area: (7, ["Lidl: no"]))
        self.port = self.server.server_address[1]
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def start(self, project, request_id):  # in place of runner.start: nothing is run
        if self.cannot_start:
            raise ValueError(self.cannot_start)
        self.started.append(request_id)

    def lookup(self, project, name, qty, chains):  # in place of the store websites
        self.looked.append((name, qty, chains))
        return self.website

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()
        super().tearDown()

    def call(self, method, path, body=None, headers=None):
        connection = http.client.HTTPConnection("127.0.0.1", self.port, timeout=5)
        try:
            connection.request(method, path, body=body, headers=headers or {})
            reply = connection.getresponse()
            return reply.status, dict(reply.getheaders()), reply.read()
        finally:
            connection.close()

    def post(self, path, data, headers=None):
        sent = {"Content-Type": "application/json"}
        sent.update(headers or {})
        return self.call("POST", path, json.dumps(data), sent)

    def test_the_page_and_state_are_served_with_safe_headers(self):
        status, headers, body = self.call("GET", "/")
        self.assertEqual(status, 200)
        self.assertIn(b"<title>Meal Planner</title>", body)
        self.assertIn("default-src 'none'", headers["Content-Security-Policy"])
        self.assertEqual(headers["X-Content-Type-Options"], "nosniff")
        status, headers, body = self.call("GET", "/api/state")
        self.assertEqual((status, json.loads(body)["status"]), (200, "none"))
        self.assertEqual(self.call("GET", "/nothing")[0], 404)

    def test_a_small_answer_says_how_the_planner_is_getting_on(self):
        self.seed_plan(request=fx.request(id="req-1"), plan=fx.plan(plan_id="req-0"))
        runner.write_run(self.project, state="running", request_id="req-1", step="Planning the week")
        with mock.patch.object(runner, "take_run_lock", lambda project: None):  # the job holds its lock
            status, headers, body = self.call("GET", "/api/run")
        found = json.loads(body)
        self.assertEqual((status, found["status"], found["run"]["state"], found["run"]["step"]),
                         (200, "making", "running", "Planning the week"))
        self.assertLess(len(body), 500)  # the page asks every few seconds: no plan, no list, no store list
        self.assertEqual(headers["Cache-Control"], "no-store")
        self.put("state/meals/plan.json", fx.plan(plan_id="req-1"))
        runner.write_run(self.project, state="done", usage={"cost": 1.2, "turns": 9, "input": 5, "output": 3, "calls": 1})
        found = json.loads(self.call("GET", "/api/run")[2])
        self.assertEqual((found["status"], found["run"]["usage"]["cost"]), ("ready", 1.2))
        self.assertEqual(json.loads(self.call("GET", "/api/state")[2])["run"]["usage"]["cost"], 1.2)  # for the page's note

    def test_only_this_computers_own_page_may_ask(self):
        for headers in ({"Host": "evil.example"}, {"Host": "localhost:1"}):
            for path in ("/api/state", "/api/run", "/recipe-image/" + DISH):
                self.assertEqual(self.call("GET", path, headers=headers)[0], 403, path)
        self.assertEqual(self.post("/api/request", {"action": "save", "form": form()}, {"Origin": "http://evil.example"})[0], 403)
        self.assertEqual(self.call("GET", "/api/state", headers={"Origin": "http://localhost:%d" % self.port})[0], 200)

    def test_posts_must_be_json_for_the_right_address(self):
        body = json.dumps({"action": "save", "form": form()})
        for kind in ("text/plain", "application/x-www-form-urlencoded", "multipart/form-data; boundary=x", "image/jpeg", None):
            self.assertEqual(self.call("POST", "/api/request", body, {"Content-Type": kind} if kind else {})[0], 403, kind)
        for path in ("/api/other", "/api/photo?where=fridge", "/api/photo/delete"):  # photo upload is gone
            self.assertEqual(self.call("POST", path, body, {"Content-Type": "application/json"})[0], 403, path)

    def test_a_recipe_photo_is_served_from_the_cache_and_nothing_else_is(self):
        os.makedirs(os.path.join(self.project, recipes.IMAGES))
        with open(os.path.join(self.project, recipes.IMAGES, DISH), "wb") as handle:
            handle.write(JPEG)
        with open(os.path.join(self.project, recipes.INDEX), "w") as handle:
            handle.write("{}")
        status, headers, body = self.call("GET", "/recipe-image/" + DISH)
        self.assertEqual((status, headers["Content-Type"], body), (200, "image/jpeg", JPEG))
        self.assertEqual(headers["X-Content-Type-Options"], "nosniff")
        # A photo is named after its page and does not change, so the browser keeps it; everything else is fresh.
        self.assertEqual(headers["Cache-Control"], "private, max-age=86400")
        self.assertEqual(self.call("GET", "/api/state")[1]["Cache-Control"], "no-store")
        self.assertEqual(self.call("GET", "/")[1]["Cache-Control"], "no-store")
        for path in ("/recipe-image/index.json", "/recipe-image/../../request.json", "/recipe-image/..%2f..%2frequest.json",
                     "/recipe-image/" + DISH[:-4] + ".gif", "/recipe-image/", "/recipe-image/0123456789abcdef.jpg",
                     "/photo/" + DISH):
            self.assertEqual(self.call("GET", path)[0], 404, path)

    def test_the_page_may_show_its_own_pictures_and_nothing_from_elsewhere(self):
        policy = self.call("GET", "/")[1]["Content-Security-Policy"]
        self.assertIn("img-src 'self';", policy)
        self.assertNotIn("blob:", policy)
        self.assertNotIn("http", policy)

    def test_a_request_is_saved_and_answered_with_its_status(self):
        status, _, body = self.post("/api/request", {"action": "request", "form": form()})
        found = json.loads(body)
        self.assertEqual((status, found["status"], found["request"]["id"]), (200, "requested", "req-20261220-100000"))
        self.assertEqual((found["run"], self.started), ({"started": True}, ["req-20261220-100000"]))
        status, _, body = self.post("/api/request", {"action": "request", "form": form(budget_sek="")})
        self.assertEqual(status, 400)
        self.assertIn("budget", json.loads(body)["error"])
        self.assertEqual(self.post("/api/request", ["not", "an", "object"])[0], 400)
        self.assertEqual(self.call("POST", "/api/request", "{broken", {"Content-Type": "application/json"})[0], 400)

    def add(self, item):
        status, _, body = self.post("/api/shopping", {"op": "add", "item": item, "store": ""})
        self.assertEqual(status, 200)
        found = json.loads(body)["shopping"]
        return found, {row["id"]: row for row in found["rows"]}[json.loads(body)["added"]]

    def test_saving_a_draft_does_not_start_the_planner(self):
        self.post("/api/request", {"action": "save", "form": form()})
        self.assertEqual(self.started, [])

    def test_a_request_is_kept_when_the_planner_cannot_be_started(self):
        self.cannot_start = "Claude Code was not found on this computer."
        status, _, body = self.post("/api/request", {"action": "request", "form": form()})
        found = json.loads(body)
        self.assertEqual((status, found["run"]), (200, {"started": False, "message": self.cannot_start}))
        self.assertEqual(dashboard.read_json(self.project, "state/meals/request.json")["status"], "requested")

    def test_the_planner_can_be_stopped_and_started_again(self):
        self.assertEqual(self.post("/api/run", {"op": "start"})[0], 400)  # nothing to plan yet
        self.post("/api/request", {"action": "request", "form": form()})
        status, _, body = self.post("/api/run", {"op": "start"})
        self.assertEqual((status, json.loads(body), len(self.started)), (200, {"started": True}, 2))
        status, _, body = self.post("/api/run", {"op": "stop"})
        self.assertEqual((status, json.loads(body), self.stopped), (200, {"stopped": True}, [self.project]))
        self.assertEqual(self.post("/api/run", {"op": "dance"})[0], 400)

    def test_the_store_list_is_read_again_when_asked(self):
        status, _, body = self.post("/api/stores", {})
        found = json.loads(body)
        self.assertEqual((status, found["count"], found["problems"]), (200, 7, ["Lidl: no"]))
        self.assertEqual(len(found["store_list"]["stores"]), len(fx.STORES))

    def test_a_recipe_is_saved_from_the_plan(self):
        self.seed_plan()
        status, _, body = self.post("/api/recipe", {"op": "try", "recipe_id": "r3"})
        found = json.loads(body)
        self.assertEqual((status, found["result"]), (200, "It is one of your recipes already."))
        plan = fx.plan()
        plan["recipes"][2].update(n=None, name="Tomato pasta of our own")
        self.put("state/meals/plan.json", plan)
        found = json.loads(self.post("/api/recipe", {"op": "try", "recipe_id": "r3"})[2])
        self.assertEqual((found["result"], found["recipe_states"]["r3"]), ("Saved to try another week.", "to_try"))
        key = found["saved"]["to_try"][0]["key"]
        found = json.loads(self.post("/api/recipe", {"op": "like", "key": key})[2])
        self.assertEqual((found["saved"]["to_try"], found["recipe_states"]["r3"]), ([], "liked"))
        self.assertIn("Tomato pasta of our own", [f["name"] for f in found["saved"]["favourites"]])
        for bad in ({"op": "like", "recipe_id": "r99"}, {"op": "like", "key": "nope"}, {"op": "untry", "key": "nope"},
                    {"op": "eat", "recipe_id": "r3"}):
            self.assertEqual(self.post("/api/recipe", bad)[0], 400, bad)

    def test_an_item_added_from_the_page_is_priced_from_a_store_website(self):
        self.seed_plan()
        self.website = {"chain": "Willys", "sek": 23.5, "product": "Bananer (Testfrukt)", "size": "1 kg",
                        "qty": "1 kg", "date": "2026-12-20"}
        found, row = self.add("Bananer")
        self.assertEqual(self.looked, [("Bananer", "", ["ICA", "Willys", "Coop", "Hemköp"])])
        self.assertEqual((row["sek"], row["tag"], row["rough"], row["store"]), (23.5, "VERIFIED", False, "Willys"))
        self.assertEqual(found["total"], 236 + 23.5)

    def test_a_website_price_from_a_chain_not_compared_is_only_an_estimate(self):
        self.seed_plan(request=fx.request(stores=["ICA", "Willys"]))
        self.website = {"chain": "Hemköp", "sek": 24.4, "product": "Bananer", "size": "1 kg", "qty": "1 kg",
                        "date": "2026-12-20"}
        row = self.add("Bananer")[1]
        self.assertEqual((row["sek"], row["tag"], row["rough"], row["web"]), (24.4, "ESTIMATED", False, True))
        self.assertIn("hemkop.se 2026-12-20: Bananer", row["source_note"])

    def test_an_item_no_website_has_keeps_its_rough_price(self):
        self.seed_plan()
        found, row = self.add("Bananer")
        self.assertEqual((row["sek"], row["tag"], row["rough"]), (27, "ESTIMATED", True))  # the usual amount
        self.assertEqual((found["total"], found["rough"], found["rough_total"]), (236 + 27, 1, 27))

    def test_the_page_has_one_list_for_what_is_at_home_a_total_and_no_marker(self):
        html = dashboard.page()
        for gone in ("🟧", "use_first", "fridge_text", "freezer_text", "pantry_text", "Use up first", "Rough kr",
                     "Cupboard, shelves and counter", "Area (city)", "Your postcode", "renderDays",
                     "favorites:", "Price flag"):
            self.assertNotIn(gone, html, gone)
        for kept in ("at_home_text", "Groceries at home", "totalCard(C)", "Check at home first", "Meals this week",
                     "Stores you shop at", "Saved to try", "Save to my recipes", "Try later", "No amount or price to type"):
            self.assertIn(kept, html, kept)

    def test_the_shopping_list_is_edited_over_http(self):
        self.seed_plan()
        status, _, body = self.post("/api/shopping", {"op": "add", "item": "Bananer", "sek": 25})
        found = json.loads(body)
        self.assertEqual((status, found["shopping"]["total"]), (200, 236 + 25))
        self.assertIn("Bananer", found["text"])
        status, _, body = self.post("/api/shopping", {"op": "resolve", "id": "s4", "value": "buy"})
        self.assertEqual(json.loads(body)["shopping"]["unsure_total"], 0)
        status, _, body = self.post("/api/shopping", {"op": "remove", "id": "zzz"})
        self.assertEqual(status, 400)
        status, _, body = self.post("/api/export", {})
        self.assertEqual((status, json.loads(body)["path"]), (200, os.path.join("digests", "meals-2026-12-21.md")))
        status, headers, body = self.call("GET", "/export.md")
        self.assertEqual((status, headers["Content-Type"]), (200, "text/markdown; charset=utf-8"))
        self.assertIn(b"## 5. Prep", body)

    def test_a_huge_message_is_refused(self):
        big = json.dumps({"action": "save", "form": form(deals_text="x" * (dashboard.MAX_JSON + 1))})
        self.assertEqual(self.call("POST", "/api/request", big, {"Content-Type": "application/json"})[0], 400)


if __name__ == "__main__":
    unittest.main()
