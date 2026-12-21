"""Recipes the household saves from the dashboard.

  liked   a recipe they cooked and liked: a numbered line under "Favorite Recipes" in agents/meals/README.md
          (the planner's brief), with the whole recipe kept in state/meals/liked.json
  to try  a recipe to test another week: kept in state/meals/to_try.json only. It is not one of the household's
          recipes until it is liked, and the planner may not read the list: it only gets the ones ticked in a
          request.

A recipe's text comes from the planner, which reads other people's pages, and the planner obeys its brief. So
only a cleaned name is written to the README, with the page's address only when the brief already uses that
site (an address in the brief also opens that site to the planner, see tools/meals_policy.py). Standard library
only.
"""

import json
import os
import re
import sys
import unicodedata
from urllib.parse import urlsplit

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from tools import meals_policy  # noqa: E402

README = "agents/meals/README.md"
LIKED = "state/meals/liked.json"
TO_TRY = "state/meals/to_try.json"
SECTION = "## Favorite Recipes"
LINE = re.compile(r"^(\d+)\.\s+(.+?)(?:\s+—\s+(https?://\S+))?(?:\s+\(([^()]*)\))?\s*$")
ADDRESS = re.compile(r"^https://[^\s()<>\[\]\"'`|]{1,250}$")
KEPT = ("name", "n", "use", "note", "why", "serves", "time_min", "baby", "toddler", "matlada", "ingredients", "steps",
        "tips", "source_name", "source_url", "photo_from")


def read_text(project, path):
    try:
        with open(os.path.join(project, path), encoding="utf-8") as handle:
            return handle.read()
    except OSError:
        return ""


def write_text(project, path, text):
    full = os.path.join(project, path)
    os.makedirs(os.path.dirname(full), exist_ok=True)
    with open(full + ".tmp", "w", encoding="utf-8") as handle:
        handle.write(text)
    os.replace(full + ".tmp", full)


def read_list(project, path):
    try:
        found = json.loads(read_text(project, path) or "[]")
    except ValueError:
        return []
    return [entry for entry in found if isinstance(entry, dict) and isinstance(entry.get("key"), str)
            and isinstance(entry.get("name"), str) and isinstance(entry.get("recipe"), dict)] \
        if isinstance(found, list) else []


def write_list(project, path, entries):
    write_text(project, path, json.dumps(entries, ensure_ascii=False, indent=1))


def section(lines):
    """(first line, line after the last) of the favourites in the brief's lines, or None."""
    for number, line in enumerate(lines):
        if line.startswith(SECTION):
            end = next((other for other in range(number + 1, len(lines)) if lines[other].startswith("## ")),
                       len(lines))
            return number + 1, end
    return None


def favourites(project):
    """[{"n", "name", "url", "note"}]: the numbered favourite recipes of the brief."""
    lines = read_text(project, README).splitlines()
    found = section(lines)
    if not found:
        return []
    matches = [LINE.match(line) for line in lines[found[0]:found[1]]]
    return [{"n": int(m.group(1)), "name": m.group(2), "url": m.group(3) or "", "note": m.group(4) or ""}
            for m in matches if m]


def clean_name(text):
    """A recipe's name with nothing that could be read as markup or an address."""
    text = unicodedata.normalize("NFC", str(text or ""))
    text = "".join(char if char.isalnum() or char in " ,.'&+%/-–" else " " for char in text)
    words = [word for word in text.split() if "//" not in word and not word.lower().startswith("www.")]
    name = " ".join(words)[:70].strip(" ,.-–/")
    return name if sum(char.isalpha() for char in name) >= 2 else ""


def key_of(name):
    return re.sub(r"[^a-z0-9åäö]+", "-", clean_name(name).lower()).strip("-")


def allowed_address(project, url):
    """url when it is a plain https address of a site the brief already uses, else ""."""
    if not isinstance(url, str) or not ADDRESS.match(url):
        return ""
    host = (urlsplit(url).hostname or "").lower()
    host = host[4:] if host.startswith("www.") else host
    return url if host in meals_policy.allowed_hosts(project) else ""


def keep(recipe):
    out = {key: recipe[key] for key in KEPT if key in recipe}
    if len(json.dumps(out, ensure_ascii=False)) > 30000:
        raise ValueError("that recipe is too long to save")
    return out


def entry_for(recipe, today):
    name = clean_name(recipe.get("name"))
    if not name:
        raise ValueError("that recipe has no name to save it by")
    return {"key": key_of(name), "name": name, "saved_at": today.isoformat(), "recipe": keep(recipe)}


def in_brief(listed, recipe, key):
    """The favourite this recipe is already: the same name, or the one it follows without changes."""
    return next((f for f in listed if key_of(f["name"]) == key or (f["n"] == recipe.get("n") and
                                                                    recipe.get("use") == "direct")), None)


def like(project, recipe, today):
    """Save a recipe the household liked. Returns what happened, in words."""
    entry = entry_for(recipe, today)
    listed = favourites(project)
    existing = in_brief(listed, recipe, entry["key"])
    to_try = read_list(project, TO_TRY)
    if any(one["key"] == entry["key"] for one in to_try):
        write_list(project, TO_TRY, [one for one in to_try if one["key"] != entry["key"]])
    if existing:
        entry["n"] = existing["n"]
        answer = "It is in your recipes already, as number %d." % existing["n"]
    else:
        text = read_text(project, README)
        lines = text.splitlines()
        found = section(lines)
        if not found:
            raise ValueError("agents/meals/README.md has no \"%s\" heading to add it under" % SECTION)
        entry["n"] = max([f["n"] for f in listed] or [0]) + 1
        url = allowed_address(project, recipe.get("source_url"))
        line = "%d. %s%s (liked, saved %s)" % (entry["n"], entry["name"], " — " + url if url else "",
                                                today.isoformat())
        numbered = [number for number in range(*found) if LINE.match(lines[number])]
        lines.insert(numbered[-1] + 1 if numbered else found[0], line)
        write_text(project, README, "\n".join(lines) + ("\n" if text.endswith("\n") else ""))
        answer = "Added to your recipes as number %d." % entry["n"]
    liked = [one for one in read_list(project, LIKED) if one["key"] != entry["key"]]
    write_list(project, LIKED, liked + [entry])
    return answer


def add_to_try(project, recipe, today):
    """Keep a recipe to test another week. Returns what happened, in words."""
    entry = entry_for(recipe, today)
    if in_brief(favourites(project), recipe, entry["key"]):
        return "It is one of your recipes already."
    to_try = read_list(project, TO_TRY)
    if any(one["key"] == entry["key"] for one in to_try):
        return "It is saved to try already."
    write_list(project, TO_TRY, to_try + [entry])
    return "Saved to try another week."


def remove_to_try(project, key):
    to_try = read_list(project, TO_TRY)
    left = [one for one in to_try if one["key"] != key]
    if len(left) == len(to_try):
        raise ValueError("that recipe is not saved to try")
    write_list(project, TO_TRY, left)
    return "Removed."


def get(project, key):
    """The recipe saved under key, to try or liked, or None."""
    found = next((one for one in read_list(project, TO_TRY) + read_list(project, LIKED) if one["key"] == key), None)
    return dict(found["recipe"], name=found["name"]) if found else None


def load(project):
    return {"liked": read_list(project, LIKED), "to_try": read_list(project, TO_TRY)}


def states(project, plan_recipes):
    """{recipe id: "liked" | "to_try"} for the plan's recipes ({id: recipe}) that are saved already."""
    listed, tries = favourites(project), {one["key"] for one in read_list(project, TO_TRY)}
    out = {}
    for ident, recipe in plan_recipes.items():
        name = clean_name(recipe.get("name"))
        if not name:
            continue
        if in_brief(listed, recipe, key_of(name)):
            out[ident] = "liked"
        elif key_of(name) in tries:
            out[ident] = "to_try"
    return out


def summary(project):
    """What the page shows: the favourites of the brief and the recipes saved to try."""
    return {"favourites": [{"n": f["n"], "name": f["name"], "key": key_of(f["name"])} for f in favourites(project)],
            "to_try": read_list(project, TO_TRY)}
