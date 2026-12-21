"""What the meal planner agent may do: which files it writes and which sites it fetches.

check() returns why a tool call must be blocked, or None to leave it to the normal permission
prompts. tools/guard_hook.py applies it after the mail rules. Only the meal-planner agent is
held to these rules; the rest of the session is not.

The agent reads pasted deals and web pages written by others. If one of them tried to steer
it, the most it could do is write a bad plan: it cannot write other files, it can only fetch
pages from Matpriskollen (the one price site) and the favourite-recipe sites, and it can only
read the meal planner's own files. The read rule applies where the hook is asked about Read:
the run the dashboard starts (agents/meals/runner.py) asks it. Standard library only.
"""

import json
import os
import posixpath
import re
from urllib.parse import unquote, urlsplit

MEAL_AGENT = "meal-planner"

WRITABLE = ("plan.json", "reprice.json", "observed_prices.txt")
# A plan with three recipes for each meal has about a dozen, too many for one file write: the recipes
# are written a few at a time, one file per meal to cook (see agents/meals/plan.py, load_plan).
RECIPE_FILE = re.compile(r"plan-recipes-[1-9][0-9]?\.json")
SHOP_HOSTS = ("matpriskollen.se",)
# What matpriskollen.se's robots.txt asks automated readers to stay out of (a prefix match, as in robots.txt).
SHOP_BLOCKED = ("/api", "/login", "/create-account", "/konto", "/auth", "/favorites", "/minainkop",
                "/inkopslistor", "/bevakningar", "/sharedlist", "/family-invite", "/deal", "/sok",
                "/test-startsida", "/aktuellt-api")
# The pages that show Matpriskollen's own default area (Falkenberg), not the household's: the front page,
# the offer and category lists, and a chain's front page. The planner reads the stores of the household's
# area instead: /butiker/<store> and /mataffarer/<chain>/<city>.
SHOP_DEFAULT_AREA = ("/erbjudanden", "/kategorier")
README = os.path.join("agents", "meals", "README.md")
# What the agent may read: the meal planner's code and brief, its data, and the project's notes. The recipes
# saved to try are not part of the household's recipes: it gets the ones ticked in the request instead.
READABLE_FOLDERS = (("agents", "meals"), ("state", "meals"))
READABLE_FILES = ("CLAUDE.md", "README.md", os.path.join(".claude", "agents", "meal-planner.md"))
UNREADABLE = ("to_try.json",)


def check(tool_name, tool_input, project_dir, agent_type=None):
    """Return the reason to block this call, or None."""
    if agent_type != MEAL_AGENT:
        return None
    if tool_name == "Read":
        return _check_read(tool_input, project_dir)
    if tool_name in ("Write", "Edit", "NotebookEdit"):
        return _check_file(tool_name, tool_input, project_dir)
    if tool_name == "WebFetch":
        return _check_fetch(tool_input, project_dir)
    if tool_name == "WebSearch":
        return _check_search(tool_input, project_dir)
    return None


def _check_read(args, project_dir):
    root = os.path.realpath(project_dir)
    target = os.path.realpath(os.path.join(root, str(args.get("file_path", ""))))
    path = os.path.relpath(target, root)
    parts = path.split(os.sep)
    if path in READABLE_FILES or (len(parts) > 2 and tuple(parts[:2]) in READABLE_FOLDERS
                                  and parts[-1].lower() not in UNREADABLE):
        return None
    return "the meal planner only reads agents/meals/, state/meals/ (not to_try.json) and the project's notes."


def _check_file(tool_name, args, project_dir):
    if tool_name != "Write":
        return "the meal planner only writes whole files with Write."
    root = os.path.realpath(project_dir)
    target = os.path.realpath(os.path.join(root, str(args.get("file_path", ""))))
    parts = os.path.relpath(target, root).split(os.sep)
    if not (len(parts) == 3 and parts[:2] == ["state", "meals"]
            and (parts[2] in WRITABLE or RECIPE_FILE.fullmatch(parts[2]))):
        return "the meal planner may only write %s and plan-recipes-<n>.json in state/meals/." % ", ".join(WRITABLE)
    if parts[2].endswith(".json"):
        try:
            if not isinstance(json.loads(str(args.get("content", ""))), dict):
                raise ValueError
        except ValueError:
            return "%s must be a JSON object." % parts[2]
    return None


def allowed_hosts(project_dir):
    """Matpriskollen, plus the sites of the favourite recipes in the README."""
    hosts = set(SHOP_HOSTS)
    try:
        with open(os.path.join(project_dir, README), encoding="utf-8") as handle:
            text = handle.read()
    except OSError:
        return hosts
    for host in re.findall(r"https?://([^/\s)>\]]+)", text):
        host = host.lower().split("@")[-1].split(":")[0]
        hosts.add(host[4:] if host.startswith("www.") else host)
    return hosts


def postcodes(project_dir):
    """The household's postcode(s) from the request and the saved preferences, as five digits."""
    found = set()
    for name in ("request.json", "preferences.json"):
        try:
            with open(os.path.join(project_dir, "state", "meals", name), encoding="utf-8") as handle:
                value = json.load(handle).get("postcode")
        except (OSError, ValueError, AttributeError):
            continue
        digits = re.sub(r"\D", "", value) if isinstance(value, str) else ""
        if len(digits) == 5:
            found.add(digits)
    return found


def _leaks_postcode(text, project_dir):
    """True when text holds the household's postcode, written 41318, 413 18 or 413-18."""
    for code in postcodes(project_dir):
        if re.search(r"(?<!\d)%s[\s\-+]*%s(?!\d)" % (code[:3], code[3:]), text):
            return True
    return False


LEAK = ("the household's postcode must not be sent out in a search or a web address: compare it with the "
        "postcodes you read on the store pages instead.")


def _check_search(args, project_dir):
    text = " ".join(str(value) for value in args.values() if isinstance(value, (str, int, float)))
    return LEAK if _leaks_postcode(unquote(text), project_dir) else None


def _check_fetch(args, project_dir):
    try:
        parts = urlsplit(str(args.get("url", "")).strip())
        host, port = (parts.hostname or "").lower().rstrip("."), parts.port
    except ValueError:
        return "that address could not be read."
    if parts.scheme != "https":
        return "only https pages may be fetched."
    if _leaks_postcode(unquote(unquote(str(args.get("url", "")))), project_dir):
        return LEAK
    if parts.username is not None or parts.password is not None or port not in (None, 443):
        return "the address may not carry a login or a port."
    if not any(host == name or host.endswith("." + name) for name in allowed_hosts(project_dir)):
        return "%s is not Matpriskollen or a favourite-recipe site (see agents/meals/README.md)." % (host or "that address")
    if any(host == name or host.endswith("." + name) for name in SHOP_HOSTS):
        path = _clean_path(parts.path)
        if any(path.startswith(blocked) for blocked in SHOP_BLOCKED):
            return "matpriskollen.se asks automated readers to stay out of that part of the site (its robots.txt)."
        if (path == "/" or any(path.startswith(shown) for shown in SHOP_DEFAULT_AREA)
                or re.fullmatch(r"/mataffarer(/[^/]+)?", path)):
            return ("that page shows Matpriskollen's default area (Falkenberg), not the household's: read the store "
                    "pages under /butiker/ and the chain pages /mataffarer/<chain>/<city> named in the request.")
    return None


def _clean_path(path):
    """The path as a server would read it: escapes decoded, slashes and dots resolved, lower case."""
    for _ in range(3):
        path = unquote(path)
    path = re.sub(r"/+", "/", "/" + path.replace("\\", "/"))
    return posixpath.normpath(path).lower() if path != "/" else path
