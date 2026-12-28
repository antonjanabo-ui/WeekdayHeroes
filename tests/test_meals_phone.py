"""The family app's allergy and diet check (agents/meals/phone.html), run with node; skipped where there is none."""
import json
import os
import shutil
import subprocess
import unittest

PAGE = os.path.join(os.path.dirname(__file__), "..", "agents", "meals", "phone.html")


def verdicts(items, **settings):
    """{item: why the page rejects it, or ""}."""
    with open(PAGE, encoding="utf-8") as page:
        source = page.read()
    check = source[source.index("/* check:start */"):source.index("/* check:end */")]
    script = "%s\nconst set = %s; console.log(JSON.stringify(%s.map(item => breaks(item, set))))" % (
        check, json.dumps(dict({"diet": "all", "kids": 2}, **settings)), json.dumps(items))
    out = subprocess.run(["node", "-e", script], capture_output=True, text=True, check=True)
    return dict(zip(items, json.loads(out.stdout)))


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


if __name__ == "__main__":
    unittest.main()
