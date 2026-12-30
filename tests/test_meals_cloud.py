"""The meal planner in a cloud session: the request without the dashboard and the state bundle. Made-up data."""

import json
import os
import shutil
import sys
import tempfile
import unittest
from datetime import date, datetime, timezone

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from agents.meals import cloud, dashboard, recipes, storeweb  # noqa: E402
from tests import fixtures_meals as fx  # noqa: E402

NOW = datetime(2026, 12, 20, 10, 0, 0)
EARLY = datetime(2027, 1, 4, 5, 0, tzinfo=timezone.utc).timestamp()  # willys.se may be read
NOON = datetime(2027, 1, 4, 12, 0, tzinfo=timezone.utc).timestamp()  # and here it may not
PAGE = "https://matpriskollen.se/butiker/%s--00000000-0000-0000-0000-%012d"
SHOPS = [{"chain": "ICA", "name": "ICA Påhittad", "url": PAGE % ("ica", 1)},
         {"chain": "Willys", "name": "Willys Påhittad", "url": PAGE % ("willys", 2)}]


class CloudTest(unittest.TestCase):
    def setUp(self):
        self.project = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.project)
        self.write("stores.json", json.dumps({"area": "Göteborg", "fetched": "2026-12-20", "stores": SHOPS}))

    def write(self, name, text):
        folder = os.path.join(self.project, "state", "meals")
        os.makedirs(folder, exist_ok=True)
        with open(os.path.join(folder, name), "w", encoding="utf-8") as handle:
            handle.write(text)

    def ask(self, **form):
        return cloud.request(self.project, form, NOW.date(), NOW)["request"]

    def test_request_names_stores_and_remembers_them(self):
        first = self.ask(budget_sek=1600, shops=["willys påhittad"])
        self.assertEqual(first["status"], "requested")
        self.assertEqual(first["stores"], ["Willys"])
        again = self.ask()  # the next week: budget and stores come from the saved preferences
        self.assertEqual(again["budget_sek"], 1600)
        self.assertEqual(again["store_pages"], first["store_pages"])

    def test_request_refuses_an_unclear_store_name(self):
        for name in ("påhittad", "Coop", ""):
            with self.assertRaises(ValueError):
                self.ask(budget_sek=1600, shops=[name])

    def test_bundle_round_trip_keeps_only_the_planners_files(self):
        self.write("price_log.txt", "2026-12-20 | Willys | Ägg | 30 kr\n")
        self.write("plan-recipes-1.json", "{}")
        self.write("run.log", "not kept")
        os.symlink(os.path.abspath(__file__), os.path.join(self.project, "state", "meals", "liked.json"))
        bundle = cloud.pack(self.project)
        self.assertEqual(sorted(bundle["files"]), ["plan-recipes-1.json", "price_log.txt", "stores.json"])
        other = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, other)
        cloud.unpack(other, bundle)
        self.assertEqual(cloud.pack(other), bundle)

    def test_unpack_writes_nothing_from_a_bad_bundle(self):
        for name in ("../CLAUDE.md", "/etc/passwd", "run.json", "plan-recipes-1.json/../x"):
            bundle = {"version": 1, "files": {"price_log.txt": "x", name: "x"}}
            with self.assertRaises(ValueError):
                cloud.unpack(self.project, bundle)
            self.assertIsNone(dashboard.read_json(self.project, "state/meals/price_log.txt"))
            self.assertFalse(os.path.exists(os.path.join(self.project, "state", "meals", "price_log.txt")))

    def test_weekly_reads_only_the_picked_stores(self):
        offer = {"id": 1, "offerKey": "a", "title": "Påhittad ost", "priceLabel": "50 kr"}
        page = "<script>self.__next_f.push([1,%s])</script>" % json.dumps(json.dumps(offer, separators=(",", ":")))
        asked = []

        def get(url, *args, **kwargs):
            asked.append(url)
            return page.encode(), "text/html", url

        folder = os.path.join(self.project, "out")
        manifest, problems = cloud.weekly(self.project, {"shops": ["Willys Påhittad", "Okänd"]}, folder,
                                          get=get, wait=lambda s: None, clock=lambda: NOON)  # willys.se is closed
        self.assertEqual(asked, [SHOPS[1]["url"]])
        self.assertEqual(len(problems), 3)  # the unknown store, the closed hour and so no shelf prices
        offers = dashboard.read_json(folder, "app-offers.json")["stores"]
        self.assertEqual(offers, {"Willys Påhittad": ["Påhittad ost | 50 kr"]})
        self.assertEqual({entry["path"] for entry in manifest}, {"app/typical", "app/shops", "app/offers"})

    def test_weekly_saves_the_shelf_prices_of_a_readable_chain(self):
        category = {"results": [{"name": "Grädde|Visp", "priceValue": 25.0, "priceUnit": "kr/st",
                                 "displayVolume": "5dl", "manufacturer": "Påhittad"}]}
        asked = []

        def get(url, accept="", *args, **kwargs):
            asked.append(url)
            if "/c/" in url:
                return json.dumps(category).encode(), "application/json", url
            return b"<p>inga erbjudanden</p>", "text/html", url

        folder = os.path.join(self.project, "out")
        manifest, problems = cloud.weekly(self.project, {"shops": ["Willys Påhittad"]}, folder, get=get,
                                          wait=lambda s: None, today=date(2027, 1, 4), clock=lambda: EARLY)
        self.assertEqual(problems, [])
        paths = {path for category in storeweb.all_categories() for path in storeweb.paths_at("Willys", category)}
        self.assertEqual(len([url for url in asked if "willys.se/c/" in url]), len(paths))  # each path once
        meta = dashboard.read_json(folder, "app-shelf.json")
        self.assertEqual((meta["chain"], meta["fetched"], meta["parts"]), ("Willys", "2027-01-04", 1))
        self.assertIn({"k": "riven ost", "c": storeweb.MEJERI + "ost/riven-ost", "all": True}, meta["rules"])
        chunk = dashboard.read_json(folder, "shelf-0.json")
        self.assertEqual(chunk["fetched"], "2027-01-04")
        self.assertEqual(chunk["categories"][0]["p"], ["Grädde/Visp|Påhittad|25.0|st|5dl"])
        self.assertLessEqual({"app/shelf", "shelf/0"}, {entry["path"] for entry in manifest})
        self.assertEqual(dashboard.read_json(folder, "manifest.json"), manifest)

    def test_typical_prices_have_a_category(self):
        rows = {row["names"][0]: row["cat"] for row in cloud.typical_table()["rows"]}
        self.assertEqual(rows["köttbullar"], "Kött & chark")
        self.assertEqual(rows["ägg"], "Mejeri & ägg")
        self.assertEqual(rows["kyckling"], "Fågel")

    def test_offers_are_read_from_the_pages_data(self):
        offer = {"id": 1, "offerKey": "a", "title": "Påhittad kyckling", "subtitle": "$undefined", "priceLabel": "69 kr/kg", "validTo": None}
        chunk = json.dumps('4:["x",' + json.dumps(offer, separators=(",", ":")) + "]")
        page = "<script>self.__next_f.push([1,%s])</script>" % chunk
        self.assertEqual(cloud.offers_in(page), ["Påhittad kyckling | 69 kr/kg"])

    def test_the_proxy_is_used_only_in_a_cloud_container(self):
        env = {"HTTPS_PROXY": "http://127.0.0.1:3128"}
        self.assertIsNone(recipes.cloud_proxy(env))
        self.assertIsNone(recipes.cloud_proxy({"CLAUDE_CODE_REMOTE": "true"}))
        found = recipes.cloud_proxy(dict(env, CLAUDE_CODE_REMOTE="true"))
        connection = recipes.tunnelled("matpriskollen.se", found, 10)
        self.assertEqual((connection.host, connection.port), ("127.0.0.1", 3128))
        self.assertEqual(connection._tunnel_host, "matpriskollen.se")

    def test_addresses_made_of_numbers_stay_refused(self):
        for url in ("https://127.0.0.1/x", "https://169.254.169.254/x", "https://localhost/x"):
            with self.assertRaises(recipes.Refused):
                recipes.host_of(url)


if __name__ == "__main__":
    unittest.main()
