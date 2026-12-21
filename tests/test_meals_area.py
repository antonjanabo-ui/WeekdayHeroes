"""Which stores the planner reads: the ones picked on the dashboard, from the city's list. All data is made up."""

import contextlib
import io
import json
import os
import sys
import time
import unittest
from datetime import date
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from agents.meals import dashboard, prices, recipes, shopping, stores  # noqa: E402
from agents.meals import plan as checks  # noqa: E402
from tests import fixtures_meals as fx  # noqa: E402
from tests.test_meals_dashboard import NOW, TODAY, Project, form  # noqa: E402

SITE = "https://matpriskollen.se/mataffarer/"


def read(path):
    with open(os.path.join(ROOT, path), encoding="utf-8") as handle:
        return handle.read()


def city_page(*listed):
    """A city page as Matpriskollen builds it: the stores in a JSON-LD list."""
    items = [{"@type": "ListItem", "position": number, "name": store["name"], "url": store["url"]}
             for number, store in enumerate(listed, 1)]
    return ('<html><script type="application/ld+json">{not json</script><script type="application/ld+json">%s'
            "</script></html>" % json.dumps({"@type": "ItemList", "itemListElement": items}, ensure_ascii=False))


class Slugs(unittest.TestCase):
    def test_a_place_becomes_matpriskollens_address_word(self):
        for place, slug in (("Göteborg", "goteborg"), ("Västra Frölunda", "vastra-frolunda"), ("  Mölndal ", "molndal"),
                            ("Malmö", "malmo"), ("Umeå", "umea"), ("Åre", "are"), ("Kungsbacka", "kungsbacka"),
                            ("", ""), ("???", ""), (None, "")):
            with self.subTest(place=place):
                self.assertEqual(prices.area_slug(place), slug)

    def test_each_chosen_chain_gets_its_page_for_the_city(self):
        self.assertEqual(prices.area_pages("Göteborg", ["ICA", "Hemköp", "Lidl"]),
                         {"ICA": SITE + "ica/goteborg", "Hemköp": SITE + "hemkop/goteborg", "Lidl": SITE + "lidl/goteborg"})
        self.assertEqual(prices.area_pages("Malmö", ["Aldi", "Coop"]), {"Coop": SITE + "coop/malmo"})
        self.assertEqual(prices.area_pages("", ["ICA"]), {})

    def test_every_store_the_planner_knows_has_a_page_name(self):
        self.assertEqual(set(prices.CHAIN_SLUGS), set(prices.STORES))


class StoreList(Project):
    PAGES = {"ica": [fx.ICA], "willys": [fx.WILLYS], "coop": [fx.COOP], "hemkop": [fx.HEMKOP], "lidl": []}

    def setUp(self):
        super().setUp()
        os.remove(os.path.join(self.project, stores.LIST))
        self.asked, self.waited = [], []

    def get(self, url, accept, limit, page_rules=None, truncate=False):
        self.assertIsNone(page_rules(url))  # only the city pages
        self.asked.append(url)
        listed = self.PAGES[url.split("/")[-2]]
        if listed is None:
            raise recipes.Refused("it answered 503")
        return city_page(*listed).encode("utf-8"), "text/html"

    def refresh(self, area="Göteborg"):
        return stores.refresh(self.project, area, get=self.get, wait=self.waited.append, today=date(2026, 12, 20))

    def test_each_chains_city_page_is_read_with_a_pause_and_the_stores_are_saved(self):
        count, problems = self.refresh()
        self.assertEqual(self.asked, [SITE + chain + "/goteborg" for chain in ("ica", "willys", "coop", "hemkop", "lidl")])
        self.assertEqual(self.waited, [1, 1, 1, 1])
        self.assertEqual((count, problems), (4, ["Lidl: the page listed no stores"]))
        found = stores.load(self.project)
        self.assertEqual((found["area"], found["fetched"]), ("Göteborg", "2026-12-20"))
        self.assertEqual(found["stores"], [fx.ICA, fx.WILLYS, fx.COOP, fx.HEMKOP])

    def test_a_chain_that_cannot_be_read_keeps_the_stores_it_had(self):
        self.refresh()
        with mock.patch.dict(self.PAGES, {"willys": None}):
            count, problems = self.refresh()
        self.assertIn("Willys: it answered 503", problems)
        self.assertEqual(count, 4)
        self.assertIn(fx.WILLYS, stores.load(self.project)["stores"])
        with mock.patch.dict(self.PAGES, {"willys": None}):  # stores of another city are not kept
            self.refresh("Mölndal")
        self.assertNotIn(fx.WILLYS, stores.load(self.project)["stores"])

    def test_nothing_is_saved_when_no_page_can_be_read(self):
        with mock.patch.dict(self.PAGES, {chain: None for chain in self.PAGES}):
            count, problems = self.refresh()
        self.assertEqual((count, len(problems)), (0, 5))
        self.assertFalse(os.path.exists(os.path.join(self.project, stores.LIST)))

    def test_only_store_pages_of_matpriskollen_with_plain_names_are_kept(self):
        good = dict(fx.WILLYS, name="Willys &amp; Co Testtorget")
        bad = [dict(fx.WILLYS, url=url) for url in (
            "http://matpriskollen.se/butiker/willys--00000002-0000-4000-8000-000000000000",
            "https://evil.example/butiker/willys--00000002-0000-4000-8000-000000000000",
            "https://matpriskollen.se/butiker/willys--00000002-0000-4000-8000-000000000000?x=1",
            "https://matpriskollen.se/api/willys")]
        bad += [dict(fx.WILLYS, name=name) for name in ("", "x", "y" * 81, "two\nlines\x00", 5)]
        bad += [dict(fx.WILLYS, chain="Kiosken"), "Willys", None]
        for entry in bad:
            with self.subTest(entry=entry):
                self.assertIsNone(stores.clean_store(entry))
        self.assertEqual(stores.clean_store(good)["name"], "Willys & Co Testtorget")
        self.assertEqual(stores.parse_list(city_page(fx.WILLYS), "Willys"), [fx.WILLYS])
        self.assertEqual(stores.parse_list("<html>no list</html>", "Willys"), [])

    def test_the_list_pages_are_the_only_ones_read_for_it(self):
        self.assertIsNone(stores.rules(SITE + "willys/goteborg"))
        for url in ("https://matpriskollen.se/erbjudanden", "https://example.com/mataffarer/willys/goteborg",
                    "https://matpriskollen.se/api/stores"):
            self.assertTrue(stores.rules(url), url)

    def test_a_broken_or_hand_edited_list_is_read_as_far_as_it_holds(self):
        self.put(stores.LIST, {"area": "Göteborg", "stores": [fx.WILLYS, {"chain": "Willys"}, fx.WILLYS, "x"]})
        self.assertEqual(stores.load(self.project)["stores"], [fx.WILLYS])
        with open(os.path.join(self.project, stores.LIST), "w") as handle:
            handle.write("{oops")
        self.assertEqual(stores.load(self.project), {"area": "", "fetched": "", "stores": []})


class Requests(Project):
    def save(self, action="request", **changes):
        return dashboard.save_request(self.project, form(**changes), action, TODAY, NOW)["request"]

    def test_the_picked_stores_are_saved_with_the_request_and_for_next_time(self):
        picks = [fx.COOP["url"], fx.WILLYS["url"], fx.ICA["url"]]
        request = self.save(store_pages=picks)
        self.assertEqual(request["store_pages"], [fx.ICA, fx.WILLYS, fx.COOP])
        self.assertEqual(request["stores"], ["ICA", "Willys", "Coop"])
        self.assertEqual(dashboard.load_prefs(self.project)["store_pages"], [fx.ICA, fx.WILLYS, fx.COOP])

    def test_a_store_picked_before_stays_pickable_when_the_list_no_longer_has_it(self):
        self.save()
        self.put(stores.LIST, {"area": "Göteborg", "stores": [fx.COOP]})
        self.assertEqual(self.save()["store_pages"], [fx.ICA, fx.WILLYS])

    def test_a_draft_may_have_no_stores_yet_but_a_request_needs_one(self):
        draft = self.save("save", store_pages=[])
        self.assertEqual(draft["store_pages"], [])
        self.assertEqual(draft["stores"], ["ICA", "Willys", "Coop", "Hemköp"])  # the chains compared by default
        with self.assertRaisesRegex(ValueError, "pick the stores you shop at"):
            self.save(store_pages=[])

    def test_saved_preferences_that_are_wrong_fall_back_to_the_defaults(self):
        self.put("state/meals/preferences.json", {"area": 5, "store_pages": "Willys", "dinner_options": 7})
        found = dashboard.load_prefs(self.project)
        self.assertEqual((found["area"], found["store_pages"], found["dinner_options"]), ("Göteborg", [], 3))
        self.put("state/meals/preferences.json", {"dinner_options": True})
        self.assertEqual(dashboard.load_prefs(self.project)["dinner_options"], 3)
        self.put("state/meals/preferences.json", {"dinner_options": 2})
        self.assertEqual(dashboard.load_prefs(self.project)["dinner_options"], 2)
        self.put("state/meals/preferences.json", {"area": "!!!", "store_pages": [fx.WILLYS, {"url": "x"}]})
        found = dashboard.load_prefs(self.project)
        self.assertEqual((found["area"], found["store_pages"]), ("Göteborg", [fx.WILLYS]))


class ForTheSkill(Project):
    def run_main(self, *args):
        out = io.StringIO()
        with mock.patch.object(sys, "argv", ["dashboard.py", "--project", self.project] + list(args)):
            with contextlib.redirect_stdout(out):
                dashboard.main()
        return out.getvalue().strip().splitlines()

    def test_the_planner_is_handed_the_city_and_the_picked_stores(self):
        self.put("state/meals/request.json", fx.request(area="Göteborg", store_pages=[fx.WILLYS]))
        lines = self.run_main("--area")
        self.assertEqual(len(lines), 1)
        self.assertEqual(json.loads(lines[0]), {"area": "Göteborg", "stores": [fx.WILLYS]})

    def test_a_request_from_before_stores_could_be_picked_uses_the_saved_ones(self):
        self.put("state/meals/preferences.json", {"store_pages": [fx.COOP]})
        found = dashboard.area_settings(fx.request(), dashboard.load_prefs(self.project))
        self.assertEqual(found, {"area": "Göteborg", "stores": [fx.COOP]})

    def test_the_command_works_before_any_request_exists(self):
        self.assertEqual(json.loads(self.run_main("--area")[0]), {"area": "Göteborg", "stores": []})
        self.assertFalse(os.path.exists(os.path.join(self.project, "state/meals/request.json")))

    def test_the_status_line_names_the_picked_stores(self):
        self.put("state/meals/request.json", fx.request(store_pages=[fx.ICA, fx.WILLYS], meals=42))
        found = json.loads(self.run_main("--status")[0])
        self.assertEqual((found["picked_stores"], found["meals"]), (["ICA Maxi Testgatan", "Willys Testtorget"], 42))

    def test_all_lists_every_item_still_to_buy_and_not_only_the_unpriced(self):
        self.seed_plan()
        dashboard.shopping_change(self.project, {"op": "add", "item": "Surdegsbröd", "qty": "1 st"}, TODAY)
        dashboard.shopping_change(self.project, {"op": "resolve", "id": "s4", "value": "have"}, TODAY)
        dashboard.shopping_change(self.project, {"op": "remove", "id": "s5"}, TODAY)
        self.assertEqual(self.run_main("--unpriced"), ["u1 | Surdegsbröd | 1 st"])
        self.assertEqual([line.split(" | ")[0] for line in self.run_main("--unpriced", "--all")],
                         ["s1", "s2", "s3", "u1"])

    def test_the_shopping_code_knows_which_items_are_still_to_buy(self):
        state = shopping.seed(fx.plan(), now=0)
        self.assertEqual(shopping.all_ids(state), ["s1", "s2", "s3", "s4", "s5"])
        state["resolved"]["s4"] = "have"
        state["removed"].append("s5")
        self.assertEqual(shopping.all_ids(state), ["s1", "s2", "s3"])


class PriceNotes(Project):
    NOTES = {"store_strategy": "Coop Göteborg Andra Långgatan has the cream and the shrimp.",
             "price_flags": ["Lemons 3 for 10 kr at Willys Hemma Göteborg Heden."],
             "notes": ["Prices are from stores in Göteborg."], "blocked_sources": ["ICA showed no offers."]}

    def write_reprice(self, data, later=True):
        """reprice.json, made a little newer (or older) than plan.json."""
        self.seed_plan()
        self.put("state/meals/reprice.json", data)
        plan = os.path.join(self.project, "state/meals/plan.json")
        reprice = os.path.join(self.project, "state/meals/reprice.json")
        stamp = os.path.getmtime(plan)
        os.utime(reprice, (stamp + (60 if later else -60),) * 2)

    def summary(self):
        return dashboard.current(self.project)[2]["summary"]

    def test_a_later_reprice_replaces_the_price_notes_of_the_plan(self):
        self.write_reprice({"_summary": self.NOTES})
        found = self.summary()
        self.assertEqual(found["store_strategy"], self.NOTES["store_strategy"])
        self.assertEqual((found["price_flags"], found["notes"], found["blocked_sources"]),
                         (self.NOTES["price_flags"], self.NOTES["notes"], self.NOTES["blocked_sources"]))
        self.assertEqual(found["estimated_total_sek"], fx.plan()["summary"]["estimated_total_sek"])
        self.assertEqual(dashboard.api_state(self.project, TODAY)["plan"]["summary"]["notes"], self.NOTES["notes"])
        on_disk = dashboard.read_json(self.project, "state/meals/plan.json")
        self.assertEqual(on_disk["summary"], fx.plan()["summary"])  # the planner's own file is left alone

    def test_the_notes_also_go_with_the_plan_that_is_put_aside_while_a_new_one_is_made(self):
        self.write_reprice({"_summary": self.NOTES})
        live = os.path.join(self.project, "state/meals/plan.json")
        aside = os.path.join(self.project, "state/meals/previous")
        os.makedirs(aside)
        os.replace(live, os.path.join(aside, "plan.json"))  # as runner.stash_plan does: the file time goes along
        self.assertEqual(self.summary()["store_strategy"], self.NOTES["store_strategy"])
        stamp = os.path.getmtime(os.path.join(self.project, "state/meals/reprice.json"))
        os.utime(os.path.join(aside, "plan.json"), (stamp + 60,) * 2)  # a plan newer than the reprice is left as it is
        self.assertEqual(self.summary(), fx.plan()["summary"])

    def test_a_new_plan_is_not_overruled_by_an_older_reprice_file(self):
        self.write_reprice({"_summary": self.NOTES}, later=False)
        self.assertEqual(self.summary(), fx.plan()["summary"])

    def test_notes_that_are_not_in_the_format_are_ignored(self):
        for bad in ({"notes": "one text"}, {"store_strategy": ["a"]}, {"mood": "good"}, ["notes"]):
            with self.subTest(bad=bad):
                self.write_reprice({"_summary": bad})
                self.assertEqual(self.summary(), fx.plan()["summary"])

    def test_the_check_accepts_good_notes_and_names_the_bad_ones(self):
        ids = {"s1"}
        self.assertEqual(checks.validate_reprice({"_summary": self.NOTES}, ids), [])
        self.assertEqual(checks.validate_reprice({"_summary": {}}, ids), [])
        for bad in ({"notes": "one text"}, {"price_flags": [1]}, {"store_strategy": 3}, {"mood": "good"}, []):
            with self.subTest(bad=bad):
                errors = checks.validate_reprice({"_summary": bad}, ids)
                self.assertTrue(errors)
                self.assertTrue(all(message.startswith("reprice._summary") for message in errors), errors)

    def test_pricing_everything_again_replaces_the_old_prices(self):
        self.seed_plan()
        dashboard.current(self.project)  # the list exists before the new prices arrive
        self.put("state/meals/reprice.json", {
            "s1": {"prices": {"Coop": fx.price(80)}, "estimate_sek": None},   # now only Coop has it
            "s5": {"prices": {}, "estimate_sek": 40},                          # no store in the area has it
            "_summary": self.NOTES})
        later = time.time() + 30
        os.utime(os.path.join(self.project, "state/meals/reprice.json"), (later, later))
        state = dashboard.current(self.project)[4]
        self.assertEqual(list(shopping.find(state, "s1")["prices"]), ["Coop"])
        self.assertEqual((shopping.find(state, "s5")["prices"], shopping.find(state, "s5")["estimate_sek"]), ({}, 40))
        self.assertEqual(list(shopping.find(state, "s2")["prices"]), ["ICA", "Willys"])  # not listed: unchanged


class Briefs(unittest.TestCase):
    def test_the_planner_reads_the_offers_of_the_picked_stores(self):
        brief = read(".claude/agents/meal-planner.md")
        for text in ("store_pages", "/butiker/", "Matpriskollen", "_summary", "reprice.json"):
            self.assertIn(text, brief)
        for gone in ("area_pages", "store_names_text", "postcode closest"):
            self.assertNotIn(gone, brief)
        spec = read("agents/meals/README.md")
        self.assertIn("Falkenberg", spec)
        self.assertIn("Gothenburg", spec)

    def test_the_planner_is_not_made_to_read_what_it_does_not_need(self):
        brief = read(".claude/agents/meal-planner.md")
        for text in ("state/meals/price_recent.txt", "`limit: 60`", "without reading it first"):
            self.assertIn(text, brief)
        with open(os.path.join(ROOT, "agents/meals/plan.py"), encoding="utf-8") as handle:
            top = handle.read().split('"""')  # the rules are the module's top comment: the brief reads its first 60 lines
        self.assertLessEqual(top[0].count("\n") + top[1].count("\n") + 1, 60)
        self.assertIn("prices.py --recent", read(".claude/skills/meals/SKILL.md"))

    def test_the_page_says_how_long_a_plan_takes_and_what_the_last_one_used(self):
        page = dashboard.page()
        for text in ("five to ten minutes", "lastCost()", "the last plan used about", '"/api/run"'):
            self.assertIn(text, page)
        self.assertNotIn("half an hour", page)

    def test_the_skill_hands_over_the_stores_and_knows_reprice_all(self):
        skill = read(".claude/skills/meals/SKILL.md")
        for text in ("dashboard.py --area", "--unpriced --all", "reprice [all]"):
            self.assertIn(text, skill)

    def test_the_form_has_a_list_of_stores_to_pick_from(self):
        page = dashboard.page()
        for text in ("Stores you shop at", "Update the list", "/api/stores"):
            self.assertIn(text, page)
        for gone in ("Area (city)", "Your usual stores", "store_names_text", "picks the area from your internet address"):
            self.assertNotIn(gone, page)


if __name__ == "__main__":
    unittest.main()
