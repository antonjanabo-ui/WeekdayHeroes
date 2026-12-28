#!/usr/bin/env python3
"""Photos for the recipes of a plan.

  --images   fetch the photo of every recipe of the plan (state/meals/plan.json and
             plan-recipes-<n>.json; the /meals command runs this)

A recipe names the page it is based on (source_url) and, when that page cannot be read, another page
on an allowed recipe site whose photo may stand in (photo_from). This program opens that page, finds
the main photo (og:image, the recipe's schema.org image, twitter:image, or a picture on the page named
like the dish), downloads it and keeps it in state/meals/recipe_images/. The dashboard shows it from
there, so the page itself never loads anything from the network, and says where it came from.

The pages and pictures are other people's material, so every step is careful:
  - the page must pass the meal guard's rules for the planner (https, Matpriskollen or a favourite-recipe
    site, not what robots.txt closes); a redirect must pass them too;
  - the picture may come from any public https host, but only from an address that is public (never this
    computer or the local network), and the program connects to the address it checked. In a Claude
    cloud container the only way out is its proxy, which looks names up itself: there the proxy and the
    environment's allowed hosts decide what can be reached;
  - replies are cut off at a size and a time; a picture must really be a JPEG, PNG or WebP (SVG is refused)
    and large enough to be a photo, not an icon;
  - files are kept under names this program chooses.

Standard library only.
"""

import argparse
import base64
import hashlib
import html.parser
import http.client
import ipaddress
import json
import os
import re
import socket
import ssl
import sys
import time
from datetime import date
from urllib.parse import quote, urljoin, urlsplit

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from agents.meals import plan as plan_module  # noqa: E402
from tools import meals_policy  # noqa: E402

IMAGES = "state/meals/recipe_images"
INDEX = IMAGES + "/index.json"
FILE = re.compile(r"^[0-9a-f]{16}\.(jpg|png|webp)$")
TYPES = {"jpg": "image/jpeg", "png": "image/png", "webp": "image/webp"}
USER_AGENT = "Mozilla/5.0 (compatible; HouseholdMealPlanner/1.0)"
MAX_PAGE = 1500 * 1000
MAX_IMAGE = 4 * 1000 * 1000
MIN_SIDE = (240, 160)  # a photo is at least this wide and this high; anything smaller is an icon
TIME_LIMIT = 25        # seconds for one reply
HOPS = 3               # redirects followed
TRIES = 5              # pictures tried for one recipe
# Words in a picture's address that mean a logo or a placeholder, not the dish.
NOT_A_DISH = re.compile(r"logo|favicon|sprite|avatar|placeholder|/icons?/|default[-_]image|blank\.|pixel\.", re.I)


class Refused(Exception):
    """A page or picture this program will not fetch, with the reason in words."""


# --- Fetching ---------------------------------------------------------------------------------


def is_public(address):
    """True for an address on the open internet: not private, loopback, link-local, multicast or reserved."""
    return address.is_global and not (address.is_multicast or address.is_reserved or address.is_loopback
                                      or address.is_link_local or address.is_unspecified or address.is_private)


def public_addresses(host, resolve=socket.getaddrinfo):
    """The addresses of host, if every one is public (not this computer, not the local network)."""
    try:
        found = resolve(host, 443, type=socket.SOCK_STREAM)
    except OSError:
        raise Refused("%s could not be found" % host)
    addresses = []
    for info in found:
        try:
            address = ipaddress.ip_address(info[4][0])
        except ValueError:
            raise Refused("%s has an address that could not be read" % host)
        mapped = getattr(address, "ipv4_mapped", None)
        if not is_public(mapped or address):
            raise Refused("%s points at a non-public address" % host)
        if str(address) not in addresses:
            addresses.append(str(address))
    if not addresses:
        raise Refused("%s could not be found" % host)
    return addresses


class Pinned(http.client.HTTPSConnection):
    """An https connection that goes to addresses already checked, and still checks the certificate."""

    def __init__(self, host, addresses, timeout):
        super().__init__(host, 443, timeout=timeout, context=ssl.create_default_context())
        self.addresses = addresses

    def connect(self):
        last = None
        for address in self.addresses:
            try:
                sock = socket.create_connection((address, 443), self.timeout)
                self.sock = self._context.wrap_socket(sock, server_hostname=self.host)
                return
            except OSError as error:
                last = error
        raise last or OSError("no address to connect to")


def cloud_proxy(env=None):
    """The split address of a Claude cloud container's proxy, or None anywhere else."""
    env = os.environ if env is None else env
    if env.get("CLAUDE_CODE_REMOTE") != "true":
        return None
    found = urlsplit(env.get("HTTPS_PROXY") or env.get("https_proxy") or "")
    return found if found.hostname else None


def tunnelled(host, proxy, timeout):
    """An https connection to host through the proxy; the certificate is checked against host."""
    headers = {}
    if proxy.username:
        login = "%s:%s" % (proxy.username, proxy.password or "")
        headers["Proxy-Authorization"] = "Basic " + base64.b64encode(login.encode()).decode()
    connection = http.client.HTTPSConnection(proxy.hostname, proxy.port or 80, timeout=timeout,
                                             context=ssl.create_default_context())
    connection.set_tunnel(host, 443, headers)
    return connection


def host_of(url):
    try:
        parts = urlsplit(url)
        host, port = (parts.hostname or "").lower().rstrip("."), parts.port
    except ValueError:
        raise Refused("that address could not be read")
    if parts.scheme != "https" or not host or "." not in host:
        raise Refused("only https addresses are fetched")
    if parts.username is not None or parts.password is not None or port not in (None, 443):
        raise Refused("the address may not carry a login or a port")
    try:
        ipaddress.ip_address(host)
    except ValueError:
        return host
    raise Refused("an address made of numbers is not fetched")


def target_of(parts):
    """The path and query of a split address, percent-encoded: a request line may only hold ASCII."""
    safe = "/%:@!$&'()*+,;=-._~"
    return quote(parts.path or "/", safe=safe) + ("?" + quote(parts.query, safe=safe + "?") if parts.query else "")


def fetch(url, accept, limit, page_rules=None, truncate=False, resolve=socket.getaddrinfo, connect=Pinned):
    """(bytes, content type, final address) of an https address, following a few redirects.

    page_rules(url) returns the reason a page may not be fetched (or None); pictures have no such rule.
    A reply over the limit is cut off with truncate (a page's start holds what we need), else refused.
    """
    for _ in range(HOPS + 1):
        host = host_of(url)
        reason = page_rules(url) if page_rules else None
        if reason:
            raise Refused(reason)
        # A test that hands in its own network never goes to the real proxy.
        proxy = cloud_proxy() if connect is Pinned and resolve is socket.getaddrinfo else None
        connection = tunnelled(host, proxy, 10) if proxy else connect(host, public_addresses(host, resolve), 10)
        try:
            connection.request("GET", target_of(urlsplit(url)), headers={
                "User-Agent": USER_AGENT, "Accept": accept, "Accept-Encoding": "identity"})
            reply = connection.getresponse()
            if reply.status in (301, 302, 303, 307, 308) and reply.getheader("Location"):
                url = urljoin(url, reply.getheader("Location"))
                continue
            if reply.status != 200:
                raise Refused("%s answered %s%s" % (host, reply.status, " (it blocks automated readers)"
                                                    if reply.status in (401, 403, 429) else ""))
            if (reply.getheader("Content-Encoding") or "identity").lower() != "identity":
                raise Refused("%s sent a compressed reply" % host)
            data, started = b"", time.monotonic()
            while len(data) <= limit:
                chunk = reply.read(65536)
                if not chunk:
                    break
                data += chunk
                if time.monotonic() - started > TIME_LIMIT:
                    raise Refused("%s was too slow" % host)
            if len(data) > limit:
                if not truncate:
                    raise Refused("the reply from %s is too large" % host)
                data = data[:limit]
            return data, (reply.getheader("Content-Type") or "").split(";")[0].strip().lower(), url
        except (OSError, http.client.HTTPException, ValueError) as error:
            raise Refused("%s could not be read (%s)" % (host, type(error).__name__))
        finally:
            connection.close()
    raise Refused("too many redirects")


# --- Finding the photo -------------------------------------------------------------------------


class Meta(html.parser.HTMLParser):
    """Collects what a recipe page says about its picture."""

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.og, self.twitter, self.ld, self.pictures = [], [], [], []
        self._script = None

    def handle_starttag(self, tag, attrs):
        attrs = {key.lower(): value or "" for key, value in attrs}
        if tag == "meta":
            name = (attrs.get("property") or attrs.get("name") or "").lower()
            if name in ("og:image", "og:image:secure_url", "og:image:url"):
                self.og.append(attrs.get("content", ""))
            elif name in ("twitter:image", "twitter:image:src"):
                self.twitter.append(attrs.get("content", ""))
        elif tag == "script" and "ld+json" in attrs.get("type", "").lower():
            self._script = []
        elif tag == "img":
            for key in ("src", "data-src", "data-lazy-src", "data-original"):
                if attrs.get(key):
                    self.pictures.append(attrs[key])
            listed = (attrs.get("srcset") or attrs.get("data-srcset") or "").strip()
            if listed:  # candidates are split at a comma and a space: an address may hold commas of its own
                first = re.split(r",\s+", listed)[0].split()
                if first:
                    self.pictures.append(first[0])

    def handle_data(self, data):
        if self._script is not None:
            self._script.append(data)

    def handle_endtag(self, tag):
        if tag == "script" and self._script is not None:
            try:
                self.ld.append(json.loads("".join(self._script)))
            except ValueError:
                pass
            self._script = None


def recipe_images(data):
    """The image addresses of the Recipe nodes in a piece of schema.org JSON."""
    found = []

    def walk(node):
        if isinstance(node, list):
            for item in node:
                walk(item)
        elif isinstance(node, dict):
            kind = node.get("@type")
            if "Recipe" in (kind if isinstance(kind, list) else [kind]):
                found.extend(image_urls(node.get("image")))
            for value in node.values():
                if isinstance(value, (dict, list)):
                    walk(value)

    def image_urls(value):
        if isinstance(value, str):
            return [value]
        if isinstance(value, dict):
            return image_urls(value.get("url") or value.get("contentUrl"))
        if isinstance(value, list):
            return [url for item in value for url in image_urls(item)]
        return []

    walk(data)
    return found


def candidates(page, base, dish="", skip=()):
    """Picture addresses on a recipe page, best first. skip holds the site's own default picture."""
    parser = Meta()
    try:
        parser.feed(page)
        parser.close()
    except Exception:  # broken markup must never stop the week's plan
        pass
    words = [word for word in re.findall(r"[a-zåäö]{4,}", dish.lower())]
    named = [url for url in parser.pictures if any(word in url.lower() for word in words)]
    try:
        schema = recipe_images(parser.ld)[:2]
    except Exception:  # absurdly nested data on a page
        schema = []
    ordered = parser.og + schema + parser.twitter + named
    found = []
    for raw in ordered:
        try:
            url = urljoin(base, raw.strip()).split("#")[0]
        except ValueError:
            continue
        if url.startswith("https://") and url not in found and url not in skip and not NOT_A_DISH.search(url):
            found.append(url)
    return found


def sniff(data):
    """jpg, png or webp, judged by the first bytes and not by what the sender says; else None."""
    if data.startswith(b"\xff\xd8\xff"):
        return "jpg"
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "png"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "webp"
    return None


def dimensions(data, kind):
    """(width, height) read from the file's header, or None."""
    try:
        if kind == "png":
            return int.from_bytes(data[16:20], "big"), int.from_bytes(data[20:24], "big")
        if kind == "webp":
            chunk = data[12:16]
            if chunk == b"VP8X":
                return 1 + int.from_bytes(data[24:27], "little"), 1 + int.from_bytes(data[27:30], "little")
            if chunk == b"VP8 ":
                return int.from_bytes(data[26:28], "little") & 0x3FFF, int.from_bytes(data[28:30], "little") & 0x3FFF
            if chunk == b"VP8L":
                bits = int.from_bytes(data[21:25], "little")
                return (bits & 0x3FFF) + 1, ((bits >> 14) & 0x3FFF) + 1
            return None
        position = 2  # jpeg: walk the segments to the frame header
        while position + 9 < len(data):
            if data[position] != 0xFF:
                position += 1
                continue
            marker = data[position + 1]
            if marker in (0xD8, 0x01) or 0xD0 <= marker <= 0xD7 or marker == 0xFF:
                position += 1 if marker == 0xFF else 2
                continue
            if 0xC0 <= marker <= 0xCF and marker not in (0xC4, 0xC8, 0xCC):
                return int.from_bytes(data[position + 7:position + 9], "big"), int.from_bytes(data[position + 5:position + 7], "big")
            position += 2 + int.from_bytes(data[position + 2:position + 4], "big")
    except (IndexError, ValueError):
        pass
    return None


def check_picture(data, kind):
    """None when the bytes are a photo worth keeping, else the reason not."""
    if kind is None:
        return "it is not a JPEG, PNG or WebP picture"
    size = dimensions(data, kind)
    if size is None:
        return None if len(data) >= 8000 else "it is too small to be a photo"
    if size[0] < MIN_SIDE[0] or size[1] < MIN_SIDE[1]:
        return "it is only %dx%d pixels, so it is an icon, not a photo" % size
    return None


# --- The cache ------------------------------------------------------------------------------------


def key_of(page):
    return hashlib.sha256(page.encode("utf-8")).hexdigest()[:16]


def photo_page(recipe):
    """The address whose photo a recipe shows: photo_from, else the page it is based on."""
    for name in ("photo_from", "source_url"):
        value = recipe.get(name) if isinstance(recipe, dict) else None
        if isinstance(value, str) and value.startswith("https://"):
            return value
    return None


def read_index(project):
    try:
        with open(os.path.join(project, INDEX), encoding="utf-8") as handle:
            data = json.load(handle)
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def write_file(project, path, data):
    full = os.path.join(project, path)
    os.makedirs(os.path.dirname(full), exist_ok=True)
    with open(full + ".tmp", "wb") as handle:
        handle.write(data)
    os.replace(full + ".tmp", full)


def image_for(project, recipe, index=None):
    """What the page needs to show a recipe's photo, or why there is none: {file, credit, page, note}."""
    page = photo_page(recipe)
    if page is None:
        return {"file": None, "note": "This recipe has no source page to take a photo from."}
    entry = (index if index is not None else read_index(project)).get(key_of(page))
    if not isinstance(entry, dict):
        return {"file": None, "page": page, "note": "No photo has been fetched yet (the /meals command does it)."}
    name = entry.get("file")
    if isinstance(name, str) and FILE.match(name) and os.path.exists(os.path.join(project, IMAGES, name)):
        return {"file": name, "credit": entry.get("credit", ""), "page": page, "note": ""}
    return {"file": None, "page": page, "note": str(entry.get("error") or "No photo was found on that page.")[:200]}


def images_for_plan(project, plan):
    """{recipe id: image_for(...)} for the recipes of a plan."""
    recipes = plan.get("recipes") if isinstance(plan, dict) else None
    if not isinstance(recipes, list):
        return {}
    index = read_index(project)
    return {recipe["id"]: image_for(project, recipe, index) for recipe in recipes
            if isinstance(recipe, dict) and isinstance(recipe.get("id"), str)}


def read_image(project, name):
    """The bytes and content type of a cached photo, or None. Names that are not ours are refused."""
    if not isinstance(name, str) or not FILE.match(name):
        return None
    try:
        with open(os.path.join(project, IMAGES, name), "rb") as handle:
            return handle.read(), TYPES[name.rsplit(".", 1)[1]]
    except OSError:
        return None


def fetch_photo(project, page, dish, rules, get=fetch, fronts=None):
    """Fetch the main photo of a recipe page: (file name, picture address) or raises Refused.

    fronts remembers each site's front-page pictures for the run, so a site is asked once.
    """
    fronts = {} if fronts is None else fronts
    body, content_type, final = get(page, "text/html,application/xhtml+xml", MAX_PAGE, rules, True)
    if content_type not in ("text/html", "application/xhtml+xml", ""):
        raise Refused("that page is not a web page")
    found = candidates(body.decode("utf-8", "replace"), final, dish)
    if found:
        host = urlsplit(final).hostname
        if host not in fronts:
            try:  # a picture the site's front page uses too is its logo or default, not this dish
                front, _, _ = get("https://%s/" % host, "text/html", MAX_PAGE, rules, True)
                fronts[host] = tuple(candidates(front.decode("utf-8", "replace"), "https://%s/" % host)[:1])
            except Refused:
                fronts[host] = ()
        found = [url for url in found if url not in fronts[host]]
    problems = []
    for url in found[:TRIES]:
        try:
            data, _, _ = get(url, "image/jpeg,image/png,image/webp;q=0.9", MAX_IMAGE)
        except Refused as error:
            problems.append(str(error))
            continue
        kind = sniff(data)
        reason = check_picture(data, kind)
        if reason:
            problems.append("%s: %s" % (urlsplit(url).hostname, reason))
            continue
        name = "%s.%s" % (key_of(page), kind)
        write_file(project, IMAGES + "/" + name, data)
        return name, url
    raise Refused(problems[0] if problems else "the page names no photo")


def fetch_all(project, plan, today=None, get=fetch, log=print):
    """Fetch the photos of a plan's recipes into the cache and prune the rest. Returns {id: file or None}."""
    today = (today or date.today()).isoformat()
    rules = lambda url: meals_policy.check("WebFetch", {"url": url}, project, meals_policy.MEAL_AGENT)  # noqa: E731
    index, out, keep, fronts = read_index(project), {}, set(), {}
    for recipe in plan.get("recipes", []) if isinstance(plan, dict) else []:
        if not isinstance(recipe, dict) or not isinstance(recipe.get("id"), str):
            continue
        page = photo_page(recipe)
        if page is None:
            out[recipe["id"]] = None
            log("%s | %s | no source page" % (recipe["id"], recipe.get("name", "")))
            continue
        key = key_of(page)
        keep.add(key)
        host = urlsplit(page).hostname or ""
        have = image_for(project, recipe, index)
        if have["file"]:
            out[recipe["id"]] = have["file"]
            log("%s | %s | photo already saved" % (recipe["id"], host))
            continue
        try:
            name, picture = fetch_photo(project, page, str(recipe.get("name", "")), rules, get, fronts)
            index[key] = {"page": page, "image": picture, "file": name, "credit": host.replace("www.", ""),
                          "fetched": today}
            out[recipe["id"]] = name
            log("%s | %s | photo saved" % (recipe["id"], host))
        except Exception as error:  # one page or picture must never stop the other recipes
            reason = str(error) if isinstance(error, Refused) else "something unexpected happened (%s)" % type(error).__name__
            index[key] = {"page": page, "error": "Could not fetch it: %s." % reason.rstrip("."), "fetched": today}
            out[recipe["id"]] = None
            log("%s | %s | no photo: %s" % (recipe["id"], host, reason))
    for stale in [key for key in index if key not in keep]:
        index.pop(stale)
    used = {entry.get("file") for entry in index.values() if isinstance(entry, dict)}
    try:
        names = os.listdir(os.path.join(project, IMAGES))
    except OSError:
        names = []
    for name in names:  # pictures of earlier plans, and anything left behind by a stopped run
        if FILE.match(name) and name not in used:
            try:
                os.remove(os.path.join(project, IMAGES, name))
            except OSError:
                pass
    write_file(project, INDEX, json.dumps(index, ensure_ascii=False, indent=1).encode("utf-8"))
    return out


def main():
    parser = argparse.ArgumentParser(description="Photos for the recipes of the plan")
    parser.add_argument("--images", action="store_true", help="fetch the photos of state/meals/plan.json")
    parser.add_argument("--project", default=ROOT, help=argparse.SUPPRESS)
    args = parser.parse_args()
    if not args.images:
        parser.print_help()
        return 0
    plan = plan_module.load_plan(args.project)[0]  # plan.json with the recipes of plan-recipes-<n>.json
    if not isinstance(plan, dict):
        print("there is no plan to fetch photos for (state/meals/plan.json)")
        return 1
    found = fetch_all(args.project, plan)
    print("%d of %d recipes have a photo" % (sum(1 for name in found.values() if name), len(found)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
