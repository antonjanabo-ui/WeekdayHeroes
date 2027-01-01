"""Prices from the grocery chains' own websites, for items Matpriskollen and the price log have none for.

Hemköp and Willys (both Axfood) show each product category as JSON at /c/<category>. One category, picked from
the item's name, is read and the product is matched here, on this computer. Their robots.txt leaves these pages
open, and what it asks for is followed: 10 seconds between requests to a site, and willys.se only between 04:00
and 08:45 UTC. ICA refuses automated readers and Coop's pages hold no price until a browser runs them, so
neither is read. A category is kept for a day in state/meals/store_cache/.

  lookup(project, name, qty, chains)  -> {"chain", "sek", "product", "size", "qty", "date"} or None
  apply(item, found, chains)             put it on a shopping item (see shopping.py)
  fill(project)                          do that for every item on the list without a price

A price at a chain the household compares is VERIFIED for that chain; at another chain it is only an estimate.
The names on those pages are other people's text: they are matched and shown, never followed. Standard
library only.
"""

import contextlib
import fcntl
import json
import math
import os
import re
import sys
import time
from datetime import date, datetime, timezone

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from agents.meals import prices, recipes, typical  # noqa: E402

# chain: (website, hours in minutes after midnight UTC when its robots.txt wants visitors, or None for any time)
SITES = {"Willys": ("www.willys.se", (4 * 60, 8 * 60 + 45)), "Hemköp": ("www.hemkop.se", None)}
DELAY = 10
CACHE = "state/meals/store_cache"
CACHE_SECONDS = 24 * 3600
MAX_REPLY = 3 * 1000 * 1000
PAGES = 3  # of 100 products each, the most read of one category

MEJERI = "mejeri-ost-och-agg/"
FRUKT = "frukt-och-gront/"
KRYDD = "skafferi/kryddor-och-smaksattare/"
KONSERV = "skafferi/konserver-och-burkar/"
FISK = "fisk-och-skaldjur/"
BROD = "brod-och-kakor/"
# Which category holds an item: (words that must all be in its name, category). A word also matches the end of a
# longer one ("tomater" in "körsbärstomater"). The first line that fits wins, so the specific ones come first.
# Frozen goods (the name says fryst) are looked for in FROZEN only.
FROZEN = (
    (("spenat", "ärt", "broccoli", "blomkål", "grönsaker", "wok", "majs", "haricots", "böna"),
     "fryst/gronsaker/gronsaker-och-rotfrukter"),
    (("lax", "sej", "torsk", "kolja", "pollock", "fisk", "laxfile", "sejfile", "torskfile", "fiskfile"),
     "fryst/fisk-och-skaldjur/fisk"),
    (("räka", "musslor", "skaldjur"), "fryst/fisk-och-skaldjur/skaldjur-och-havsdelikatesser"),
    (("kyckling", "kycklingfile", "kycklinglår"), "fryst/kott-och-kyckling/kyckling-och-ovrig-fagel"),
    (("dill", "persilja", "örter"), "fryst/gronsaker/kryddor"),
    (("bär", "hallon", "jordgubbar", "mango"), "fryst/bar-och-frukt"),
)
CATEGORIES = (
    (("kokosmjölk", "kokosgrädde"), "skafferi/asien/kokosmjolk-och-kokosgradde"),
    (("havredryck", "havremjölk", "sojadryck", "mandeldryck"), MEJERI + "vaxtbaserat-mejeri/dryck"),
    (("filmjölk", "fil"), MEJERI + "yoghurt-och-filmjolk/naturell-fil"),
    (("lättmjölk",), MEJERI + "mjolk/lattmjolk"),
    (("standardmjölk",), MEJERI + "mjolk/standardmjolk"),
    (("mjölk",), MEJERI + "mjolk/mellanmjolk"),
    (("vispgrädde",), MEJERI + "gradde/vispgradde"),
    (("grädde",), MEJERI + "gradde/matlagningsgradde"),
    (("fraiche",), MEJERI + "matlagningsmejerier/creme-fraiche"),
    (("gräddfil",), MEJERI + "matlagningsmejerier/graddfil"),
    (("kvarg",), MEJERI + "kvarg"),
    (("keso",), MEJERI + "cottage-cheese"),
    (("cottage",), MEJERI + "cottage-cheese"),
    (("yoghurt",), MEJERI + "yoghurt-och-filmjolk/naturell-yoghurt"),
    (("smör",), MEJERI + "smor-margarin-och-jast/smor-och-margarin"),
    (("jäst",), MEJERI + "smor-margarin-och-jast/jast"),
    (("ägg",), MEJERI + "agg/agg"),
    (("nudlar",), "skafferi/asien/nudlar-"),
    (("riven", "ost"), MEJERI + "ost/riven-ost"),
    (("riven", "parmesan"), MEJERI + "ost/riven-ost"),
    (("parmesan", "grana"), MEJERI + "ost/hardost-lagrad"),
    (("chevre", "brie", "camembert"), MEJERI + "ost/dessertost"),
    (("fetaost", "feta", "halloumi", "paneer", "grillost", "mozzarella", "ricotta"), MEJERI + "ost/matlagningsost"),
    (("färskost", "mascarpone"), MEJERI + "ost/farskost"),
    (("ost",), MEJERI + "ost/hardost-mild-mellan"),
    (("soltorkad", "tomat"), "skafferi/oliver-och-delikatesser/delikatesser"),  # not with the fresh ones
    (("krossad", "tomat"), KONSERV + "tomatkonserver"),
    (("passerad", "tomat"), KONSERV + "tomatkonserver"),
    (("tomatpure",), KONSERV + "tomatkonserver"),  # as words() writes it
    (("kikärt", "böna", "kidneyböna"), KONSERV + "bonor-och-baljvaxter"),
    (("ansjovis", "ansjovisfile", "sardeller"), KONSERV + "sardeller-och-musslor-"),
    (("tonfisk", "makrill"), KONSERV + "tonfisk-och-makrill"),
    (("banan",), FRUKT + "frukt/bananer"),
    (("äpple",), FRUKT + "frukt/applen"),
    (("päron",), FRUKT + "frukt/paron"),
    (("citron", "lime", "apelsin", "clementin", "satsumas", "grapefrukt"), FRUKT + "frukt/citrusfrukt"),
    (("mango", "ananas", "kiwi", "granatäpple"), FRUKT + "frukt/exotisk-frukt"),
    (("druvor",), FRUKT + "frukt/druvor"),
    (("melon",), FRUKT + "frukt/meloner"),
    (("avokado",), FRUKT + "gronsaker/avokado"),
    (("gräslök", "dill", "persilja", "basilika", "koriander", "mynta", "rosmarin"),
     FRUKT + "kryddor-och-smaksattare/kryddor-och-orter"),
    (("lök",), FRUKT + "gronsaker/lok"),
    (("tomat",), FRUKT + "gronsaker/tomater"),
    (("gurka",), FRUKT + "gronsaker/gurka"),
    (("paprika",), FRUKT + "gronsaker/paprika"),
    (("zucchini", "squash", "aubergine"), FRUKT + "gronsaker/aubergine-och-zucchini"),
    (("sallad", "spenat", "ruccola", "rucola"), FRUKT + "gronsaker/sallader-och-salladspasar"),
    (("broccoli", "blomkål", "kål"), FRUKT + "kal-och-rotsaker/kal"),
    (("morot", "palsternacka", "rotselleri", "rödbeta", "rotfrukter", "kålrot"), FRUKT + "kal-och-rotsaker/rotfrukter"),
    (("potatis",), FRUKT + "potatis"),
    (("champinjon", "svamp", "shiitake", "kantarell"), FRUKT + "svamp"),
    (("chili",), FRUKT + "kryddor-och-smaksattare/chili"),
    (("ingefära", "pepparrot", "citrongräs"), FRUKT + "kryddor-och-smaksattare/smaksattare"),
    (("sparris", "fänkål", "selleri", "majskolv", "rabarber"), FRUKT + "gronsaker/ovriga-gronsaker"),
    (("pumpa",), FRUKT + "gronsaker/pumpa"),
    (("sockerärt", "haricots", "groddar"), FRUKT + "gronsaker/bonor-och-groddar"),
    (("rökt", "lax"), FISK + "fisk/rokt-och-gravad-fisk"),
    (("gravad", "lax"), FISK + "fisk/rokt-och-gravad-fisk"),
    (("lax", "laxfile", "laxsida", "torsk", "torskfile", "sej", "sejfile", "kolja", "rödspätta", "fisk", "fiskfile"),
     FISK + "fisk/farsk-fisk"),
    (("räka",), FISK + "skaldjur/frysta-skaldjur"),
    (("sill",), FISK + "sill"),
    (("kalkonbacon",), "kott-fagel-och-chark/chark/bacon-och-stekflask"),
    (("kycklingfärs", "kalkonfärs"), "kott-fagel-och-chark/kott/kottfars"),  # with the mince, not with the birds
    (("kyckling", "kycklingfile", "kycklinglår", "kalkon"),
     "kott-fagel-och-chark/fagel-/farsk-fagel"),
    (("tortilla",), "skafferi/texmex/tacoskal-och-brod"),
    (("pitabröd", "pita", "naan"), BROD + "brod/korv-och-hamburgerbrod/pita-och-orientaliska-brod"),
    (("knäckebröd",), BROD + "knackebrod-och-skorpor/knackebrod"),
    (("rostbröd", "toast"), BROD + "brod/rostbrod"),
    (("bröd", "limpa"), BROD + "brod/matbrod"),
    (("linser",), "skafferi/bonor-och-linser/linser"),
    (("lins",), "skafferi/bonor-och-linser/linser"),
    (("pasta", "spaghetti", "penne", "fusilli", "tagliatelle", "makaroner", "lasagneplattor"), "skafferi/pasta/pasta"),
    (("kapris",), "skafferi/oliver-och-delikatesser/delikatesser"),
    (("ris", "basmatiris", "jasminris"), "skafferi/ris-mos-och-gryner-/ris"),
    (("couscous", "bulgur", "quinoa"), "skafferi/ris-mos-och-gryner-/couscous-och-bulgur"),
    (("buljong", "fond"), KRYDD + "buljong-och-fond"),
    (("sojasås", "soja"), "skafferi/asien/soja"),
    (("curry", "gurkmeja", "spiskummin", "masala", "paprikapulver", "chiliflakes", "kanel", "oregano", "timjan",
      "peppar"), KRYDD + "kryddor"),
    (("olivolja",), "skafferi/olja-och-vinager/olivolja"),
    (("olja",), "skafferi/olja-och-vinager/rapsolja"),
    (("vinäger", "ättika"), "skafferi/olja-och-vinager/attika-och-vinager"),
    (("salt",), KRYDD + "salt"),
    (("ketchup", "senap"), KRYDD + "ketchup-och-senap"),
    (("majonnäs",), KRYDD + "majonnas"),
    (("oliver",), "skafferi/oliver-och-delikatesser/oliver"),
    (("nöt", "cashewnöt", "mandel", "hasselnöt", "jordnöt", "valnöt"), "skafferi/bakning/notter"),
    (("mjöl",), "skafferi/bakning/mjol"),
    (("socker", "honung"), "skafferi/bakning/socker-och-honung"),
    (("havregryn", "gryn"), "skafferi/flingor-och-musli/gryner-"),
    (("müsli", "musli"), "skafferi/flingor-och-musli/m-sli"),
    (("flingor",), "skafferi/flingor-och-musli/flingor"),
    (("sylt",), "skafferi/sylt-och-marmelad/sylt"),
    (("tofu",), "vegetariskt/tofu"),
    (("juice",), "dryck/juice-och-fruktdryck/kyld-juice"),
    (("kaffe",), "skafferi/kaffe/bryggkaffe"),
    (("glass",), "fryst/glass/glasspaket"),
)

# Willys files many things elsewhere than Hemköp does. The categories above are Hemköp's paths; these are
# Willys's for the same goods (one path, or several). A path that is not here is the same at both.
_KOTT, _SKAFFERI = "kott-chark-och-fagel/", "skafferi/"
_GRYN, _FLINGOR = _SKAFFERI + "pasta-ris-och-matgryn/", _SKAFFERI + "flingor-gryner-och-musli/"
_ROT, _KONSERVFISK = FRUKT + "potatis-och-rotsaker/", KONSERV + "fisk-och-skaldjurskonserver"
WILLYS = {
    MEJERI + "vaxtbaserat-mejeri/dryck": MEJERI + "havre-soja-risdryck-mm",
    MEJERI + "yoghurt-och-filmjolk/naturell-fil": MEJERI + "filmjolk-och-yoghurt/filmjolk",
    MEJERI + "yoghurt-och-filmjolk/naturell-yoghurt": MEJERI + "filmjolk-och-yoghurt/naturell-yoghurt",
    MEJERI + "gradde/vispgradde": MEJERI + "matlagning/gradde",
    MEJERI + "gradde/matlagningsgradde": MEJERI + "matlagning/gradde",
    MEJERI + "matlagningsmejerier/creme-fraiche": MEJERI + "matlagning/graddfil-och-creme-fraiche",
    MEJERI + "matlagningsmejerier/graddfil": MEJERI + "matlagning/graddfil-och-creme-fraiche",
    MEJERI + "kvarg": MEJERI + "kvarg-och-cottage-cheese/kvarg",
    MEJERI + "cottage-cheese": MEJERI + "kvarg-och-cottage-cheese/cottage-cheese",
    MEJERI + "smor-margarin-och-jast/smor-och-margarin": (MEJERI + "smor-margarin-och-jast/matfett",
                                                         MEJERI + "smor-margarin-och-jast/bordsmargarin"),
    MEJERI + "agg/agg": MEJERI + "agg",
    "skafferi/asien/nudlar-": "skafferi/asien/nudlar",
    KONSERV + "sardeller-och-musslor-": FISK + "sill-ansjovis-och-sardiner/ansjovis",
    KONSERV + "tonfisk-och-makrill": _KONSERVFISK + "/tonfisk-och-makrill",
    FRUKT + "frukt/meloner": FRUKT + "frukt/melon",
    FRUKT + "frukt/citrusfrukt": (FRUKT + "frukt/citrusfrukt", FRUKT + "kryddor-och-smaksattare/citron-och-lime"),
    FRUKT + "gronsaker/lok": _ROT + "lok",
    FRUKT + "gronsaker/aubergine-och-zucchini": FRUKT + "gronsaker/auberginer-och-zucchini",
    FRUKT + "gronsaker/sallader-och-salladspasar": FRUKT + "gronsaker/sallad-och-kal",
    FRUKT + "kal-och-rotsaker/kal": (FRUKT + "gronsaker/sallad-och-kal", FRUKT + "gronsaker/blomkal-och-broccoli"),
    FRUKT + "kal-och-rotsaker/rotfrukter": _ROT + "rotsaker",
    FRUKT + "potatis": _ROT + "potatis",
    FRUKT + "gronsaker/pumpa": FRUKT + "gronsaker/ovriga-gronsaker",
    FISK + "fisk/rokt-och-gravad-fisk": FISK + "fisk/rokt-och-gravat",
    FISK + "fisk/farsk-fisk": (FISK + "fisk/kyld-fisk", FISK + "fisk/fryst-fisk"),
    FISK + "skaldjur/frysta-skaldjur": FISK + "skaldjur-och-havsdelikatesser/frysta-skaldjur-och-havsdelikatesser",
    FISK + "sill": FISK + "sill-ansjovis-och-sardiner/sill",
    MEJERI + "ost/hardost-lagrad": MEJERI + "ost/matlagningsost",  # where Willys keeps parmesan
    "kott-fagel-och-chark/chark/bacon-och-stekflask": _KOTT + "chark/bacon-och-stekflask",
    "kott-fagel-och-chark/kott/kottfars": _KOTT + "kott/kottfars",
    "kott-fagel-och-chark/fagel-/farsk-fagel": _KOTT + "fagel/farsk-fagel",
    "skafferi/texmex/tacoskal-och-brod": "skafferi/texmex/brod-chips-och-skal",
    BROD + "brod/korv-och-hamburgerbrod/pita-och-orientaliska-brod": BROD + "fastfoodbrod/pitabrod-mm",
    "skafferi/bonor-och-linser/linser": "skafferi/torra-baljvaxter/artor-linser-och-bonor",
    "skafferi/pasta/pasta": _GRYN + "pasta",
    "skafferi/ris-mos-och-gryner-/ris": _GRYN + "ris",
    "skafferi/ris-mos-och-gryner-/couscous-och-bulgur": _GRYN + "couscous-och-bulgur-",
    KRYDD + "buljong-och-fond": (KRYDD + "buljong", KRYDD + "fond"),
    "skafferi/olja-och-vinager/attika-och-vinager": "skafferi/olja-och-vinager",
    KRYDD + "ketchup-och-senap": (KRYDD + "ketchup-och-chilisas", KRYDD + "senap"),
    KRYDD + "majonnas": KRYDD + "sas-dressing-och-majonnas",
    "skafferi/flingor-och-musli/gryner-": _FLINGOR + "gryner-och-grot",
    "skafferi/flingor-och-musli/m-sli": _FLINGOR + "musli",
    "skafferi/flingor-och-musli/flingor": _FLINGOR + "flingor",
    "skafferi/sylt-och-marmelad/sylt": "skafferi/sylt-mos-och-marmelad/sylt",
    "dryck/juice-och-fruktdryck/kyld-juice": "dryck/juice-fruktdryck-och-smoothie/kyld-juice-och-nektar",
    "skafferi/kaffe/bryggkaffe": "dryck/kaffe/bonkaffe",
    "fryst/gronsaker/gronsaker-och-rotfrukter": ("fryst/gronsaker-och-kryddor/gronsaker",
                                                 "fryst/gronsaker-och-kryddor/wok"),
    "fryst/kott-och-kyckling/kyckling-och-ovrig-fagel": "fryst/kott-och-fagel/fagel",
    "fryst/gronsaker/kryddor": "fryst/gronsaker-och-kryddor/kryddor",
    "fryst/bar-och-frukt": "fryst/frukt-och-bar",
}

# Plural, inflected and foreign words as the site's product names have them. The first that fits a word is used.
SINGULAR = {"ansjovisfiléer": "ansjovis", "ansjovisfilé": "ansjovis", "ansjovisfile": "ansjovis", "morötter": "morot", "tomater": "tomat", "citroner": "citron", "bananer": "banan", "äpplen": "äpple",
            "lökar": "lök", "paprikor": "paprika", "champinjoner": "champinjon", "räkor": "räka", "ärtor": "ärt",
            "ärter": "ärt", "bönor": "böna", "kikärtor": "kikärt", "nötter": "nöt", "rödbetor": "rödbeta",
            "gurkor": "gurka", "potatisar": "potatis", "mangor": "mango", "avokador": "avokado", "filéer": "file",
            "tortillas": "tortilla", "frysta": "fryst", "krossade": "krossad", "passerade": "passerad",
            "skivat": "skivad", "skivade": "skivad", "rivet": "riven", "rivna": "riven", "röda": "röd",
            "gula": "gul", "vita": "vit", "svarta": "svart", "färska": "färsk", "kokta": "kokt", "spagetti": "spaghetti",
            "torkade": "torkad", "sköljda": "sköljd", "avrunna": "avrunnen", "rucola": "ruccola",
            "buljongtärning": "buljong", "buljongtärningar": "buljong", "ekologiska": "ekologisk",
            "marinerade": "marinerad", "panerade": "panerad", "grillade": "grillad", "rökta": "rökt",
            "gravade": "gravad", "smaksatta": "smaksatt", "fyllda": "fylld", "frasiga": "frasig",
            "sprödbakade": "sprödbakad", "chilli": "chili", "parmigiano": "parmesan", "gröna": "grön", "bruna": "brun"}
ACCENTS = str.maketrans("éèêî", "eeei")
# Words that describe an item without naming it: a product need not have them.
QUALIFIERS = {"fryst", "färsk", "skivad", "riven", "hackad", "tärnad", "mald", "torkad", "naturell", "stor",
              "liten", "röd", "gul", "vit", "svart", "grön", "urkärnade", "klass", "krossad", "passerad",
              "kokt", "burk", "på", "med", "ben", "skinn", "sköljd", "avrunnen", "i", "olja"}
# Words that make a product something other than the plain grocery, unless the item says them too.
AVOID = ("marinerad", "grillad", "rökt", "gravad", "smaksatt", "laktosfri", "glutenfri", "eko",
         "ekologisk", "fylld", "gratäng", "soppa", "pulver", "chips", "smak", "choklad", "dessert", "mix", "sallad",
         "dryck", "tomatsås", "sivri", "carli", "snacks", "mager")
# Words that make a product another food altogether: it is never picked unless the item says them.
NEVER = ("panerad", "sprödbakad", "sprödpanerad", "frasig", "habanero", "reaper")
# What an item says that rules products out, unless it names one of those words itself: a thigh with the bone is not a
# fillet. "Smör" is butter: not a liquid cooking fat, and, unless the item asks for one (liquid fats are blends too),
# not a blend with rapeseed oil or a margarine "with butter" in it.
UNLESS = (("med ben", "file benfri urbenad"), ("smör", "flytande"), ("smör", "raps rapsolja flytande med"))
# A product of another colour than the item names is another grocery (white beans are not black ones).
COLOURS = ("röd", "gul", "vit", "svart", "grön", "brun")
# Pieces that come many to a pack (stock cubes, lasagne sheets): one pack of them does for a recipe.
INSIDE = ("buljong", "lasagneplattor")
# "400g", "4x125g", and "380/230g", which is a can's whole and drained weight
PACK = re.compile(r"^(?:(\d+)\s*[x×]\s*)?(\d+(?:[.,]\d+)?)(?:\s*/\s*(\d+(?:[.,]\d+)?))?\s*-?\s*(kg|hg|g|ml|cl|dl|l|pack|st|p)\b")


def words(name):
    """The words of a name as they are matched: lower case, singular, é as e."""
    out = []
    for word in re.findall(r"[a-zåäöéèêîü]+", str(name).lower()):
        for plural, single in SINGULAR.items():
            if word == plural or (len(plural) >= 5 and word.endswith(plural)):
                word = word[: len(word) - len(plural)] + single
                break
        out.append(word.translate(ACCENTS))
    return out


def holds(listed, word):
    """True when word is one of the listed words or the end of one."""
    return any(other == word or (len(word) >= 3 and other.endswith(word)) for other in listed)


# A line starting with one of these, or with a qualifier, needs all its words; any other line is a list of synonyms.
BOTH = ("rökt", "gravad", "soltorkad")


def category_of(name):
    """The category page to look in, or None when the name fits none."""
    named = words(name)
    if "fryst" in named:
        for keys, category in FROZEN:
            if any(holds(named, key) for key in keys):
                return category
        return None
    for keys, category in CATEGORIES:
        # A line of two words that describe ("riven", "ost") needs both; a line of synonyms needs one.
        if keys[0] in QUALIFIERS or keys[0] in BOTH:
            if all(holds(named, key) for key in keys):
                return category
        elif any(holds(named, key) for key in keys):
            return category
    return None


def score(item_words, product_words):
    """How well a product's name fits an item's, or None when it is another grocery."""
    if any(holds(product_words, word) and not holds(item_words, word) for word in NEVER):
        return None
    for said, ruled_out in UNLESS:
        out = ruled_out.split()
        if (all(word in item_words for word in said.split()) and not any(holds(item_words, w) for w in out)
                and any(holds(product_words, w) for w in out)):
            return None
    wanted, got = set(item_words) & set(COLOURS), set(product_words) & set(COLOURS)
    if wanted and got and not wanted & got:
        return None
    needed = [word for word in item_words if word not in QUALIFIERS] or item_words
    total = 0
    for word in needed:
        if word in product_words:
            total += 3
        elif len(word) >= 3 and any(other.endswith(word) for other in product_words):
            total += 2
        elif any(first + second == word for first, second in zip(product_words, product_words[1:])):
            total += 3  # "laxfilé" is written "Lax Filé"; "Lök Vit" is not "vitlök"
        elif len(word) >= 5 and any(other.startswith(word) for other in product_words):
            total += 1
        else:
            return None
    # "fryst" already chose the frozen category, where a name that repeats it is no better a match.
    total += sum(1 for word in item_words if word in QUALIFIERS and word != "fryst" and holds(product_words, word))
    total -= 2 * sum(1 for word in AVOID if holds(product_words, word) and not holds(item_words, word))
    return total


def parse_pack(text):
    """"400g" -> (400.0, "mass"), "ca 1,5l" -> (1500.0, "volume"), "15p" -> (15.0, "count"). None if unclear."""
    found = PACK.match(re.sub(r"^\s*ca\s*[.:]?\s*", "", str(text or "").lower()).strip())
    if not found:
        return None
    times, number, other, unit = found.groups()
    amount = max(float(n.replace(",", ".")) for n in (number, other or "0")) * float(times or 1)
    family, factor = ("count", 1) if unit in ("p", "st", "pack") else prices.unit_family(unit)
    return (amount * factor, family) if amount > 0 and family else None


def pack_text(pack):
    """(1500.0, "volume") -> "1.5 l"."""
    if pack is None:
        return ""
    amount, family = pack
    if family == "count":
        return "%g st" % amount
    if family == "mass":
        return "%g kg" % (amount / 1000) if amount >= 1000 else "%g g" % amount
    if amount >= 1000:
        return "%g l" % (amount / 1000)
    return "%g dl" % (amount / 100) if amount >= 100 else "%g ml" % amount


def need_of(name, qty):
    """(amount, family) to buy: what the row says, else the usual amount of typical.py, else None (one pack)."""
    found = prices.parse_qty(qty)
    if found is not None:
        return found
    row = typical.find(name)
    if row is None:
        return None
    unit, usual = row[1], row[3]
    if unit == "kg":
        return usual * 1000, "mass"
    if unit == "l":
        return usual * 1000, "volume"
    return (usual, "count") if unit == "st" else None


# Grams in a millilitre of what a recipe measures by volume and a shop weighs; GOODS in the page says the same.
PER_ML = {"vetemjöl": .6, "rågmjöl": .55, "ströbröd": .55, "pankoströbröd": .25, "panko": .25, "socker": .85, "strösocker": .85,
          "havregryn": .4, "ris": .85, "jasminris": .85, "basmatiris": .85, "arborioris": .85, "risottoris": .85, "bulgur": .8, "couscous": .7, "quinoa": .8,
          "röda linser": .85, "riven ost": .4, "parmesan": .4, "smör": .95, "tomatpuré": 1.1, "honung": 1.4, "majs": .65,
          "ärtor": .65, "olja": .9, "rapsolja": .9, "olivolja": .9, "soja": 1.2, "japansk soja": 1.2, "ägg": 1.1,
          "hasselnötter": .6, "valnötter": .45, "cashewnötter": .6, "jordnötter": .6, "mandel": .6, "pinjenötter": .6,
          "sesamfrön": .6, "solrosfrön": .55, "pumpafrön": .55, "russin": .65, "mozzarella": .4, "parmesanost": .4,
          "pecorino": .4}
PREPARED = re.compile(r"^(riven|rivet|rivna|hackade?|hackat|rostade?|skivade?|skivad) ")
SPICE = re.compile(r"pulver$|^curry|gurkmeja|spiskummin|kanel|oregano|timjan|rosmarin|chiliflingor|flakes")


def per_ml(name):
    """Grams in a millilitre of a grocery; one for what nothing is known about."""
    text = str(name).lower().strip()
    return PER_ML.get(text) or PER_ML.get(PREPARED.sub("", text)) or (.5 if SPICE.search(text) else 1)


def price_for(product, need, inside=False, ml=1):
    """(kronor, what is bought) for an amount of one product, or None when the units cannot be compared. inside is
    for pieces that come many to a pack, ml the grams in a millilitre of the grocery."""
    sek, pack = product["sek"], product["pack"]
    if product["unit"] == "kg":  # sold by weight: sek is the price of a kilo
        if need is None:
            return sek, "1 kg"
        amount, family = need
        if family == "mass":
            if pack and pack[1] == "mass":  # at least one piece: 100 g cannot be had of a 500 g cheese
                amount = max(amount, pack[0])
            return sek * amount / 1000, pack_text((amount, family))
        if family == "count" and pack and pack[1] == "mass":
            return sek * amount * pack[0] / 1000, pack_text(need)
        return None
    if need is None or pack is None:
        if need and need[1] != "count" and need[0] > 500:  # how many packs a large amount takes cannot be told
            return None
        times = math.ceil(need[0]) if need and need[1] == "count" else 1
        return sek * times, "%d × %s" % (times, product["size"]) if times > 1 else product["size"]
    amount, family = need
    if family == pack[1] or {family, pack[1]} == {"mass", "volume"}:
        rate = 1 if family == pack[1] else ml if family == "volume" else 1 / ml
        times = max(math.ceil(amount * rate / pack[0] - 1e-9), 1)
    elif family == "count":  # "2 st" or "1 burk" of something sold in packs
        if inside or pack[0] >= 750 and amount <= 10:  # one pack of cubes or sheets, or a big bag, is bought once
            times = 1
        elif amount > 6 and pack[0] >= 200:  # pieces counted inside a pack (12 lasagne sheets): no price from its weight
            return None
        else:
            times = max(math.ceil(amount), 1)
    else:
        return None
    text = pack_text(pack)
    return sek * times, "%d × %s" % (times, text) if times > 1 else text


def products(data):
    """The sane products of a category reply."""
    out = []
    for row in data.get("results") or [] if isinstance(data, dict) else []:
        if not isinstance(row, dict):
            continue
        name, sek, unit = row.get("name"), row.get("priceValue"), row.get("priceUnit")
        size = row.get("displayVolume") if isinstance(row.get("displayVolume"), str) else ""
        if not isinstance(name, str) or not 2 <= len(name) <= 100 or not name.isprintable():
            continue
        if isinstance(sek, bool) or not isinstance(sek, (int, float)) or not 0.5 <= sek <= 3000:
            continue
        if unit not in ("kr/st", "kr/kg"):
            continue
        maker = row.get("manufacturer") if isinstance(row.get("manufacturer"), str) else ""
        out.append({"name": " ".join(name.split()), "sek": float(sek), "unit": unit[3:], "size": size[:20],
                    "pack": parse_pack(size), "maker": " ".join(maker.split())[:40]})
    return out


def best(name, qty, listed):
    """The product to price an item by: the closest name, then the cheapest way to get the amount."""
    named, need, found = words(name), need_of(name, qty), []
    inside = any(holds(named, word) for word in INSIDE)
    for product in listed:
        fit = score(named, words(product["name"]))
        cost = price_for(product, need, inside, per_ml(name)) if fit is not None and fit > 0 else None
        if cost is not None:
            found.append((-fit, cost[0], product["name"], product, cost))
    if not found:
        return None
    _, _, _, product, (sek, bought) = min(found, key=lambda entry: entry[:3])
    label = product["name"] + (" (%s)" % product["maker"] if product["maker"] else "")
    return {"sek": round(sek, 2), "product": label[:120], "size": product["size"], "qty": bought}


# --- Reading the sites -----------------------------------------------------------------


def open_now(chain, now=None):
    """True when the chain's website may be read at this moment."""
    hours = SITES[chain][1]
    if hours is None:
        return True
    at = now or datetime.now(timezone.utc)
    return hours[0] <= at.hour * 60 + at.minute <= hours[1]


@contextlib.contextmanager
def one_at_a_time(project):
    """One reader of the sites at a time, across the dashboard and a run."""
    folder = os.path.join(project, CACHE)
    os.makedirs(folder, exist_ok=True)
    handle = os.open(os.path.join(folder, "lock"), os.O_CREAT | os.O_RDWR, 0o600)
    try:
        fcntl.flock(handle, fcntl.LOCK_EX)
        yield folder
    finally:
        os.close(handle)


def rules_for(host):
    def rules(url):
        if not url.startswith("https://%s/c/" % host):
            return "only %s's category pages are read" % host
        return None
    return rules


def paths_at(chain, category):
    """The chain's own path or paths for one of the categories."""
    found = WILLYS.get(category, category) if chain == "Willys" else category
    return found if isinstance(found, tuple) else (found,)


def listing(project, host, path, page, get, sleep, clock):
    """(products, how many pages there are) for one page of a category, from today's copy or the site."""
    name = "%s-%s%s.json" % (host.split(".")[1], re.sub(r"[^a-z0-9]+", "-", path), "-%d" % page if page else "")
    with one_at_a_time(project) as folder:
        saved_at, last = os.path.join(folder, name), os.path.join(folder, "last-" + host)
        try:
            with open(saved_at, encoding="utf-8") as handle:
                saved = json.load(handle)
            if clock() - saved["fetched"] < CACHE_SECONDS:
                return saved["products"], saved.get("pages", 1)
        except (OSError, ValueError, KeyError, TypeError):
            pass
        try:
            wait = DELAY - (clock() - os.path.getmtime(last))
        except OSError:
            wait = 0
        if wait > 0:
            sleep(min(wait, DELAY))
        url = "https://%s/c/%s?page=%d&size=100" % (host, path, page)
        try:
            data = get(url, "application/json", MAX_REPLY, page_rules=rules_for(host))[0]
        finally:
            with open(last, "w"):
                pass
            os.utime(last, (clock(), clock()))
        try:
            data = json.loads(data.decode("utf-8", "replace"))
        except ValueError:
            raise recipes.Refused("%s did not answer with products" % host)
        found = products(data)
        pagination = data.get("pagination") if isinstance(data, dict) else None
        pages = pagination.get("numberOfPages") if isinstance(pagination, dict) else 1
        pages = pages if isinstance(pages, int) else 1
        with open(saved_at + ".tmp", "w", encoding="utf-8") as handle:
            json.dump({"fetched": clock(), "products": found, "pages": pages}, handle, ensure_ascii=False)
        os.replace(saved_at + ".tmp", saved_at)
        return found, pages


def category_products(project, chain, category, get=recipes.fetch, sleep=time.sleep, clock=time.time):
    """The products of one category at one chain, under the chain's own paths and over their pages (at most PAGES
    of each). Raises recipes.Refused."""
    found = {}
    for path in paths_at(chain, category):
        page, pages = 0, 1
        while page < min(pages, PAGES):
            listed, pages = listing(project, SITES[chain][0], path, page, get, sleep, clock)
            for product in listed:
                found.setdefault((product["name"], product["size"], product["sek"]), product)
            page += 1
    return list(found.values())


def lookup(project, name, qty, chains, now=None, log=None, **reading):
    """A store website's price for an item, or None. Willys is asked first when it is compared and open."""
    category = category_of(name)
    if category is None:
        return None
    order = (["Willys"] if "Willys" in chains and open_now("Willys", now) else []) + ["Hemköp"]
    for chain in order:
        try:
            listed = category_products(project, chain, category, **reading)
        except recipes.Refused as error:
            if log:
                log("%s: %s" % (name, error))
            continue
        found = best(name, qty, listed)
        if found:
            return dict(found, chain=chain, date=date.today().isoformat())
    return None


# --- Everything a chain lists, for the family's app ----------------------------------------


def all_categories():
    return list(dict.fromkeys(category for _, category in CATEGORIES + FROZEN))


def catalogue(project, chain, get=recipes.fetch, sleep=time.sleep, clock=time.time):
    """({category: products}, problems): every category at one chain, for the family's app, which matches its own
    groceries against them. Stops when the site's visit hours end, or when it refuses three times in a row."""
    listed, problems, refused = {}, [], 0
    for category in all_categories():
        if not open_now(chain, datetime.fromtimestamp(clock(), timezone.utc)):
            problems.append("%s may not be read at this hour (04:00-08:45 UTC)" % SITES[chain][0])
            break
        try:
            listed[category] = category_products(project, chain, category, get=get, sleep=sleep, clock=clock)
            refused = 0
        except recipes.Refused as error:
            problems.append("%s: %s" % (category, error))
            if not str(error).endswith("answered 404"):  # a category that has moved is not the site refusing
                refused += 1
            if refused == 3:
                break
    return listed, problems


def matching_rules():
    """The rules above as data, for the app's copy of the matching."""
    return {"rules": [{"k": " ".join(keys), "c": category, "all": keys[0] in QUALIFIERS or keys[0] in BOTH}
                      for keys, category in CATEGORIES],
            "frozen": [{"k": " ".join(keys), "c": category} for keys, category in FROZEN],
            "singular": ["%s %s" % pair for pair in SINGULAR.items()],
            "qualifiers": sorted(QUALIFIERS), "avoid": list(AVOID), "never": list(NEVER), "inside": list(INSIDE),
            "colours": list(COLOURS),
            "unless": [{"k": said, "no": ruled_out} for said, ruled_out in UNLESS]}


# --- The shopping list -----------------------------------------------------------------


def needs_price(item, chains):
    """True for an item with no price from a compared store, a website or the user."""
    listed = any(store in chains for store in (item.get("prices") or {}))
    return not listed and item.get("web_sek") is None and "override_sek" not in item


def apply(item, found, chains):
    """Put a website's price on a shopping item: a store price when the chain is compared, else an estimate."""
    site = SITES[found["chain"]][0].replace("www.", "")
    note = "%s %s: %s%s" % (site, found["date"], found["product"], ", " + found["qty"] if found.get("qty") else "")
    if found["chain"] in chains:
        item.setdefault("prices", {})[found["chain"]] = {"sek": found["sek"], "tag": "VERIFIED", "source": note}
    else:
        item["web_sek"], item["web_note"] = found["sek"], note
    if not item.get("qty") and found.get("qty"):
        item["qty"] = found["qty"]


def fill(project, lookup=lookup):
    """Look up every item on the list that has no price. Yields a line for each, and saves as it goes."""
    from agents.meals import dashboard, runner  # imported here: both import this module

    with runner.state_lock(project):
        request, prefs, _, _, state = dashboard.current(project)
    if state is None:
        return
    chains = dashboard.shop_settings(request, prefs)["stores"]
    missing = [(item["id"], item["item"], item.get("qty", "")) for item in state["items"] if needs_price(item, chains)]
    for ident, name, qty in missing:
        problems = []
        found = lookup(project, name, qty, chains, log=problems.append)
        if found is None:
            yield "%s: no price on a store website%s" % (name, " (%s)" % "; ".join(problems) if problems else "")
            continue
        with runner.state_lock(project):
            request, prefs, _, _, state = dashboard.current(project)
            item = next((item for item in (state or {}).get("items", []) if item["id"] == ident), None)
            if item is None:
                continue
            apply(item, found, chains)
            dashboard.write_json(project, dashboard.DIR + "/shopping.json", state)
        yield "%s: %.2f kr at %s (%s)" % (name, found["sek"], found["chain"], found["product"])
