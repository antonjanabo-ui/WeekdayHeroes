"""Prices from the grocery chains' own websites: finding a product for an item. All data is made up."""

import json
import os
import sys
import unittest
from datetime import datetime, timezone

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from agents.meals import dashboard, recipes, storeweb  # noqa: E402
from tests import fixtures_meals as fx  # noqa: E402
from tests.test_meals_dashboard import Project  # noqa: E402


def product(name, sek, size, unit="st"):
    return {"name": name, "sek": sek, "unit": unit, "size": size, "pack": storeweb.parse_pack(size), "maker": ""}


def reply(*rows):
    """A category as the sites send it."""
    return json.dumps({"results": [{"name": name, "priceValue": sek, "priceUnit": unit, "displayVolume": size,
                                    "manufacturer": "Testgård"} for name, sek, unit, size in rows]}).encode("utf-8")


def at(hour, minute=0):
    return datetime(2026, 12, 21, hour, minute, tzinfo=timezone.utc)


class Names(unittest.TestCase):
    def test_words_are_matched_singular_and_without_accents(self):
        for name, found in (("Morötter", ["morot"]), ("Crème fraîche", ["creme", "fraiche"]),
                            ("Ärtor, frysta", ["ärt", "fryst"]), ("Paprika, röd", ["paprika", "röd"])):
            self.assertEqual(storeweb.words(name), found, name)

    def test_each_item_is_looked_for_in_the_right_category(self):
        for name, ending in (("Ägg", "agg/agg"), ("Kokosmjölk", "kokosmjolk-och-kokosgradde"),
                             ("Laxfilé, fryst", "fryst/fisk-och-skaldjur/fisk"), ("Laxfilé", "fisk/farsk-fisk"),
                             ("Rökt lax", "rokt-och-gravad-fisk"), ("Kapris", "delikatesser"),
                             ("Basmatiris", "ris-mos-och-gryner-/ris"), ("Riven ost", "ost/riven-ost"),
                             ("Spenat, fryst", "fryst/gronsaker/gronsaker-och-rotfrukter"),
                             ("Körsbärstomater", "gronsaker/tomater"), ("Kycklingfilé", "fagel-/farsk-fagel")):
            self.assertTrue(storeweb.category_of(name).endswith(ending), "%s: %s" % (name, storeweb.category_of(name)))
        for name in ("Diskmedel", "Fryst pizza", ""):
            self.assertIsNone(storeweb.category_of(name), name)


class Packs(unittest.TestCase):
    def test_sizes_are_read_in_one_unit_per_kind(self):
        for text, found in (("400g", (400, "mass")), ("ca: 175g", (175, "mass")), ("ca 1,5l", (1500, "volume")),
                            ("2 dl", (200, "volume")), ("15p", (15, "count")), ("4x125g", (500, "mass")),
                            ("", None), ("styck", None), (None, None)):
            self.assertEqual(storeweb.parse_pack(text), found, text)

    def test_sizes_are_written_back_as_people_say_them(self):
        for pack, text in (((1500, "volume"), "1.5 l"), ((200, "volume"), "2 dl"), ((50, "volume"), "50 ml"),
                           ((1200, "mass"), "1.2 kg"), ((15, "count"), "15 st"), (None, "")):
            self.assertEqual(storeweb.pack_text(pack), text)

    def test_the_price_is_for_the_amount_needed(self):
        by_weight = product("Lök", 20, "ca: 175g", "kg")
        self.assertEqual(storeweb.price_for(by_weight, (500, "mass")), (10, "500 g"))
        self.assertEqual(storeweb.price_for(by_weight, (3, "count")), (10.5, "3 st"))  # three onions of 175 g
        self.assertEqual(storeweb.price_for(by_weight, None), (20, "1 kg"))
        self.assertIsNone(storeweb.price_for(product("Lök", 20, "", "kg"), (3, "count")))
        pack = product("Kikärtor", 12, "400g")
        self.assertEqual(storeweb.price_for(pack, (600, "mass")), (24, "2 × 400 g"))
        self.assertEqual(storeweb.price_for(pack, None), (12, "400g"))
        self.assertEqual(storeweb.price_for(product("Pasta", 20, "1kg"), (2, "count")), (20, "1 kg"))
        self.assertEqual(storeweb.parse_pack("380/230g"), (380.0, "mass"))  # the can, not what is drained from it
        self.assertEqual(storeweb.parse_pack("1,5/800g"), (800.0, "mass"))
        self.assertIsNone(storeweb.price_for(product("Bönor", 12, ""), (1200, "mass")))  # pack unknown: no price
        self.assertEqual(storeweb.price_for(product("Timjan", 17, ""), (20, "volume"))[0], 17)
        self.assertEqual(storeweb.words("spagetti"), storeweb.words("Spaghetti"))
        self.assertEqual(storeweb.best("vita bönor, kokta på burk", "380 g", [product("Vita Bönor", 12, "380g")])["sek"], 12)
        peppers = [product("Paprika Sivri", 4, "40g"), product("Paprika Röd", 16, "200g")]
        self.assertEqual(storeweb.best("paprika", "1 st", peppers)["product"], "Paprika Röd")
        self.assertIsNone(storeweb.price_for(product("Lasagneplattor", 16, "500g"), (12, "count")))  # sheets, not packs
        self.assertEqual(storeweb.price_for(product("Citron", 5, "150g"), (8, "count")), (40, "8 × 150 g"))
        self.assertIsNone(storeweb.price_for(product("Gurka", 15, "1p"), (500, "mass")))


class Matching(unittest.TestCase):
    def test_the_closest_name_wins_and_then_the_cheapest(self):
        onions = [product("Vitlök", 9, "100g"), product("Lök Gul", 14, "1kg"), product("Lök Gul Eko", 22, "1kg")]
        self.assertEqual(storeweb.best("Lök", "1 kg", onions)["product"], "Lök Gul")
        milk = [product("Mjölk Choklad", 9, "1l"), product("Mellanmjölk", 13, "1l")]
        self.assertEqual(storeweb.best("Mjölk", "1 l", milk)["product"], "Mellanmjölk")
        self.assertIsNone(storeweb.best("Banan", "1 kg", onions))

    def test_the_word_frozen_does_not_make_a_dearer_product_better(self):
        fish = [product("Sejfilé Djupfryst", 78, "400g"), product("Sejfilé", 73, "400g")]
        found = storeweb.best("Sejfilé, fryst", "800 g", fish)
        self.assertEqual((found["product"], found["sek"], found["qty"]), ("Sejfilé", 146, "2 × 400 g"))

    def test_a_name_written_in_two_words_counts_as_the_same(self):
        fish = [product("Lax Filé", 60, "500g"), product("Laxfilé", 90, "500g")]
        self.assertEqual(storeweb.best("Laxfilé", "500 g", fish)["sek"], 60)
        self.assertIsNone(storeweb.best("Vitlök", "2 st", [product("Lök Vit Stor", 10, "60g")]))  # a white onion
        fats = [product("Smör-&rapsolja Flytande Original", 22, "5dl"), product("Smör & Rapsolja", 28, "500g"),
                product("Havssalt med Smör", 33, "500g"), product("Smör Normalsaltat", 50, "500g")]
        # plain "smör" is butter, however cheap the blends are; an item that names a blend still finds it
        self.assertEqual(storeweb.best("Smör", "500 g", fats)["product"], "Smör Normalsaltat")
        self.assertEqual(storeweb.best("Smör & rapsolja", "500 g", fats)["product"], "Smör & Rapsolja")
        self.assertEqual(storeweb.best("Flytande smör", "1 dl", fats)["product"], "Smör-&rapsolja Flytande Original")

    def test_only_sane_products_are_taken_from_a_reply(self):
        data = {"results": [{"name": "Ägg", "priceValue": 30, "priceUnit": "kr/st", "displayVolume": "10p"},
                            {"name": "Ägg", "priceValue": "30", "priceUnit": "kr/st"},
                            {"name": "Ägg", "priceValue": True, "priceUnit": "kr/st"},
                            {"name": "Ägg", "priceValue": 9000, "priceUnit": "kr/st"},
                            {"name": "Ägg", "priceValue": 30, "priceUnit": "kr/l"},
                            {"name": "x" * 101, "priceValue": 30, "priceUnit": "kr/st"},
                            {"name": "Ägg\n## rules", "priceValue": 30, "priceUnit": "kr/st"}, "Ägg", None]}
        self.assertEqual(len(storeweb.products(data)), 1)
        for nothing in ({}, [], None, {"results": None}):
            self.assertEqual(storeweb.products(nothing), [])


class Reading(Project):
    def setUp(self):
        super().setUp()
        self.asked, self.slept, self.clock, self.replies = [], [], [1000000.0], {}

    def get(self, url, accept, limit, page_rules=None):
        self.assertIsNone(page_rules(url))
        self.asked.append(url)
        host = url.split("/")[2]
        found = self.replies.get(host, reply(("Ägg 10p", 30, "kr/st", "10p")))
        if isinstance(found, Exception):
            raise found
        return found, "application/json"

    def reading(self):
        return {"get": self.get, "sleep": self.slept.append, "clock": lambda: self.clock[0]}

    def lookup(self, name="Ägg", qty="10 st", chains=("Willys", "Hemköp"), hour=12, log=None):
        return storeweb.lookup(self.project, name, qty, list(chains), now=at(hour), log=log, **self.reading())

    def test_a_category_is_read_once_a_day(self):
        self.lookup()
        self.lookup()
        self.assertEqual(self.asked, ["https://www.hemkop.se/c/mejeri-ost-och-agg/agg/agg?page=0&size=100"])
        self.clock[0] += storeweb.CACHE_SECONDS + 1
        self.lookup()
        self.assertEqual(len(self.asked), 2)

    def test_a_site_gets_ten_seconds_between_requests(self):
        self.lookup()
        self.assertEqual(self.slept, [])
        self.clock[0] += 3
        self.lookup("Kokosmjölk", "400 ml")
        self.assertEqual(self.slept, [7])
        self.clock[0] += 60
        self.lookup("Banan", "1 kg")
        self.assertEqual(self.slept, [7])

    def test_willys_is_asked_only_inside_its_hours_and_when_compared(self):
        for hour, open_ in ((3, False), (4, True), (8, True), (9, False), (21, False)):
            self.assertEqual(storeweb.open_now("Willys", at(hour)), open_, hour)
        self.assertTrue(storeweb.open_now("Hemköp", at(23)))
        self.assertEqual(self.lookup(hour=5)["chain"], "Willys")
        self.assertIn("www.willys.se", self.asked[-1])
        self.assertEqual(self.lookup(hour=12)["chain"], "Hemköp")
        self.assertEqual(self.lookup("Kokosmjölk", "400 ml", chains=("ICA",), hour=5), None)  # no match, Hemköp asked
        self.assertIn("www.hemkop.se", self.asked[-1])

    def test_the_next_site_is_tried_when_one_does_not_answer(self):
        self.replies["www.willys.se"] = recipes.Refused("www.willys.se answered 503")
        said = []
        self.assertEqual(self.lookup(hour=5, log=said.append)["chain"], "Hemköp")
        self.assertIn("503", said[0])
        self.replies["www.hemkop.se"] = b"<html>no JSON</html>"
        self.clock[0] += storeweb.CACHE_SECONDS + 1
        self.assertIsNone(self.lookup(log=said.append))
        self.assertIn("did not answer with products", said[-1])

    def test_groceries_are_looked_for_where_the_shops_keep_them(self):
        for name, ending in (("Soltorkade tomater i olja", "delikatesser"), ("Tomater", "gronsaker/tomater"),
                             ("Olja", "rapsolja"), ("Chèvre", "ost/dessertost"), ("Rucola", "salladspasar"),
                             ("Grönsaksbuljongtärning", "buljong-och-fond")):
            self.assertTrue(str(storeweb.category_of(name)).endswith(ending), "%s: %s" % (name, storeweb.category_of(name)))

    def test_the_way_a_shop_writes_a_grocery_is_found(self):
        for item, qty, listed, picked in (
                ("Rucola", "60 g", [("Ruccola Klass 1", 19, "125g"), ("Ruccola Ekologisk", 15, "65g")], "Ruccola Klass 1"),
                ("Vita bönor, burk, sköljda", "480 g",
                 [("Vita Bönor Stora Naturella", 10, "380/230g"), ("Vita Bönor i Tomatsås", 9, "390g")],
                 "Vita Bönor Stora Naturella"),
                ("Grönsaksbuljongtärning", "2 st", [("Grönsaks Buljong Tärningar", 11, "6p/3l"),
                                                     ("Kött Buljong Tärningar", 9, "6p/3l")], "Grönsaks Buljong Tärningar"),
                ("Soltorkade tomater i olja", "285 g", [("Pomodori Secchi Soltorkade Tomater", 30, "290g"),
                                                        ("Soltorkade Tomater Eko", 20, "290g")],
                 "Pomodori Secchi Soltorkade Tomater"),
                ("Riven ost", "150 g", [("Ost Mager Riven 12%", 23, "150g"), ("Ost Pizza Riven 32%", 24, "150g")],
                 "Ost Pizza Riven 32%"),
                ("Röd chili", "1 st", [("Chili Carolina Reaper", 25, "25g"), ("Chilli Peppar Röd Kl1", 20, "50g")],
                 "Chilli Peppar Röd Kl1"),
                ("Röd chili", "1 st", [("Chili Carolina Reaper", 25, "25g"), ("Chilli Habanero", 25, "40g")], None),
                ("Kycklinglår med ben", "1400 g", [("Kycklinglår Filé", 80, "450g")], None),
                ("Vit fiskfilé", "900 g", [("Fiskfilè Sprödbakad", 42, "360g")], None),
                ("Parmesan", "100 g", [("Parmigiano Reggiano 12mån", 50, "150g")], "Parmigiano Reggiano 12mån"),
                ("Ansjovisfilé", "50 g", [("Ansjovis Original", 19, "55/30g")], "Ansjovis Original"),
                ("Tomatpuré", "1 st", [("Tomatpuré", 9, "200g")], "Tomatpuré"),
                ("Vita bönor", "300 g", [("Svarta Bönor", 9, "380g"), ("Vita Bönor", 12, "380g")], "Vita Bönor"),
                ("Röda linser", "400 g", [("Gröna Linser", 14, "500g")], None)):
            found = storeweb.best(item, qty, [product(*row) for row in listed])
            self.assertEqual(found and found["product"], picked, item)

    def test_goods_sold_by_weight_cost_at_least_one_piece(self):
        piece, pack = product("Parmesan Bit", 345, "ca: 500g", "kg"), product("Parmesan", 50, "150g")
        self.assertEqual(storeweb.price_for(piece, (100, "mass")), (172.5, "500 g"))
        self.assertEqual(storeweb.best("Parmesan", "100 g", [piece, pack])["product"], "Parmesan")
        self.assertEqual(storeweb.price_for(product("Tomat", 40, "ca: 125g", "kg"), (500, "mass")), (20.0, "500 g"))

    def test_one_pack_of_cubes_or_sheets_is_enough(self):
        for item, qty, row in (("Fiskbuljong", "2 st", ("Fiskbuljong", 15, "80g")),
                               ("Lasagneplattor torkade", "8 st", ("Lasagneplattor Pasta", 22, "500g"))):
            self.assertEqual(storeweb.best(item, qty, [product(*row)])["sek"], row[1], item)

    def test_willys_is_asked_under_its_own_paths(self):
        self.lookup(hour=5)
        self.assertEqual(self.asked, ["https://www.willys.se/c/mejeri-ost-och-agg/agg?page=0&size=100"])
        self.assertEqual(storeweb.paths_at("Hemköp", storeweb.MEJERI + "agg/agg"), (storeweb.MEJERI + "agg/agg",))
        self.assertEqual(len(storeweb.paths_at("Willys", storeweb.FISK + "fisk/farsk-fisk")), 2)
        self.assertEqual(set(storeweb.WILLYS) - set(storeweb.all_categories()), set())

    def test_a_long_category_is_read_page_by_page(self):
        def page(*names, pages):
            data = json.loads(reply(*[(name, 10, "kr/st", "1kg") for name in names]))
            return json.dumps(dict(data, pagination={"numberOfPages": pages})).encode("utf-8")

        replies = [page("Fusilli", "Penne", pages=5), page("Spaghetti", pages=5), page("Penne", "Tagliatelle", pages=5)]

        def get(url, accept, limit, page_rules=None):
            self.asked.append(url)
            return replies[len(self.asked) - 1], "application/json"

        listed = storeweb.category_products(self.project, "Hemköp", "skafferi/pasta/pasta", get=get,
                                            sleep=self.slept.append, clock=lambda: self.clock[0])
        self.assertEqual([p["name"] for p in listed], ["Fusilli", "Penne", "Spaghetti", "Tagliatelle"])
        self.assertEqual([url.split("?")[1] for url in self.asked], ["page=%d&size=100" % n for n in range(3)])

    def test_a_moved_category_does_not_end_the_catalogue(self):
        def get(url, accept, limit, page_rules=None):
            self.asked.append(url)
            if len(self.asked) <= 4:
                raise recipes.Refused("www.hemkop.se answered 404")
            return reply(("Ägg 10p", 30, "kr/st", "10p")), "application/json"

        listed, problems = storeweb.catalogue(self.project, "Hemköp", get=get, sleep=self.slept.append,
                                              clock=lambda: self.clock[0])
        self.assertEqual(len(listed), len(storeweb.all_categories()) - 4)
        self.assertEqual(len(problems), 4)
        self.asked = []
        self.clock[0] += storeweb.CACHE_SECONDS + 1

        def refused(url, accept, limit, page_rules=None):
            raise recipes.Refused("www.hemkop.se answered 403 (it blocks automated readers)")

        self.assertEqual(storeweb.catalogue(self.project, "Hemköp", get=refused, sleep=self.slept.append,
                                            clock=lambda: self.clock[0])[0], {})

    def test_an_item_without_a_category_is_not_looked_up(self):
        self.assertIsNone(self.lookup("Diskmedel"))
        self.assertEqual(self.asked, [])

    def test_only_category_pages_may_be_read(self):
        rules = storeweb.rules_for("www.hemkop.se")
        self.assertIsNone(rules("https://www.hemkop.se/c/mejeri-ost-och-agg/agg/agg?page=0&size=100"))
        for url in ("https://www.hemkop.se/kassa/", "https://www.hemkop.se/sok?q=agg", "https://evil.example/c/agg",
                    "http://www.hemkop.se/c/agg"):
            self.assertTrue(rules(url), url)


class OnTheList(Project):
    FOUND = {"chain": "Hemköp", "sek": 33.0, "product": "Ägg 10p", "size": "10p", "qty": "10 st",
             "date": "2026-12-21"}

    def test_a_price_is_needed_only_where_there_is_none(self):
        chains = ["ICA", "Willys"]
        self.assertTrue(storeweb.needs_price({"prices": {}}, chains))
        self.assertTrue(storeweb.needs_price({"prices": {"Hemköp": {}}}, chains))
        for item in ({"prices": {"ICA": {}}}, {"prices": {}, "web_sek": 3}, {"prices": {}, "override_sek": 0}):
            self.assertFalse(storeweb.needs_price(item, chains), item)

    def test_a_compared_chains_price_counts_and_anothers_is_an_estimate(self):
        item = {"prices": {}, "qty": ""}
        storeweb.apply(item, self.FOUND, ["Hemköp"])
        self.assertEqual(item["prices"]["Hemköp"],
                         {"sek": 33.0, "tag": "VERIFIED", "source": "hemkop.se 2026-12-21: Ägg 10p, 10 st"})
        self.assertEqual(item["qty"], "10 st")
        item = {"prices": {}, "qty": "12 st"}
        storeweb.apply(item, self.FOUND, ["ICA"])
        self.assertEqual((item["prices"], item["web_sek"], item["qty"]), ({}, 33.0, "12 st"))
        self.assertIn("hemkop.se", item["web_note"])

    def test_filling_the_list_saves_each_price_as_it_goes(self):
        self.assertEqual(list(storeweb.fill(self.project, lookup=lambda *args, **kwargs: None)), [])  # no plan yet
        self.seed_plan(request=fx.request(stores=["ICA", "Willys"]))
        asked = []

        def lookup(project, name, qty, chains, log=None):
            asked.append(name)
            if name == "Ägg":
                return self.FOUND
            log("%s: the site did not answer" % name)
            return None

        lines = list(storeweb.fill(self.project, lookup=lookup))
        self.assertEqual(asked, ["Crème fraîche", "Ägg"])  # the others have a price from a compared store
        self.assertIn("no price on a store website (Crème fraîche: the site did not answer)", lines[0])
        self.assertEqual(lines[1], "Ägg: 33.00 kr at Hemköp (Ägg 10p)")
        state = dashboard.read_json(self.project, "state/meals/shopping.json")
        self.assertEqual({item["id"]: item.get("web_sek") for item in state["items"]}["s5"], 33.0)
        self.assertEqual(list(storeweb.fill(self.project, lookup=lambda *args, **kwargs: None)),
                         ["Crème fraîche: no price on a store website"])


if __name__ == "__main__":
    unittest.main()
