"""The meal planner in a cloud session: the request without the dashboard and the state bundle. Made-up data."""

import json
import os
import shutil
import sys
import tempfile
import unittest
from datetime import datetime

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from agents.meals import cloud, dashboard, recipes  # noqa: E402
from tests import fixtures_meals as fx  # noqa: E402

NOW = datetime(2026, 12, 20, 10, 0, 0)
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

    def test_export_has_a_list_for_every_choice_of_dinners(self):
        plan = fx.plan_with_options()
        self.write("plan.json", json.dumps(plan))
        docs = cloud.documents(self.project)
        lists = docs["lists/0"]["lists"]
        self.assertEqual(len(lists), 27)
        self.assertNotEqual(lists["r1,r2,r3"], lists["r4,r2,r3"])
        self.assertIn("recipes/r9", docs)
        self.assertEqual(docs["app/plan"]["meals"][0]["options"], ["r1", "r4", "r5"])

    def test_bundle_documents_join_again(self):
        self.write("price_log.txt", "rad\n" * 40000)
        folder = os.path.join(self.project, "out")
        cloud.export(self.project, folder)
        self.assertGreater(dashboard.read_json(folder, "app-bundle.json")["parts"], 1)
        parts = dashboard.read_json(folder, "app-bundle.json")["parts"]
        saved = os.path.join(folder, "listed.txt")
        with open(saved, "w", encoding="utf-8") as handle:
            for number in reversed(range(parts)):
                data = dashboard.read_json(folder, "bundle-%03d.json" % number)
                handle.write(json.dumps({"id": "%03d" % number, "data": data}) + "\n")
            handle.write(json.dumps({"id": "999", "data": {"text": "left over"}}) + "\n")
        self.assertEqual(cloud.read_bundle(saved, parts), cloud.pack(self.project))

    def test_offers_are_read_from_the_pages_data(self):
        offer = {"id": 1, "offerKey": "a", "title": "Påhittad kyckling", "priceLabel": "69 kr/kg", "validTo": None}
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
