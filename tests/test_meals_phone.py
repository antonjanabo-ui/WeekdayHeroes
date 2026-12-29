"""The family app's own rules (agents/meals/phone.html): allergy check, prices, lists, menus, history and photos, run with node."""
import base64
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


def budget(expression):
    """The value of an expression run on the page's price and budget rules."""
    before = ('const S = {typical: null}; const arr = v => Array.isArray(v) ? v : [], str = v => typeof v === "string" ? v : "", '
              'num = v => Number.isFinite(Number(v)) ? Number(v) : 0;')
    return run("%s\n%s\n%s\nconsole.log(JSON.stringify(%s))" % (before, block("price"), block("budget"), expression))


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
    def record(self, picks, recipes):
        plan = {"id": "p1", "people": 4, "meals": [{"id": "m0", "boxes": 3, "options": ["a", "b"]}, {"id": "m1", "boxes": 2, "options": ["c"]}]}
        return run("%s\nconsole.log(JSON.stringify(historyRecord(%s, %s, %s, new Date(\"2026-12-28T12:00:00Z\"))))"
                   % (block("history"), json.dumps(plan), json.dumps(recipes), json.dumps(picks)))

    def test_the_record_holds_the_picked_dishes_as_they_were(self):
        record = self.record({"m0": "b"}, {"b": {"namn": "Soppa", "steg": ["Koka."]}, "c": {"namn": "Gryta", "bild": "abc"}})
        self.assertEqual(record["people"], 4)
        self.assertEqual([(d["rid"], d["namn"], d["boxes"], d["bild"]) for d in record["dishes"]], [("b", "Soppa", 3, ""), ("c", "Gryta", 2, "abc")])

    def test_nothing_is_recorded_while_a_recipe_is_missing(self):
        self.assertIsNone(self.record({}, {"a": {"namn": "Soppa"}}))

    def test_a_dinner_written_for_another_family_size_keeps_it(self):
        plan = {"id": "p1", "people": 4, "meals": [{"id": "m0", "boxes": 3, "options": ["a"], "people": 5}, {"id": "m1", "boxes": 2, "options": ["c"]}]}
        recipes = {"a": {"namn": "Soppa"}, "c": {"namn": "Gryta"}}
        record = run("%s\nconsole.log(JSON.stringify(historyRecord(%s, %s, {}, new Date(0))))" % (block("history"), json.dumps(plan), json.dumps(recipes)))
        self.assertEqual([d.get("people") for d in record["dishes"]], [5, None])

    def test_week_numbers_follow_iso(self):
        dates = ["2026-12-28", "2027-01-03", "2027-01-04", "2026-01-01"]
        weeks = run("%s\nconsole.log(JSON.stringify(%s.map(d => isoWeek(new Date(d + \"T12:00:00\")))))" % (block("history"), json.dumps(dates)))
        self.assertEqual(weeks, [53, 53, 1, 1])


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

    def test_the_chosen_dish_is_kept_first_with_the_two_cheapest_others(self):
        six = "[9, 8, 7, 6, 5, 4]"
        self.assertEqual(budget("shortlist(%s, 7, n => n)" % six), [7, 4, 5])
        self.assertEqual(budget("shortlist([3, 9, 1], 3, n => n)"), [3, 9, 1])

    def test_a_menu_costs_whole_packs_of_what_is_not_at_home(self):
        pasta = {"vara": "Pasta", "mangd": 200, "enhet": "g"}
        cream = {"vara": "Grädde", "mangd": 300, "enhet": "ml", "hemma": True}
        unsure = {"vara": "Mjölk", "mangd": 500, "enhet": "ml", "hemma": True, "osaker": True}
        dishes = json.dumps([{"ingredienser": [pasta, cream]}, {"ingredienser": [pasta, unsure]}])
        prices = json.dumps({"pasta|g": {"pack": 500, "sek": 20}, "mjölk|ml": {"pack": 1000, "sek": 15}})
        self.assertEqual(budget("menuCost(%s, %s)" % (dishes, prices)), 20)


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

    def test_dishes_locked_in_the_last_three_weeks_are_not_suggested(self):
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
                 [{"mangd": 500}, {"v": 0, "need": 500}]]
        got = run("%s\nconsole.log(JSON.stringify(%s.map(([row, edit]) => withEdit(row, edit)).map(r => [r.mangd, r.edited])))" % (block("qty"), json.dumps(cases)))
        self.assertEqual(got, [[500, False], [900, True], [300, False], [0, True]])


if __name__ == "__main__":
    unittest.main()
