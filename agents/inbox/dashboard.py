#!/usr/bin/env python3
"""Build Emil's inbox dashboard: digests/dashboard.html.

Reads state/activity.json (what was done), state/actions.yaml (to-dos),
state/subscriptions.yaml, state/labels.json and state/dashboard.json (current
Gmail totals). All of it comes from mail, so every string is escaped and only
web and mail links become clickable. The page loads nothing from the network.

--missing prints newsletter senders that still need their latest mail opened.
Standard library only.
"""

import json
import os
import re
import sys
from datetime import date
from html import escape
from urllib.parse import quote_plus, urlsplit

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

NEWSLETTERS = "Type/Newsletters"
LABELS = [  # name, color of the Gmail label
    ("Action/1 Today", "#fb4c2f"), ("Action/2 This week", "#ffad47"),
    ("Action/3 Later", "#fad165"), ("Action/4 Waiting", "#4a86e8"),
    ("Type/Newsletters", "#8a8a8a"), ("Type/Reference", "#c4c4c4"),
    ("Type/Receipts", "#16a765"), ("Type/Bookings", "#2da2bb"), ("Type/Subscriptions", "#a479e2"),
]
PRIORITIES = {"today": "Today", "week": "This week", "later": "Later", "waiting": "Waiting"}


def parse_list(text):
    """The flat list of key: value maps the assistant writes. Not general YAML."""
    items = []
    for line in text.splitlines():
        if line.startswith("- "):
            items.append({})
            line = "  " + line[2:]
        match = re.match(r"\s+([A-Za-z_]+):\s*(.*)$", line)
        if match and items:
            key, value = match.group(1), match.group(2).strip()
            if len(value) > 1 and value[0] == value[-1] and value[0] in "\"'":
                value = value[1:-1].replace('\\"', '"')
            items[-1][key] = None if value in ("", "null", "~") else value
    return items


def read(project, path, default=""):
    try:
        with open(os.path.join(project, path), encoding="utf-8") as handle:
            return handle.read()
    except OSError:
        return default


def load(project):
    return {
        "activity": json.loads(read(project, "state/activity.json", "{}")),
        "labels": json.loads(read(project, "state/labels.json", "{}")),
        "extra": json.loads(read(project, "state/dashboard.json", "{}")),
        "actions": parse_list(read(project, "state/actions.yaml")),
        "subscriptions": parse_list(read(project, "state/subscriptions.yaml")),
    }


def safe_url(url):
    url = str(url or "").strip()
    return url if urlsplit(url).scheme.lower() in ("https", "http", "mailto") else ""


def link(url, text, css=""):
    url = safe_url(url)
    if not url:
        return ""
    return '<a class="%s" href="%s" target="_blank" rel="noopener noreferrer">%s</a>' % (
        css, escape(url), escape(text))


def label_counts(data):
    """Per label: conversations Emil labeled, how many left the inbox, and others' additions."""
    threads = data["activity"].get("threads", {})
    gmail = data["activity"].get("gmail", {})
    rows = []
    for name, color in LABELS:
        ident = data["labels"].get(name)
        mine = [entry for entry in threads.values() if ident in entry.get("labels", [])]
        now = gmail.get(name, {})
        others = max(now.get("conversations", len(mine)) - len(mine), 0)
        rows.append({
            "name": name, "color": color, "count": len(mine),
            "archived": sum(entry.get("archived", False) for entry in mine),
            "emails": max(now.get("emails", len(mine)) - others, len(mine)), "others": others,
        })
    return rows


def newsletter_senders(data):
    ident = data["labels"].get(NEWSLETTERS)
    known = data["activity"].get("senders", {})
    rows = {}
    for thread, entry in data["activity"].get("threads", {}).items():
        if ident not in entry.get("labels", []) or not entry.get("sender"):
            continue
        row = rows.setdefault(entry["sender"], {
            "address": entry["sender"], "count": 0, "archived": 0, "forwarded": 0, "latest_thread": thread})
        row["count"] += 1
        row["archived"] += bool(entry.get("archived"))
        row["forwarded"] += bool(entry.get("forwarded"))
        row["latest_thread"] = max(row["latest_thread"], thread)  # Gmail ids grow with time
    for address, row in rows.items():
        found = known.get(address, {})
        row.update(
            name=found.get("name") or address, opened=address in known,
            unsubscribe=safe_url(found.get("unsubscribe")), kind=found.get("kind"),
            view=found.get("view"))
    return sorted(rows.values(), key=lambda row: (-row["count"], row["name"].lower()))


def due_text(due, today):
    try:
        days = (date.fromisoformat(due) - today).days
    except (TypeError, ValueError):
        return "No date", ""
    if days < 0:
        return "Overdue since %s" % due, "urgent"
    if days < 2:
        return ("Due today" if days == 0 else "Due tomorrow"), "urgent"
    return "Due %d %s" % (date.fromisoformat(due).day, date.fromisoformat(due).strftime("%b %Y")), ""


def todo_rows(data, today):
    drafts = {draft.get("thread"): draft for draft in data["activity"].get("drafts", {}).values()}
    order = list(PRIORITIES)
    actions = [a for a in data["actions"] if a.get("status") != "done"]
    actions.sort(key=lambda a: (order.index(a.get("priority")) if a.get("priority") in order else 9,
                                a.get("due") or "9999"))
    html = []
    for action in actions:
        priority = action.get("priority") if action.get("priority") in PRIORITIES else "later"
        when, urgent = due_text(action.get("due"), today)
        buttons = link(action.get("link"), "Open", "btn ghost")
        draft = drafts.get(action.get("thread"))
        if draft:
            buttons = link(draft.get("view") or action.get("link"), "Review draft", "btn") + buttons
        html.append(
            '<li class="todo p-%s"><span class="pill">%s</span><div class="what"><p>%s</p>'
            '<small><span class="%s">%s</span>%s</small></div><div class="buttons">%s</div></li>'
            % (priority, PRIORITIES[priority], escape(action.get("title") or "Untitled"), urgent, escape(when),
               escape(" · " + action["from"]) if action.get("from") else "", buttons))
    return len(actions), "".join(html)


def label_rows(rows):
    top = max([row["emails"] for row in rows] + [1])
    html = []
    for row in rows:
        notes = []
        if row["emails"] != row["count"]:
            notes.append("%d conversations" % row["count"])
        if row["archived"]:
            notes.append("%d archived" % row["archived"])
        if row["others"]:
            notes.append("+%d added by you" % row["others"])
        html.append(
            '<div class="bar-row" title="%s: %d emails, %d conversations archived"><span class="name">'
            '<i style="background:%s"></i>%s</span><span class="track"><span class="fill" style="width:%.1f%%"></span>'
            '</span><span class="value">%d</span><span class="note">%s</span></div>'
            % (escape(row["name"]), row["emails"], row["archived"], row["color"], escape(row["name"]),
               100.0 * row["emails"] / top, row["emails"], escape(" · ".join(notes))))
    return "".join(html)


def newsletter_rows(rows):
    html = []
    for row in rows:
        forwarded = row["forwarded"] > 0
        if row["unsubscribe"]:
            parts = urlsplit(row["unsubscribe"])
            domain = parts.netloc or "by email"
            text = "Manage preferences" if row["kind"] == "preferences" else "Unsubscribe"
            action = link(row["unsubscribe"], text + " ↗", "btn") + '<small title="%s">%s</small>' % (
                escape(row["unsubscribe"]), escape(domain))
        else:
            hint = "Unsubscribe in Hotmail" if forwarded else "Use Gmail’s Unsubscribe button"
            action = '<span class="none">No link in the mail</span><small>%s</small>' % hint
        badge = '<span class="badge">via Hotmail</span>' if forwarded else ""
        html.append(
            '<tr data-text="%s" data-forwarded="%d"><td><b>%s</b>%s<small>%s</small></td><td class="num">%d</td>'
            '<td class="num">%d</td><td class="act">%s</td><td>%s</td></tr>'
            % (escape((row["name"] + " " + row["address"]).lower()), forwarded, escape(row["name"]), badge,
               escape(row["address"]), row["count"], row["archived"], action,
               link(row["view"], "Latest mail", "quiet")))
    return "".join(html)


def paid_rows(subscriptions):
    html = []
    for item in subscriptions:
        if item.get("kind") != "paid":
            continue
        amount = item.get("amount_sek")
        money = "%s SEK" % amount if amount else "not in SEK"
        html.append('<li><div><b>%s</b><small>%s</small></div><div class="money">%s<small>%s</small></div></li>' % (
            link(item.get("link"), item.get("vendor") or "?", "quiet") or escape(item.get("vendor") or "?"),
            escape(item.get("why") or ""), escape(money), escape(item.get("cadence") or "")))
    return "".join(html)


def authuser(data):
    for action in data["actions"]:
        match = re.search(r"authuser=([^#&]+)", action.get("link") or "")
        if match:
            return match.group(1)
    return ""


def render(data, today):
    counts = label_counts(data)
    newsletters = newsletter_senders(data)
    open_count, todos = todo_rows(data, today)
    threads = data["activity"].get("threads", {})
    drafts = data["activity"].get("drafts", {})
    draft_items = "".join(
        '<li><div><b>%s</b><small>To %s</small></div>%s</li>' % (
            escape(str(draft.get("subject") or "Draft")),
            escape(", ".join(draft["to"]) if isinstance(draft.get("to"), list) else str(draft.get("to") or "")),
            link(draft.get("view") or "https://mail.google.com/mail/?authuser=%s#drafts" % quote_plus(authuser(data), safe="@."),
                 "Review ↗", "btn"))
        for draft in drafts.values()) or '<li class="empty">No drafts waiting.</li>'
    alerts = "".join(
        '<div class="alert"><b>Suspicious mail</b><span>%s</span>%s</div>' % (
            escape(item.get("text", "")), link(item.get("link"), "View (don’t click its links)", "quiet"))
        for item in data["extra"].get("suspicious", []))
    tiles = [
        ("Conversations labeled", sum(bool(entry.get("labels")) for entry in threads.values())),
        ("Archived", sum(bool(entry.get("archived")) for entry in threads.values())),
        ("Open to-dos", open_count),
        ("Newsletter senders", len(newsletters)),
        ("Drafts to review", len(drafts)),
    ]
    values = {
        "date": "%d %s" % (today.day, today.strftime("%B %Y")),
        "tiles": "".join('<div class="tile"><span>%s</span><b>%s</b></div>' % (escape(k), format(v, ",")) for k, v in tiles),
        "alerts": alerts,
        "todos": todos or '<li class="empty">Nothing to do.</li>',
        "labels": label_rows(counts),
        "drafts": draft_items,
        "paid": paid_rows(data["subscriptions"]) or '<li class="empty">None found.</li>',
        "newsletters": newsletter_rows(newsletters),
        "total": len(newsletters),
        "linked": sum(bool(row["unsubscribe"]) for row in newsletters),
        "notes": "".join("<p>%s</p>" % escape(note) for note in data["extra"].get("notes", [])),
    }
    return PAGE % values


PAGE = """<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'; script-src 'unsafe-inline'; base-uri 'none'; form-action 'none'">
<meta name="referrer" content="no-referrer">
<title>Emil · Inbox dashboard</title>
<style>
:root{--bg:#f4f5f9;--card:#fff;--ink:#14161f;--muted:#676d7e;--line:#e6e8ef;--accent:#4f46e5;--soft:#eef0ff;--shadow:0 1px 2px rgba(16,24,40,.05),0 8px 24px rgba(16,24,40,.05)}
@media (prefers-color-scheme:dark){:root{--bg:#0e1016;--card:#171a23;--ink:#eceef5;--muted:#9aa0b3;--line:#282c3a;--accent:#8b85ff;--soft:#222549;--shadow:none}}
*{box-sizing:border-box;margin:0;padding:0}
body{background:var(--bg);color:var(--ink);font:14px/1.45 -apple-system,BlinkMacSystemFont,"Segoe UI",Inter,Roboto,sans-serif;padding:28px}
.wrap{max-width:1240px;margin:0 auto;display:grid;gap:18px}
header{display:flex;align-items:center;gap:14px}
.avatar{width:48px;height:48px;border-radius:14px;background:linear-gradient(135deg,#4f46e5,#8b5cf6);color:#fff;display:grid;place-items:center;font-size:22px;font-weight:700}
h1{font-size:22px;letter-spacing:-.01em}h2{font-size:15px;margin-bottom:12px}
small{display:block;color:var(--muted);font-size:12px}
header .date{margin-left:auto;color:var(--muted)}
.tiles{display:grid;grid-template-columns:repeat(auto-fit,minmax(130px,1fr));gap:12px}
.tile,.card{background:var(--card);border:1px solid var(--line);border-radius:14px;box-shadow:var(--shadow)}
.tile{padding:14px 16px}.tile span{color:var(--muted);font-size:12px}.tile b{display:block;font-size:28px;letter-spacing:-.02em;margin-top:2px}
.card{padding:18px;min-width:0}
.columns{display:grid;grid-template-columns:minmax(0,1.35fr) minmax(0,1fr);gap:18px;align-items:start}
.stack{display:grid;gap:18px}
ul{list-style:none}
.alert{display:flex;gap:10px;flex-wrap:wrap;align-items:center;border:1px solid #f59e0b66;background:#f59e0b14;border-radius:12px;padding:10px 14px}
.todo{display:grid;grid-template-columns:86px minmax(0,1fr) auto;gap:12px;align-items:center;padding:11px 0 11px 12px;border-top:1px solid var(--line);border-left:3px solid var(--tone)}
.todo p{font-weight:550}
.pill{justify-self:start;font-size:11px;font-weight:650;border-radius:99px;padding:2px 9px;background:color-mix(in srgb,var(--tone) 16%%,transparent);border:1px solid color-mix(in srgb,var(--tone) 55%%,transparent);white-space:nowrap}
.p-today{--tone:#e5391f}.p-week{--tone:#f08c00}.p-later{--tone:#d9b100}.p-waiting{--tone:#3f78e0}
.urgent{color:#e5391f;font-weight:650}
.buttons{display:flex;gap:6px}
.btn{display:inline-block;background:var(--accent);color:#fff;border:1px solid var(--accent);border-radius:8px;padding:4px 11px;font-size:12px;font-weight:600;text-decoration:none;white-space:nowrap}
.btn.ghost{background:transparent;color:var(--accent);border-color:var(--line)}
.btn:hover{filter:brightness(1.1)}
a.quiet{color:var(--accent);text-decoration:none}a.quiet:hover{text-decoration:underline}
.bar-row{display:grid;grid-template-columns:132px minmax(40px,1fr) 40px;column-gap:10px;align-items:center;padding:5px 0}
.bar-row .name{display:flex;align-items:center;gap:7px;font-size:12.5px}
.bar-row i{width:10px;height:10px;border-radius:3px;flex:none}
.track{height:10px}.fill{display:block;height:100%%;min-width:3px;background:var(--accent);border-radius:0 4px 4px 0}
.value{text-align:right;font-weight:650;font-variant-numeric:tabular-nums}
.bar-row .note{grid-column:2 / 4;font-size:11.5px;color:var(--muted)}
.note:empty{display:none}
.plain li{display:flex;justify-content:space-between;gap:12px;align-items:center;padding:9px 0;border-top:1px solid var(--line)}
.money{text-align:right;white-space:nowrap;font-weight:600}
.empty{color:var(--muted)}
.tools{display:flex;gap:12px;align-items:center;flex-wrap:wrap;margin-bottom:8px}
input[type=search]{flex:1;min-width:200px;max-width:340px;padding:8px 12px;border-radius:9px;border:1px solid var(--line);background:var(--bg);color:var(--ink);font:inherit}
.scroll{overflow-x:auto}
table{width:100%%;border-collapse:collapse}
th{text-align:left;font-size:11px;letter-spacing:.06em;text-transform:uppercase;color:var(--muted);font-weight:600;padding:8px 10px;border-bottom:1px solid var(--line)}
td{padding:9px 10px;border-bottom:1px solid var(--line);vertical-align:middle}
td.num,th.num{text-align:right;font-variant-numeric:tabular-nums}
td.act small{margin-top:3px;max-width:230px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.badge{margin-left:8px;font-size:10.5px;font-weight:600;background:var(--soft);color:var(--accent);border-radius:99px;padding:1px 8px}
.none{color:var(--muted);font-size:12.5px}
footer{color:var(--muted);font-size:12px;padding:0 4px 8px}
@media (max-width:980px){.columns{grid-template-columns:1fr}}
@media (max-width:620px){body{padding:14px}.todo{grid-template-columns:1fr}.buttons{justify-content:flex-start}}
</style>
</head>
<body>
<div class="wrap">
<header><div class="avatar">E</div><div><h1>Emil</h1><small>Your Inbox Triage Agent</small></div><span class="date">%(date)s</span></header>
<section class="tiles">%(tiles)s</section>
%(alerts)s
<div class="columns">
<section class="card"><h2>To-do list</h2><ul>%(todos)s</ul></section>
<div class="stack">
<section class="card"><h2>Emails per label</h2>%(labels)s</section>
<section class="card"><h2>Drafts to review</h2><ul class="plain">%(drafts)s</ul></section>
<section class="card"><h2>Paid subscriptions</h2><ul class="plain">%(paid)s</ul></section>
</div>
</div>
<section class="card">
<h2>Newsletters and where to unsubscribe</h2>
<div class="tools"><input type="search" id="find" placeholder="Search sender…" aria-label="Search sender">
<label><input type="checkbox" id="hotmail"> Only forwarded from Hotmail</label>
<small id="shown">%(total)s senders, %(linked)s with a link</small></div>
<div class="scroll"><table><thead><tr><th>Sender</th><th class="num">Emails</th><th class="num">Archived</th><th>Unsubscribe</th><th></th></tr></thead>
<tbody id="rows">%(newsletters)s</tbody></table></div>
</section>
<footer>%(notes)s<p>Unsubscribe links are copied from the mails themselves. Emil has not opened any of them. This page is a file on your computer and is not published.</p></footer>
</div>
<script>
(function(){var find=document.getElementById("find"),only=document.getElementById("hotmail"),shown=document.getElementById("shown"),
rows=[].slice.call(document.querySelectorAll("#rows tr"));
function apply(){var q=find.value.trim().toLowerCase(),n=0;rows.forEach(function(row){
var ok=row.dataset.text.indexOf(q)>-1&&(!only.checked||row.dataset.forwarded==="1");row.hidden=!ok;if(ok)n++;});
shown.textContent=n+" of "+rows.length+" senders";}
find.addEventListener("input",apply);only.addEventListener("change",apply);})();
</script>
</body>
</html>
"""


def main():
    data = load(ROOT)
    if sys.argv[1:] == ["--missing"]:
        for row in newsletter_senders(data):
            if not row["opened"]:
                print(row["latest_thread"], row["address"])
        return
    path = os.path.join(ROOT, "digests", "dashboard.html")
    os.makedirs(os.path.dirname(path), exist_ok=True)
    day = data["extra"].get("date")
    with open(path, "w", encoding="utf-8") as handle:
        handle.write(render(data, date.fromisoformat(day) if day else date.today()))
    newsletters = newsletter_senders(data)
    print("wrote %s: %d newsletter senders, %d with a link, %d not yet opened"
          % (path, len(newsletters), sum(bool(r["unsubscribe"]) for r in newsletters),
             sum(not r["opened"] for r in newsletters)))


if __name__ == "__main__":
    main()
