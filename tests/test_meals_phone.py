"""The family app's allergy check and prices (agents/meals/phone.html), run with node; skipped where there is none."""
import json
import os
import shutil
import subprocess
import unittest

from agents.meals import cloud

PAGE = os.path.join(os.path.dirname(__file__), "..", "agents", "meals", "phone.html")


def block(name):
    """The page's code between the /* name:start */ and /* name:end */ markers."""
    with open(PAGE, encoding="utf-8") as page:
        source = page.read()
    return source[source.index("/* %s:start */" % name):source.index("/* %s:end */" % name)]


def run(script):
    out = subprocess.run(["node", "-e", script], capture_output=True, text=True, check=True)
    return json.loads(out.stdout)


def row_prices(cases):
    """The kr the page shows for each (item, amount, unit, Claude's price or None)."""
    before = ('const S = {typical: %s}; const arr = v => Array.isArray(v) ? v : [], str = v => typeof v === "string" ? v : "";'
              % json.dumps(cloud.typical_table()))
    rows = [[{"vara": vara, "mangd": mangd, "enhet": enhet}, price] for vara, mangd, enhet, price in cases]
    return run("%s\n%s\nconsole.log(JSON.stringify(%s.map(([row, price]) => rowPrice(row, price).sek)))"
               % (before, block("price"), json.dumps(rows)))


def bought(pack, sek, offer=""):
    return {"pack": pack, "sek": sek, "shop": "Butik", "offer": offer}


def verdicts(items, **settings):
    """{item: why the page rejects it, or ""}."""
    script = "%s\nconst set = %s; console.log(JSON.stringify(%s.map(item => breaks(item, set))))" % (
        block("check"), json.dumps(dict({"diet": "all", "kids": 2}, **settings)), json.dumps(items))
    return dict(zip(items, run(script)))


@unittest.skipUnless(shutil.which("node"), "node is not installed")
class PhoneCheckTest(unittest.TestCase):
    def assert_rejected(self, items, **settings):
        self.assertEqual([item for item, why in verdicts(items, **settings).items() if not why], [])

    def assert_allowed(self, items, **settings):
        self.assertEqual({item: why for item, why in verdicts(items, **settings).items() if why}, {})

    def test_milk_allergy_finds_dairy_that_does_not_say_milk(self):
        dairy = ["Mjölk", "Gräddfil", "Vispgrädde", "Färskost", "Västerbottensost", "Riven ost", "Keso", "Paneer"]
        self.assert_rejected(dairy, allergies="mjölk")
        self.assert_allowed(["Havremjölk", "Kokosmjölk", "Rostad lök", "Ostronskivling"], allergies="mjölk")

    def test_gluten_allergy_finds_pasta_shapes_and_leaves_milk(self):
        self.assert_rejected(["Penne", "Spaghetti", "Vetemjöl", "Mjöl", "Ströbröd", "Sojasås"], allergies="gluten")
        self.assert_allowed(["Mjölk", "Svartpeppar, hela pepparkorn", "Majskorn", "Risnudlar", "Röd currypasta",
                             "Glutenfri pasta", "Potatismjöl"], allergies="gluten")

    def test_allergies_written_as_a_sentence(self):
        self.assert_rejected(["Vispgrädde", "Ägg"], allergies="mjölk och ägg")
        self.assert_rejected(["Mjölk", "Ost"], allergies="mjölkallergi")
        self.assert_rejected(["Valnötter", "Pesto"], allergies="nötallergi")
        self.assert_allowed(["Mandelpotatis"], allergies="nötter")

    def test_diet_and_children(self):
        self.assert_rejected(["Fläskfilé", "Köttbuljong", "Blandfärs"], diet="pesc_chicken")
        self.assert_allowed(["Kycklingkorv", "Vegofärs", "Bifftomat", "Räkor"], diet="pesc_chicken")
        self.assert_rejected(["Hönsbuljong", "Kycklingfilé", "Lax"], diet="veg")
        self.assert_rejected(["Gäddfilé, gädda", "Svärdfisk"], diet="all")
        self.assert_rejected(["Honung", "Honungssenap"], kids=1)
        self.assert_allowed(["Honungsmelon"], kids=1)
        self.assert_allowed(["Honung"], kids=0)


@unittest.skipUnless(shutil.which("node"), "node is not installed")
class PhonePriceTest(unittest.TestCase):
    def test_a_price_far_off_the_list_is_replaced_unless_a_store_offers_it(self):
        onions = [("Gullök", 3, "st", bought(3, 135)), ("Gullök", 3, "st", bought(3, 135, "Lök 3-pack"))]
        self.assertEqual(row_prices(onions), [15, 135])

    def test_a_whole_pack_of_something_dear_stays(self):
        self.assertEqual(row_prices([("Parmesan", 10, "g", bought(200, 39))]), [39])

    def test_garlic_in_recipes_is_cloves_and_bought_as_bulbs(self):
        cases = [("Vitlök", 9, "st", bought(2, 8)), ("Vitlök", 24, "st", None), ("Vitlöksbröd", 4, "st", bought(1, 20))]
        self.assertEqual(row_prices(cases), [8, 24, 80])

    def test_an_offer_is_shown_without_placeholders_time_stamps_and_repeats(self):
        line = "Pasta | 500 g | 500 g | 2 för 42,00 | $undefined | 1798412400 | 1799017199"
        shown = run("%s\nconsole.log(JSON.stringify(offerText(%s)))" % (block("price"), json.dumps(line)))
        self.assertEqual(shown, "Pasta, 500 g, 2 för 42,00")


if __name__ == "__main__":
    unittest.main()
