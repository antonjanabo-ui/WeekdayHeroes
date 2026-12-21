"""Recipe photos: careful fetching, finding the picture and the cache. No network: all replies are made up."""

import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from datetime import date

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from agents.meals import recipes  # noqa: E402
from tests import fixtures_meals as fx  # noqa: E402


def png(width=800, height=600):
    return (b"\x89PNG\r\n\x1a\n" + (13).to_bytes(4, "big") + b"IHDR" + width.to_bytes(4, "big")
            + height.to_bytes(4, "big") + b"\x08\x02\x00\x00\x00" + b"\0" * 20)


def jpeg(width=800, height=600):
    app0 = b"\xff\xe0" + (16).to_bytes(2, "big") + b"JFIF\0\x01\x01\x00\x00\x01\x00\x01\x00\x00"
    frame = (b"\xff\xc0" + (17).to_bytes(2, "big") + b"\x08" + height.to_bytes(2, "big") + width.to_bytes(2, "big")
             + b"\x03\x01\x22\x00\x02\x11\x01\x03\x11\x01")
    return b"\xff\xd8" + app0 + frame + b"\xff\xd9"


def webp(width=800, height=600):
    return (b"RIFF" + (30).to_bytes(4, "little") + b"WEBP" + b"VP8X" + (10).to_bytes(4, "little") + b"\x00\x00\x00\x00"
            + (width - 1).to_bytes(3, "little") + (height - 1).to_bytes(3, "little"))


def addresses(*names):
    return lambda host, port, type=None: [(2, 1, 6, "", (name, port)) for name in names]


PUBLIC = addresses("93.184.216.34")


class Addresses(unittest.TestCase):
    def test_only_https_addresses_with_a_name_are_fetched(self):
        self.assertEqual(recipes.host_of("https://www.Koket.se/x"), "www.koket.se")
        for url in ("http://www.koket.se/x", "ftp://koket.se/", "https://user@koket.se/", "https://koket.se:8443/",
                    "https://127.0.0.1/", "https://[::1]/", "https://localhost/", "https://10.0.0.1/x", "", "koket.se",
                    "https://", "javascript:alert(1)"):
            with self.subTest(url=url):
                with self.assertRaises(recipes.Refused):
                    recipes.host_of(url)

    def test_an_address_must_be_public(self):
        self.assertEqual(recipes.public_addresses("koket.se", PUBLIC), ["93.184.216.34"])
        for bad in ("127.0.0.1", "10.1.2.3", "192.168.0.5", "172.16.0.1", "169.254.169.254", "100.64.0.1", "0.0.0.0",
                    "::1", "fe80::1", "fc00::1", "::ffff:127.0.0.1", "::ffff:10.0.0.1", "224.0.0.1"):
            with self.subTest(address=bad):
                with self.assertRaises(recipes.Refused):
                    recipes.public_addresses("sneaky.example", addresses(bad))

    def test_one_private_address_among_public_ones_is_enough_to_refuse(self):
        with self.assertRaises(recipes.Refused):
            recipes.public_addresses("sneaky.example", addresses("93.184.216.34", "127.0.0.1"))

    def test_a_name_that_does_not_resolve_is_refused(self):
        def nothing(host, port, type=None):
            raise OSError("no such host")
        with self.assertRaises(recipes.Refused):
            recipes.public_addresses("nowhere.example", nothing)
        with self.assertRaises(recipes.Refused):
            recipes.public_addresses("empty.example", addresses())
        with self.assertRaises(recipes.Refused):
            recipes.public_addresses("odd.example", addresses("not-an-address"))


class Network:
    """A made-up internet: replies by host and path, and a record of what was asked."""

    def __init__(self, **pages):
        self.pages, self.asked, self.connections = pages, [], []

    def connect(self, host, addrs, timeout):
        self.connections.append((host, addrs))
        return Connection(self, host)


class Reply:
    def __init__(self, status=200, body=b"", **headers):
        self.status, self.body, self.headers = status, body, {key.lower().replace("_", "-"): value for key, value in headers.items()}

    def getheader(self, name, default=None):
        return self.headers.get(name.lower(), default)

    def read(self, count=-1):
        chunk, self.body = self.body[:count], self.body[count:]
        return chunk


class Connection:
    def __init__(self, net, host):
        self.net, self.host = net, host

    def request(self, method, path, headers=None):
        self.net.asked.append((method, self.host + path, headers))
        self.path = path

    def getresponse(self):
        found = self.net.pages.get(self.host + self.path)
        if isinstance(found, Exception):
            raise found
        return found or Reply(404)

    def close(self):
        pass


class Fetching(unittest.TestCase):
    def get(self, net, url, accept="text/html", limit=1000, rules=None, truncate=False):
        return recipes.fetch(url, accept, limit, rules, truncate, resolve=PUBLIC, connect=net.connect)

    def test_a_page_comes_back_with_its_type_and_the_polite_headers(self):
        net = Network(**{"www.koket.se/x?a=1": Reply(200, b"<html>", Content_Type="text/html; charset=utf-8")})
        body, kind, final = self.get(net, "https://www.koket.se/x?a=1")
        self.assertEqual((body, kind, final), (b"<html>", "text/html", "https://www.koket.se/x?a=1"))
        method, where, headers = net.asked[0]
        self.assertEqual((method, where), ("GET", "www.koket.se/x?a=1"))
        self.assertEqual(headers["Accept-Encoding"], "identity")
        self.assertIn("HouseholdMealPlanner", headers["User-Agent"])
        self.assertNotIn("Cookie", headers)
        self.assertEqual(net.connections, [("www.koket.se", ["93.184.216.34"])])

    def test_letters_outside_ascii_and_spaces_are_encoded_in_the_request(self):
        net = Network(**{"www.koket.se/gr%C3%B6nsaker/lax%20med%20ris?x=%C3%A5&y=a%20b": Reply(200, b"ok", Content_Type="text/html")})
        self.assertEqual(self.get(net, "https://www.koket.se/grönsaker/lax med ris?x=å&y=a%20b")[0], b"ok")
        self.assertEqual(net.asked[0][1], "www.koket.se/gr%C3%B6nsaker/lax%20med%20ris?x=%C3%A5&y=a%20b")

    def test_it_connects_to_the_address_it_checked(self):
        net = Network(**{"koket.se/": Reply(200, b"x")})
        self.get(net, "https://koket.se/")
        self.assertEqual(net.connections[0][1], ["93.184.216.34"])

    def test_a_private_address_is_never_connected_to(self):
        net = Network(**{"sneaky.example/": Reply(200, b"secret")})
        with self.assertRaises(recipes.Refused):
            recipes.fetch("https://sneaky.example/", "text/html", 1000, resolve=addresses("127.0.0.1"), connect=net.connect)
        self.assertEqual(net.connections, [])

    def test_redirects_are_followed_a_few_times_and_each_one_is_checked(self):
        net = Network(**{"koket.se/a": Reply(301, b"", Location="/b"), "koket.se/b": Reply(302, b"", Location="https://img.example/c.jpg"),
                         "img.example/c.jpg": Reply(200, b"pic", Content_Type="image/jpeg")})
        self.assertEqual(self.get(net, "https://koket.se/a")[2], "https://img.example/c.jpg")
        loop = Network(**{"koket.se/a": Reply(302, b"", Location="/a")})
        with self.assertRaisesRegex(recipes.Refused, "redirects"):
            self.get(loop, "https://koket.se/a")

    def test_a_redirect_to_plain_http_or_a_private_name_is_refused(self):
        down = Network(**{"koket.se/a": Reply(302, b"", Location="http://koket.se/b")})
        with self.assertRaises(recipes.Refused):
            self.get(down, "https://koket.se/a")
        inward = Network(**{"koket.se/a": Reply(302, b"", Location="https://127.0.0.1/admin")})
        with self.assertRaises(recipes.Refused):
            self.get(inward, "https://koket.se/a")
        self.assertEqual(len(inward.connections), 1)

    def test_the_page_rules_apply_to_every_hop(self):
        rules = lambda url: "not allowed" if "evil" in url else None  # noqa: E731
        net = Network(**{"koket.se/a": Reply(302, b"", Location="https://evil.example/b")})
        with self.assertRaisesRegex(recipes.Refused, "not allowed"):
            self.get(net, "https://koket.se/a", rules=rules)
        self.assertEqual(len(net.connections), 1)

    def test_a_blocking_site_is_reported_in_words(self):
        for status, words in ((403, "blocks automated readers"), (429, "blocks automated readers"), (404, "answered 404")):
            net = Network(**{"www.ica.se/x": Reply(status)})
            with self.assertRaisesRegex(recipes.Refused, words):
                self.get(net, "https://www.ica.se/x")

    def test_large_replies_are_refused_or_cut_off(self):
        net = Network(**{"koket.se/big": Reply(200, b"x" * 5000)})
        with self.assertRaisesRegex(recipes.Refused, "too large"):
            self.get(net, "https://koket.se/big", limit=1000)
        net = Network(**{"koket.se/big": Reply(200, b"x" * 5000)})
        self.assertEqual(len(self.get(net, "https://koket.se/big", limit=1000, truncate=True)[0]), 1000)

    def test_a_compressed_or_broken_reply_is_refused(self):
        net = Network(**{"koket.se/z": Reply(200, b"x", Content_Encoding="gzip")})
        with self.assertRaisesRegex(recipes.Refused, "compressed"):
            self.get(net, "https://koket.se/z")
        net = Network(**{"koket.se/e": ConnectionResetError("reset")})
        with self.assertRaisesRegex(recipes.Refused, "could not be read"):
            self.get(net, "https://koket.se/e")


class Finding(unittest.TestCase):
    PAGE = """<html><head>
      <meta property="og:image" content="https://img.example/dish.jpg?w=1200&amp;h=630">
      <meta name="twitter:image" content="/images/twitter.jpg">
      <script type="application/ld+json">{"@context":"https://schema.org","@graph":[
        {"@type":"WebSite","image":"https://img.example/site.jpg"},
        {"@type":"Recipe","name":"Dhal","image":["https://img.example/recipe-1.jpg","https://img.example/recipe-2.jpg","https://img.example/recipe-3.jpg"]}]}</script>
      </head><body><img src="/uploads/palak-paneer.jpg" alt=""><img data-src="/uploads/banner.png">
      <img srcset="/uploads/dhal-big.jpg 1500w, /uploads/dhal-small.jpg 500w"></body></html>"""

    def test_the_photo_is_found_in_the_order_the_pages_are_most_likely_to_be_right(self):
        found = recipes.candidates(self.PAGE, "https://www.koket.se/dhal", "Indian lentil dhal")
        self.assertEqual(found[0], "https://img.example/dish.jpg?w=1200&h=630")
        self.assertEqual(found[1:3], ["https://img.example/recipe-1.jpg", "https://img.example/recipe-2.jpg"])
        self.assertEqual(found[3], "https://www.koket.se/images/twitter.jpg")
        self.assertEqual(found[4], "https://www.koket.se/uploads/dhal-big.jpg")  # named like the dish
        self.assertNotIn("https://img.example/recipe-3.jpg", found)
        self.assertNotIn("https://www.koket.se/uploads/banner.png", found)

    def test_a_picture_named_like_the_dish_is_used_when_the_page_says_nothing_else(self):
        page = '<img src="/wp/palak-paneer.jpg"><img src="/wp/other.jpg">'
        self.assertEqual(recipes.candidates(page, "https://zeinaskitchen.se/p/", "Palak paneer"),
                         ["https://zeinaskitchen.se/wp/palak-paneer.jpg"])
        self.assertEqual(recipes.candidates(page, "https://zeinaskitchen.se/p/", "Soup"), [])

    def test_a_picture_list_may_hold_addresses_with_commas(self):
        page = '<img srcset="/c/w_1200,h_630,c_fill/dhal.jpg 1200w, /c/w_600/dhal.jpg 600w">'
        self.assertEqual(recipes.candidates(page, "https://x.example/r", "Indian lentil dhal"),
                         ["https://x.example/c/w_1200,h_630,c_fill/dhal.jpg"])

    def test_logos_placeholders_and_plain_http_pictures_are_left_out(self):
        page = ('<meta property="og:image" content="https://x.example/logo.png">'
                '<meta name="twitter:image" content="http://x.example/dish.jpg">'
                '<meta property="og:image:url" content="https://x.example/assets/icons/star.png">'
                '<meta name="twitter:image:src" content="https://x.example/dish.jpg">')
        self.assertEqual(recipes.candidates(page, "https://x.example/r"), ["https://x.example/dish.jpg"])

    def test_the_sites_own_default_picture_is_skipped(self):
        page = '<meta property="og:image" content="https://x.example/default.jpg"><meta name="twitter:image" content="https://x.example/dish.jpg">'
        self.assertEqual(recipes.candidates(page, "https://x.example/r", skip=("https://x.example/default.jpg",)),
                         ["https://x.example/dish.jpg"])

    def test_absurdly_nested_data_never_stops_the_search(self):
        page = ('<meta property="og:image" content="https://x.example/a.jpg"><script type="application/ld+json">'
                + "[" * 990 + "]" * 990 + "</script>")
        self.assertEqual(recipes.candidates(page, "https://x.example/r"), ["https://x.example/a.jpg"])

    def test_broken_markup_and_json_never_stop_the_search(self):
        page = '<meta property="og:image" content="https://x.example/a.jpg"><script type="application/ld+json">{oops</script><img src='
        self.assertEqual(recipes.candidates(page, "https://x.example/r"), ["https://x.example/a.jpg"])
        self.assertEqual(recipes.candidates("", "https://x.example/r"), [])
        self.assertEqual(recipes.candidates("<<<>>>&&&", "https://x.example/r"), [])

    def test_schema_images_may_be_text_objects_or_lists(self):
        for image in ("https://x.example/a.jpg", {"@type": "ImageObject", "url": "https://x.example/a.jpg"},
                      [{"url": "https://x.example/a.jpg"}], ["https://x.example/a.jpg"]):
            data = {"@type": ["Thing", "Recipe"], "image": image}
            self.assertEqual(recipes.recipe_images(data), ["https://x.example/a.jpg"], image)
        self.assertEqual(recipes.recipe_images([{"@type": "Article", "image": "https://x.example/n.jpg"}]), [])


class Pictures(unittest.TestCase):
    def test_the_kind_comes_from_the_bytes_not_from_what_the_sender_says(self):
        self.assertEqual((recipes.sniff(jpeg()), recipes.sniff(png()), recipes.sniff(webp())), ("jpg", "png", "webp"))
        for data in (b"<svg xmlns='http://www.w3.org/2000/svg'><script>alert(1)</script></svg>", b"<!DOCTYPE html>",
                     b"GIF89a....", b"", b"MZ\x90\x00", b"RIFF....WAVE"):
            self.assertIsNone(recipes.sniff(data), data)

    def test_the_size_is_read_from_the_header(self):
        self.assertEqual(recipes.dimensions(jpeg(1200, 630), "jpg"), (1200, 630))
        self.assertEqual(recipes.dimensions(png(640, 480), "png"), (640, 480))
        self.assertEqual(recipes.dimensions(webp(1024, 768), "webp"), (1024, 768))
        self.assertIsNone(recipes.dimensions(b"\xff\xd8\xff\xd9", "jpg"))
        self.assertIsNone(recipes.dimensions(b"RIFF....WEBPJUNKxxxxxxxxxxxxxxxxxxxxxxxxxxxx", "webp"))

    def test_icons_and_tiny_pictures_are_not_photos(self):
        self.assertIsNone(recipes.check_picture(jpeg(1200, 630), "jpg"))
        self.assertIn("icon", recipes.check_picture(png(64, 64), "png"))
        self.assertIn("icon", recipes.check_picture(jpeg(1200, 100), "jpg"))
        self.assertIn("not a JPEG", recipes.check_picture(b"<html>", None))
        self.assertIn("too small", recipes.check_picture(b"\xff\xd8\xff\xe0made-up", "jpg"))
        self.assertIsNone(recipes.check_picture(b"\xff\xd8\xff\xe0" + b"x" * 9000, "jpg"))  # size unknown but plausible


class Cache(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.project = self.tmp.name
        os.makedirs(os.path.join(self.project, "agents/meals"))
        shutil.copy(os.path.join(ROOT, "agents/meals/README.md"), os.path.join(self.project, "agents/meals/README.md"))
        self.log = []

    def tearDown(self):
        self.tmp.cleanup()

    def web(self, pages):
        """A made-up get(): pages maps an address to (bytes, type) or an error text; every address is logged."""
        self.calls = []

        def get(url, accept, limit, rules=None, truncate=False):
            self.calls.append(url)
            reason = rules(url) if rules else None
            if reason:
                raise recipes.Refused(reason)
            found = pages.get(url)
            if isinstance(found, Exception):
                raise found
            if found is None:
                raise recipes.Refused("%s answered 404" % url)
            if isinstance(found, str):
                raise recipes.Refused(found)
            return found[0], found[1], url
        return get

    def run_all(self, plan, pages, today=date(2026, 12, 20)):
        return recipes.fetch_all(self.project, plan, today, self.web(pages), self.log.append)

    def test_each_recipe_gets_the_photo_of_its_page(self):
        pages = {"https://www.koket.se/dhal-med-spenat": (b'<meta property="og:image" content="https://img.koket.se/dhal.jpg">', "text/html"),
                 "https://www.koket.se/": (b'<meta property="og:image" content="https://img.koket.se/logo.jpg">', "text/html"),
                 "https://img.koket.se/dhal.jpg": (jpeg(), "image/jpeg"),
                 "https://www.koket.se/lax-i-kramig-citronsas-med-rakor-och-pressad-potatis": (b'<meta property="og:image" content="https://img.koket.se/lax.png">', "text/html"),
                 "https://img.koket.se/lax.png": (png(1200, 630), "image/png")}
        found = self.run_all(fx.plan(), pages)
        key1 = recipes.key_of("https://www.koket.se/dhal-med-spenat")
        self.assertEqual(found["r1"], key1 + ".jpg")
        self.assertEqual(found["r2"], recipes.key_of("https://www.koket.se/lax-i-kramig-citronsas-med-rakor-och-pressad-potatis") + ".png")
        self.assertEqual(found["r3"], None)  # the zeinaskitchen page is not in this made-up web
        with open(os.path.join(self.project, recipes.IMAGES, key1 + ".jpg"), "rb") as handle:
            self.assertEqual(handle.read(), jpeg())
        index = recipes.read_index(self.project)
        self.assertEqual(index[key1]["credit"], "koket.se")
        self.assertEqual(index[key1]["image"], "https://img.koket.se/dhal.jpg")
        self.assertEqual(index[key1]["fetched"], "2026-12-20")
        self.assertIn("r1 | www.koket.se | photo saved", self.log)

    def test_the_page_the_photo_comes_from_is_photo_from_before_source_url(self):
        recipe = {"id": "r1", "name": "Dhal", "source_url": "https://www.ica.se/recept/x", "photo_from": "https://www.koket.se/dhal"}
        self.assertEqual(recipes.photo_page(recipe), "https://www.koket.se/dhal")
        recipe["photo_from"] = None
        self.assertEqual(recipes.photo_page(recipe), "https://www.ica.se/recept/x")
        self.assertIsNone(recipes.photo_page({"photo_from": "http://x.example", "source_url": None}))
        self.assertIsNone(recipes.photo_page("nonsense"))

    def test_a_blocked_page_leaves_a_note_and_is_tried_again_next_time(self):
        plan = fx.plan()
        plan["recipes"] = [dict(plan["recipes"][0], photo_from="https://www.coop.se/recept/x")]
        self.run_all(plan, {"https://www.coop.se/recept/x": "www.coop.se answered 403 (it blocks automated readers)"})
        self.assertIn("403", recipes.images_for_plan(self.project, plan)["r1"]["note"])
        self.assertIsNone(recipes.images_for_plan(self.project, plan)["r1"]["file"])
        before = len(self.calls)
        self.run_all(plan, {"https://www.coop.se/recept/x": (b'<meta property="og:image" content="https://img.example/a.jpg">', "text/html"),
                            "https://www.coop.se/": (b"", "text/html"), "https://img.example/a.jpg": (jpeg(), "image/jpeg")})
        self.assertTrue(recipes.images_for_plan(self.project, plan)["r1"]["file"])
        self.assertGreaterEqual(len(self.calls), 1)
        self.assertIsNotNone(before)

    def test_a_photo_already_saved_is_not_fetched_again(self):
        plan = fx.plan()
        plan["recipes"] = plan["recipes"][:1]
        pages = {"https://www.koket.se/dhal-med-spenat": (b'<meta property="og:image" content="https://img.koket.se/dhal.jpg">', "text/html"),
                 "https://www.koket.se/": (b"", "text/html"), "https://img.koket.se/dhal.jpg": (jpeg(), "image/jpeg")}
        self.run_all(plan, pages)
        self.run_all(plan, pages)
        self.assertEqual(self.calls, [])
        self.assertIn("r1 | www.koket.se | photo already saved", self.log)

    def test_a_site_logo_that_the_front_page_also_uses_is_skipped(self):
        plan = fx.plan()
        plan["recipes"] = [dict(plan["recipes"][0], photo_from="https://zeinaskitchen.se/palak/")]
        pages = {"https://zeinaskitchen.se/palak/": (b'<meta property="og:image" content="https://i0.wp.com/vinjett.jpg"><img src="/uploads/dhal-1.jpg">', "text/html"),
                 "https://zeinaskitchen.se/": (b'<meta property="og:image" content="https://i0.wp.com/vinjett.jpg">', "text/html"),
                 "https://i0.wp.com/vinjett.jpg": (jpeg(), "image/jpeg"), "https://zeinaskitchen.se/uploads/dhal-1.jpg": (png(1500, 1124), "image/png")}
        found = self.run_all(plan, pages)
        self.assertTrue(found["r1"].endswith(".png"))
        self.assertNotIn("https://i0.wp.com/vinjett.jpg", self.calls)

    def test_a_front_page_is_asked_once_per_site(self):
        plan = fx.plan()
        pages = {"https://www.koket.se/dhal-med-spenat": (b'<meta property="og:image" content="https://img.koket.se/dhal.jpg">', "text/html"),
                 "https://www.koket.se/": (b"", "text/html"), "https://img.koket.se/dhal.jpg": (jpeg(), "image/jpeg"),
                 "https://www.koket.se/lax-i-kramig-citronsas-med-rakor-och-pressad-potatis": (b'<meta property="og:image" content="https://img.koket.se/lax.jpg">', "text/html"),
                 "https://img.koket.se/lax.jpg": (jpeg(), "image/jpeg")}
        self.run_all(plan, pages)
        self.assertEqual(self.calls.count("https://www.koket.se/"), 1)

    def test_something_unexpected_with_one_page_does_not_stop_the_others(self):
        plan = fx.plan()
        pages = {"https://www.koket.se/dhal-med-spenat": RecursionError("deep"),
                 "https://www.koket.se/lax-i-kramig-citronsas-med-rakor-och-pressad-potatis": (b'<meta property="og:image" content="https://img.example/a.jpg">', "text/html"),
                 "https://www.koket.se/": (b"", "text/html"), "https://img.example/a.jpg": (jpeg(), "image/jpeg")}
        found = self.run_all(plan, pages)
        self.assertIsNone(found["r1"])
        self.assertTrue(found["r2"])
        self.assertIn("something unexpected", recipes.images_for_plan(self.project, plan)["r1"]["note"])

    def test_a_picture_that_is_not_a_photo_is_not_kept(self):
        plan = fx.plan()
        plan["recipes"] = plan["recipes"][:1]
        for bad, words in ((b"<svg onload=alert(1)>", "not a JPEG"), (png(48, 48), "icon"), (b"GIF89a" + b"x" * 9000, "not a JPEG")):
            self.run_all(plan, {"https://www.koket.se/dhal-med-spenat": (b'<meta property="og:image" content="https://img.example/a.jpg">', "text/html"),
                                "https://www.koket.se/": (b"", "text/html"), "https://img.example/a.jpg": (bad, "image/jpeg")})
            self.assertIn(words, recipes.images_for_plan(self.project, plan)["r1"]["note"])
        self.assertEqual(os.listdir(os.path.join(self.project, recipes.IMAGES)), ["index.json"])

    def test_the_meal_guards_rules_apply_to_the_page_but_not_to_the_picture_host(self):
        plan = fx.plan()
        plan["recipes"] = [dict(plan["recipes"][0], photo_from="https://example.com/dhal")]
        self.run_all(plan, {"https://example.com/dhal": (b"<html>", "text/html")})
        self.assertEqual(self.calls, ["https://example.com/dhal"])
        self.assertIn("not Matpriskollen or a favourite-recipe site", recipes.images_for_plan(self.project, plan)["r1"]["note"])
        plan["recipes"] = [dict(plan["recipes"][0], photo_from="https://matpriskollen.se/sok?q=lax")]
        self.run_all(plan, {})
        self.assertIn("robots", recipes.images_for_plan(self.project, plan)["r1"]["note"])

    def test_recipes_with_no_page_get_no_photo_and_say_so(self):
        plan = fx.plan()
        plan["recipes"][1].update(source_url=None, photo_from=None)
        found = self.run_all(plan, {})
        self.assertIsNone(found["r2"])
        self.assertIn("no source page", self.log[1])
        self.assertIn("no source page", recipes.images_for_plan(self.project, plan)["r2"]["note"])

    def test_pictures_of_earlier_plans_and_leftovers_are_cleaned_up(self):
        folder = os.path.join(self.project, recipes.IMAGES)
        os.makedirs(folder)
        for name in ("0123456789abcdef.jpg", "fedcba9876543210.png", "notes.txt"):
            with open(os.path.join(folder, name), "wb") as handle:
                handle.write(b"old")
        with open(os.path.join(folder, "index.json"), "w") as handle:
            json.dump({"0123456789abcdef": {"file": "0123456789abcdef.jpg", "page": "https://old.example/"}}, handle)
        plan = fx.plan()
        plan["recipes"] = plan["recipes"][:1]
        self.run_all(plan, {})
        self.assertEqual(sorted(os.listdir(folder)), ["index.json", "notes.txt"])
        self.assertNotIn("0123456789abcdef", recipes.read_index(self.project))

    def test_only_names_the_program_chose_are_served(self):
        folder = os.path.join(self.project, recipes.IMAGES)
        os.makedirs(folder)
        with open(os.path.join(folder, "0123456789abcdef.jpg"), "wb") as handle:
            handle.write(jpeg())
        with open(os.path.join(self.project, "state/secret.txt"), "w") if os.path.isdir(os.path.join(self.project, "state")) else open(os.devnull, "w") as handle:
            handle.write("secret")
        self.assertEqual(recipes.read_image(self.project, "0123456789abcdef.jpg"), (jpeg(), "image/jpeg"))
        for name in ("../secret.txt", "index.json", "0123456789abcdef.gif", "0123456789ABCDEF.jpg", "0123456789abcdef.jpg/", "", None, 5):
            self.assertIsNone(recipes.read_image(self.project, name), name)

    def test_a_damaged_index_is_ignored(self):
        os.makedirs(os.path.join(self.project, recipes.IMAGES))
        with open(os.path.join(self.project, recipes.INDEX), "w") as handle:
            handle.write("[not an object")
        self.assertEqual(recipes.read_index(self.project), {})
        recipe = fx.plan()["recipes"][0]
        self.assertIn("fetched yet", recipes.image_for(self.project, recipe)["note"])


class Command(unittest.TestCase):
    def test_without_a_plan_it_says_so(self):
        with tempfile.TemporaryDirectory() as project:
            result = subprocess.run([sys.executable, os.path.join(ROOT, "agents/meals/recipes.py"), "--images", "--project", project],
                                    capture_output=True, text=True)
            self.assertEqual(result.returncode, 1)
            self.assertIn("no plan", result.stdout)


if __name__ == "__main__":
    unittest.main()
