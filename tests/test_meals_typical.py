"""The rough prices for groceries you add by hand (agents/meals/typical.py). All data is made up."""

import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from agents.meals import plan as plan_module  # noqa: E402
from agents.meals import prices, typical  # noqa: E402


def sek(name, qty="", aisle=None):
    return typical.estimate(name, qty, aisle)["sek"]


class TheList(unittest.TestCase):
    def test_the_list_is_read_and_is_sensible(self):
        self.assertGreater(len(typical.ROWS), 100)
        for alternatives, unit, price, usual, extra in typical.ROWS:
            with self.subTest(names=alternatives[0]):
                self.assertIn(unit, typical.UNITS)
                self.assertTrue(1 <= price <= 500 and usual > 0 and (extra is None or extra > 0))

    def test_no_two_rows_have_the_same_name(self):
        seen = {}
        for number, row in enumerate(typical.ROWS):
            for alternative in row[0]:
                self.assertEqual(seen.setdefault(tuple(alternative), number), number,
                                 "%s is in two rows" % " ".join(alternative))

    def test_every_name_in_the_list_finds_its_own_row(self):
        for line in typical.TABLE.splitlines():
            if not line.strip() or line.strip().startswith("#"):
                continue
            names, unit = [part.strip() for part in line.split("|")[:2]]
            for name in names.split(","):
                found = typical.find(name.strip())
                self.assertIsNotNone(found, name)
                self.assertEqual(found[1], unit, name)

    def test_a_broken_line_is_refused_not_ignored(self):
        for line in ("mjölk | gallon | 16 | 1", "mjölk | l | abc | 1", " | l | 16 | 1", "mjölk | l | 16"):
            with self.subTest(line=line):
                with self.assertRaises(ValueError):
                    typical.parse(line)

    def test_the_aisles_of_the_flat_guess_are_the_plans_aisles(self):
        self.assertTrue(set(typical.GENERIC) <= set(plan_module.AISLES))


class FindingTheRow(unittest.TestCase):
    def test_the_most_specific_name_wins(self):
        for name, unit, price in (("Rökt lax", "kg", 330), ("Laxfilé", "kg", 230), ("Kycklingfärs", "kg", 105),
                                  ("Kycklinglår", "kg", 79), ("Kycklingfilé", "kg", 119), ("Äggplanta", "kg", 48),
                                  ("Äggnudlar", "pk", 25), ("Ägg", "st", 3.6), ("Tomatsås", "st", 20),
                                  ("Krossade tomater", "st", 12), ("Tomater", "kg", 45), ("Pastasås", "st", 25),
                                  ("Grekisk yoghurt", "kg", 45), ("Yoghurt", "kg", 32), ("Frysta spenat", "kg", 55)):
            with self.subTest(name=name):
                row = typical.find(name)
                self.assertEqual((row[1], row[2]), (unit, price))

    def test_plurals_compounds_and_english_names_are_found(self):
        for name in ("Bananer", "Äpplen", "Morötter", "Körsbärstomater", "Klyftpotatis", "Tunnbröd", "Havremjöl",
                     "chicken breast", "Eko kycklingfilé", "Laktosfri mjölk", "Gul lök", "Frysta ärtor"):
            with self.subTest(name=name):
                self.assertIsNotNone(typical.find(name))

    def test_onion_compounds_are_onions_and_oyster_sauce_is_not_cheese(self):
        self.assertEqual(typical.find("Gullök")[2], 15)
        self.assertEqual(typical.find("Rödlök")[2], 28)
        self.assertIsNone(typical.find("Ostronsås"))

    def test_unknown_things_are_not_found(self):
        for name in ("Zzyzx", "", "%%%", "123", "Spökkaka"):
            with self.subTest(name=name):
                self.assertIsNone(typical.find(name))


class Amounts(unittest.TestCase):
    def test_kilograms_litres_and_their_parts(self):
        self.assertEqual(sek("Mjölk", "1 l"), 16)
        self.assertEqual(sek("Mjölk", "2 dl"), 3)
        self.assertEqual(sek("Mjölk", "1,5 liter"), 24)
        self.assertEqual(sek("Smör", "250 g"), 35)
        self.assertEqual(sek("Potatis", "½ kg"), 9)
        self.assertEqual(sek("Potatis", "1½ kg"), 27)
        self.assertEqual(sek("Potatis", "~2 kg"), 36)
        self.assertEqual(sek("Pasta", "2 x 500 g"), 32)

    def test_pieces_become_weight_for_things_sold_by_the_kilo(self):
        self.assertEqual(sek("Bananer", "6 st"), 21)
        self.assertEqual(sek("Tomater", "4 st"), 18)
        self.assertEqual(sek("Lök", "2 st"), 5)

    def test_weight_becomes_pieces_for_things_sold_by_the_piece(self):
        self.assertEqual(sek("Kikärtor", "800 g"), 30)
        self.assertEqual(sek("Mozzarella", "250 g"), 32)
        self.assertEqual(sek("Kokosmjölk", "400 ml"), 20)

    def test_pack_words_mean_one_pack_each(self):
        self.assertEqual(sek("Pasta", "2 förp"), 32)
        self.assertEqual(sek("Kikärtor", "2 burkar"), 30)
        self.assertEqual(sek("Ägg", "1 förp"), 43)
        self.assertEqual(sek("Spenat", "1 påse"), 28)

    def test_a_count_of_things_that_come_in_packs_is_rounded_up_to_whole_packs(self):
        self.assertEqual(sek("Tortillas", "8 st"), 30)
        self.assertEqual(sek("Tortillas", "3 st"), 30)
        self.assertEqual(sek("Tortillas", "9 st"), 60)
        self.assertEqual(sek("Buljongtärningar", "2 st"), 22)
        self.assertEqual(sek("Bröd", "2 st"), 70)

    def test_no_amount_means_the_usual_pack_and_says_so(self):
        found = typical.estimate("Ägg")
        self.assertEqual(found["sek"], 43)
        self.assertIn("assuming 12 st", found["note"])
        self.assertIn("assuming 1 l", typical.estimate("Mjölk")["note"])
        self.assertIn("assuming 5 dl", typical.estimate("Olivolja")["note"])
        self.assertIn("assuming 500 g", typical.estimate("Lax", "lite")["note"])
        self.assertEqual(sek("Tortillas"), 30)
        self.assertEqual(sek("Blöjor"), 170)

    def test_an_amount_that_is_not_understood_means_the_usual_pack(self):
        for qty in ("lite", "1 opened bag", "0", "-3", "många"):
            with self.subTest(qty=qty):
                self.assertEqual(sek("Mjölk", qty), 16)

    def test_an_amount_typed_into_the_name_is_read(self):
        self.assertEqual(typical.split_amount("Mjölk 2 l"), ("Mjölk", "2 l"))
        self.assertEqual(typical.split_amount("2 l mjölk"), ("mjölk", "2 l"))
        self.assertEqual(typical.split_amount("Crème fraîche 2 dl"), ("Crème fraîche", "2 dl"))
        self.assertEqual(typical.split_amount("Ägg 6"), ("Ägg", "6"))
        self.assertEqual(typical.split_amount("Mjölk 3%"), ("Mjölk 3%", ""))
        self.assertEqual(typical.split_amount("500 g"), ("500 g", ""))
        self.assertEqual(typical.split_amount("Mjölk", "1 l"), ("Mjölk", "1 l"))  # an amount already given wins
        self.assertEqual(sek("Mjölk 2 l"), 32)
        self.assertEqual(sek("500 g pasta"), 16)


class TheGuess(unittest.TestCase):
    def test_a_flat_guess_by_aisle_when_nothing_fits(self):
        found = typical.estimate("Zzyzx", "", "Frukt & grönt")
        self.assertEqual((found["sek"], found["source"]), (30, "guess"))
        self.assertIn("guess", found["note"])
        self.assertEqual(sek("Zzyzx", "", "Fisk & skaldjur"), 90)
        self.assertEqual(sek("Zzyzx", "", "Övrigt"), typical.GENERIC_OTHER)
        self.assertEqual(sek("Zzyzx", "", None), typical.GENERIC_OTHER)
        self.assertEqual(sek("Zzyzx", "", "An aisle nobody knows"), typical.GENERIC_OTHER)

    def test_a_row_of_the_list_is_not_called_a_guess(self):
        found = typical.estimate("Mjölk", "1 l")
        self.assertEqual(found["source"], "typical")
        self.assertIn("typical price", found["note"])

    def test_odd_input_never_fails_and_stays_within_what_the_list_accepts(self):
        names = ["", " ", None, "x" * 500, "%%%", "ÅÄÖ", "1e5 kg", "Mjölk\n2 l", "Mjölk 99999999999999999999 l"]
        amounts = ["", None, "1e5", "1000 kg", "99999999999999999999 kg", "0,0 l", "½", "x 5", "2 x", "1/2 kg", "1 ½ l"]
        for name in names:
            for qty in amounts:
                found = typical.estimate(name, qty, "Övrigt")
                self.assertTrue(1 <= found["sek"] <= typical.LIMIT, (name, qty, found))
                self.assertIn(found["source"], ("typical", "guess"))

    def test_the_price_never_goes_over_what_the_shopping_list_accepts(self):
        self.assertEqual(sek("Mjölk", "1000 kg"), typical.LIMIT)

    def test_the_price_log_reader_and_this_list_agree_on_units(self):
        self.assertEqual(prices.parse_qty("2 dl"), (200, "volume"))
        self.assertEqual(typical.read_amount("2 dl"), (0.2, "l"))
        self.assertEqual(typical.read_amount("400 g"), (0.4, "kg"))
        self.assertEqual(typical.read_amount("3 st"), (3, "piece"))
        self.assertEqual(typical.read_amount("1 burk"), (1, "pack"))


if __name__ == "__main__":
    unittest.main()
