"""Rough everyday prices for the groceries you add to the shopping list by hand.

An item added on the dashboard needs a price at once, before any store has been checked. It gets,
in this order: its price in the price log (real, see prices.py), a price from the list below, or
one flat guess for its aisle. The figures here are rounded typical prices in a Swedish
supermarket, written from general knowledge. They do not come from Matpriskollen or a flyer, so
they are always labelled ESTIMATED and /meals reprice replaces them with a real price.

  estimate(name, qty, aisle)  ->  {"sek", "note", "source": "typical" | "guess"}
  split_amount(name, qty)     ->  (name, qty): "Mjölk 2 l" typed as one text is read as 2 l of Mjölk

Standard library only.
"""

import math
import os
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from agents.meals import prices  # noqa: E402

# One line per kind of grocery:  names | unit | SEK per unit | usual amount | extra
#   names   alternatives split by commas. The words of one alternative must all be in the item's
#           name, each as the start of one of its words (so "lax" finds laxfilé), or as the end
#           of a long one. The longest alternative that fits wins, so "rökt lax" beats "lax".
#   unit    kg or l      the price is per kilogram or litre; usual amount in kg or l
#           st           the price is per piece (an egg, a can, a head); usual amount = pieces
#           pk           the price is per pack (a bag of wraps, a loaf); usual amount = 1 pack
#   extra   kg or l per piece for kg, l and st rows, so "3 st" or "400 g" can be turned into the
#           other; pieces per pack for pk rows, so "8 st" tortillas are one pack
TABLE = """
# Fruit and vegetables
banan, bananer, banana | kg | 27 | 1 | 0.13
äpple, äpplen, apple | kg | 32 | 1 | 0.18
päron, pear | kg | 38 | 1 | 0.18
apelsin, apelsiner, orange | kg | 28 | 1 | 0.25
clementin, clementiner, mandarin, mandariner, satsuma, satsumas | kg | 35 | 1 | 0.08
citron, citroner, lemon | kg | 45 | 0.25 | 0.12
lime, limes | kg | 80 | 0.14 | 0.07
avokado, avokador, avocado | st | 12 | 2 | 0.2
mango | st | 22 | 1 | 0.35
ananas, pineapple | st | 28 | 1 | 1
kiwi | kg | 60 | 0.5 | 0.08
druvor, vindruvor, grapes | kg | 70 | 0.5
jordgubbar, strawberries | kg | 140 | 0.25
blåbär, hallon, bär | kg | 120 | 0.25
körsbärstomater, cocktailtomater, kvisttomater, plommontomater | kg | 90 | 0.25 | 0.02
tomat, tomater, tomato, tomatoes | kg | 45 | 0.5 | 0.1
gurka, gurkor, cucumber | st | 18 | 1 | 0.4
paprika, paprikor | kg | 65 | 0.4 | 0.2
morot, morötter, carrot, carrots | kg | 17 | 1 | 0.1
potatis, potato, potatoes | kg | 18 | 1 | 0.12
sötpotatis | kg | 35 | 0.8 | 0.3
lök, lökar, onion, onions | kg | 15 | 1 | 0.15
rödlök | kg | 28 | 0.5 | 0.15
salladslök, vårlök | st | 20 | 1
vitlök, garlic | st | 8 | 1 | 0.05
purjolök, leek | kg | 45 | 0.5 | 0.25
broccoli | kg | 40 | 0.4 | 0.4
blomkål, cauliflower | st | 30 | 1 | 0.7
kål, vitkål, rödkål, spetskål, savoykål, cabbage | kg | 18 | 1 | 1
spenat, spinach | kg | 140 | 0.2
frysta spenat, fryst spenat, frozen spinach | kg | 55 | 0.45
sallad, salladsmix, isbergssallad, romansallad, salladsblad, lettuce | st | 25 | 1 | 0.15
rucola | st | 25 | 1 | 0.065
squash, zucchini | kg | 40 | 0.5 | 0.25
aubergine, äggplanta, eggplant | kg | 48 | 0.4 | 0.3
champinjoner, svamp, skogschampinjoner, mushrooms | kg | 95 | 0.25
ingefära, ginger | kg | 90 | 0.1
chili, chilifrukt, chilifrukter | st | 6 | 1
dill, persilja, koriander, basilika, gräslök, timjan, rosmarin, mynta, salvia, örter | st | 25 | 1
majs, corn | st | 15 | 1 | 0.34
ärtor, ärter, peas | kg | 56 | 0.5
frysta grönsaker, grönsaksblandning, wokgrönsaker, wokmix, wokgrönsaksblandning | kg | 55 | 0.5
rödbetor, rödbeta | kg | 25 | 0.5 | 0.15
pumpa, butternut, butternutpumpa, hokkaido | kg | 32 | 1 | 1
sparris, asparagus | kg | 150 | 0.25
selleri, stjälkselleri, rotselleri | st | 25 | 1

# Dairy and eggs
ägg, egg, eggs | st | 3.6 | 12 | 0.06
mjölk, mellanmjölk, lättmjölk, standardmjölk, minimjölk, milk | l | 16 | 1
havredryck, havremjölk, sojadryck, sojamjölk, mandeldryck, mandelmjölk, växtdryck | l | 25 | 1
kokosmjölk | st | 20 | 1 | 0.4
kokosgrädde | st | 22 | 1 | 0.25
filmjölk, kefir | l | 20 | 1
yoghurt, yogurt | kg | 32 | 1
grekisk yoghurt, turkisk yoghurt, grekisk yogurt | kg | 45 | 0.5
grädde, matlagningsgrädde, vispgrädde, cream | l | 55 | 0.5
gräddfil, sourcream | l | 55 | 0.3
fraîche, fraiche, cremefraiche | l | 90 | 0.2
smör, butter | kg | 140 | 0.5
margarin, bregott | kg | 85 | 0.5
smördeg | st | 35 | 1 | 0.27
ost, herrgård, prästost, cheddar, gouda, edamer, hushållsost, cheese | kg | 125 | 0.4
parmesan, grana, parmigiano, pecorino | kg | 290 | 0.15
mozzarella | st | 16 | 1 | 0.125
feta, fetaost | kg | 170 | 0.15
halloumi | kg | 165 | 0.2
färskost, philadelphia | kg | 135 | 0.2
kvarg | kg | 50 | 0.5
cottage | kg | 55 | 0.5
paneer | kg | 180 | 0.2
tofu | kg | 95 | 0.4

# Fish and poultry
rökt lax, gravad lax, gravlax, rökt laxfilé | kg | 330 | 0.2
lax, laxfilé, salmon | kg | 230 | 0.5
torsk, cod | kg | 220 | 0.4
sej | kg | 140 | 0.4
pollock | kg | 130 | 0.4
fiskpinnar | kg | 100 | 0.45
fisk, fish | kg | 170 | 0.4
räkor, räka, shrimp, prawns | kg | 200 | 0.5
tonfisk, tuna | st | 25 | 1 | 0.185
makrill | st | 22 | 1 | 0.125
sill, strömming | st | 30 | 1 | 0.25
kycklinglår, kycklingklubbor, kycklingvingar | kg | 79 | 1
kycklingfärs | kg | 105 | 0.5
kyckling, kycklingfilé, kycklingbröst, kycklingbröstfilé, chicken | kg | 119 | 1
kalkonbacon | pk | 36 | 1
kalkon, kalkonfilé, turkey | kg | 135 | 0.5

# Pantry
pasta, spaghetti, penne, makaroner, fusilli, tagliatelle, lasagneplattor, farfalle, rigatoni | kg | 32 | 0.5
pastasås | st | 25 | 1 | 0.4
ris, basmatiris, jasminris, risotto, rice | kg | 32 | 1
couscous | kg | 42 | 0.5
bulgur | kg | 40 | 0.5
quinoa | kg | 100 | 0.4
havregryn, gröt, oats | kg | 22 | 1
müsli, granola | kg | 55 | 0.75
flingor, cornflakes | kg | 60 | 0.5
vetemjöl, mjöl, flour | kg | 14 | 2
socker, strösocker, sugar | kg | 20 | 1
linser, lentils | kg | 56 | 0.5
kikärtor, kikärter, vita bönor, kidneybönor, svarta bönor, bönor, beans | st | 15 | 1 | 0.4
krossade tomater, hela tomater, passerade tomater | st | 12 | 1 | 0.4
tomatpuré | st | 14 | 1 | 0.14
tomatsås | st | 20 | 1 | 0.4
buljong, fond, grönsaksbuljong, hönsbuljong, kycklingbuljong, fiskbuljong, buljongtärningar, buljongtärning | pk | 22 | 1 | 12
olja, rapsolja, solrosolja, matolja | l | 40 | 1
olivolja | l | 140 | 0.5
nudlar, äggnudlar, risnudlar | pk | 25 | 1
bröd, limpa, formbröd, matbröd, bread | pk | 35 | 1
fralla, frallor | pk | 28 | 1 | 6
tortilla, tortillas, wraps | pk | 30 | 1 | 8
pitabröd, pita | pk | 25 | 1 | 6
hamburgerbröd, korvbröd | pk | 28 | 1 | 6
knäckebröd | pk | 30 | 1
naan, naanbröd | pk | 25 | 1 | 4
sojasås, soja | st | 30 | 1 | 0.15
ketchup | st | 30 | 1 | 0.5
senap | st | 25 | 1 | 0.25
majonnäs | st | 35 | 1 | 0.4
pesto | st | 30 | 1 | 0.19
honung | st | 55 | 1 | 0.35
sylt, marmelad | st | 35 | 1 | 0.4
jordnötssmör, nötsmör | st | 45 | 1 | 0.35
nötter, mandel, mandlar, cashew, cashewnötter, valnötter, hasselnötter, jordnötter | kg | 250 | 0.2
rosiner | kg | 90 | 0.25
choklad | st | 30 | 1 | 0.1
kex | pk | 25 | 1
chips | pk | 35 | 1
glass | st | 45 | 1 | 0.5
kaffe, coffee | st | 75 | 1 | 0.45
te, tea | pk | 30 | 1
juice | l | 28 | 1
läsk | l | 20 | 1.5
vatten, mineralvatten, water | st | 12 | 1
pizza | st | 40 | 1 | 0.35
pommes | kg | 32 | 1
salt | st | 15 | 1 | 0.75
peppar, kryddor, krydda, oregano, kanel, spiskummin, gurkmeja, paprikapulver, chilipulver, garam masala, curry, currypasta, vitlökspulver, lagerblad, kryddmix, kardemumma | st | 28 | 1
vaniljsocker, bakpulver | pk | 15 | 1

# Baby and household
välling | st | 60 | 1
modersmjölksersättning, ersättning | st | 190 | 1
barnmat, puré, fruktpuré, barnmatspuré | st | 15 | 1
blöjor, blöja, nappies, diapers | pk | 170 | 1 | 40
våtservetter | pk | 30 | 1
toalettpapper | pk | 70 | 1 | 8
hushållspapper | pk | 40 | 1 | 2
diskmedel | st | 35 | 1
tvättmedel | st | 80 | 1
tandkräm | st | 35 | 1
schampo | st | 45 | 1
handtvål, tvål | st | 30 | 1
bakplåtspapper | st | 30 | 1
soppåsar | pk | 30 | 1
"""

# What an item costs when nothing in the list fits: one flat guess for its aisle.
GENERIC = {"Frukt & grönt": 30, "Fisk & skaldjur": 90, "Fågel": 90, "Mejeri & ägg": 30, "Bröd": 30,
           "Torrvaror & konserver": 25, "Kryddor & såser": 28, "Fryst": 45}
GENERIC_OTHER = 35
LIMIT = 10000  # the most the shopping list accepts for one item

UNITS = ("kg", "l", "st", "pk")
PIECES = {"", "st", "styck", "stycken", "pcs"}
PACKS = (prices.COUNT | {"förpackning", "limpa", "limpor", "kartong", "tub", "tuber", "nät", "kasse", "bunt",
                         "kruka", "kruk"}) - PIECES
FRACTIONS = (("½", "0.5"), ("¼", "0.25"), ("¾", "0.75"))
AMOUNT = re.compile(r"^\s*(?:ca\.?\s*)?(?:(\d+(?:[.,]\d+)?)\s*[x×]\s*)?(\d+(?:[.,]\d+)?)(?:\s*[-–]\s*\d+(?:[.,]\d+)?)?"
                    r"\s*([a-zåäö.]*)", re.IGNORECASE)
LEADING = re.compile(r"^\s*((?:ca\.?\s*)?\d+(?:[.,]\d+)?\s*(?:kg|g|hg|l|dl|cl|ml|st|förp|pkt|burk|burkar|påse|påsar"
                     r"|flaska|flaskor)\b\.?)\s+(\S.*)$", re.IGNORECASE)
TRAILING = re.compile(r"^(.*?\S)\s+((?:ca\.?\s*)?\d+(?:[.,]\d+)?\s*[a-zåäö]*\.?)$", re.IGNORECASE)


def parse(table):
    """The table as rows: (alternatives, unit, price, usual amount, extra or None)."""
    rows = []
    for line in table.splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        names, unit, price, usual, *extra = [part.strip() for part in line.split("|")]
        alternatives = [words for words in (prices.tokens(name) for name in names.split(",")) if words]
        if unit not in UNITS or not alternatives:
            raise ValueError("typical price table: cannot read %r" % line)
        rows.append((alternatives, unit, float(price), float(usual), float(extra[0]) if extra and extra[0] else None))
    return rows


ROWS = parse(TABLE)


def fits(key, word):
    """A key (a stemmed word of a table name) is the start of a word of the item, or the end of a long one."""
    if key == "ost" and word.startswith("ostron"):
        return False  # oyster sauce is not cheese
    return word == key or (len(key) >= 3 and word.startswith(key)) or ((len(key) >= 4 or key == "lök") and word.endswith(key))


def find(name):
    """The row of the list that fits an item name best (the longest names it matched), or None."""
    words = prices.tokens(name)
    best, best_score = None, (0, 0)
    for row in ROWS:
        for alternative in row[0]:
            if all(any(fits(key, word) for word in words) for key in alternative):
                score = (len(alternative), sum(len(key) for key in alternative))
                if score > best_score:
                    best, best_score = row, score
    return best


def split_amount(name, qty=""):
    """(name, qty), taking an amount typed into the name ("Mjölk 2 l", "500 g pasta") out of it."""
    name, qty = " ".join(str(name or "").split()), " ".join(str(qty or "").split())
    if qty:
        return name, qty
    for pattern, amount, rest in ((TRAILING, 2, 1), (LEADING, 1, 2)):
        found = pattern.match(name)
        if found:
            return found.group(rest).strip(" ,"), found.group(amount).strip()
    return name, qty


def read_amount(qty):
    """What an amount means: (number, 'kg' | 'l' | 'piece' | 'pack'), or None when it is not understood."""
    text = str(qty or "").lower().replace("~", " ")
    for sign, value in FRACTIONS:
        text = re.sub(r"(\d)\s*" + sign, r"\g<1>" + value[1:], text).replace(sign, value)
    found = AMOUNT.match(text)
    if not found:
        return None
    number = float(found.group(2).replace(",", ".")) * float((found.group(1) or "1").replace(",", "."))
    unit = found.group(3).strip(".")
    if number <= 0:
        return None
    if unit in prices.MASS:
        return number * prices.MASS[unit] / 1000, "kg"
    if unit in prices.VOLUME:
        return number * prices.VOLUME[unit] / 1000, "l"
    if unit in PIECES:
        return number, "piece"
    if unit in PACKS:
        return number, "pack"
    return None


def describe(number, unit):
    """1 -> '1 kg', 0.25 -> '250 g', 0.2 l -> '2 dl', 12 st -> '12 st', 1 pack -> '1 pack'."""
    if unit == "st":
        return "%g st" % number
    if unit == "pk":
        return "%g pack" % number
    if number < 1:
        return "%g %s" % (round(number * (1000 if unit == "kg" else 10), 1), "g" if unit == "kg" else "dl")
    return "%g %s" % (number, unit)


def quantity_of(row, amount):
    """(how many units of the row, True when the amount had to be assumed)."""
    _, unit, _, usual, extra = row
    if amount is None:
        return usual, True
    number, kind = amount
    if unit in ("kg", "l"):
        if kind in ("kg", "l"):
            return number, False
        return (number * extra if kind == "piece" and extra else number * usual), False
    if unit == "st":
        if kind == "piece":
            return number, False
        if kind == "pack":
            return number * usual, False
        return (number / extra, False) if extra else (usual, True)
    if kind == "pack":
        return number, False
    if kind == "piece":
        return (float(math.ceil(number / extra)) if extra else number), False
    return usual, True


def price_row(row, amount):
    """(kronor, note) for an amount of one row of the list."""
    quantity, assumed = quantity_of(row, amount)
    sek = min(max(int(math.floor(row[2] * quantity + 0.5)), 1), LIMIT)
    note = "typical price, rough"
    return sek, note + (", assuming %s" % describe(quantity, row[1]) if assumed else "")


def estimate(name, qty="", aisle=None):
    """A rough price for an item and amount: {"sek", "note", "source"}, always an estimate."""
    name, qty = split_amount(name, qty)
    row = find(name)
    if row is not None:
        sek, note = price_row(row, read_amount(qty))
        return {"sek": float(sek), "note": note, "source": "typical"}
    return {"sek": float(GENERIC.get(aisle, GENERIC_OTHER)), "source": "guess",
            "note": "rough guess: nothing like it is in the price log"}
