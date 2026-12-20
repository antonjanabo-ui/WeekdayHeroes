#!/usr/bin/env python3
"""Record what the inbox assistant did, for the dashboard.

Runs as a PostToolUse hook on label_thread, unlabel_thread, get_thread,
create_draft and list_labels, and can backfill from session transcripts
(--backfill DIR). It keeps state/activity.json: the labels added and threads
archived, Gmail's own label totals, each sender's unsubscribe link copied
exactly from opened mail, and drafts created. It never opens a link.
Standard library only.
"""

import fcntl
import glob
import html
import json
import os
import re
import sys
from email.utils import parseaddr

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, ROOT)

from agents.inbox import senders  # noqa: E402

LINK = re.compile(r"(?:https?://|mailto:)[^\s<>\"'()\[\]{}]+", re.I)
ANCHOR = re.compile(r"<a\b[^>]*?\bhref\s*=\s*([\"'])(.*?)\1[^>]*>(.*?)</a>", re.I | re.S)
STOP = re.compile(
    r"unsubscri|avregistr|avprenumer"
    r"|(?:avsluta|avbryt)\s+(?:din[a]?\s+|min[a]?\s+)?(?:prenumeration|bevakning|utskick)"
    r"|opt[\s-]?out|sluta\s+(?:att\s+)?(?:få|ta\s+emot)|inte\s+(?:längre\s+)?(?:vill\s+)?(?:få|ta\s+emot)"
    r"|stop\s+receiving|no\s+longer\s+wish|don.?t\s+want\s+to\s+receive|avanmäl|tacka\s+nej",
    re.I,
)
PREFERENCES = re.compile(
    r"preferen|inställningar|hantera\s+(?:din\s+|dina\s+|mina\s+)?(?:prenumeration|utskick|nyhetsbrev|samtycke)"
    r"|manage\s+(?:your\s+|my\s+)?(?:e-?mail\s+)?(?:subscription|settings|preferences)"
    r"|notification\s+settings|e-?mail\s+settings|ändra\s+vilka",
    re.I,
)
STOP_URL = re.compile(r"unsubscri|unsub\b|opt-?out|avregistr|avprenumer", re.I)
PREFERENCES_URL = re.compile(r"preferen|subscription", re.I)


def squash(text):
    return re.sub(r"\s+", " ", re.sub(r"[\u034f\u200b-\u200f\u00ad]", "", text)).strip()


def strip_tags(markup):
    markup = re.sub(r"<(style|script)\b.*?</\1>", " ", markup, flags=re.I | re.S)
    return squash(html.unescape(re.sub(r"<[^>]+>", " ", markup)))


def links_in_text(body):
    """(url, text before, link text, text after) for every link in a plain-text body."""
    found = list(LINK.finditer(body))
    for index, match in enumerate(found):
        start = found[index - 1].end() if index else 0
        end = found[index + 1].start() if index + 1 < len(found) else len(body)
        yield (
            match.group(0).rstrip(".,;:!?"),
            squash(body[start:match.start()][-200:]),
            "",
            squash(body[match.end():end][:90]),
        )


def links_in_html(body):
    previous = 0
    for match in ANCHOR.finditer(body):
        url = html.unescape(match.group(2)).strip()
        if LINK.match(url):
            yield (
                url,
                strip_tags(body[previous:match.start()])[-200:],
                strip_tags(match.group(3)),
                strip_tags(body[match.end():match.end() + 300])[:90],
            )
        previous = match.end()


def score(url, before, label, after):
    """How surely this link stops the mail. Zero means it does not look like it."""
    total = 0
    before = before.rsplit("|", 1)[-1]  # a menu separator ends the text that belongs to this link
    if STOP.search(label):
        total = 100
    else:
        hits = [hit.end() for hit in STOP.finditer(before)]
        if hits:
            total = 90 - (len(before) - hits[-1]) // 4
        after = after.lstrip(" >])*")
        later = STOP.search(after)
        if later:
            lead = before.rstrip(" <[(*")
            carries_on = after[:1].islower()  # "Click here<url> to unsubscribe"
            names_it = later.start() == 0 and (not lead or lead[-1] in ".!?:")  # "<url> Unsubscribe"
            if carries_on or names_it:
                total = max(total, 50 - later.start() // 4)
    if STOP_URL.search(url):
        total += 60
    if not total:
        if PREFERENCES.search(label) or PREFERENCES.search(before[-80:]):
            total = 30
        elif PREFERENCES_URL.search(url):
            total = 20
    return total


def unsubscribe_link(message):
    """(url, what kind, link text) from one mail, or None. The url is copied, never changed."""
    for body, reader in ((message.get("plaintextBody"), links_in_text), (message.get("htmlBody"), links_in_html)):
        best = None
        for url, before, label, after in reader(body or ""):
            points = score(url, before, label, after)
            if points and (best is None or points >= best[0]):
                text = label or before[-60:].strip(" :|-[(<")
                kind = "unsubscribe" if points >= 40 else "preferences"
                best = (points, url, kind, text)
        if best:
            return best[1:]
    return None


def who(message):
    """(address, display name, forwarded) of the real sender."""
    envelope = senders.clean(parseaddr(str(message.get("sender") or ""))[1] or str(message.get("sender") or ""))
    original = senders.original_sender(message.get("snippet"))
    if not original:
        for entry in message.get("addressDisplayNames") or []:
            if senders.clean(entry.get("emailAddress") or "") == envelope:
                return envelope, squash(entry.get("displayName") or ""), False
        return envelope, "", False
    head = squash(html.unescape(str(message.get("plaintextBody") or message.get("snippet") or "")))[:400]
    match = re.search(r"(?:Från|From):\s*([^<]{1,100}?)\s*<", head)
    name = match.group(1).strip("\"' ") if match else ""
    if "@" in name:
        other = re.search(r">\s*(?:För|On behalf of)\s*([^<]{1,100}?)\s*<", head)
        name = other.group(1) if other else ""
    return senders.clean(original), name, True


def saved_threads(note):
    """Threads from a result too large to return, which the app saved to a file instead."""
    saved = re.search(r"saved to:?\s*(/[^\s\"']+)", note)
    path = saved.group(1).rstrip(".,:;") if saved else ""
    if os.sep + "tool-results" + os.sep not in path or not os.path.isfile(path):
        return []
    try:
        with open(path, encoding="utf-8", errors="replace") as handle:
            return find_threads(json.load(handle))
    except ValueError:
        return []


def find_threads(value):
    """Every thread in a tool result, however it is wrapped."""
    if isinstance(value, str):
        try:
            return find_threads(json.loads(value))
        except ValueError:
            return saved_threads(value)
    if isinstance(value, dict):
        if isinstance(value.get("messages"), list):
            return [value]
        value = list(value.values())
    if isinstance(value, list):
        return [thread for item in value for thread in find_threads(item)]
    return []


def record_opened(state, response):
    for thread in find_threads(response):
        for message in thread.get("messages") or []:
            if set(message.get("labelIds") or []) & {"SENT", "DRAFT"} or not message.get("sender"):
                continue
            address, name, forwarded = who(message)
            day = senders.day(message.get("date"))
            found = unsubscribe_link(message)
            known = state["senders"].get(address, {})
            newer = day >= known.get("day", "")
            entry = dict(known)
            if newer:
                entry.update(day=day, thread=thread.get("id", ""), view=thread.get("viewUrl", ""))
            if name and (newer or not entry.get("name")):
                entry["name"] = name
            if found and (newer or not entry.get("unsubscribe")):
                entry.update(unsubscribe=found[0], kind=found[1], link_text=found[2], link_forwarded=forwarded)
            state["senders"][address] = entry


def record_labels(state, tool, data, cache):
    ident = data.get("threadId")
    changed = data.get("labelIds") or []
    if not ident or not changed:
        return
    entry = state["threads"].setdefault(ident, {"labels": [], "archived": False})
    if tool == "label_thread":
        entry["labels"] = sorted(set(entry["labels"]) | {label for label in changed if label != "INBOX"})
        if "INBOX" in changed:
            entry["archived"] = False
    else:
        entry["labels"] = sorted(set(entry["labels"]) - set(changed))
        if "INBOX" in changed:
            entry["archived"] = True
    mails = cache.get(ident)
    if mails:
        best = max(mails, key=lambda mail: (mail.get("forwarded", False), mail.get("day", "")))
        entry.update(sender=best["sender"], forwarded=bool(best.get("forwarded")))


def unwrap(response):
    """The result object of a tool call, however it is wrapped."""
    result = response
    while isinstance(result, (str, list)) or (isinstance(result, dict) and isinstance(result.get("content"), list)):
        if isinstance(result, dict):
            result = result["content"]
        elif isinstance(result, str):
            try:
                result = json.loads(result)
            except ValueError:
                return {}
        else:
            result = next((item.get("text") for item in result if isinstance(item, dict) and "text" in item), {})
    return result if isinstance(result, dict) else {}


def record_totals(state, response):
    """What Gmail itself counts under each of the assistant's labels."""
    for label in unwrap(response).get("labels") or []:
        name = label.get("name") or ""
        if name.startswith(("Action/", "Type/")):
            state["gmail"][name] = {
                "conversations": label.get("threadsTotal", 0), "emails": label.get("messagesTotal", 0)}


def record_draft(state, data, response):
    result = unwrap(response)
    message = result.get("message") if isinstance(result.get("message"), dict) else {}
    ident = result.get("id") or result.get("draftId")
    if ident:
        state["drafts"][ident] = {
            "to": data.get("to"),
            "subject": data.get("subject"),
            "reply_to": data.get("replyToMessageId"),
            "thread": result.get("threadId") or message.get("threadId") or "",
            "view": result.get("viewUrl") or message.get("viewUrl") or "",
        }


def thread_cache(project):
    try:
        with open(os.path.join(project, "state", "cache", "senders.json"), encoding="utf-8") as handle:
            mails = json.load(handle)
    except (OSError, ValueError):
        return {}
    threads = {}
    for mail in mails.values():
        threads.setdefault(mail.get("thread"), []).append(mail)
    return threads


def update(project, calls):
    """Apply (tool, input, response) calls to state/activity.json."""
    folder = os.path.join(project, "state")
    os.makedirs(folder, exist_ok=True)
    cache = thread_cache(project)
    with open(os.path.join(folder, ".activity.lock"), "w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)  # parallel agents run this hook at once
        path = os.path.join(folder, "activity.json")
        try:
            with open(path, encoding="utf-8") as handle:
                state = json.load(handle)
        except (OSError, ValueError):
            state = {}
        for key in ("threads", "senders", "drafts", "gmail"):
            state.setdefault(key, {})
        for tool, data, response in calls:
            name = tool.split("__")[-1]
            if name in ("label_thread", "unlabel_thread"):
                record_labels(state, name, data, cache)
            elif name == "get_thread":
                record_opened(state, response)
            elif name == "create_draft":
                record_draft(state, data, response)
            elif name == "list_labels":
                record_totals(state, response)
        with open(path + ".tmp", "w", encoding="utf-8") as handle:
            json.dump(state, handle, ensure_ascii=False, indent=1)
        os.replace(path + ".tmp", path)
    return state


def transcript_calls(folder):
    """Successful mail calls from every session and agent transcript, oldest first."""
    uses, results = {}, {}
    for path in glob.glob(os.path.join(folder, "*.jsonl")) + glob.glob(os.path.join(folder, "*", "subagents", "*.jsonl")):
        with open(path, encoding="utf-8", errors="replace") as handle:
            for line in handle:
                try:
                    event = json.loads(line)
                    content = event["message"]["content"]
                except (ValueError, KeyError, TypeError):
                    continue
                for block in content if isinstance(content, list) else []:
                    if not isinstance(block, dict):
                        continue
                    if block.get("type") == "tool_use" and block.get("name", "").startswith("mcp__"):
                        uses[block["id"]] = (block["name"], block.get("input") or {})
                    elif block.get("type") == "tool_result" and not block.get("is_error"):
                        # A result can be logged twice, one copy without a time: keep the timed one.
                        ident, stamp = block.get("tool_use_id"), event.get("timestamp") or ""
                        if ident not in results or (stamp and not results[ident][0]):
                            results[ident] = (stamp, block.get("content"))
    for ident, (_, content) in sorted(results.items(), key=lambda item: item[1][0]):
        if ident in uses:
            if isinstance(content, list):
                content = "".join(part.get("text", "") for part in content if isinstance(part, dict))
            yield uses[ident][0], uses[ident][1], content


def main():
    project = os.environ.get("CLAUDE_PROJECT_DIR") or ROOT
    if sys.argv[1:2] == ["--backfill"]:
        state = update(project, transcript_calls(sys.argv[2]))
        links = sum(bool(entry.get("unsubscribe")) for entry in state["senders"].values())
        print("threads %d, senders opened %d, with a link %d, drafts %d"
              % (len(state["threads"]), len(state["senders"]), links, len(state["drafts"])))
    else:
        event = json.load(sys.stdin)
        update(project, [(event.get("tool_name", ""), event.get("tool_input") or {}, event.get("tool_response"))])


if __name__ == "__main__":
    main()
