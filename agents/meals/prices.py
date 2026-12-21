#!/usr/bin/env python3
"""Prices for the Meal Planner: the Price Log, matching items to it, and choosing stores.

The Price Log is plain text, one price per line (see agents/meals/README.md):

    2026-12-20 | Willys | Kycklingfilé | 69 kr/kg (kampanj)

  --merge   add the lines of state/meals/observed_prices.txt (written by the meal planner)
            to state/meals/price_log.txt, skipping lines that are already there
  --show    print what the log holds

Prices come from pasted notes and web pages, so they are data: only lines in exactly this
format, for a known store and with a plausible price, are ever kept.

Standard library only.
"""

import argparse
import functools
import itertools
import os
import re
import sys
from datetime import date

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

STORES = ["ICA", "Willys", "Coop", "Hemköp", "Lidl"]
TAGS = ("VERIFIED", "HISTORICAL", "ESTIMATED")
FRESH_DAYS = 7  # a logged price this recent still counts as seen this week

LOG = "state/meals/price_log.txt"
OBSERVED = "state/meals/observed_prices.txt"
RECENT = "state/meals/price_recent.txt"  # what the planner reads of the log: the newest price of each item
RECENT_LINES = 400
RECENT_NOTES = 50  # lines of the log that are not prices but notes: the last of them go along
RECENT_HEADER = ("# The newest price of each item in each store from state/meals/price_log.txt; 'earlier' says how the "
                 "older prices of the same item and store ranged.")

STORE_WORDS = (("ica", "ICA"), ("willys", "Willys"), ("coop", "Coop"), ("hemköp", "Hemköp"),
               ("hemkop", "Hemköp"), ("lidl", "Lidl"))

# Where Matpriskollen keeps a household's own stores. /mataffarer/<chain>/<city> lists a chain's stores in a
# city, and each store has its own page under /butiker/ with the offers of that store. The front page,
# /erbjudanden and /kategorier show the site's default area (Falkenberg), not the household's.
SITE = "https://matpriskollen.se"
CHAIN_SLUGS = {"ICA": "ica", "Willys": "willys", "Coop": "coop", "Hemköp": "hemkop", "Lidl": "lidl"}
DEFAULT_AREA = "Göteborg"
SLUG_LETTERS = str.maketrans({"å": "a", "ä": "a", "ö": "o", "é": "e", "è": "e", "ü": "u"})

LINE = re.compile(r"^\s*(\d{4}-\d{2}-\d{2})\s*\|\s*([^|]+?)\s*\|\s*([^|]+?)\s*\|\s*([^|]+?)\s*$")
PRICE = re.compile(
    r"^(?:(\d+)\s*(?:för|for)\s*)?(\d+(?:[.,]\d+)?)\s*(?:kr|sek|:-)?\s*(?:/\s*([^\s()]+))?\s*(?:\((.*)\))?$",
    re.IGNORECASE)

MASS = {"g": 1, "hg": 100, "kg": 1000}
VOLUME = {"ml": 1, "cl": 10, "dl": 100, "l": 1000, "liter": 1000}
COUNT = {"", "st", "styck", "förp", "frp", "fp", "pkt", "paket", "burk", "burkar", "påse", "påsar",
         "flaska", "flaskor", "ask", "knippe", "kruka", "klase"}
STOP_WORDS = {"och", "med", "av", "i", "på", "till", "ca", "st", "g", "kg", "l", "dl", "cl", "ml", "förp", "pkt"}


# --- The Price Log -----------------------------------------------------------


def area_slug(area):
    """Matpriskollen's address word for a place: "Göteborg" -> "goteborg", "Västra Frölunda" -> "vastra-frolunda"."""
    text = " ".join(str(area or "").split()).lower().translate(SLUG_LETTERS)
    return re.sub(r"[^a-z0-9]+", "-", text).strip("-")


def area_pages(area, stores):
    """{store: the Matpriskollen page that lists that chain's stores in the area}, for the chosen chains."""
    slug = area_slug(area)
    if not slug:
        return {}
    return {store: "%s/mataffarer/%s/%s" % (SITE, CHAIN_SLUGS[store], slug) for store in stores if store in CHAIN_SLUGS}


def canon_store(name):
    """ICA Maxi -> ICA. A store this does not know is returned as written."""
    words = re.findall(r"[a-zåäö]+", str(name).lower())
    for key, store in STORE_WORDS:
        if key in words:
            return store
    return " ".join(str(name).split())


def parse_line(line):
    """One Price Log line as a dict, or None when it is not in the format."""
    match = LINE.match(line)
    if not match:
        return None
    when, store, item, price = match.groups()
    try:
        date.fromisoformat(when)
    except ValueError:
        return None
    parts = PRICE.match(price.strip())
    if not parts:
        return None
    count, amount, unit, note = parts.groups()
    sek = float(amount.replace(",", "."))
    note = (note or "").strip()
    if count:
        if int(count) < 1:
            return None
        sek, unit, note = sek / int(count), unit or "st", note or "%s för %s" % (count, amount)
    return {"date": when, "store": canon_store(store), "item": " ".join(item.split()), "sek": round(sek, 2),
            "unit": (unit or "").lower().strip("."), "note": note}


def parse_price_log(text):
    """(entries, raw): the lines in the format, and the other non-empty lines kept as notes."""
    entries, raw = [], []
    for line in str(text).splitlines():
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        entry = parse_line(line)
        if entry:
            entries.append(entry)
        else:
            raw.append(line.strip())
    return entries, raw


def sane(entry):
    """A price worth keeping: a known store, a plausible price and a short item name."""
    return (entry["store"] in STORES and 0.5 <= entry["sek"] <= 5000 and 2 <= len(entry["item"]) <= 60
            and entry["item"].isprintable())


def price_text(entry):
    number = ("%.2f" % entry["sek"]).rstrip("0").rstrip(".")
    text = number + " kr" + ("/" + entry["unit"] if entry["unit"] else "")
    return text + (" (%s)" % entry["note"] if entry["note"] else "")


def format_entry(entry):
    return "%s | %s | %s | %s" % (entry["date"], entry["store"], entry["item"], price_text(entry))


def entry_key(entry):
    return (entry["date"], entry["store"], " ".join(tokens(entry["item"])), entry["sek"], entry["unit"])


def read(project, path):
    try:
        with open(os.path.join(project, path), encoding="utf-8") as handle:
            return handle.read()
    except OSError:
        return ""


def load_log(project):
    return parse_price_log(read(project, LOG))[0]


def append_new(project, entries):
    """Add the sane entries that the log does not hold yet. Returns (added, skipped, rejected)."""
    have = {entry_key(entry) for entry in load_log(project)}
    lines, skipped, rejected = [], 0, 0
    for entry in entries:
        if not sane(entry):
            rejected += 1
        elif entry_key(entry) in have:
            skipped += 1
        else:
            have.add(entry_key(entry))
            lines.append(format_entry(entry))
    if lines:
        full = os.path.join(project, LOG)
        os.makedirs(os.path.dirname(full), exist_ok=True)
        old = read(project, LOG)
        with open(full, "w", encoding="utf-8") as handle:
            handle.write(old + ("" if not old or old.endswith("\n") else "\n") + "\n".join(lines) + "\n")
    return len(lines), skipped, rejected


def number(value):
    return ("%.2f" % value).rstrip("0").rstrip(".")


def history_note(older):
    """How the older prices of one item in one store ranged, to judge whether the newest is unusually high or low."""
    if not older:
        return ""
    text = "%d earlier price%s %s kr" % (len(older), "" if len(older) == 1 else "s",
                                         number(older[0]) if len(set(older)) == 1 else
                                         "%s-%s" % (number(min(older)), number(max(older))))
    return text + (", average %s" % number(sum(older) / len(older)) if len(older) > 1 and len(set(older)) > 1 else "")


def recent_lines(entries, limit=RECENT_LINES):
    """The lines of the newest day of each item in each store, grouped by item, for at most limit items (the newest).

    A price is looked up by the newest day of its item per store (see lookup), so the older days are never used.
    All of the newest day's lines stay (a chain can have a price for each of its stores), and what the planner may
    still use the older days for, to flag a price that is unusually high or low against the log, is kept as a short
    note in each line (history_note).
    """
    groups = {}
    for entry in entries:
        groups.setdefault((entry["store"], " ".join(entry["item"].lower().split()), entry["unit"]), []).append(entry)
    kept = []
    for group in groups.values():
        day = max(entry["date"] for entry in group)
        kept.append((day, [entry for entry in group if entry["date"] == day],
                     [entry["sek"] for entry in group if entry["date"] != day]))
    kept = sorted(kept, key=lambda found: found[0], reverse=True)[:limit]
    lines = []
    for day, latest, older in sorted(kept, key=lambda found: (found[1][0]["item"].lower(), found[1][0]["store"], found[1][0]["unit"])):
        note = history_note(older)
        lines += [format_entry(dict(entry, note="; ".join(part for part in (entry["note"], note) if part))) for entry in latest]
    return lines


def write_recent(project):
    """Write the short copy of the log that the planner reads (the log itself keeps growing every week)."""
    entries, raw = parse_price_log(read(project, LOG))
    full = os.path.join(project, RECENT)
    os.makedirs(os.path.dirname(full), exist_ok=True)
    with open(full + ".tmp", "w", encoding="utf-8") as handle:
        handle.write("\n".join([RECENT_HEADER] + recent_lines(entries) + raw[-RECENT_NOTES:]) + "\n")
    os.replace(full + ".tmp", full)


# --- Matching an item to the log ----------------------------------------------


def stem(word):
    for suffix in ("erna", "arna", "orna", "er", "ar", "or", "en", "et", "na"):
        if word.endswith(suffix) and len(word) - len(suffix) >= 3:
            return word[: -len(suffix)]
    return word


@functools.lru_cache(maxsize=8192)
def word_tuple(name):
    """The words of a name that count when matching, stemmed. Remembered: the log is matched over and over."""
    words = re.findall(r"[a-zåäöéèü]+", name.lower())
    return tuple(stem(word) for word in words if word not in STOP_WORDS and len(word) > 1)


def tokens(name):
    return list(word_tuple(str(name)))


def same_word(first, second):
    if first == second:
        return True
    small, big = sorted((first, second), key=len)
    return len(small) >= 6 and big.startswith(small)  # kyckling ~ kycklingfilé


def names_match(query, item):
    first, second = word_tuple(str(query)), word_tuple(str(item))
    if not first or not second:
        return False
    short, long_ = (first, second) if len(first) <= len(second) else (second, first)
    return all(any(same_word(word, other) for other in long_) for word in short)


def unit_family(unit):
    unit = (unit or "").lower().strip(".")
    if unit in MASS:
        return "mass", MASS[unit]
    if unit in VOLUME:
        return "volume", VOLUME[unit]
    if unit in COUNT:
        return "count", 1
    return None, 1


FRACTIONS = {"½": 0.5, "¼": 0.25, "¾": 0.75, "⅓": 1 / 3, "⅔": 2 / 3, "⅛": 0.125}
NUMBER = r"(?:\d+\s+\d+/\d+|\d+/\d+|\d+\s*[½¼¾⅓⅔⅛]|[½¼¾⅓⅔⅛]|\d+(?:[.,]\d+)?)"
QTY = re.compile(r"^\s*(?:(?:ca\.?|circa|c:a|~)\s*)?(?:(%s)\s*[x×]\s*)?(%s)(?:\s*[-–]\s*(%s))?\s*([A-Za-zåäöÅÄÖ.]*)"
                 % (NUMBER, NUMBER, NUMBER), re.I)


def to_number(text):
    """'1,5' -> 1.5, '1/2' -> 0.5, '1 1/2' and '1½' -> 1.5. None for a fraction with 0 below the line."""
    total = 0.0
    for part in re.sub(r"([½¼¾⅓⅔⅛])", r" \1", text).replace(",", ".").split():
        if part in FRACTIONS:
            total += FRACTIONS[part]
        elif "/" in part:
            top, bottom = part.split("/")
            if float(bottom) == 0:
                return None
            total += float(top) / float(bottom)
        else:
            total += float(part)
    return total


def parse_qty(text):
    """'2 x 400 g' -> (800.0, 'mass'). Fractions ('1/2 st', '1½ dl'), 'ca 2 dl' and a range ('3-4 st', read as the
    larger) work too. None when the amount or unit is not understood."""
    match = QTY.match(str(text or ""))
    if not match:
        return None
    times = to_number(match.group(1)) if match.group(1) else 1.0
    first = to_number(match.group(2))
    last = to_number(match.group(3)) if match.group(3) else first
    if times is None or first is None or last is None:
        return None
    family, factor = unit_family(match.group(4))
    return None if family is None else (max(first, last) * times * factor, family)


def scale(entry, qty_text):
    """(the price for qty_text, True), or (the logged price as it is, False) when the units differ."""
    want = parse_qty(qty_text)
    family, factor = unit_family(entry["unit"])
    if want is None or family is None or want[1] != family:
        return entry["sek"], False
    if family == "count":
        return entry["sek"] * want[0], True
    return entry["sek"] * want[0] / factor, True


def lookup(name, qty, entries, today=None, stores=None):
    """{store: {"sek", "tag", "source"}}: the newest logged price of an item per store, for qty."""
    today = today or date.today()
    newest = {}
    for entry in entries:
        if (stores and entry["store"] not in stores) or not names_match(name, entry["item"]):
            continue
        old = newest.get(entry["store"])
        if old is None or (entry["date"], -entry["sek"]) > (old["date"], -old["sek"]):
            newest[entry["store"]] = entry
    found = {}
    for store, entry in newest.items():
        sek, scaled = scale(entry, qty)
        age = (today - date.fromisoformat(entry["date"])).days
        tag = "ESTIMATED" if not scaled else ("VERIFIED" if age <= FRESH_DAYS else "HISTORICAL")
        found[store] = {"sek": round(sek, 2), "tag": tag,
                        "source": "price log %s: %s, %s" % (entry["date"], entry["item"], price_text(entry))}
    return found


# --- Choosing the stores -------------------------------------------------------


def fallback(item):
    """What an item costs where no price is known: its own estimate, else the highest price seen."""
    if item.get("estimate") is not None:
        return item["estimate"]
    seen = [price for price in item["prices"].values() if price is not None]
    return max(seen) if seen else None


def assign_item(item, subset, primary):
    """Where to buy one item. kind: price (a store in the set has it), estimate, outside or none."""
    if item.get("pin"):
        price = item["prices"].get(item["pin"])
        if price is not None:
            return {"store": item["pin"], "sek": price, "kind": "price"}
        return {"store": item["pin"], "sek": item.get("estimate"),
                "kind": "none" if item.get("estimate") is None else "estimate"}
    options = {store: price for store, price in item["prices"].items() if store in subset and price is not None}
    if options:
        store = min(options, key=lambda name: (options[name], subset.index(name)))
        return {"store": store, "sek": options[store], "kind": "price"}
    if item.get("estimate") is not None:
        return {"store": primary, "sek": item["estimate"], "kind": "estimate"}
    value = fallback(item)
    return {"store": primary, "sek": value, "kind": "none" if value is None else "outside"}


def choose_stores(items, stores, max_stores=2, min_saving=25):
    """Pick up to max_stores stores for the cheapest basket, an extra store only if it saves enough.

    items: [{"id", "prices": {store: sek}, "estimate": sek or None, "pin": store or None}].
    Every set of up to max_stores stores is tried. Going from one store to k stores must save
    min_saving per extra store. Items without a price in the set cost their estimate, else the
    highest price seen, so a set that really has prices wins. Returns the chosen stores (in the
    order given), the primary one, where each item goes, and the cost of the basket.
    """
    stores, items = list(stores), list(items)
    if not stores:
        return {"stores": [], "primary": None, "assign": {}, "cost": 0.0,
                "single": {"store": None, "cost": 0.0}, "all_cost": 0.0}

    def basket(subset):
        total, priced = 0.0, 0
        for item in items:
            if item.get("pin"):
                continue  # costs the same wherever else we go
            options = [price for store, price in item["prices"].items() if store in subset and price is not None]
            if options:
                total, priced = total + min(options), priced + 1
            else:
                total += fallback(item) or 0.0
        return round(total, 2), priced

    limit = max(1, min(int(max_stores), len(stores)))
    best = {}
    for size in range(1, limit + 1):
        options = []
        for order, subset in enumerate(itertools.combinations(stores, size)):
            cost, priced = basket(subset)
            options.append((cost, -priced, order, subset))
        best[size] = min(options)
    size = 1
    for other in range(2, limit + 1):
        if best[size][0] - best[other][0] >= min_saving * (other - size) - 1e-9:
            size = other
    cost, _, _, subset = best[size]

    assign, counts = {}, {store: 0 for store in subset}
    for item in items:
        found = assign_item(item, subset, None)
        if found["kind"] == "price":
            assign[item["id"]] = found
            if found["store"] in counts:
                counts[found["store"]] += 1
    primary = max(subset, key=lambda store: (counts[store], -subset.index(store)))
    for item in items:
        if item["id"] not in assign:
            assign[item["id"]] = assign_item(item, subset, primary)

    everywhere = 0.0
    for item in items:
        if item.get("pin"):
            continue
        options = [price for store, price in item["prices"].items() if store in stores and price is not None]
        everywhere += min(options) if options else (fallback(item) or 0.0)
    return {"stores": list(subset), "primary": primary, "assign": assign, "cost": cost,
            "single": {"store": best[1][3][0], "cost": best[1][0]}, "all_cost": round(everywhere, 2)}


# --- Command line ----------------------------------------------------------------


def merge(project):
    entries, raw = parse_price_log(read(project, OBSERVED))
    added, skipped, rejected = append_new(project, entries)
    return added, skipped, rejected + len(raw)


def main():
    parser = argparse.ArgumentParser(description="Meal Planner price log")
    parser.add_argument("--merge", action="store_true", help="add observed_prices.txt to the price log")
    parser.add_argument("--recent", action="store_true",
                        help="write price_recent.txt, the newest price of each item, for the planner to read")
    parser.add_argument("--show", action="store_true", help="print the price log")
    parser.add_argument("--project", default=ROOT, help=argparse.SUPPRESS)
    args = parser.parse_args()
    if args.merge:
        print("price log: %d added, %d already there, %d rejected" % merge(args.project))
    elif args.recent:
        write_recent(args.project)
        print("wrote " + RECENT)
    else:
        for entry in load_log(args.project):
            print(format_entry(entry))


if __name__ == "__main__":
    sys.exit(main())
