"""The meal planner's limits: which files it reads and writes, which sites it fetches. All data is made up."""

import json
import os
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from tools import meals_policy as policy  # noqa: E402

AGENT = "meal-planner"


class Files(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = self.tmp.name

    def tearDown(self):
        self.tmp.cleanup()

    def write(self, path, content="{}", tool="Write", agent=AGENT):
        return policy.check(tool, {"file_path": path, "content": content}, self.root, agent)

    def test_it_may_write_its_three_files(self):
        for name in policy.WRITABLE:
            content = "{}" if name.endswith(".json") else "2026-12-20 | ICA | Smör | 49 kr\n"
            self.assertIsNone(self.write("state/meals/" + name, content), name)
            self.assertIsNone(self.write(os.path.join(self.root, "state/meals", name), content), name)

    def test_the_recipes_may_be_written_a_few_at_a_time_in_numbered_files(self):
        for name in ("plan-recipes-1.json", "plan-recipes-7.json", "plan-recipes-12.json"):
            self.assertIsNone(self.write("state/meals/" + name), name)
        for name in ("plan-recipes-0.json", "plan-recipes-100.json", "plan-recipes-01.json", "plan-recipes-.json",
                     "plan-recipes-1.json.bak", "plan-recipes-1.txt", "recipes-1.json", "plan-recipes-a.json"):
            self.assertIsNotNone(self.write("state/meals/" + name), name)
        self.assertIsNotNone(self.write("state/meals/plan-recipes-1.json", "[1]"))  # still a JSON object
        self.assertIsNotNone(self.write("state/meals/sub/plan-recipes-1.json"))

    def test_nothing_else_may_be_written(self):
        for path in ("CLAUDE.md", ".claude/settings.json", "state/meals/shopping.json", "state/meals/request.json",
                     "state/meals/price_log.txt", "state/meals/recipe_images/x.jpg", "state/actions.yaml",
                     "digests/meals-2026-12-21.md", "tools/meals_policy.py", "state/meals/plan.json.bak",
                     "state/meals/sub/plan.json", "../outside.json", "state/meals/../../CLAUDE.md", ""):
            with self.subTest(path=path):
                self.assertIsNotNone(self.write(path), path)

    def test_a_link_cannot_lead_out_of_the_folder(self):
        outside = tempfile.TemporaryDirectory()
        try:
            os.makedirs(os.path.join(self.root, "state/meals"))
            os.symlink(os.path.join(outside.name, "plan.json"), os.path.join(self.root, "state/meals/plan.json"))
            self.assertIsNotNone(self.write("state/meals/plan.json"))
        finally:
            outside.cleanup()

    def test_only_whole_files_with_write(self):
        self.assertIsNotNone(self.write("state/meals/plan.json", tool="Edit"))
        self.assertIsNotNone(self.write("state/meals/plan.json", tool="NotebookEdit"))

    def test_the_json_files_must_hold_a_json_object(self):
        for content in ("", "not json", "[1, 2]", '"text"', "{"):
            with self.subTest(content=content):
                self.assertIsNotNone(self.write("state/meals/plan.json", content))
        self.assertIsNone(self.write("state/meals/reprice.json", json.dumps({"u1": {}})))

    def test_everyone_else_is_left_alone(self):
        for agent in (None, "inbox-assistant", "other"):
            self.assertIsNone(self.write("CLAUDE.md", agent=agent))
            self.assertIsNone(policy.check("WebFetch", {"url": "http://example.com"}, self.root, agent))


class Postcode(unittest.TestCase):
    """The household's postcode never leaves this computer in a search or a web address."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = self.tmp.name
        os.makedirs(os.path.join(self.root, "state/meals"))

    def tearDown(self):
        self.tmp.cleanup()

    def save(self, name, data):
        with open(os.path.join(self.root, "state/meals", name), "w", encoding="utf-8") as handle:
            json.dump(data, handle)

    def search(self, query, agent=AGENT):
        return policy.check("WebSearch", {"query": query}, self.root, agent)

    def fetch(self, url, agent=AGENT):
        return policy.check("WebFetch", {"url": url}, self.root, agent)

    def test_a_search_with_the_postcode_in_any_form_is_refused(self):
        self.save("request.json", {"postcode": "413 18"})
        for query in ("Willys butiker 413 18", "willys 41318", "ica nära 413-18 göteborg", "SE-413 18 kyckling",
                      "41318", "butik nära 413  18", "413+18 coop"):
            with self.subTest(query=query):
                self.assertIn("postcode", self.search(query))

    def test_other_searches_and_numbers_pass(self):
        self.save("request.json", {"postcode": "413 18"})
        for query in ("koket.se kyckling curry recept", "kycklingfilé 900 g 79 90", "pris 4131 85", "412 18 butik",
                      "4131 8", "bostad 1413 18", "lax 413 180"):
            with self.subTest(query=query):
                self.assertIsNone(self.search(query))

    def test_a_web_address_with_the_postcode_is_refused_however_it_is_written(self):
        self.save("request.json", {"postcode": "413 18"})
        for url in ("https://www.matpriskollen.se/butiker/x?postnummer=41318", "https://www.matpriskollen.se/butiker/41318",
                    "https://www.matpriskollen.se/butiker/x?zip=413%2018", "https://www.matpriskollen.se/x?q=413+18",
                    "https://www.matpriskollen.se/x?q=413%252018"):
            with self.subTest(url=url):
                self.assertIn("postcode", self.fetch(url))
        self.assertIsNone(self.fetch("https://www.matpriskollen.se/butiker/willys-hemma-goteborg-heden--2cdf5af4"))

    def test_the_saved_preferences_count_too_and_no_postcode_blocks_nothing(self):
        self.assertIsNone(self.search("Willys 41318"))
        self.save("preferences.json", {"postcode": "411 03"})
        self.assertIn("postcode", self.search("coop 411 03"))
        self.save("request.json", {"postcode": ""})
        self.assertIsNone(self.search("coop 413 18"))

    def test_a_broken_or_odd_request_file_blocks_nothing_by_mistake(self):
        for content in ("{not json", "[1]", '{"postcode": 41318}', '{"postcode": "12"}', '{"postcode": null}'):
            with open(os.path.join(self.root, "state/meals/request.json"), "w", encoding="utf-8") as handle:
                handle.write(content)
            self.assertIsNone(self.search("willys 413 18"), content)

    def test_everyone_else_may_search_for_anything(self):
        self.save("request.json", {"postcode": "413 18"})
        for agent in (None, "inbox-assistant"):
            self.assertIsNone(self.search("willys 413 18", agent))
            self.assertIsNone(self.fetch("https://example.com/?q=41318", agent))


class Fetching(unittest.TestCase):
    def fetch(self, url):
        return policy.check("WebFetch", {"url": url, "prompt": "price"}, ROOT, AGENT)

    def test_matpriskollen_and_the_favourite_recipe_sites_are_open(self):
        for url in ("https://matpriskollen.se/butiker/willys-hemma-goteborg-heden--2cdf5af4",
                    "https://www.matpriskollen.se/mataffarer/willys/goteborg", "https://matpriskollen.se/recept",
                    "https://matpriskollen.se/produkter/31befa68-e96b", "https://MATPRISKOLLEN.SE:443/x",
                    "https://www.ica.se/recept/x", "https://www.coop.se/recept/",
                    "https://alltommat.expressen.se/recept/x", "https://www.koket.se/x",
                    "https://zeinaskitchen.se/palak-paneer/", "https://www.landleyskok.se/x",
                    "https://svenskpotatis.se/x"):
            with self.subTest(url=url):
                self.assertIsNone(self.fetch(url))

    def test_matspar_and_the_store_sites_are_closed(self):
        for url in ("https://www.matspar.se/produkt/kycklingfile", "https://matspar.se/", "https://handla.willys.se/",
                    "https://www.willys.se/", "https://www.hemkop.se/", "https://www.lidl.se/",
                    "https://www.prisjakt.nu/"):
            with self.subTest(url=url):
                self.assertIsNotNone(self.fetch(url), url)

    def test_everything_else_is_closed(self):
        for url in ("http://www.matpriskollen.se/", "https://example.com/", "https://matpriskollen.se.evil.example/",
                    "https://evilmatpriskollen.se/", "https://expressen.se/", "https://user:pw@matpriskollen.se/",
                    "https://matpriskollen.se:8443/", "https://matpriskollen.se@evil.example/",
                    "https://matpriskollen.se\\@evil.example/", "ftp://matpriskollen.se/", "file:///etc/passwd",
                    "matpriskollen.se", "", "https://"):
            with self.subTest(url=url):
                self.assertIsNotNone(self.fetch(url), url)

    def test_the_parts_of_matpriskollen_its_robots_file_closes_stay_closed(self):
        for path in ("/sok?q=lax", "/SOK", "/sok/", "//sok", "/%73ok", "/%2573ok", "/a/../sok", "/./sok", "/api",
                     "/api/products", "/deal/12", "/minainkop", "/inkopslistor", "/bevakningar", "/login",
                     "/create-account?returnTo=/", "/konto", "/auth/x", "/favorites", "/sharedlist/1",
                     "/family-invite", "/test-startsida", "/aktuellt-api", "/.%2e/sok"):
            with self.subTest(path=path):
                reason = self.fetch("https://matpriskollen.se" + path)
                self.assertIsNotNone(reason, path)
                self.assertIn("robots", reason)

    def test_its_store_recipe_and_product_pages_are_open(self):
        for path in ("/butiker/willys-hemma-goteborg-heden--2cdf5af4-d5bf-444e-b897-8eb624e9dd08",
                     "/butiker/coop-goteborg-andra-langgatan--c1636424", "/mataffarer/ica/goteborg",
                     "/mataffarer/hemkop/goteborg/", "/recept", "/recept/fiskgryta", "/produkter/31befa68",
                     "/aktuellt/2026/12/julmat"):
            with self.subTest(path=path):
                self.assertIsNone(self.fetch("https://www.matpriskollen.se" + path), path)

    def test_the_pages_that_show_its_default_area_are_closed(self):
        # Without a chosen area Matpriskollen shows stores in Falkenberg: those prices are not the household's.
        for path in ("/", "", "/erbjudanden", "/erbjudanden/fisk", "/kategorier", "/kategorier/kott", "/mataffarer",
                     "/mataffarer/ica", "/mataffarer/ica/", "/MATAFFARER/Willys", "/%65rbjudanden", "/a/../erbjudanden",
                     "//kategorier/fisk-skaldjur", "/./erbjudanden?vecka=52"):
            with self.subTest(path=path):
                reason = self.fetch("https://matpriskollen.se" + path)
                self.assertIsNotNone(reason, path)
                self.assertIn("default area", reason)

    def test_the_recipe_sites_follow_the_readme(self):
        with tempfile.TemporaryDirectory() as project:
            os.makedirs(os.path.join(project, "agents/meals"))
            with open(os.path.join(project, policy.README), "w", encoding="utf-8") as handle:
                handle.write("1. Soup — https://soups.example/a (note)\n")
            self.assertIsNone(policy.check("WebFetch", {"url": "https://www.soups.example/b"}, project, AGENT))
            self.assertIsNotNone(policy.check("WebFetch", {"url": "https://zeinaskitchen.se/"}, project, AGENT))
            self.assertIsNone(policy.check("WebFetch", {"url": "https://matpriskollen.se/butiker/x"}, project, AGENT))
            self.assertIsNotNone(policy.check("WebFetch", {"url": "https://matspar.se/"}, project, AGENT))

    def test_other_tools_are_not_this_guards_business(self):
        for tool in ("WebSearch", "Bash"):
            self.assertIsNone(policy.check(tool, {}, ROOT, AGENT))


class Reading(unittest.TestCase):
    """What the unattended planner may read: its own files, the data of the meal planner and the project's notes."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = os.path.realpath(self.tmp.name)  # temporary folders are reached through a link on a Mac

    def tearDown(self):
        self.tmp.cleanup()

    def read(self, path, agent=AGENT):
        return policy.check("Read", {"file_path": path}, self.root, agent)

    def test_it_reads_the_meal_planners_files_and_the_projects_notes(self):
        for path in ("agents/meals/README.md", "agents/meals/plan.py", "state/meals/request.json",
                     "state/meals/liked.json", "state/meals/price_log.txt", "state/meals/store_cache/hemkop-x.json",
                     "state/meals/plan-recipes-1.json", "CLAUDE.md", "README.md", ".claude/agents/meal-planner.md"):
            self.assertIsNone(self.read(path), path)
            self.assertIsNone(self.read(os.path.join(self.root, path)), path)

    def test_it_reads_nothing_else(self):
        for path in ("state/subscriptions.yaml", "state/actions.yaml", "approvals/draft.md", "digests/inbox.md", ".env",
                     ".claude/settings.json", "tools/mail_policy.py", "agents/inbox/RULES.md", "state/meals",
                     "agents/meals", "state/meals/../actions.yaml", "../outside.txt", "/etc/hosts", "~/.ssh/id_rsa", ""):
            with self.subTest(path=path):
                self.assertIn("only reads", self.read(path) or "")

    def test_the_recipes_saved_to_try_are_not_part_of_its_recipes(self):
        for path in ("state/meals/to_try.json", "state/meals/TO_TRY.JSON", os.path.join(self.root, "state/meals/to_try.json")):
            self.assertIsNotNone(self.read(path), path)

    def test_a_link_cannot_lead_out_of_those_folders(self):
        os.makedirs(os.path.join(self.root, "state/meals"))
        with open(os.path.join(self.root, "state/actions.yaml"), "w") as handle:
            handle.write("made up")
        os.symlink(os.path.join(self.root, "state/actions.yaml"), os.path.join(self.root, "state/meals/note.json"))
        self.assertIsNotNone(self.read("state/meals/note.json"))
        os.symlink(os.path.join(self.root, "state/meals/to_try.json"), os.path.join(self.root, "state/meals/plan.json"))
        self.assertIsNotNone(self.read("state/meals/plan.json"))

    def test_everyone_else_reads_freely(self):
        for agent in (None, "inbox-assistant", "other"):
            self.assertIsNone(self.read("state/actions.yaml", agent=agent))


if __name__ == "__main__":
    unittest.main()
