"""What the assistant may do with Gmail, Google Calendar and files.

check() returns why a tool call must be blocked, or None to leave it to the
normal permission prompts. It only reads: approval records, state/labels.json
and the state/DRY_RUN flag. tools/guard_hook.py applies it before each call.
Standard library only, so it runs on the system Python.
"""

import json
import os
import re

INBOX_AGENT = "inbox-assistant"

GMAIL_SERVERS = frozenset({"df89fcda-56cb-42ba-841a-54f0ed1a9d3b", "claude_ai_Gmail"})
CALENDAR_SERVERS = frozenset(
    {"ce3a7a61-8a83-4271-80d8-c3072fc41fb8", "claude_ai_Google_Calendar"}
)

GMAIL_READ = frozenset(
    {"search_threads", "get_thread", "get_message", "list_labels", "list_drafts", "get_draft"}
)
GMAIL_CHANGE = frozenset({"create_label", "label_thread", "unlabel_thread", "create_draft"})

# Tool names only Gmail uses: still guarded if the connector returns under a new id.
GMAIL_ONLY = frozenset(
    {
        "search_threads", "get_thread", "list_drafts", "get_draft",
        "label_thread", "unlabel_thread", "label_message", "unlabel_message",
        "update_message_labels", "create_draft", "update_draft", "delete_draft",
        "trash_thread", "trash_message", "untrash_thread", "untrash_message",
        "mark_thread_spam", "mark_message_spam", "unmark_thread_spam", "unmark_message_spam",
        "apply_sensitive_thread_label", "apply_sensitive_message_label",
        "download_gmail_attachment", "delete_label",
    }
)

# Blocked on every server. Claude's own session tools (ccd_*) are not mail.
NEVER = frozenset(
    {
        "send_message", "send_email", "reply", "reply_now", "forward", "forward_email",
        "delete_email", "trash_email", "empty_trash",
    }
)

CALENDAR_READ = frozenset(
    {"list_calendars", "list_events", "search_events", "get_event", "suggest_time"}
)
CALENDAR_CHANGE = frozenset({"create_event", "update_event", "delete_event", "respond_to_event"})

REMINDER_FIELDS = frozenset(
    {
        "summary", "startTime", "endTime", "allDay", "description", "availability", "timeZone",
        "colorId", "useDefaultReminders", "overrideReminders", "visibility", "notificationLevel",
    }
)
DRAFT_FIELDS = frozenset({"to", "cc", "subject", "body", "replyToMessageId"})
OWN_LABEL_PREFIXES = ("Action/", "Type/")

GMAIL_LINK = "https://mail.google.com/"
LINK = re.compile(r"(?:https?://|www\.)[^\s\"'<>]*", re.IGNORECASE)
HREF = re.compile(r"href\s*=", re.IGNORECASE)


def check(tool_name, tool_input, project_dir, agent_type=None):
    """Return the reason to block this call, or None."""
    if tool_name in ("Write", "Edit", "NotebookEdit"):
        if agent_type != INBOX_AGENT:
            return None
        return _check_file(tool_name, tool_input, project_dir)

    parts = tool_name.split("__")
    if len(parts) < 3 or parts[0] != "mcp":
        return None
    server, tool = "__".join(parts[1:-1]), parts[-1]
    if server.startswith("ccd_"):
        return None
    if tool in NEVER:
        return "sending, forwarding and deleting mail are never allowed. Save a draft instead."
    if server in GMAIL_SERVERS or tool in GMAIL_ONLY:
        return _check_gmail(tool, tool_input, project_dir, agent_type)
    if server in CALENDAR_SERVERS or tool in CALENDAR_CHANGE:
        return _check_calendar(tool, tool_input, project_dir, agent_type)
    return None


# --- Gmail -----------------------------------------------------------------


def _check_gmail(tool, args, project_dir, agent_type):
    if tool in GMAIL_READ:
        return None
    if tool not in GMAIL_CHANGE:
        return "%s is not an allowed Gmail action." % tool
    if _dry_run(project_dir):
        return "this is a dry run (state/DRY_RUN exists), so Gmail must not change."
    if tool == "create_draft":
        return _check_draft(args, project_dir)
    if tool == "create_label":
        return "only the /inbox skill creates labels." if agent_type == INBOX_AGENT else None
    return _check_labels(tool, args, project_dir, agent_type)


def _check_labels(tool, args, project_dir, agent_type):
    label_ids = args.get("labelIds")
    if not isinstance(label_ids, list) or not label_ids:
        return "labelIds must be a non-empty list."
    own = own_label_ids(project_dir)
    for label_id in label_ids:
        if label_id == "INBOX":
            if tool == "unlabel_thread" and not archive_approved(project_dir, args.get("threadId")):
                return (
                    "archiving needs an approvals/archive-*.md marked 'status: approved' "
                    "that lists this thread."
                )
        elif label_id == "UNREAD":
            if agent_type == INBOX_AGENT:
                return "the assistant leaves read state alone."
        elif not str(label_id).startswith("Label_"):
            return "the %s label may not be changed (adding TRASH or SPAM deletes mail)." % label_id
        elif agent_type == INBOX_AGENT and label_id not in own:
            return "%s is not one of the assistant's own labels (state/labels.json)." % label_id
    return None


def own_label_ids(project_dir):
    try:
        labels = json.loads(_read(os.path.join(project_dir, "state", "labels.json")))
        return {value for name, value in labels.items() if name.startswith(OWN_LABEL_PREFIXES)}
    except (ValueError, AttributeError):
        return set()


def _check_draft(args, project_dir):
    extra = sorted(key for key, value in args.items() if key not in DRAFT_FIELDS and value)
    if extra:
        return "drafts are plain text to named recipients; remove %s." % ", ".join(extra)
    if not (args.get("to") and args.get("subject") and args.get("body")):
        return "a draft needs to, subject and body."
    wanted = (
        _addresses(args["to"]),
        _addresses(args.get("cc")),
        args["subject"].strip(),
        _body(args["body"]),
        args.get("replyToMessageId") or "",
    )
    if any(draft_record(text) == wanted for text in _records(project_dir, "draft-")):
        return None
    return (
        "write the review record first: approvals/draft-<name>.md with exactly this to, cc, "
        "subject and body, plus a thread summary and a reason."
    )


def draft_record(text):
    """(to, cc, subject, body, reply id) from a complete review record, else None."""
    head, marker, body = text.replace("\r\n", "\n").partition("\n## Body\n")
    if not marker:
        return None
    filled, section = set(), None
    for line in head.split("\n"):
        if line.startswith("## "):
            section = line[3:].strip()
        elif section and line.strip():
            filled.add(section)
    if not {"Thread summary", "Reason"} <= filled:
        return None
    fields = front_matter(head)
    return (
        _addresses(fields.get("to")),
        _addresses(fields.get("cc")),
        fields.get("subject", ""),
        _body(body),
        fields.get("reply_to_message_id", ""),
    )


def _addresses(value):
    if isinstance(value, str):
        value = value.split(",")
    return frozenset(item.strip().lower() for item in value or [] if item.strip())


def _body(text):
    return text.replace("\r\n", "\n").strip()


# --- Approval records ------------------------------------------------------


def front_matter(text):
    """The leading '---' block as a dict; empty if missing or unterminated."""
    lines = text.splitlines()
    fields = {}
    if lines and lines[0].strip() == "---":
        for line in lines[1:]:
            if line.strip() == "---":
                return fields
            key, colon, value = line.partition(":")
            if colon:
                fields[key.strip().lower()] = value.strip()
    return {}


def status(text):
    return front_matter(text).get("status", "").lower()


def listed_threads(text):
    """Thread ids listed as '- <id> ...' under '## Thread IDs'."""
    ids, listing = set(), False
    for line in text.splitlines():
        if line.startswith("## "):
            listing = line.strip() == "## Thread IDs"
        elif listing and line.startswith("- "):
            ids.update(line[2:].split()[:1])
    return ids


def archive_approved(project_dir, thread_id):
    return bool(thread_id) and any(
        status(text) == "approved" and thread_id in listed_threads(text)
        for text in _records(project_dir, "archive-")
    )


def _records(project_dir, prefix):
    folder = os.path.join(project_dir, "approvals")
    try:
        names = sorted(os.listdir(folder))
    except OSError:
        return
    for name in names:
        if name.startswith(prefix) and name.endswith(".md"):
            yield _read(os.path.join(folder, name))


# --- Calendar --------------------------------------------------------------


def _check_calendar(tool, args, project_dir, agent_type):
    if tool in CALENDAR_CHANGE and _dry_run(project_dir):
        return "this is a dry run (state/DRY_RUN exists), so the calendar must not change."
    if agent_type != INBOX_AGENT or tool in CALENDAR_READ:
        return None
    if tool != "create_event":
        return "the assistant only creates reminders; it never edits, deletes or answers events."
    extra = sorted(key for key, value in args.items() if key not in REMINDER_FIELDS and value)
    if extra:
        return "a reminder may not set %s (no guests, meetings or other calendars)." % ", ".join(extra)
    if args.get("notificationLevel", "NONE") != "NONE":
        return "a reminder must not send notifications."
    if args.get("visibility", "default") not in ("default", "private"):
        return "a reminder must not be public."
    if any(item.get("method") != "popup" for item in args.get("overrideReminders") or []):
        return "a reminder may pop up but not send email."
    for field in ("summary", "description"):
        text = str(args.get(field, ""))
        if HREF.search(text) or any(not link.startswith(GMAIL_LINK) for link in LINK.findall(text)):
            return "a reminder may only link to Gmail."
    return None


# --- Files (inbox agent only) ----------------------------------------------


def _check_file(tool_name, args, project_dir):
    if tool_name != "Write":
        return "the assistant only writes whole files with Write."
    root = os.path.realpath(project_dir)
    target = os.path.realpath(os.path.join(root, str(args.get("file_path", ""))))
    parts = os.path.relpath(target, root).split(os.sep)
    state_file = parts in (["state", "actions.yaml"], ["state", "subscriptions.yaml"])
    report = len(parts) == 2 and parts[0] in ("approvals", "digests") and parts[1].endswith(".md")
    if not (state_file or report):
        return (
            "the assistant may only write state/actions.yaml, state/subscriptions.yaml, "
            "approvals/*.md and digests/*.md."
        )
    if parts[0] == "approvals":
        if status(str(args.get("content", ""))) not in ("", "pending"):
            return "only the user approves; write approval files as 'status: pending'."
        if status(_read(target)) not in ("", "pending"):
            return "this approval file is already approved or applied and cannot be changed."
    return None


def _dry_run(project_dir):
    return os.path.exists(os.path.join(project_dir, "state", "DRY_RUN"))


def _read(path):
    try:
        with open(path, encoding="utf-8") as handle:
            return handle.read()
    except OSError:
        return ""
