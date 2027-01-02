"""The family app's own rules (agents/meals/phone.html): allergy check, prices, lists, menus, history and photos, run with node."""
import base64
import json
import os
import shutil
import subprocess
import unittest

from agents.meals import cloud, storeweb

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


def budget(expression):
    """The value of an expression run on the page's price and budget rules."""
    before = ('const S = {typical: null}; const arr = v => Array.isArray(v) ? v : [], str = v => typeof v === "string" ? v : "", '
              'num = v => Number.isFinite(Number(v)) ? Number(v) : 0;')
    return run("%s\n%s\n%s\n%s\nconsole.log(JSON.stringify(%s))" % (before, block("price"), block("quick"), block("budget"), expression))


def bought(pack, sek, offer=""):
    return {"pack": pack, "sek": sek, "shop": "Butik", "offer": offer}


def verdicts(items, **settings):
    """{item: why the page rejects it, or ""}."""
    script = "%s\nconst set = %s; console.log(JSON.stringify(%s.map(item => breaks(item, set))))" % (
        block("check"), json.dumps(dict({"diet": "all", "kids": 2}, **settings)), json.dumps(items))
    return dict(zip(items, run(script)))


KRYDD = storeweb.KRYDD


def product(name, sek, size="", unit="st", maker=""):
    return {"name": name, "maker": maker, "sek": float(sek), "unit": unit, "size": size, "pack": storeweb.parse_pack(size)}


def shelf_page(listed, expression, blocks=("price",), **state):
    """The value of an expression on the price rules, with the shelf prices the weekly job would save for `listed`."""
    docs = cloud.shelf_documents("Willys", listed, "2027-01-04")
    before = ('const S = %s; const num = v => Number.isFinite(Number(v)) ? Number(v) : 0, arr = v => Array.isArray(v) ? v : [], '
              'str = v => typeof v === "string" ? v : "";' % json.dumps(dict({"typical": None}, **state)))
    load = 'S.shelf = shelfData(%s, %s, Date.parse("2027-01-05"));' % (
        json.dumps(docs["app/shelf"]), json.dumps({"0": docs["shelf/0"]}))
    return run("\n".join([before, *map(block, blocks), load, "console.log(JSON.stringify(%s))" % expression]))


@unittest.skipUnless(shutil.which("node"), "node is not installed")
class PhoneShelfTest(unittest.TestCase):
    LISTED = {
        storeweb.FRUKT + "gronsaker/lok": [product("Lök Gul", 14, "1kg"), product("Lök Vit Stor", 10, "2p"),
                                           product("Vitlök", 9, "100g"), product("Rödlök", 25, "ca: 150g", "kg")],
        storeweb.MEJERI + "gradde/matlagningsgradde": [product("Matlagningsgrädde 15%", 16, "5dl", maker="Påhittad"),
                                                       product("Grädde Laktosfri", 12, "5dl")],
        storeweb.MEJERI + "agg/agg": [product("Ägg 15p Inne M", 40, "15p"), product("Ägg 6p Eko", 30, "6p")],
        storeweb.MEJERI + "ost/riven-ost": [product("Riven Ost", 33, "300g"), product("Ost Skivad", 20, "150g"),
                                           product("Parmigiano Reggiano Grovriven", 30, "85g")],
        storeweb.KONSERV + "tomatkonserver": [product("Krossade Tomater", 8, "400g"), product("Tomatpuré", 9, "200g")],
        "kott-fagel-och-chark/kott/kottfars": [product("Kycklingfärs Sverige", 99, "1kg"), product("Kycklingfärs Naturell", 45, "500g")],
        storeweb.KONSERV + "bonor-och-baljvaxter": [product("Svarta Bönor", 11, "380/230g"), product("Vita Bönor", 12, "")],
        "skafferi/pasta/pasta": [product("Lasagneplattor", 16, "500g"), product("Spagetti", 18, "1kg")],
        "skafferi/bonor-och-linser/linser": [product("Röda Linser", 16, "380/230g"), product("Gröna Linser", 14, "380g")],
        storeweb.FISK + "fisk/farsk-fisk": [product("Lax Filé", 160, "ca: 500g", "kg"), product("Sejfilé Djupfryst", 78, "400g")],
        "fryst/fisk-och-skaldjur/fisk": [product("Sejfilé", 73, "400g"), product("Laxfilé 4-pack", 99, "500g")],
        storeweb.FRUKT + "gronsaker/sallader-och-salladspasar": [product("Ruccola Klass 1", 19, "125g")],
        storeweb.MEJERI + "ost/dessertost": [product("Chèvre Getost", 30, "150g")],
        KRYDD + "buljong-och-fond": [product("Grönsaks Buljong Tärningar", 11, "6p/3l"), product("Fiskbuljong", 15, "80g")],
        storeweb.FRUKT + "kryddor-och-smaksattare/chili": [product("Chili Carolina Reaper", 25, "25g"),
                                                           product("Chilli Peppar Röd Kl1", 20, "50g")],
        "kott-fagel-och-chark/fagel-/farsk-fagel": [product("Kycklinglår Filé", 80, "450g"), product("Kycklinglår", 45, "1kg")],
        storeweb.MEJERI + "ost/hardost-lagrad": [product("Parmigiano Reggiano 12mån", 50, "150g"),
                                                  product("Parmigiano Reggiano Bit", 345, "ca: 500g", "kg")],
        "skafferi/oliver-och-delikatesser/delikatesser": [product("Soltorkade Tomater Eko", 20, "290g"),
                                                          product("Pomodori Secchi Soltorkade Tomater", 30, "290g")],
        storeweb.MEJERI + "smor-margarin-och-jast/smor-och-margarin": [
            product("Smör-&rapsolja Flytande Original", 22, "5dl"), product("Smör & Rapsolja Normalsaltat", 28, "500g"),
            product("Havssalt med Smör", 33, "500g"), product("Smör Normalsaltat", 50, "500g")],
    }
    ROWS = [("Gul lök", 3, "st"), ("Lök", 1500, "g"), ("Vitlök", 2, "st"), ("Rödlök", 2, "st"), ("Grädde", 7, "dl"),
            ("Matlagningsgrädde", 300, "ml"), ("Ägg", 8, "st"), ("Riven ost", 450, "g"), ("Krossade tomater", 800, "g"),
            ("Tomatpuré", 1, "st"), ("Svarta bönor", 1200, "g"), ("Vita bönor", 1200, "g"),
            ("Vita bönor", 300, "g"), ("Kycklingfärs", 900, "g"), ("Lasagneplattor", 12, "st"), ("Lasagneplattor", 250, "g"), ("Röda linser", 400, "g"),
            ("Laxfilé", 600, "g"), ("Sejfilé, fryst", 800, "g"), ("Citroner", 2, "st"), ("Något okänt", 1, "st"),
            ("Rucola", 60, "g"), ("Chèvre", 140, "g"), ("Grönsaksbuljongtärning", 2, "st"),
            ("Vita bönor, burk, sköljda", 480, "g"), ("Soltorkade tomater i olja", 285, "g"), ("Röd chili", 1, "st"),
            ("Kycklinglår med ben", 1400, "g"), ("Fiskbuljong", 2, "st"), ("Parmesan", 100, "g"),
            ("Smör", 500, "g"), ("Smör", 2, "st"), ("Smör & rapsolja", 500, "g"), ("Flytande smör", 100, "ml"),
            ("Riven parmesan", 300, "ml"), ("Vitlök", 24, "st")]

    def test_the_page_matches_products_as_the_planner_does(self):
        rows = [{"vara": vara, "mangd": mangd, "enhet": enhet} for vara, mangd, enhet in self.ROWS]
        got = shelf_page(self.LISTED, "%s.map(row => { const found = shelfPrice(row, S.shelf); "
                         "return found && [found.product.name, found.sek]; })" % json.dumps(rows))
        expected = []
        for vara, mangd, enhet in self.ROWS:
            mangd = -(-mangd // 10) if vara == "Vitlök" else mangd  # the app's recipes count cloves; a shop sells bulbs
            found = storeweb.best(vara, "%g %s" % (mangd, enhet), self.LISTED.get(storeweb.category_of(vara), []))
            expected.append(found and [found["product"].split(" (")[0], found["sek"]])
        self.assertEqual(got, expected)
        self.assertEqual(got[-1], ["Vitlök", 27])  # 24 cloves are three bulbs
        bulbs = {"vara": "Vitlök", "mangd": 2, "enhet": "st", "whole": True}
        self.assertEqual(shelf_page(self.LISTED, "shelfPrice(%s, S.shelf).sek" % json.dumps(bulbs)), 18)

    def test_a_bunch_of_spring_onions_does_for_about_six_stalks(self):
        listed = {storeweb.FRUKT + "gronsaker/lok": [product("Salladslök Knippe", 14.9, "100g")]}
        row = lambda mangd, **more: dict({"vara": "Salladslök", "mangd": mangd, "enhet": "st"}, **more)
        rows = [row(3), row(7), row(2, whole=True)]  # a whole one is what the family typed: two bunches
        price = "%s.map(r => rowPrice(r, undefined).sek)" % json.dumps(rows)
        self.assertEqual(shelf_page(listed, price), [14.9, 29.8, 29.8])
        paid = {"salladslök|count": {"sek": 20, "amount": 1, "at": 1}}  # a typed price is for a bunch
        self.assertEqual(shelf_page(listed, price, paid=paid), [20, 40, 40])

    def test_what_the_family_paid_beats_an_older_offer_and_the_shelf(self):
        offer = {"pack": 500, "sek": 12, "shop": "Butik", "offer": "Grädde | 12,00/frp | 8000000000 | 9000000000"}
        row = {"vara": "Grädde", "mangd": 700, "enhet": "ml"}
        price = "[rowPrice(%s, %s), rowPrice(%s, undefined)].map(p => [p.sek, p.paid ? 'own' : p.offer ? 'offer' : p.web ? 'web' : 'guess'])" % (
            json.dumps(row), json.dumps(offer), json.dumps(row))
        paid = lambda at: {"grädde|volume": {"sek": 20, "amount": 500, "at": at}}
        self.assertEqual(shelf_page(self.LISTED, price, plan={"id": "p2000"}), [[24, "offer"], [32, "web"]])
        self.assertEqual(shelf_page(self.LISTED, price, plan={"id": "p2000"}, paid=paid(1000)), [[24, "offer"], [40, "own"]])
        self.assertEqual(shelf_page(self.LISTED, price, plan={"id": "p2000"}, paid=paid(3000)), [[40, "own"], [40, "own"]])
        other = {"shops": ["Coop Butik"]}  # the chain of the shelf prices is no longer one of the family's
        self.assertEqual(shelf_page(self.LISTED, "shelfNow()", settings=other), None)
        self.assertEqual(shelf_page(self.LISTED, "shelfNow().chain", settings={"shops": ["Willys Butik"]}), "Willys")

    def test_an_offer_gives_way_to_a_cheaper_price_on_the_shelf(self):
        row = {"vara": "Grädde", "mangd": 700, "enhet": "ml"}  # two 5 dl packs: 32 kr on the shelf
        offer = lambda sek: {"pack": 500, "sek": sek, "shop": "Butik", "offer": "Grädde | %d,00/frp | 8000000000 | 9000000000" % sek}
        price = "%s.map(p => rowPrice(%s, p)).map(p => [p.sek, p.offer ? 'offer' : p.web ? 'web' : 'guess', p.shop])" % (
            json.dumps([offer(12), offer(16), offer(21)]), json.dumps(row))
        self.assertEqual(shelf_page(self.LISTED, price), [[24, "offer", "Butik"], [32, "web", ""], [32, "web", ""]])

    def test_a_price_for_a_pack_is_not_read_as_one_for_a_piece(self):
        paid = {"tortilla|pack": {"sek": 25, "amount": 1, "at": 1}}
        rows = [{"vara": "Tortilla", "mangd": 8, "enhet": "st"}, {"vara": "Tortilla", "mangd": 2, "enhet": "förp"},
                {"vara": "Tortilla", "mangd": 0, "enhet": "st"}]
        self.assertEqual(shelf_page(self.LISTED, "%s.map(row => (paidPrice(row, S.paid) || {}).sek || 0)" % json.dumps(rows), paid=paid),
                         [0, 50, 25])

    def test_old_shelf_prices_and_other_weeks_parts_are_left_out(self):
        docs = cloud.shelf_documents("Willys", self.LISTED, "2027-01-04")
        script = ('%s\nconst meta = %s, part = %s; console.log(JSON.stringify([shelfData(meta, {"0": part}, Date.parse("2027-03-01")), '
                  'Object.keys(shelfData(meta, {"0": {...part, fetched: "2026-12-28"}}, Date.parse("2027-01-05")).categories).length]))')
        self.assertEqual(run(script % (block("price"), json.dumps(docs["app/shelf"]), json.dumps(docs["shelf/0"]))), [None, 0])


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
        self.assert_rejected(["Gäddfilé", "Svärdfisk"], diet="all")
        self.assert_rejected(["Honung", "Honungssenap"], kids=1)
        self.assert_allowed(["Honungsmelon"], kids=1)
        self.assert_allowed(["Honung"], kids=0)


@unittest.skipUnless(shutil.which("node"), "node is not installed")
class PhonePriceTest(unittest.TestCase):
    def test_a_price_far_off_the_list_is_replaced_unless_a_store_offers_it(self):
        onions = [("Gullök", 3, "st", bought(3, 135)),
                  ("Gullök", 3, "st", bought(3, 135, "Lök | 3-pack | 135,00/frp | 8000000000 | 9000000000"))]
        self.assertEqual(row_prices(onions), [15, 135])

    def test_a_whole_pack_of_something_dear_stays(self):
        self.assertEqual(row_prices([("Parmesan", 10, "g", bought(200, 39))]), [39])

    def test_garlic_in_recipes_is_cloves_and_bought_as_bulbs(self):
        cases = [("Vitlök", 9, "st", bought(2, 8)), ("Vitlök", 24, "st", None), ("Vitlöksbröd", 4, "st", bought(1, 20))]
        self.assertEqual(row_prices(cases), [8, 24, 80])

    def test_spring_onions_in_recipes_are_stalks_and_bought_as_bunches(self):
        cases = [("Salladslök", 7, "st", bought(1, 15)), ("Vårlök", 3, "st", None), ("Färsk salladslök", 13, "st", bought(1, 15))]
        self.assertEqual(row_prices(cases), [30, 20, 45])
        notes = budget('[13, 6, 0].map(mangd => bunchNote({vara: "Vårlök", mangd, enhet: "st"}))')
        self.assertEqual(notes, ["Köp 3 knippen, ca 6 stjälkar i varje", "Köp 1 knippe, ca 6 stjälkar i varje", ""])

    def test_an_offer_counts_only_when_it_states_the_price_and_still_runs(self):
        stamps = " | 1798412400 | 1799017199"
        before, after = 1798500000000, 1799100000000  # ms: while the offer runs, and once it has ended
        cases = [("Pasta | 500 g | 23,90/frp", "g", 500, 23.9, True), ("Grädde | 5 dl | 2 för 50,00 | 50,00/l", "ml", 500, 25, True),
                 ("Fläsk | 99,90/kg", "g", 800, 79.9, True), ("Ris | 9,90-19,90/frp", "g", 1000, 15, True),
                 ("Haricots | 20,00/frp | 133,33/kg", "g", 150, 20, True), ("Pasta | 500 g | 23,90/frp", "g", 500, 12, False),
                 ("Lök 3-pack", "st", 3, 135, False)]
        script = "%s\nconsole.log(JSON.stringify([%s]))" % (block("price"), ", ".join(
            "offerHolds(%s, %s, %s, %d)" % (json.dumps(line + stamps), json.dumps({"pack": pack, "sek": sek}), json.dumps(unit), before)
            for line, unit, pack, sek, _ in cases))
        self.assertEqual(run(script), [case[-1] for case in cases])
        line = json.dumps("Pasta | 500 g | 23,90/frp" + stamps)
        ended = 'offerHolds(%s, {pack: 500, sek: 23.9}, "g", %d)' % (line, after)
        self.assertEqual(run("%s\nconsole.log(JSON.stringify(%s))" % (block("price"), ended)), False)

    def test_an_offer_is_shown_without_placeholders_time_stamps_and_repeats(self):
        line = "Pasta | 500 g | 500 g | 2 för 42,00 | $undefined | 1798412400 | 1799017199"
        shown = run("%s\nconsole.log(JSON.stringify(offerText(%s)))" % (block("price"), json.dumps(line)))
        self.assertEqual(shown, "Pasta, 500 g, 2 för 42,00")


@unittest.skipUnless(shutil.which("node"), "node is not installed")
class PhoneChildAgeTest(unittest.TestCase):
    def why(self, item, **settings):
        return verdicts([item], **settings)[item]

    def test_honey_is_refused_only_with_a_child_under_one(self):
        self.assertTrue(self.why("Honung", babies=1, kids=0))
        self.assertFalse(self.why("Honung", babies=0, kids=2))

    def test_mercury_fish_is_refused_with_children_of_any_age(self):
        for fish in ("Gäddfilé", "Abborrfilé", "Färsk tonfiskfilé", "Svärdfisk"):
            self.assertTrue(self.why(fish, babies=0, kids=2), fish)
        self.assertTrue(self.why("Gäddfilé", babies=1, kids=0))
        self.assertFalse(self.why("Gäddfilé", babies=0, kids=0))
        self.assertFalse(self.why("Tonfisk i vatten", babies=1, kids=2))

    def test_claude_is_told_to_cook_the_babys_fish_poultry_and_egg_through(self):
        rules = run("%s\nconsole.log(JSON.stringify([{kids: 1, babies: 1}, {kids: 2, babies: 0}, {kids: 0, babies: 0}].map(littleRules)))" % block("check"))
        self.assertIn("fisk, skaldjur, fågel och ägg i spädbarnets portion är alltid helt genomlagade", rules[0])
        self.assertIn("ska ett steg säga hur den tillagas klart", rules[0])
        self.assertIn("färdigsaltad mat", rules[0])
        self.assertIn("ingen honung", rules[0])
        self.assertNotIn("genomlagade", rules[1])
        self.assertNotIn("färdigsaltad", rules[1])
        self.assertIn("hela nötter", rules[1])
        self.assertEqual(rules[2], "")

    def test_settings_saved_before_the_split_count_as_maybe_a_baby(self):
        self.assertTrue(self.why("Honung", kids=2))


@unittest.skipUnless(shutil.which("node"), "node is not installed")
class PhoneHistoryTest(unittest.TestCase):
    def script(self, expression):
        return run("%s\nconsole.log(JSON.stringify(%s))" % (block("history"), expression))

    def entry(self, recipe, meal):
        return self.script('historyEntry(%s, %s, "a", 4, Date.parse("2026-12-30T17:00:00Z"))' % (json.dumps(recipe), json.dumps(meal)))

    def test_a_cooked_dinner_is_kept_as_it_was(self):
        entry = self.entry({"namn": "Soppa", "steg": ["Koka."]}, {"id": "m0", "boxes": 3, "options": ["a", "b"]})
        self.assertEqual((entry["date"], entry["people"], len(entry["dishes"])), ("2026-12-30T17:00:00.000Z", 4, 1))
        dish = entry["dishes"][0]
        self.assertEqual((dish["rid"], dish["namn"], dish["boxes"], dish["steg"], dish["bild"], dish.get("people")), ("a", "Soppa", 3, ["Koka."], "", None))

    def test_a_dinner_written_for_another_family_size_keeps_it(self):
        self.assertEqual(self.entry({"namn": "Soppa"}, {"id": "m0", "boxes": 3, "people": 5})["dishes"][0]["people"], 5)

    def test_a_dinner_planned_by_portions_keeps_them(self):
        dish = self.entry({"namn": "Soppa"}, {"id": "m0", "boxes": 3, "evenings": 2, "portions": 14})["dishes"][0]
        self.assertEqual((dish["evenings"], dish["portions"]), (2, 14))

    def test_cooked_dinners_are_grouped_by_week_the_latest_first(self):
        history = {"old-week": {"date": "2026-12-22T12:00:00", "dishes": []}, "p1-m1": {"date": "2027-01-05T12:00:00", "dishes": []},
                   "p1-m0": {"date": "2026-12-30T12:00:00", "dishes": []}, "p1-m2": {"date": "2027-01-02T12:00:00", "dishes": []},
                   "broken": {"date": "", "dishes": []}}
        got = self.script("historyWeeks(%s).map(w => [w.week, w.entries.map(([id]) => id)])" % json.dumps(history))
        self.assertEqual(got, [[1, ["p1-m1"]], [53, ["p1-m0", "p1-m2"]], [52, ["old-week"]]])  # 2 January is still week 53

    def test_week_numbers_follow_iso(self):
        dates = ["2026-12-28", "2027-01-03", "2027-01-04", "2026-01-01"]
        self.assertEqual(self.script('%s.map(d => isoWeek(new Date(d + "T12:00:00")))' % json.dumps(dates)), [53, 53, 1, 1])


@unittest.skipUnless(shutil.which("node"), "node is not installed")
class PhoneCookTest(unittest.TestCase):
    def script(self, expression):
        return run("%s\nconsole.log(JSON.stringify(%s))" % (block("cook"), expression))

    def test_a_step_offers_a_timer_for_the_times_it_mentions(self):
        cases = {"Koka 15 minuter tills potatisen är mjuk.": [[900, "15 min"]],
                 "Stek 3–4 minuter per sida.": [[180, "3 min"]],
                 "Sätt in i ugnen på 200 °C i ca 25 min.": [[1500, "25 min"]],
                 "Låt puttra 1,5 timmar och vila en kvart.": [[5400, "1,5 tim"], [900, "15 min"]],
                 "Låt jäsa en halvtimme.": [[1800, "30 min"]],
                 "Fräs i 30 sekunder, sedan 2 till 3 minuter.": [[30, "30 sek"], [120, "2 min"]],
                 "Lägg i 2 timjankvistar och 1 msk minst.": [],
                 "Låt stå 1 1/2 timme.": [],  # none rather than a wrong one
                 "Låt stå en och en halv timme.": [],
                 "Koka pastan enligt förpackningen.": []}
        got = self.script("%s.map(t => timersIn(t).map(x => [x.seconds, x.label]))" % json.dumps(list(cases)))
        self.assertEqual(dict(zip(cases, got)), cases)

    def test_steps_about_the_children_are_pointed_out(self):
        steps = ["Ta ur spädbarnets portion innan du saltar.", "Mosa barnens potatis.", "Smaka av, men salta först efteråt före saltet.",
                 "Ta undan till småbarnen.", "Hacka löken fint.", "Värm ugnen."]
        self.assertEqual(self.script("%s.map(childStep)" % json.dumps(steps)), [True, True, True, True, False, False])

    def test_the_time_left_is_shown_as_a_clock(self):
        self.assertEqual(self.script("[0, 9, 75, 900, 5400].map(clock)"), ["0:00", "0:09", "1:15", "15:00", "1:30:00"])


@unittest.skipUnless(shutil.which("node"), "node is not installed")
class PhoneWeeklyTest(unittest.TestCase):
    ITEMS = {"milk": {"name": "Mjölk", "weekly": True, "done": True}, "bread": {"name": "Bröd", "weekly": True},
             "banana": {"name": "Banan", "weekly": True, "skip": True}, "bulb": {"name": "Glödlampa", "done": True},
             "foil": {"name": "Folie"}}

    def script(self, expression):
        return run("%s\nconst items = %s; console.log(JSON.stringify(%s))" % (block("weekly"), json.dumps(self.ITEMS), expression))

    def test_a_skipped_item_is_left_off_this_weeks_list(self):
        self.assertEqual(self.script("onList(items).map(([id]) => id)"), ["milk", "bread", "bulb", "foil"])

    def test_a_new_menu_brings_back_every_week_items_and_clears_ticked_one_offs(self):
        self.assertEqual(self.script("newWeek(items)"), {"reset": ["milk", "banana"], "remove": ["bulb"]})
        self.assertEqual(self.script("nextWeek(items).map(([id]) => id)"), ["milk", "bread", "banana", "foil"])

    def test_an_amount_typed_for_one_trip_does_not_follow_to_the_next_menu(self):
        self.assertEqual(self.script('newWeek({rice: {name: "Ris", weekly: true, buy: {v: 2, missing: 500}}, '
                                     'oats: {name: "Havregryn", weekly: true, buy: 0}})'), {"reset": ["rice"], "remove": []})


    def joined(self, items, plan):
        """{grocery: [items on its line, amount, of which every week]} for some dishes' lines."""
        rows = [{"vara": "Mjölk", "enhet": "ml", "mangd": 300}, {"vara": "Ägg", "enhet": "st", "mangd": 9},
                {"vara": "Vitlök", "enhet": "st", "mangd": 11}, {"vara": "Gurka", "enhet": "st", "mangd": 1, "osaker": True},
                {"vara": "Salladslök", "enhet": "st", "mangd": 7}]
        before = ('const S = {typical: %s}; const arr = v => Array.isArray(v) ? v : [], str = v => typeof v === "string" ? v : "", '
                  'num = v => Number.isFinite(Number(v)) ? Number(v) : 0;' % json.dumps(cloud.typical_table()))
        script = "\n".join([before, block("price"), block("budget"), block("home"), block("typed"), block("weekly"),
                            "console.log(JSON.stringify(withWeekly(%s, %s, %s)))" % (json.dumps(rows), json.dumps(items), json.dumps(plan))])
        return {r["vara"]: [r.get("weekly", []), r["mangd"], r.get("extra", 0), r.get("osaker", False)] for r in run(script)}

    def test_an_every_week_item_joins_the_line_the_dishes_need_it_on(self):
        items = {"milk": {"name": "mjölk", "qty": "2 l", "weekly": True},
                 "carton": {"name": "Mjölk", "qty": "1 förp", "weekly": True},  # a pack is no number of millilitres
                 "eggs": {"name": "Ägg", "mangd": 9, "enhet": "st", "weekly": True, "covers": "p1"},  # ticked on the line
                 "bulb": {"name": "Vitlök", "qty": "1 st", "weekly": True},  # a whole one: ten cloves
                 "onions": {"name": "Vårlök", "qty": "2", "weekly": True},  # two bunches: twelve stalks
                 "cucumber": {"name": "Gurka", "qty": "2", "weekly": True},
                 "once": {"name": "Gurka", "qty": "5"}, "bread": {"name": "Bröd", "qty": "1", "weekly": True}}
        self.assertEqual(self.joined(items, "p1"), {
            "Mjölk": [["milk"], 2300, 2000, False], "Ägg": [["eggs"], 9, 0, False],
            "Vitlök": [["bulb"], 21, 10, False], "Gurka": [["cucumber"], 3, 2, False],  # bought anyway: no need to check
            "Salladslök": [["onions"], 19, 12, False]})
        self.assertEqual(self.joined(items, "p2")["Ägg"], [["eggs"], 18, 9, False])  # the next week: on top of the dishes

    def test_a_skipped_item_adds_nothing_and_one_with_no_amount_adds_the_usual(self):
        skipped = self.joined({"milk": {"name": "Mjölk", "qty": "2 l", "weekly": True, "skip": True},
                               "cucumber": {"name": "Gurka", "qty": "2", "weekly": True, "skip": True}}, "p1")
        self.assertEqual([skipped["Mjölk"], skipped["Gurka"]], [[["milk"], 300, 0, False], [["cucumber"], 1, 0, True]])
        self.assertEqual(self.joined({"milk": {"name": "Mjölk", "weekly": True}}, "p1")["Mjölk"], [["milk"], 1300, 1000, False])

    def test_the_week_a_line_is_ticked_it_never_holds_less_than_that(self):
        eggs = {"eggs": {"name": "Ägg", "mangd": 12, "enhet": "st", "weekly": True, "covers": "p1"}}  # dishes need 9 now
        self.assertEqual(self.joined(eggs, "p1")["Ägg"], [["eggs"], 12, 3, False])


@unittest.skipUnless(shutil.which("node"), "node is not installed")
class PhoneTypedTest(unittest.TestCase):
    def typed(self, expression, listed=None):
        return shelf_page(listed or {}, expression, ("price", "home", "typed"), typical=cloud.typical_table())

    def test_a_number_on_its_own_takes_the_grocery_s_unit(self):
        amounts = [["Mjölk", "4.5"], ["Potatis", "2"], ["Ägg", "12"], ["Köttfärs", "500"], ["Smör", "2"],
                   ["Mjölk", "2 förpackningar"], ["Smör", "500 gram"], ["Mjölk", "ett paket"]]
        self.assertEqual(self.typed("%s.map(([name, qty]) => amountText(name, qty))" % json.dumps(amounts)),
                         ["4.5 l", "2 kg", "12 st", "500 g", "2 st", "2 förp", "500 g", "ett paket"])
        # a new number keeps a unit typed before it, and one with its own unit wins
        self.assertEqual(self.typed('[keepUnit("3", "2 förp"), keepUnit("3 l", "2 förp"), keepUnit("3", "4.5"), readQty("½ kg")]'),
                         ["3 förp", "3 l", "3", [0.5, "kg"]])

    def test_the_price_is_for_the_whole_amount(self):
        cartons = [product("Mellanmjölk 1,5%", 11.9, "1l"), product("Mellanmjölk 1,5%", 16.9, "1,5l")]
        amounts = ["4.5", "1", "2 st", "3 förp"]  # three of the big cartons beat five small ones
        prices = self.typed('%s.map(qty => itemPrice({name: "Mjölk", qty}).sek)' % json.dumps(amounts),
                            {storeweb.category_of("Mjölk"): cartons})
        self.assertEqual(prices, [50.7, 11.9, 23.8, 35.7])

    def test_a_count_picks_the_cheapest_way_to_get_that_many(self):
        jars = [product("Ketchup", 20, "500g"), product("Ketchup", 33, "1000g")]  # two small cost more than one big
        prices = self.typed('["2", "1"].map(qty => itemPrice({name: "Ketchup", qty}).sek)', {storeweb.category_of("Ketchup"): jars})
        self.assertEqual(prices, [40, 20])  # two jars are two jars, and the small one is cheaper twice


@unittest.skipUnless(shutil.which("node"), "node is not installed")
class PhonePhotoTest(unittest.TestCase):
    def photo(self, expression):
        return run("%s\nconsole.log(JSON.stringify(%s))" % (block("photo"), expression))

    def test_social_networks_and_ica_are_not_read(self):
        images = [{"url": url, "imageUrl": "https://bilder.example.se/soppa.jpg", "imageWidth": 900} for url in
                  ("https://www.ica.se/recept/soppa", "https://www.instagram.com/p/x", "http://example.se/soppa", "https://recept.example.se/soppa")]
        self.assertEqual([c["page"] for c in self.photo("photoCandidates(%s)" % json.dumps(images))], ["https://recept.example.se/soppa"])

    def test_the_pattern_allows_other_sizes_of_the_same_picture(self):
        urls = ["https://a.se/media/img_528b81f5d8165bdc-960.jpg", "https://a.se/api/recipes/106850/image?shape=1x1"]
        self.assertEqual(self.photo("%s.map(photoPattern)" % json.dumps(urls)),
                         ["https://a.se/*img_528b81f5d8165bdc*", "https://a.se/*106850/image*"])

    def test_a_connector_answer_is_read_from_a_file_beside_its_preview(self):
        data = base64.b64encode(json.dumps({"network": [{"url": "x"}]}).encode()).decode()
        result = {"payload": {"preview": True, "counts": {"network": 1}},
                  "content": [{"type": "resource", "resource": {"blob": data}}, {"type": "text", "text": json.dumps({"preview": True})}]}
        self.assertEqual(self.photo('toolList(%s, "network")' % json.dumps(result)), [{"url": "x"}])
        self.assertEqual(self.photo('toolList(%s, "images")' % json.dumps({"payload": {"data": {"images": [1]}}})), [1])
        self.assertIsNone(self.photo('toolList(%s, "network")' % json.dumps({"payload": {"preview": True}})))

    def test_only_real_pictures_are_kept_from_a_pages_requests(self):
        big = base64.b64encode(b"\xff\xd8" + b"0" * 4000).decode()
        requests = [{"encoding": "base64", "body": base64.b64encode(b"tiny").decode()},
                    {"encoding": "base64", "body": big, "contentType": "image/jpeg; q=1"}]
        self.assertEqual(self.photo("networkImages(%s).map(i => [i.type, i.data.length])" % json.dumps(requests)), [["image/jpeg", 4002]])


@unittest.skipUnless(shutil.which("node"), "node is not installed")
class PhoneAtHomeTest(unittest.TestCase):
    def test_lines_of_the_old_text_box_become_an_item_and_a_quantity(self):
        lines = ["Yoghurt 5dl", "Mjölk 1.5 l", "Morötter", "Persilja 1 knippe", "2 st ägg", "2,5 dl ris", "3 limefrukter", "Mjöl 1 hg", "  "]
        got = run("%s\nconsole.log(JSON.stringify(%s.map(homeLine).map(i => i && [i.namn, i.mangd, i.enhet])))" % (block("home"), json.dumps(lines)))
        self.assertEqual(got, [["Yoghurt", 5, "dl"], ["Mjölk", 1.5, "l"], ["Morötter", "", "st"], ["Persilja", 1, "st"],
                               ["Ägg", 2, "st"], ["Ris", 2.5, "dl"], ["Limefrukter", 3, "st"], ["Mjöl", 100, "g"], None])

    def test_the_list_goes_to_claude_as_one_line_each(self):
        items = {"a": {"namn": "Grädde", "mangd": 3, "enhet": "dl"}, "b": {"namn": "Tomater", "mangd": "", "enhet": "st"}}
        self.assertEqual(run("%s\nconsole.log(JSON.stringify(homeText(%s)))" % (block("home"), json.dumps(items))), "Grädde 3 dl\nTomater")


@unittest.skipUnless(shutil.which("node"), "node is not installed")
class PhoneUnitTest(unittest.TestCase):
    def test_a_grocery_gets_its_unit_from_its_name(self):
        cases = {"Grädde": "dl", "Crème fraiche": "dl", "Rapsolja": "dl", "Mellanmjölk": "l", "Apelsinjuice": "l",
                 "Grekisk yoghurt": "l", "Kokosmjölk": "st", "Krossade tomater": "st", "Tonfisk i olja": "st",
                 "Fiskbuljong": "st", "Gul lök": "st", "Ägg": "st", "Banan": "st", "Vaniljsocker": "st",
                 "Vetemjöl": "kg", "Jasminris": "kg", "Potatis": "kg", "Smör": "g", "Riven ost": "g",
                 "Kycklingfärs": "g", "Laxfilé": "g", "Pasta": "g", "Frysta ärtor": "g"}
        got = run("%s\nconsole.log(JSON.stringify(%s.map(n => homeUnit(n, null))))" % (block("home"), json.dumps(list(cases))))
        self.assertEqual(dict(zip(cases, got)), cases)

    def test_a_number_too_big_for_its_unit_is_a_weight_or_a_volume(self):
        cases = [("Hallonsylt", 200, "g"), ("Senap", 1, "st"), ("Chiliolja", 200, "ml"), ("Svampsoja", 100, "ml"),
                 ("Farinsocker", 475, "g"), ("Vetemjöl", 2, "kg"), ("Olivolja", 20, "dl"), ("Olivolja", 500, "ml"),
                 ("Kaffefilter", 90, "st"), ("Ägg", 60, "st"), ("Bröd", 50, "st"), ("Vitlök", 60, "st"), ("Äggnudlar", 500, "g"),
                 ("Gräslök", 15, "g"), ("Basilika", 1, "st"), ("Apelsin", 12, "st"), ("Smör", 500, "g")]
        got = run("%s\nconsole.log(JSON.stringify(%s.map(([n, m]) => fitUnit(n, m, homeUnit(n, null)))))"
                  % (block("home"), json.dumps([case[:2] for case in cases])))
        self.assertEqual([(name, number, unit) for (name, number, _), unit in zip(cases, got)], cases)
        self.assertEqual(run('%s\nconsole.log(JSON.stringify([fitUnit("Grädde", "½", "dl"), fitUnit("Senap", "", "st")]))' % block("home")),
                         ["dl", "st"])

    def test_an_unknown_name_takes_the_price_lists_kind_of_measure(self):
        rows = [{"unit": "kg"}, {"unit": "l"}, {"unit": "pk"}, {"unit": "st"}, None]
        got = run("%s\nconsole.log(JSON.stringify(%s.map(r => homeUnit(\"Okänd vara\", r))))" % (block("home"), json.dumps(rows)))
        self.assertEqual(got, ["g", "l", "st", "st", "st"])


class PhoneBudgetTest(unittest.TestCase):
    def test_the_limit_is_the_budget_plus_the_allowed_share(self):
        got = budget("[limitOf(100, 10), limitOf(500, 0), limitOf(500, undefined), limitOf(0, 10), limitOf(100, 250)]")
        self.assertEqual(got, [110, 500, 500, 0, 200])

    def test_a_week_over_the_limit_changes_as_few_dinners_as_it_needs_to(self):
        dinners = "[[{p: 300}, {p: 100}], [{p: 200}, {p: 150}]]"
        cost = "picks => picks.reduce((s, d) => s + d.p, 0)"
        for limit, kr, total in ((600, [300, 200], 500), (350, [100, 200], 300), (100, [100, 150], 250), (0, [300, 200], 500)):
            with self.subTest(limit=limit):
                got = budget("withinLimit(%s, %s, %d)" % (dinners, cost, limit))
                self.assertEqual(([d["p"] for d in got["picks"]], got["total"]), (kr, total))

    def test_the_quick_dinners_are_the_fish_dinner_and_then_from_the_top(self):
        got = budget("[quickSlots(4, 3, 3), quickSlots(4, 2, -1), quickSlots(4, 0, 3), quickSlots(4, 9, 1), quickSlots(1, 1, -1)]")
        self.assertEqual(got, [[0, 1, 3], [0, 1], [], [0, 1, 2, 3], [0]])

    def test_the_menu_question_says_which_dinners_are_quick(self):
        several, one, none = budget("[quickNote([0, 1, 3]), quickNote([2]), quickNote([])]")
        self.assertIn("Middagarna 1, 2 och 4 ska vara snabblagade: alla 3 alternativ tar högst 45 minuter", several)
        self.assertIn("Middag 3 ska vara snabblagad:", one)
        self.assertEqual(none, "")

    def test_a_missing_quick_dinner_is_taken_from_the_ones_asked_for_first(self):
        dinners = "[[{tid: 60, n: 'a'}, {tid: 30, n: 'b'}], [{tid: 30, n: 'c'}], [{tid: 90, n: 'd'}, {tid: 40, n: 'e'}], [{tid: 120, n: 'f'}, {tid: 75, n: 'g'}]]"
        for want, asked, names in ((0, [], "acdf"), (1, [], "acdf"), (2, [], "bcdf"), (2, [2, 0], "acef"), (3, [2], "bcef"), (4, [], "bcef")):
            with self.subTest(want=want, asked=asked):
                got = budget("quickPicks(%s, %d, %s).map(d => d.n)" % (dinners, want, asked))
                self.assertEqual("".join(got), names)

    def test_a_cheaper_week_keeps_its_quick_dinners(self):
        dinners = "[[{tid: 30, p: 300}, {tid: 60, p: 10}, {tid: 20, p: 200}], [{tid: 90, p: 100}]]"
        cost = "picks => picks.reduce((s, d) => s + d.p, 0)"
        got = budget("[0, 1, 2].map(want => withinLimit(%s, %s, 50, want).total)" % (dinners, cost))
        self.assertEqual(got, [110, 300, 300])  # two quick ones cannot be had, so the one there is stays

    def test_the_other_choices_of_a_quick_dinner_are_quick_ones_first(self):
        options = "const o = [{tid: 60, p: 1}, {tid: 30, p: 9}, {tid: 90, p: 0}, {tid: 40, p: 5}];"
        got = run("%s\n%s\n%s\nconsole.log(JSON.stringify([shortlist(o, o[1], d => d.p, true), shortlist(o, o[1], d => d.p)].map(l => l.map(d => d.tid))))"
                  % (options, block("quick"), block("budget")))
        self.assertEqual(got, [[30, 40, 90], [30, 90, 60]])  # 90 is cheaper than 60 once no quick one is left

    def test_the_chosen_dish_is_kept_first_with_the_two_cheapest_others(self):
        six = "[9, 8, 7, 6, 5, 4]"
        self.assertEqual(budget("shortlist(%s, 7, n => n)" % six), [7, 4, 5])
        self.assertEqual(budget("shortlist([3, 9, 1], 3, n => n)"), [3, 9, 1])

    def test_a_menu_costs_whole_packs_of_what_is_not_at_home(self):
        pasta = {"vara": "Pasta", "mangd": 200, "enhet": "g"}
        salt = {"vara": "Salt", "mangd": 5, "enhet": "ml", "hemma": True}
        cream = {"vara": "Grädde", "mangd": 300, "enhet": "ml"}
        milk = {"vara": "Mjölk", "mangd": 500, "enhet": "ml", "hemma": True}  # Claude's word does not count: home does
        dishes = json.dumps([{"ingredienser": [pasta, cream]}, {"ingredienser": [pasta, milk, salt]}])
        home = json.dumps({"a": lot("Grädde", 3, "dl"), "b": lot("Mjölk", "", "l")})
        prices = json.dumps({"pasta|g": {"pack": 500, "sek": 20}, "mjölk|ml": {"pack": 1000, "sek": 15}, "grädde|ml": {"pack": 500, "sek": 30}})
        total = "priceRows(shortfall(needs(%s), %s, %d).buy.filter(r => !r.osaker), %s).reduce((s, r) => s + r.sek, 0)"
        self.assertEqual(stock(total % (dishes, home, NOW, prices)), 20)  # the milk of no known amount is checked first
        self.assertEqual(stock(total % (dishes, "{}", NOW, prices)), 65)


def dish(*ingredients, portions=0):
    keys = ("vara", "mangd", "enhet")
    return dict({"ingredienser": [dict(zip(keys, i), kategori="Skafferi") for i in ingredients]}, **({"portioner": portions} if portions else {}))


@unittest.skipUnless(shutil.which("node"), "node is not installed")
class PhoneListTest(unittest.TestCase):
    def rows(self, *dishes):
        got = budget("needs(%s).map(r => [r.vara, r.mangd, r.enhet, r.k])" % json.dumps(list(dishes)))
        return sorted(got)

    def test_a_grocery_measured_two_ways_is_one_row(self):
        got = self.rows(dish(("Vetemjöl", 150, "ml"), ("Ströbröd", 200, "ml")), dish(("Vetemjöl", 100, "g"), ("Ströbröd", 150, "g")))
        self.assertEqual(got, [["Ströbröd", 260, "g", "ströbröd|g"], ["Vetemjöl", 190, "g", "vetemjöl|g"]])

    def test_one_grocery_under_two_names_is_one_row(self):
        got = self.rows(dish(("Lök", 2, "st"), ("Morot", 2, "st")), dish(("Gul lök", 1, "st"), ("Morötter", 400, "g")))
        self.assertEqual([row[1:] for row in got], [[3, "st", "gullök|st"], [560, "g", "morötter|g"]])

    def test_soy_sauce_is_one_row_under_one_name(self):
        got = self.rows(dish(("Soja", 60, "ml")), dish(("Japansk soja", 15, "ml"), ("Kinesisk soja", 15, "ml")), dish(("Sojasås", 30, "ml")))
        self.assertEqual([row[:3] for row in got], [["Japansk soja", 105, "ml"], ["Kinesisk soja", 15, "ml"]])
        alone = "needs(%s)[0]" % json.dumps([dish(("Soja", 60, "ml"))])  # the name holds in any week, for a typed price
        self.assertEqual(budget("[%s.vara, %s.k]" % (alone, alone)), ["Japansk soja", "japansk soja|ml"])
        self.assertEqual(budget('marked({"soja|ml": "have"}, %s)' % alone), "have")  # what was ticked before still holds

    def test_yolks_and_whites_come_out_of_the_same_eggs(self):
        got = budget("needs(%s).map(r => [r.vara, r.mangd, r.k, r.note])" % json.dumps(
            [dish(("Ägg", 4, "st"), ("Äggula", 3, "st")), dish(("Äggvita", 2, "st"), ("Ägg", 2, "st"))]))
        self.assertEqual(got, [["Ägg", 9, "ägg|st", "Räcker även till 3 äggulor och 2 äggvitor"]])
        self.assertEqual(self.rows(dish(("Äggula", 3, "st"))), [["Ägg", 3, "st", "ägg|st"]])

    def test_a_row_of_one_kind_keeps_its_amount_and_name_in_the_list(self):
        got = self.rows(dish(("Vetemjöl", 150, "ml"), ("Koriander", 1, "st")), dish(("Vetemjöl", 45, "ml"), ("Koriander", 10, "g")))
        self.assertEqual(got, [["Koriander", 1, "st", "koriander|st"], ["Koriander", 10, "g", "koriander|g"],
                               ["Vetemjöl", 195, "ml", "vetemjöl|ml"]])

    def test_an_amount_no_dinner_could_need_is_not_bought_and_is_said(self):
        salmon = dish(("Gurka", 15, "st"), ("Laxsida med skinn", 840, "g"), ("Vatten", 9000, "ml"), ("Vitlök", 4, "st"), portions=7)
        got = budget("needs([%s]).map(r => [r.vara, r.mangd, r.koll])" % json.dumps(salmon))
        self.assertEqual([row[:2] for row in got], [["Gurka", 2], ["Laxsida med skinn", 840], ["Vatten", 9000], ["Vitlök", 4]])
        self.assertIn("Receptet säger 15 st (här räknas 2 st)", got[0][2])
        self.assertEqual(budget("needs([%s])[0].said" % json.dumps(salmon)), 15)  # so a correction made before still holds
        self.assertEqual([row[2] for row in got[1:]], ["", "", ""])
        cases = [("Gurka", 2, "st"), ("Ägg", 12, "st"), ("Dumplingdeg", 42, "st"), ("Potatis", 1400, "g"), ("Musslor, råa", 500, "g"),
                 ("Sesamolja", 15, "ml"), ("Krossade tomater", 800, "g"), ("Kycklingfilé", 1000, "g")]
        fine = "%s.map(([vara, mangd, enhet]) => tooMuch({vara, mangd, enhet}, 7))" % json.dumps(cases)
        self.assertEqual(budget(fine), [False] * len(cases))
        over = [("Gurka", 4, "st"), ("Kycklingfilé", 3000, "g"), ("Sesamolja", 250, "ml"), ("Salt", 90, "ml")]
        self.assertEqual(budget("%s.map(([vara, mangd, enhet]) => tooMuch({vara, mangd, enhet}, 7))" % json.dumps(over)), [True] * len(over))
        self.assertEqual(budget('tooMuch({vara: "Gurka", mangd: 15, enhet: "st"}, 0)'), False)  # portions unknown

    def test_a_price_and_a_tick_given_for_the_other_unit_still_count(self):
        row = "needs(%s)[0]" % json.dumps([dish(("Ströbröd", 200, "ml")), dish(("Ströbröd", 150, "g"))])
        self.assertEqual(budget('priceOf({"ströbröd|ml": {pack: 600, sek: 20}}, %s)' % row), {"pack": 330, "sek": 20})
        self.assertEqual(budget('priceOf({"ströbröd|g": {pack: 500, sek: 18}, "ströbröd|ml": {pack: 600, sek: 20}}, %s).sek' % row), 18)
        self.assertEqual(budget('marked({"ströbröd|ml": "have"}, %s)' % row), "have")
        self.assertEqual(budget('marked({"ströbröd|g": false, "ströbröd|ml": true}, %s)' % row), False)


@unittest.skipUnless(shutil.which("node"), "node is not installed")
class PhoneBoxTest(unittest.TestCase):
    NOW = "Date.parse('2027-01-04T18:00:00')"  # a Monday

    def boxes(self, expression):
        script = 'const num = v => Number.isFinite(Number(v)) ? Number(v) : 0, now = %s; %s\nconsole.log(JSON.stringify(%s))'
        return run(script % (self.NOW, block("boxes"), expression))

    def test_what_is_eaten_first_and_what_still_counts(self):
        stock = ('{a: {namn: "Gryta", kvar: 3, plats: "frys", senast: now + 80 * DAY}, b: {namn: "Soppa", kvar: 2, plats: "kyl", senast: now + 2 * DAY}, '
                 'c: {namn: "Gammal", kvar: 1, plats: "kyl", senast: now - DAY}, d: {namn: "Slut", kvar: 0, plats: "kyl", senast: now}}')
        self.assertEqual(self.boxes("boxList(%s).map(([id]) => id)" % stock), ["c", "b", "a"])
        self.assertEqual(self.boxes("boxSum(readyBoxes(%s, now))" % stock), 5)
        self.assertEqual(self.boxes("[toCook(12, 5, true), toCook(4, 9, true), toCook(12, 5, false)]"), [7, 0, 12])
        week = self.boxes("weekToCook({portions: 49, boxes: 12, dinners: 4}, 5)")  # five boxes are already in the freezer
        self.assertEqual((week["portions"], week["boxes"], week["dinners"]), (44, 7, 4))

    def test_the_day_to_eat_by_is_said_as_a_person_would(self):
        cases = [("kyl", 0), ("kyl", 1), ("kyl", 3), ("kyl", -1), ("frys", 90), ("frys", -5), ("frys", 365)]
        got = self.boxes("%s.map(([plats, days]) => eatBy({plats, senast: now + days * DAY}, now))" % json.dumps(cases))
        self.assertEqual(got, ["ät senast i dag", "ät senast i morgon", "ät senast på torsdag", "för gammal, kolla eller släng",
                               "bäst före 4 apr.", "har legat länge, ät snart", "bäst före 4 jan. 2028"])
        self.assertEqual(self.boxes("BOX_DAYS.frys"), 365)


@unittest.skipUnless(shutil.which("node"), "node is not installed")
class PhoneSplitTest(unittest.TestCase):
    def script(self, expression):
        before = "const num = v => Number.isFinite(Number(v)) ? Number(v) : 0;"
        return run("%s\n%s\nconsole.log(JSON.stringify(%s))" % (before, block("split"), expression))

    def week(self, portions, boxes, dishes):
        return self.script("splitWeek(%d, %d, %d).map(d => [d.evenings, d.boxes, d.portions])" % (portions, boxes, dishes))

    def test_each_dish_covers_whole_evenings_and_the_portions_add_up(self):
        self.assertEqual(self.week(49, 12, 4), [[2, 3, 14], [2, 3, 13], [2, 3, 14], [1, 3, 8]])
        for portions, boxes, dishes in [(49, 12, 5), (49, 12, 3), (31, 0, 7), (20, 7, 2), (13, 12, 4)]:
            week = self.week(portions, boxes, dishes)
            self.assertEqual([sum(column) for column in zip(*week)], [7, boxes, portions], (portions, boxes, dishes))

    def test_the_form_says_what_the_numbers_come_to(self):
        self.assertEqual(self.script("splitText(49, 12, 4)"),
                         "37 portioner till middag, cirka 5,3 per kväll. 3 rätter räcker 2 kvällar och 1 rätt räcker 1 kväll. "
                         "Största rätten blir 14 portioner.")
        self.assertIn("Frys in", self.script("splitText(49, 12, 2)"))  # four evenings of the same dish
        self.assertNotIn("Frys in", self.script("splitText(49, 12, 3)"))
        self.assertIn("portionerna behöver vara fler", self.script("splitText(12, 12, 4)"))
        self.assertIn("Skriv hur många", self.script("splitText(0, 12, 4)"))

    def test_the_menu_question_says_how_long_each_dinner_lasts(self):
        note = self.script("splitNote(splitWeek(49, 12, 4))")
        self.assertIn("49 vuxenportioner", note)
        self.assertIn("middag 4 räcker 1 kväll och ger 8", note)
        self.assertIn("inte fisk", note)
        self.assertNotIn("inte fisk", self.script("splitNote(splitWeek(30, 2, 7))"))  # every dish is eaten once

    def test_the_fish_dinner_is_the_one_eaten_least_and_the_question_says_so(self):
        self.assertEqual(self.script("[[49, 12, 4], [49, 12, 3], [30, 2, 7], [20, 2, 1]].map(([p, b, d]) => fishSlot(splitWeek(p, b, d)))"), [3, 2, 6, 0])
        note = self.script("splitNote(splitWeek(49, 12, 4), 3) + fishNote(3, splitWeek(49, 12, 4))")
        self.assertIn("En annan rätt som äts flera kvällar", note)
        self.assertIn("Middag 4 ska vara en fiskrätt", note)
        self.assertNotIn("går bra att värma (soppa", note)  # eaten once
        self.assertIn("går bra att värma (soppa", self.script("fishNote(2, splitWeek(49, 12, 3))"))
        self.assertEqual(self.script("fishNote(-1, splitWeek(49, 12, 3))"), "")

    def test_a_dish_says_what_it_gives(self):
        self.assertEqual(self.script('[yieldText({evenings: 2, portions: 14, boxes: 3}, 5), yieldText({boxes: 3}, 5)]'),
                         ["Ger 14 portioner: middag 2 kvällar + 3 matlådor", "Ger 8 måltider: middag för 5 + 3 matlådor"])  # new, and from before
        self.assertEqual(self.script("yieldText({evenings: 1, portions: 6, boxes: 1}, 5)"), "Ger 6 portioner: middag en kväll + 1 matlåda")
        self.assertEqual(self.script("[portionsOf({portions: 14, boxes: 3}, 5), portionsOf({boxes: 3}, 5)]"), [14, 8])


@unittest.skipUnless(shutil.which("node"), "node is not installed")
class PhoneDinnerTest(unittest.TestCase):
    """What happens to Claude's recipes: a banned dish is dropped and impossible amounts are asked about once."""

    def write(self, answers, never=(), share=None, fish=False, quick=False):
        meal = {"alternativ": [{"namn": "Lax med gurka"}, {"namn": "Soppa"}, {"namn": "Gryta"}]}
        ctx = ('{fresh: async prompt => { asked.push(prompt); return answers.shift() || {recept: []}; }, never: new Set(%s.map(plain)), '
               'portions: 4, set: {diet: "all", kids: 0, babies: 0}, household: "", forChildren: "", data: "", baby: false}'
               % json.dumps(list(never)))
        script = ('const answers = %s, asked = [];\n%s\n%s\n%s\n%s\n%s\n(async () => { const got = await writeDinner(%s, %s, 3, [], {everyday: [], party: []}, %s, %s, %s); '
                  'console.log(JSON.stringify([got.fresh.map(r => [r.namn, r.portioner, r.ingredienser[0].mangd]), asked.length, asked[asked.length - 1].includes("orimliga"), asked[0], got.safe.map(r => r.namn)])); })()')
        return run(script % (json.dumps(answers), block("check"), block("suggest"), block("quick"), block("budget"), block("dinner"), ctx,
                             json.dumps(meal), json.dumps(share) if share else "undefined", json.dumps(fish), json.dumps(quick)))

    def recipe(self, name, cucumbers=1):
        return {"namn": name, "ingredienser": [{"vara": "Gurka", "mangd": cucumbers, "enhet": "st"}], "steg": ["Skär."]}

    def test_a_banned_dish_is_not_kept(self):
        first = {"recept": [self.recipe("Soppa"), self.recipe("Gryta"), self.recipe("Fiskgratäng!")]}
        names, *_ = self.write([first, first], never=["fiskgratäng"])
        self.assertEqual([n for n, *_ in names], ["Soppa", "Gryta"])

    def test_an_impossible_amount_is_asked_about_and_the_answer_used(self):
        first = {"recept": [self.recipe("Lax med gurka", 15), self.recipe("Soppa"), self.recipe("Gryta")]}
        names, asked, about_amounts, *_ = self.write([first, {"recept": [self.recipe("Lax med gurka", 0.5)]}])
        self.assertEqual(names, [["Lax med gurka", 7, 0.5], ["Soppa", 7, 1], ["Gryta", 7, 1]])
        self.assertEqual((asked, about_amounts), (2, True))

    def fish(self, name, vara="Laxfilé", mangd=600, enhet="g"):
        return {"namn": name, "ingredienser": [{"vara": vara, "mangd": mangd, "enhet": enhet}], "steg": ["Skär."]}

    def test_the_fish_dinner_keeps_only_fish_and_asks_again(self):
        first = {"recept": [self.fish("Lax med gurka"), self.recipe("Soppa"), self.recipe("Gryta")]}
        second = {"recept": [self.fish("Lax med gurka"), self.fish("Torskgratäng", "Torskfilé"), self.fish("Seigryta", "Sejfilé")]}
        names, asked, _, question, _ = self.write([first, second], fish=True)
        self.assertEqual([n for n, *_ in names], ["Lax med gurka", "Torskgratäng", "Seigryta"])
        self.assertEqual(asked, 2)
        self.assertIn("ska ha fisk som huvudråvara", question)

    def test_a_week_without_a_usable_fish_dish_still_gets_dinners(self):
        answer = {"recept": [self.recipe("Soppa"), self.recipe("Gryta"), self.recipe("Paj")]}
        names, asked, _, _, safe = self.write([answer, answer], fish=True)
        self.assertEqual((names, asked, safe), ([], 2, ["Soppa", "Gryta", "Paj"]))  # refreshing says no fish; a menu takes these

    def test_a_second_wrong_answer_leaves_the_recipe_to_be_marked(self):
        first = {"recept": [self.recipe("Lax med gurka", 15), self.recipe("Soppa"), self.recipe("Gryta")]}
        names, asked, *_ = self.write([first, {"recept": [self.recipe("Lax med gurka", 12)]}])
        self.assertEqual((names[0], asked), (["Lax med gurka", 7, 15], 2))

    def timed(self, name, minutes, cucumbers=1):
        return dict(self.recipe(name, cucumbers), tid=minutes)

    def test_a_quick_dinner_is_asked_again_until_one_dish_is_quick(self):
        slow = {"recept": [self.timed("Lax med gurka", 60), self.timed("Soppa", 90), self.timed("Gryta", 75)]}
        fast = {"recept": [self.timed("Lax med gurka", 60), self.timed("Wok", 20), self.timed("Gryta", 75)]}
        names, asked, _, question, _ = self.write([slow, fast], quick=True)
        self.assertEqual(([n for n, *_ in names], asked), (["Lax med gurka", "Wok", "Gryta"], 2))
        self.assertIn("högst 45 minuter", question)

    def test_one_quick_dish_of_three_is_enough(self):
        answer = {"recept": [self.timed("Lax med gurka", 60), self.timed("Soppa", 30), self.timed("Gryta", 75)]}
        names, asked, *_ = self.write([answer], quick=True)
        self.assertEqual((len(names), asked), (3, 1))

    def test_a_corrected_amount_keeps_the_time(self):
        written = [self.timed("Lax med gurka", 30, 15)]
        ctx = '{fresh: async () => (%s), set: {diet: "all"}}' % json.dumps({"recept": [self.recipe("Lax med gurka", 0.5)]})
        got = run("%s\n%s\n%s\n%s\n%s\n(async () => console.log(JSON.stringify((await fixAmounts(%s, %s.map(cleanRecipe), 7, []))"
                  ".map(r => [r.ingredienser[0].mangd, r.tid]))))()" % (block("check"), block("suggest"), block("quick"), block("budget"),
                                                                      block("dinner"), ctx, json.dumps(written)))
        self.assertEqual(got, [[0.5, 30]])

    def test_a_dinner_with_its_share_of_the_week_is_written_for_that_many(self):
        first = {"recept": [self.recipe("Lax med gurka"), self.recipe("Soppa"), self.recipe("Gryta")]}
        names, _, _, question, _ = self.write([first], share={"evenings": 2, "boxes": 3, "portions": 14})
        self.assertEqual([portions for _, portions, _ in names], [14, 14, 14])
        self.assertIn("för 14 vuxenportioner (middag för familjen 2 kvällar plus 3 matlådor)", question)
        self.assertIn("hålla i kylen", question)


class PhoneAisleTest(unittest.TestCase):
    def aisles(self, names, recipes=()):
        cats = 'const CATS = ["Frukt & grönt", "Kött & chark", "Fågel", "Fisk & skaldjur", "Mejeri & ägg", "Bröd", "Skafferi", "Kryddor & såser", "Fryst", "Övrigt"];'
        return run("%s\n%s\nconsole.log(JSON.stringify(%s.map(name => aisleOf(name, %s, null))))"
                   % (cats, block("aisle"), json.dumps(names), json.dumps(list(recipes))))

    def test_a_grocery_at_home_lands_in_the_aisle_a_shop_would_use(self):
        expected = {"Grädde": "Mejeri & ägg", "Färskost": "Mejeri & ägg", "Färsk basilika": "Frukt & grönt", "Vetemjöl": "Skafferi",
                    "Kokosmjölk": "Skafferi", "Tomatpuré": "Skafferi", "Tomater": "Frukt & grönt", "Bifftomater": "Frukt & grönt",
                    "Kycklingbuljong": "Kryddor & såser", "Vitlökspulver": "Kryddor & såser", "Kycklingfärs": "Fågel",
                    "Blandfärs": "Kött & chark", "Köttbullar": "Kött & chark", "Fiskbullar": "Fisk & skaldjur",
                    "Korvbröd": "Bröd", "Tortillabröd": "Bröd", "Fryst spenat": "Fryst", "Fiskpinnar": "Fryst",
                    "Disksvamp": "Övrigt", "Något okänt": "Övrigt"}
        names = list(expected)
        self.assertEqual(dict(zip(names, self.aisles(names))), expected)

    def test_the_menu_recipes_say_where_their_own_groceries_go(self):
        recipes = [{"ingredienser": [{"vara": "Halloumi", "kategori": "Övrigt"}, {"vara": "Lök", "kategori": "not an aisle"}]}]
        self.assertEqual(self.aisles(["halloumi", "Lök"], recipes), ["Övrigt", "Frukt & grönt"])


class PhoneSuggestTest(unittest.TestCase):
    def test_names_containing_the_text_come_most_used_first(self):
        names = [{"namn": "Mjölk", "antal": 1}, {"namn": "Havremjölk", "antal": 4}, {"namn": "Kokosmjölk", "antal": 0},
                 {"namn": "Ost", "antal": 9}]
        got = run("%s\nconst names = %s; console.log(JSON.stringify(['MJÖL', 'mjölk', ' ', 'x'].map(q => matching(names, q).map(n => n.namn))))"
                  % (block("suggest"), json.dumps(names)))
        self.assertEqual(got, [["Havremjölk", "Mjölk", "Kokosmjölk"], ["Havremjölk", "Kokosmjölk"], [], []])


@unittest.skipUnless(shutil.which("node"), "node is not installed")
class PhoneMenuTest(unittest.TestCase):
    def script(self, expression):
        return run("%s\n%s\n%s\nconsole.log(JSON.stringify(%s))" % (block("check"), block("suggest"), block("avoid"), expression))

    def test_dishes_cooked_in_the_last_three_weeks_are_not_suggested(self):
        history = {"a": {"date": "2026-12-20T10:00:00Z", "dishes": [{"namn": "Soppa"}]},
                   "b": {"date": "2026-12-01T10:00:00Z", "dishes": [{"namn": "Gryta"}]}}
        self.assertEqual(self.script('recentDishes(%s, Date.parse("2026-12-29T10:00:00Z"))' % json.dumps(history)), ["Soppa"])
        self.assertEqual(self.script("recentDishes(null, 0)"), [])

    def test_only_everyday_and_party_recipes_join_a_menu(self):
        liked = {"a": {"namn": "Pasta"}, "b": {"namn": "Toast Skagen", "kategori": "Helg & fest"}, "c": {"namn": "Kladdkaka", "kategori": "Efterrätt & bak"},
                 "d": {"namn": "Tzatziki", "kategori": "Tillbehör"}, "e": {"namn": "Lax i krämig citronsås!", "kategori": "Vardagsmat"}}
        got = self.script('likedChoices(%s, new Set([plain("lax i krämig citronsås")]))' % json.dumps(liked))
        self.assertEqual({k: [r["id"] for r in v] for k, v in got.items()}, {"everyday": ["a"], "party": ["b"]})


@unittest.skipUnless(shutil.which("node"), "node is not installed")
class PhoneQuantityTest(unittest.TestCase):
    def test_a_typed_quantity_holds_until_the_recipes_need_another(self):
        cases = [[{"mangd": 500}, None], [{"mangd": 500}, {"v": 900, "need": 500}], [{"mangd": 300}, {"v": 900, "need": 500}],
                 [{"mangd": 500}, {"v": 0, "need": 500}], [{"mangd": 2, "said": 15}, {"v": 1, "need": 15}]]
        got = run("%s\nconsole.log(JSON.stringify(%s.map(([row, edit]) => withEdit(row, edit)).map(r => [r.mangd, r.edited])))" % (block("qty"), json.dumps(cases)))
        self.assertEqual(got, [[500, False], [900, True], [300, False], [0, True], [1, True]])


@unittest.skipUnless(shutil.which("node"), "node is not installed")
class PhoneFishTest(unittest.TestCase):
    def test_a_fish_dish_has_fish_as_food(self):
        dish = lambda vara, mangd=600, enhet="g": {"ingredienser": [{"vara": vara, "mangd": mangd, "enhet": enhet}]}
        cases = [dish("Laxfilé", 800), dish("Torskrygg"), dish("Sejfilé"), dish("Tonfisk på burk", 4, "st"), dish("Fiskpinnar"), dish("Ansjovisfiléer", 100),
                 dish("Fisksås", 600, "ml"), dish("Fiskbuljong", 600, "ml"), dish("Bläckfisk"), dish("Räkor"), dish("Tonfisk på burk", 1, "st"),
                 dish("Sallad"), {}]
        got = run("%s\nconsole.log(JSON.stringify(%s.map(r => isFish(r, 14))))" % (block("check"), json.dumps(cases)))
        self.assertEqual(got, [True] * 5 + [False] * 8)

    def test_a_fish_dinner_is_wanted_unless_something_rules_fish_out(self):
        base = {"diet": "pesc_chicken", "kids": 1, "babies": 0}
        cases = [base, dict(base, fishweekly=True), dict(base, fishweekly=False), dict(base, diet="veg"), dict(base, allergies="fisk"),
                 dict(base, dislikes="fisk"), dict(base, allergies="skaldjur"), dict(base, dislikes="lax")]
        got = run("%s\nconsole.log(JSON.stringify(%s.map(wantsFish)))" % (block("check"), json.dumps(cases)))
        self.assertEqual(got, [True, True, False, False, False, False, True, True])


@unittest.skipUnless(shutil.which("node"), "node is not installed")
class PhoneListErrorTest(unittest.TestCase):
    def test_millilitres_of_what_the_shop_weighs_are_counted_by_weight(self):
        listed = {storeweb.MEJERI + "ost/riven-ost": [product("Parmigiano Reggiano Grovriven", 30, "85g")]}
        row = {"vara": "Riven parmesan", "mangd": 300, "enhet": "ml"}  # about 120 g: two bags, not four
        got = shelf_page(listed, "(p => [p.sek, p.got])(rowPrice(%s, undefined))" % json.dumps(row))
        self.assertEqual((got[0], round(got[1])), (60, 425))  # 170 g is 425 ml
        names = ["Riven parmesan", "Rostade hasselnötter", "Arborioris", "Basmatiris", "Currypulver", "Olja", "Grädde", "Potatis",
                 "Hackade valnötter", "Okänt"]
        page = run("%s\nconsole.log(JSON.stringify(%s.map(perMl)))" % (block("price"), json.dumps(names)))
        self.assertEqual(page, [storeweb.per_ml(n) for n in names])
        self.assertEqual(page[:3], [.4, .6, .85])

    def test_a_two_for_offer_is_paid_for_two_and_only_when_that_is_cheaper(self):
        offer = {"pack": 1000, "sek": 99.5, "shop": "Butik", "offer": "Kyckling, 1 kg | 2 för 199,00 | 99,50/kg"}
        chicken = lambda sek: {storeweb.category_of("Kycklingfilé"): [product("Kycklingfilé", sek, "1kg")]}
        price = lambda mangd: "(p => [p.sek, p.offer ? 'offer' : 'web', p.got])(rowPrice(%s, %s))" % (
            json.dumps({"vara": "Kycklingfilé", "mangd": mangd, "enhet": "g"}), json.dumps(offer))
        self.assertEqual(shelf_page(chicken(120), price(800)), [120, "web", 1000])  # 199 for two is dearer than one
        self.assertEqual(shelf_page(chicken(250), price(800)), [199, "offer", 2000])
        self.assertEqual(shelf_page(chicken(120), price(1500)), [199, "offer", 2000])

    def test_no_more_stores_than_the_family_asked_for(self):
        listed = {storeweb.MEJERI + "gradde/matlagningsgradde": [product("Matlagningsgrädde", 16, "5dl")]}
        offer = lambda shop, sek, name: {"pack": 500, "sek": sek, "shop": shop, "offer": "%s | %d,00/frp | 8000000000 | 9000000000" % (name, sek)}
        rows = [{"vara": "Matlagningsgrädde", "mangd": 500, "enhet": "ml", "k": "a"}, {"vara": "Fetaost", "mangd": 500, "enhet": "g", "k": "b"},
                {"vara": "Crème fraiche", "mangd": 500, "enhet": "ml", "k": "c"}]
        prices = {"a": offer("ICA Butik", 10, "Grädde"), "b": offer("Coop Butik", 30, "Ost"), "c": offer("ICA Butik", 12, "Fraiche")}
        typical = {"rows": [{"names": ["fetaost"], "unit": "kg", "price": 100, "usual": .2, "cat": "Mejeri & ägg"},
                            {"names": ["crème fraiche"], "unit": "l", "price": 40, "usual": .2, "cat": "Mejeri & ägg"}], "generic": 35}
        shops = ["Willys Butik", "ICA Butik", "Coop Butik"]
        page = "(r => [r.shops, r.map(x => x.shop)])(priceRows(%s, %s))" % (json.dumps(rows), json.dumps(prices))
        run_with = lambda limit: shelf_page(listed, page, blocks=("price", "budget"), settings={"shops": shops, "maxstores": limit}, typical=typical)
        # Coop's offer saves 20 kr on the usual price, ICA's two 6 and 8 kr
        self.assertEqual(run_with(2), [["Willys Butik", "Coop Butik"], ["", "Coop Butik", ""]])
        self.assertEqual(run_with(3), [["Willys Butik", "Coop Butik", "ICA Butik"], ["ICA Butik", "Coop Butik", "ICA Butik"]])
        self.assertEqual(run_with(1), [["Willys Butik"], ["", "", ""]])

    def test_wine_is_bought_at_systembolaget(self):
        names = ["Torrt vitt vin", "Rödvin", "Mörk rom", "Vin", "Rödvinsvinäger", "Svartvinbär", "Löjrom", "Vindruvor", "Alkoholfritt vin", "Matlagningsvin"]
        got = run("%s\nconsole.log(JSON.stringify(%s.map(isLiquor)))" % (block("price"), json.dumps(names)))
        self.assertEqual([n for n, liquor in zip(names, got) if liquor], names[:4])
        offer = {"pack": 750, "sek": 85, "shop": "Butik", "offer": "Vitt vin | 85,00/frp | 8000000000 | 9000000000"}
        row = {"vara": "Torrt vitt vin", "mangd": 300, "enhet": "ml"}
        got = shelf_page({}, "(p => [p.sek, p.offer, p.shop, p.liquor, p.got])(rowPrice(%s, %s))" % (json.dumps(row), json.dumps(offer)))
        self.assertEqual(got, [85, "", "", True, None])

    def test_a_description_ends_on_a_whole_sentence(self):
        cut = "Billig gryta. Håller i ca. 30 min. Spädbarnets portion tas ur innan salt och bu"
        script = "%s\n%s\nconsole.log(JSON.stringify([sentences(%s, 60), sentences('Kort text.', 60), reason({varfor: %s}), reason({varfor: 'Hel mening.'})]))"
        old = ("En mild gryta med bönor. " * 10)[:200]
        got = run(script % ('const str = v => v, arr = v => v, num = Number, CATS = [];', block("dinner"), json.dumps(cut), json.dumps(old)))
        self.assertEqual(got[:2], ["Billig gryta. Håller i ca. 30 min.", "Kort text."])
        self.assertEqual((got[2], got[3]), (("En mild gryta med bönor. " * 7).strip(), "Hel mening."))


def stock(expression):
    """The value of an expression on the rules that keep the at-home list."""
    names = ("check", "price", "quick", "budget", "boxes", "typed", "weekly", "aisle", "home", "stock")
    return run("const S = {typical: null};\n%s\nconsole.log(JSON.stringify(%s))" % ("\n".join(map(block, names)), expression))


NOW, DAY_MS = 1_800_000_000_000, 86_400_000


def lot(namn, mangd, enhet, days=None, **more):
    """A grocery at home, put there `days` ago (None: from before dates were kept)."""
    return dict({"namn": namn, "mangd": mangd, "enhet": enhet}, **({} if days is None else {"in": NOW - days * DAY_MS}), **more)


def need(vara, mangd, enhet, **more):
    return dict({"vara": vara, "mangd": mangd, "enhet": enhet}, **more)


@unittest.skipUnless(shutil.which("node"), "node is not installed")
class PhoneStockTest(unittest.TestCase):
    def test_a_pack_answered_in_grams_for_a_counted_grocery_is_not_that_many_pieces(self):
        rows = json.dumps([need("Gullök", 12, "st", k="gullök|st"), need("Ägg", 12, "st", k="ägg|st")])
        prices = json.dumps({"gullök|st": {"pack": 1000, "sek": 22}, "ägg|st": {"pack": 15, "sek": 40}})
        got = stock("priceRows(%s, %s).map(r => [r.sek, r.got, boughtThing(r).mangd])" % (rows, prices))
        self.assertEqual(got, [[44, 20, 20], [40, 15, 15]])  # two bags of about ten onions, not a thousand
        tins = "priceRows([%s], {'krossade tomater|st': {pack: 400, sek: 9}})[0].got" % json.dumps(need("Krossade tomater", 3, "st", k="krossade tomater|st"))
        self.assertEqual(stock(tins), 3)  # a pack of 400 g is one can
        herbs = stock("boughtThing(%s)" % json.dumps(need("Basilika", 1, "st", got=50)))
        self.assertEqual(herbs["mangd"], 1)  # 50 g of basil is not fifty pots

    def test_a_ticked_line_brings_home_what_its_packs_hold(self):
        rows = [need("Basmatiris", 500, "g", got=1000), need("Ägg", 2, "st", got=6), need("Vitlök", 12, "st"),
                need("Crème fraiche", 900, "ml", got=1000), need("Pasta", 800, "g", got=None), need("Vitt vin", 200, "ml", got=750, liquor=True),
                need("Basilika", 0, "st"), need("Ris", 0, "g", edited=True)]
        self.assertEqual(stock("%s.map(boughtThing)" % json.dumps(rows)),
                         [{"namn": "Basmatiris", "mangd": 1000, "enhet": "g"}, {"namn": "Ägg", "mangd": 6, "enhet": "st"},
                          {"namn": "Vitlök", "mangd": 2, "enhet": "st"}, {"namn": "Crème fraiche", "mangd": 10, "enhet": "dl"},
                          {"namn": "Pasta", "mangd": 800, "enhet": "g"}, {"namn": "Vitt vin", "mangd": 200, "enhet": "ml"},
                          {"namn": "Basilika", "mangd": "", "enhet": "st"}, None])

    def test_fresh_food_gets_a_lot_of_its_own_and_unticking_takes_it_out(self):
        home = {"a": lot("Ris", 1, "kg"), "m": lot("Mjölk", 1, "l", 3)}
        up = "stockUp(%s, {namn: '%s', mangd: %s, enhet: '%s'}, %d, 'n')"
        rice = stock(up % (json.dumps(home), "Ris", 500, "g", NOW))
        self.assertEqual(rice, {"writes": {"a": lot("Ris", 1.5, "kg")}, "part": {"id": "a", "mangd": 0.5, "enhet": "kg"}})
        milk = stock(up % (json.dumps(home), "Mjölk", 1.5, "l", NOW))
        self.assertEqual(milk["writes"], {"n": lot("Mjölk", 1.5, "l", 0)})  # a date of its own, so a lot of its own
        after = dict(home, **rice["writes"], **milk["writes"])
        self.assertEqual(stock("takeBack(%s, %s)" % (json.dumps(after), json.dumps([rice["part"], milk["part"]]))), {"a": home["a"], "n": None})
        counted = {"n": lot("Basilika", 2, "st", 0)}  # an amount the family has given since is theirs
        self.assertEqual(stock("takeBack(%s, [{id: 'n', mangd: '', enhet: 'st'}])" % json.dumps(counted)), {})
        peas = stock(up % ("{}", "Frysta ärtor", 500, "g", NOW))  # bought frozen
        self.assertEqual(peas["writes"]["n"]["frys"], NOW)

    def test_a_cooked_dinner_takes_its_amounts_oldest_first_and_angra_gives_them_back(self):
        home = {"old": lot("Kycklingfilé", 300, "g", 1), "new": lot("Kycklingfilé", 900, "g", 0), "cold": lot("Kycklingfilé", 500, "g", 0, frys=NOW),
                "t": lot("Krossade tomater", 3, "st"), "v": lot("Vitlök", 1, "st"), "l": lot("Gul lök", 2, "st"), "r": lot("Röda linser", "", "g")}
        recipe = {"ingredienser": [need("Kycklingfilé", 500, "g"), need("Krossade tomater", 800, "g"), need("Vitlök", 5, "st"),
                                   need("Lök", 1, "st"), need("Röda linser", 400, "g"), need("Salt", 5, "ml", hemma=True)]}
        got = stock("cookFromHome(%s, %s)" % (json.dumps(home), json.dumps(recipe)))
        self.assertEqual(got["writes"], {"old": None, "new": dict(home["new"], mangd=700), "t": dict(home["t"], mangd=1),
                                         "v": dict(home["v"], mangd=0.5), "l": dict(home["l"], mangd=1)})
        self.assertEqual(got["left"], ["Röda linser"])  # at home, but with no amount to take from
        after = {k: v for k, v in dict(home, **got["writes"]).items() if v}
        self.assertEqual(stock("giveBack(%s, %s)" % (json.dumps(after), json.dumps(got["used"]))), {k: home[k] for k in ("old", "new", "t", "v", "l")})
        earlier = [{"id": "x", "namn": "Ris", "mangd": 100, "enhet": "g", "rest": 5}]  # noted by the version before
        self.assertEqual(stock("giveBack({}, %s)" % json.dumps(earlier)), {"x": {"namn": "Ris", "mangd": 100, "enhet": "g", "rest": 5}})

    def test_cooking_takes_what_the_list_counted_for_the_dinner(self):
        home = {"e": lot("Ägg", 12, "st", 0), "g": lot("Gurka", 5, "st", 0)}
        recipe = {"ingredienser": [need("Äggula", 3, "st"), need("Äggvita", 3, "st"), need("Gurka", 15, "st")], "portioner": 7}
        got = stock("cookFromHome(%s, %s)" % (json.dumps(home), json.dumps(recipe)))
        self.assertEqual(got["writes"], {"e": dict(home["e"], mangd=9), "g": dict(home["g"], mangd=3)})  # not 6 eggs or 5 cucumbers

    def test_each_dinner_still_to_cook_has_its_share_reserved(self):
        home = {"t": lot("Krossade tomater", 3, "st"), "b": lot("Basilika", 1, "st")}
        dinners = [{"nr": 1, "r": {"ingredienser": [need("Krossade tomater", 800, "g")]}},
                   {"nr": 3, "r": {"ingredienser": [need("Krossade tomater", 800, "g"), need("Basilika", 20, "g")]}}]
        got = stock("reserve(%s, %s)" % (json.dumps(home), json.dumps(dinners)))
        self.assertEqual(got["by"], {"t": [{"nr": 1, "mangd": 2, "enhet": "st"}, {"nr": 3, "mangd": 1, "enhet": "st"}],
                                     "b": [{"nr": 3, "mangd": 0}]})  # a pot of basil cannot be counted in grams
        self.assertEqual(got["free"], {"b": home["b"]})

    def test_the_list_buys_only_what_home_cannot_cover(self):
        home = {"r": lot("Ris", 200, "g"), "c": lot("Grädde", 3, "dl"), "m": lot("Mjölk", "", "l"), "s": lot("Babyspenat", 150, "g", 9),
                "b": lot("Smör", 500, "g", 1)}
        rows = [need("Ris", 500, "g"), need("Grädde", 300, "ml"), need("Mjölk", 500, "ml"), need("Babyspenat", 100, "g"),
                need("Salt", 5, "ml", basic=True), need("Smör", 50, "g", basic=True), need("Pasta", 400, "g")]
        got = stock("shortfall(%s, %s, %d)" % (json.dumps(rows), json.dumps(home), NOW))
        self.assertEqual([(r["vara"], r["mangd"], r["osaker"]) for r in got["buy"]],
                         [("Ris", 300, False), ("Mjölk", 500, True), ("Babyspenat", 100, True), ("Pasta", 400, False)])
        self.assertEqual([r["vara"] for r in got["covered"]], ["Grädde", "Smör"])

    def test_a_ticked_line_asks_only_for_what_is_not_at_home(self):
        rows = [need("Ris", 300, "g", k="ris|g", want=500), need("Pasta", 200, "g", k="pasta|g", want=900),
                need("Mjölk", 500, "ml", k="mjölk|ml", want=500), need("Ost", 100, "g", k="ost|g", want=100)]
        ticks = {"bought": {"ris|g": True, "pasta|g": True, "mjölk|ml": True}, "kopt": {"ris|g": {"want": 500}, "pasta|g": {"want": 400}}}
        home = {"r": lot("Ris", 500, "g"), "p": lot("Pasta", 700, "g")}
        self.assertEqual(stock("stillToBuy(%s, %s, %s).map(r => [r.k, r.mangd])" % (json.dumps(rows), json.dumps(ticks), json.dumps(home))),
                         [["pasta|g", 200], ["ost|g", 100]])

    def test_a_ticked_line_comes_back_when_what_was_bought_is_gone(self):
        def asked(row, noted, home):
            ticks = {"bought": {row["k"]: True}, "kopt": {row["k"]: noted}}
            return stock("stillToBuy(%s, %s, %s).map(r => r.mangd)" % (json.dumps([row]), json.dumps(ticks), json.dumps(home)))

        mince = need("Kycklingfärs", 600, "g", k="kycklingfärs|g", want=600)
        bought = {"want": 600, "mangd": 600, "left": 0}
        self.assertEqual(asked(mince, bought, {}), [600])  # thrown away
        self.assertEqual(asked(mince, bought, {"a": lot("Kycklingfärs", 600, "g", 9)}), [])  # only old: still there
        # Bought for two dinners, one cooked, the other swapped for one that needs more than is left.
        self.assertEqual(asked(need("Kycklingfärs", 200, "g", k="kycklingfärs|g", want=800), {"want": 1200, "mangd": 1200},
                               {"a": lot("Kycklingfärs", 600, "g")}), [200])
        # Part of it was at home already when the rest was bought; throwing either away asks for that much.
        self.assertEqual(asked(need("Kycklingfärs", 400, "g", k="kycklingfärs|g", want=600), {"want": 600, "mangd": 400, "left": 0},
                               {"a": lot("Kycklingfärs", 200, "g")}), [400])
        # Less was bought than asked for, on purpose.
        self.assertEqual(asked(need("Kycklingfärs", 200, "g", k="kycklingfärs|g", want=600), {"want": 600, "mangd": 400, "left": 200},
                               {"a": lot("Kycklingfärs", 400, "g")}), [])
        # Home keeps one decimal, and what cannot be counted is taken to be there.
        self.assertEqual(asked(need("Mjölk", 40, "ml", k="mjölk|ml", want=240), {"want": 240, "mangd": 240},
                               {"a": lot("Mjölk", 0.2, "l")}), [])
        self.assertEqual(asked(need("Basilika", 20, "g", k="basilika|g", want=20), {"want": 20, "mangd": 20},
                               {"a": lot("Basilika", 1, "st")}), [])

    def test_food_is_asked_about_after_its_time(self):
        cases = [lot("Kycklingfilé", 500, "g", 1), lot("Kycklingfilé", 500, "g", 3), lot("Kycklingfärs", 500, "g", 3), lot("Torskfilé", 400, "g", 3),
                 lot("Mjölk", 1, "l", 6), lot("Mjölk", 1, "l", 8), lot("Gullök", 5, "st", 8), lot("Gullök", 5, "st", 30), lot("Ägg", 6, "st", 20),
                 lot("Tonfisk", 2, "st", 100), lot("Pasta", 500, "g", 400), lot("Kycklingfilé", 500, "g"),
                 lot("Kycklingfilé", 500, "g", 100, frys=NOW - 100 * DAY_MS), lot("Kycklingfilé", 500, "g", 400, frys=NOW - 400 * DAY_MS),
                 lot("Lax", 300, "g", 5, tinad=NOW - 2 * DAY_MS), lot("Lax", 300, "g", 9, ok=NOW - DAY_MS)]
        self.assertEqual(stock("%s.map(h => flagOf(h, %d))" % (json.dumps(cases), NOW)),
                         ["", "old", "old", "old", "", "old", "", "old", "", "", "", "", "", "frys", "old", ""])
        keeps = [lot("Ströbröd", 200, "g", 60), lot("Knäckebröd", 1, "st", 60), lot("Fiskbullar", 1, "st", 60), lot("Bröd", 1, "st", 8),
                 lot("Kalkonbacon", 140, "g", 3), lot("Kalkonbacon", 140, "g", 8), lot("Rökt lax", 200, "g", 3), lot("Rökt kycklingfärs", 500, "g", 3)]
        self.assertEqual(stock("%s.map(h => flagOf(h, %d))" % (json.dumps(keeps), NOW)),
                         ["", "", "", "old", "", "old", "", "old"])

    def test_claude_is_told_what_can_be_counted_on_and_what_to_use_first(self):
        home = {"a": lot("Grädde", 3, "dl"), "b": lot("Kycklingfilé", 500, "g", 1), "c": lot("Kycklingfilé", 300, "g", 9),
                "d": lot("Broccoli", 1, "st", 3), "e": lot("Torsk", 400, "g", 0, frys=NOW)}
        self.assertEqual(stock("forClaude(%s, %d, ['Pasta'])" % (json.dumps(home), NOW)).split("\n"),
                         ["Grädde 3 dl", "Kycklingfilé 500 g", "Broccoli 1 st", "Torsk (i frysen) 400 g",
                          "Använd först, äldst först: Broccoli, Kycklingfilé, Pasta"])

    def test_an_every_week_item_buys_up_to_the_amount_wanted_at_home(self):
        milk = {"name": "Mjölk", "qty": "4.5", "weekly": True}
        ask = "ownNeed(%s, %s, %d)"
        short = stock(ask % (json.dumps(milk), json.dumps({"a": lot("Mjölk", 1.5, "l", 1)}), NOW))
        self.assertEqual([short["covered"], short["i"]["qty"], short["has"]], [False, "3000 ml", 1500])
        self.assertTrue(stock(ask % (json.dumps(milk), json.dumps({"a": lot("Mjölk", 5, "l", 1)}), NOW))["covered"])
        once = {"name": "Mjölk", "qty": "2"}  # not every week: bought as typed, whatever is at home
        self.assertEqual(stock(ask % (json.dumps(once), json.dumps({"a": lot("Mjölk", 5, "l", 1)}), NOW)), {"i": once, "covered": False})

    def test_an_amount_typed_as_what_to_buy_holds_while_the_same_is_missing(self):
        ask = "ownNeed(%s, %s, %d)"
        milk = {"name": "Mjölk", "qty": "4.5", "weekly": True, "buy": {"v": 2000, "missing": 3000}}
        home = json.dumps({"a": lot("Mjölk", 1.5, "l", 1)})
        short = stock(ask % (json.dumps(milk), home, NOW))
        self.assertEqual([short["buy"], short["missing"], short["i"]["qty"], short["want"]["mangd"]], [2000, 3000, "2000 ml", 4500])
        drunk = stock(ask % (json.dumps(milk), json.dumps({"a": lot("Mjölk", .5, "l", 1)}), NOW))  # more is missing now
        self.assertEqual([drunk["buy"], drunk["i"]["qty"]], [4000, "4000 ml"])
        self.assertTrue(stock(ask % (json.dumps(milk), json.dumps({"a": lot("Mjölk", 6, "l", 1)}), NOW))["covered"])
        none = stock(ask % (json.dumps(dict(milk, buy={"v": 0, "missing": 3000})), home, NOW))
        self.assertEqual([none["buy"], none["covered"]], [0, False])

    def test_a_number_typed_without_a_unit_is_not_taken_as_hundreds_of_jars(self):
        typed = [("Hallonsylt", "400"), ("Hallonsylt", "2"), ("Smör", "2"), ("Smör", "500"), ("Farinsocker", "475")]
        self.assertEqual(stock("%s.map(([n, q]) => typedAmount(n, q)[1])" % json.dumps(typed)), ["g", "st", "st", "g", "g"])

    def test_an_every_week_line_is_shown_in_the_unit_it_is_wanted_in(self):
        items = [{"name": "Mjölk", "qty": "4.5"}, {"name": "Grädde", "qty": "3"}, {"name": "Potatis", "qty": "2"},
                 {"name": "Vitlök", "qty": "2"}, {"name": "Vårlök", "qty": "2"}, {"name": "Banan", "qty": "6"},
                 {"name": "Vitlök", "mangd": 12, "enhet": "st"}]
        got = stock("%s.map(shownAs).map(s => [s.unit, s.rate])" % json.dumps(items))
        self.assertEqual(got, [["l", 1000], ["dl", 100], ["kg", 1000], ["st", 10], ["st", 6], ["st", 1], ["st", 1]])

    def test_a_count_on_a_safety_row_is_all_there_is_of_the_grocery(self):
        home = {"old": lot("Mjölk", 2, "l", 9), "new": lot("Mjölk", 1, "l", 1), "odd": lot("Mjölk", 1, "st", 1)}
        level = stock("levelOf(%s, 'Mjölk', 'ml')" % json.dumps(home))
        self.assertEqual((level["sum"], len(level["others"])), (3000, 1))  # the old carton counts here
        say = "countHome(%s, 'Mjölk', 'ml', %%d, %d, 'x')" % (json.dumps(home), NOW)
        fewer = stock(say % 1500)  # the oldest goes first, and what was old has now been looked at
        self.assertEqual((fewer["old"]["mangd"], fewer["old"]["ok"], fewer["odd"], "new" in fewer), (0.5, NOW, None, False))
        more = stock(say % 4000)
        self.assertEqual((more["x"]["mangd"], more["old"]["ok"]), (1, NOW))  # the difference comes in
        self.assertEqual(stock(say % 0), {"old": None, "new": None, "odd": None})

    def test_a_ticked_safety_line_comes_back_for_what_has_gone(self):
        milk = {"name": "Mjölk", "qty": "3", "weekly": True, "done": True, "lagd": {"sek": 40, "left": 0}}
        ask = "(a => a && [a.missing, a.i.qty, a.again])(ownAgain(%s, %s, %d))"

        def again(item, home):
            return stock(ask % (json.dumps(item), json.dumps(home), NOW))

        self.assertIsNone(again(milk, {"a": lot("Mjölk", 3, "l", 1)}))  # still there
        self.assertIsNone(again(milk, {"a": lot("Mjölk", 3, "l", 30)}))  # old, but not gone
        self.assertEqual(again(milk, {"a": lot("Mjölk", 1, "l", 1)}), [2000, "2000 ml", True])
        self.assertEqual(again(milk, {}), [3000, "3", True])
        self.assertIsNone(again(dict(milk, lagd={"sek": 20, "left": 2000}), {"a": lot("Mjölk", 1, "l", 1)}))  # left on purpose
        self.assertEqual(stock("ownAgain(%s, {}, %d, 2000).missing" % (json.dumps(milk), NOW)), 1000)  # left on a dishes' line
        self.assertIsNone(again(dict(milk, done=False), {}))  # not ticked: it is on the list anyway
        self.assertIsNone(again(dict(milk, skip=True), {}))
        self.assertIsNone(again(dict(milk, weekly=False), {}))  # a one-off was for this week only
        self.assertIsNone(again(milk, {"a": lot("Mjölk", "", "l", 1)}))  # cannot be counted

    def test_a_count_the_family_gives_uses_up_the_oldest_first(self):
        home = {"a": lot("Mjölk", 1, "l", 5), "b": lot("Mjölk", 1.5, "l", 1)}
        give = "setAmount(%s, 'Mjölk', 'ml', %d, %d, 'n')"
        self.assertEqual(stock(give % (json.dumps(home), 1000, NOW)), {"a": None, "b": lot("Mjölk", 1, "l", 1)})
        self.assertEqual(stock(give % (json.dumps(home), 4000, NOW)), {"n": lot("Mjölk", 1.5, "l", 0)})
        self.assertEqual(stock(give % (json.dumps(home), 2500, NOW)), {})


if __name__ == "__main__":
    unittest.main()
