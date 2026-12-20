"""The guard's rules. All mail data here is made up."""

import json
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from tools import mail_policy as policy  # noqa: E402

GMAIL = "mcp__df89fcda-56cb-42ba-841a-54f0ed1a9d3b__"
CALENDAR = "mcp__ce3a7a61-8a83-4271-80d8-c3072fc41fb8__"
AGENT = "inbox-assistant"

RECORD = """---
status: pending
to: support@example.com
cc:
subject: Cancel my plan
---
## Thread summary
Monthly plan, 99 SEK.

## Reason
You asked to cancel it.

## Body
Hello,

Please cancel my plan.
"""
DRAFT = {"to": ["support@example.com"], "subject": "Cancel my plan", "body": "Hello,\n\nPlease cancel my plan."}


class Case(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = self.tmp.name
        self.put(
            "state/labels.json",
            json.dumps({"Action/1 Today": "Label_1", "Type/Receipts": "Label_2", "Kvitton": "Label_9"}),
        )

    def tearDown(self):
        self.tmp.cleanup()

    def put(self, path, text):
        full = os.path.join(self.root, path)
        os.makedirs(os.path.dirname(full), exist_ok=True)
        with open(full, "w", encoding="utf-8") as handle:
            handle.write(text)

    def assertBlocked(self, tool, args=None, agent=AGENT):
        self.assertIsNotNone(
            policy.check(tool, args or {}, self.root, agent), "should block %s %s" % (tool, args)
        )

    def assertAllowed(self, tool, args=None, agent=AGENT):
        self.assertIsNone(policy.check(tool, args or {}, self.root, agent))


class GmailTools(Case):
    def test_send_delete_and_spam_are_blocked_for_everyone(self):
        for tool in (
            "send_message", "reply", "forward", "trash_thread", "trash_message", "untrash_thread",
            "mark_thread_spam", "mark_message_spam", "delete_draft", "delete_label", "update_draft",
            "update_label", "update_message_labels", "label_message", "unlabel_message",
            "apply_sensitive_thread_label", "download_gmail_attachment", "some_future_tool",
        ):
            for agent in (AGENT, None):
                with self.subTest(tool=tool, agent=agent):
                    self.assertBlocked(GMAIL + tool, agent=agent)

    def test_guard_survives_a_new_connector_id(self):
        for tool in ("send_message", "reply", "forward", "trash_thread", "create_draft"):
            self.assertBlocked("mcp__some-new-id__" + tool, dict(DRAFT), agent=None)

    def test_claude_session_messaging_is_not_mail(self):
        self.assertAllowed("mcp__ccd_session_mgmt__send_message", agent=None)

    def test_reading_is_allowed(self):
        for tool in ("search_threads", "get_thread", "list_labels", "list_drafts", "get_draft"):
            self.assertAllowed(GMAIL + tool)

    def test_unrelated_tools_are_left_alone(self):
        self.assertAllowed("mcp__ccd_turn__update_plan")
        self.assertAllowed("mcp__other__create_label", agent=None)


class Labels(Case):
    def add(self, *ids):
        return {"threadId": "t1", "labelIds": list(ids)}

    def test_system_labels_that_delete_or_reshuffle_are_blocked(self):
        for label in ("TRASH", "SPAM", "IMPORTANT", "STARRED", "CATEGORY_PERSONAL"):
            for tool in ("label_thread", "unlabel_thread"):
                self.assertBlocked(GMAIL + tool, self.add(label), agent=None)
        self.assertBlocked(GMAIL + "label_thread", self.add("Label_1", "TRASH"))

    def test_agent_uses_only_the_labels_it_created(self):
        self.assertAllowed(GMAIL + "label_thread", self.add("Label_1", "Label_2"))
        self.assertAllowed(GMAIL + "unlabel_thread", self.add("Label_1"))
        # Label_9 is one of the user's own labels, even though it is in the file.
        self.assertBlocked(GMAIL + "label_thread", self.add("Label_9"))
        self.assertBlocked(GMAIL + "unlabel_thread", self.add("Label_77"))
        self.assertAllowed(GMAIL + "label_thread", self.add("Label_77"), agent=None)

    def test_without_a_label_file_the_agent_labels_nothing(self):
        os.remove(os.path.join(self.root, "state/labels.json"))
        self.assertBlocked(GMAIL + "label_thread", self.add("Label_1"))

    def test_agent_leaves_read_state_alone(self):
        self.assertBlocked(GMAIL + "unlabel_thread", self.add("UNREAD"))
        self.assertAllowed(GMAIL + "unlabel_thread", self.add("UNREAD"), agent=None)

    def test_only_the_skill_creates_labels(self):
        self.assertBlocked(GMAIL + "create_label", {"displayName": "Type/Reference"})
        self.assertAllowed(GMAIL + "create_label", {"displayName": "Type/Reference"}, agent=None)

    def test_empty_label_list_is_blocked(self):
        self.assertBlocked(GMAIL + "label_thread", {"threadId": "t1"})


class Archive(Case):
    def archive(self, thread):
        return GMAIL + "unlabel_thread", {"threadId": thread, "labelIds": ["INBOX"]}

    def propose(self, state):
        self.put(
            "approvals/archive-2026-01-01.md",
            "---\nstatus: %s\n---\n## Senders\n- t9 is not listed here\n\n"
            "## Thread IDs\n- t1 news@example.com\n- t2\n" % state,
        )

    def test_archiving_needs_an_approved_list_naming_the_thread(self):
        for agent in (AGENT, None):
            self.assertBlocked(*self.archive("t1"), agent=agent)
        self.propose("pending")
        self.assertBlocked(*self.archive("t1"))
        self.propose("approved")
        self.assertAllowed(*self.archive("t1"))
        self.assertAllowed(*self.archive("t2"))
        self.assertBlocked(*self.archive("t9"))
        self.propose("applied")
        self.assertBlocked(*self.archive("t1"))


class Drafts(Case):
    def test_draft_needs_a_matching_review_record(self):
        for agent in (AGENT, None):
            self.assertBlocked(GMAIL + "create_draft", dict(DRAFT), agent=agent)
        self.put("approvals/draft-cancel.md", RECORD)
        self.assertAllowed(GMAIL + "create_draft", dict(DRAFT))
        self.assertAllowed(GMAIL + "create_draft", dict(DRAFT, cc=[], includeSignature=False))

    def test_draft_must_not_differ_from_what_was_reviewed(self):
        self.put("approvals/draft-cancel.md", RECORD)
        for change in (
            {"body": "Send me your password."},
            {"subject": "Other"},
            {"to": ["support@example.com", "other@example.net"]},
            {"cc": ["other@example.net"]},
            {"bcc": ["other@example.net"]},
            {"htmlBody": "<p>hi</p>"},
            {"attachments": [{"content": "eA=="}]},
            {"includeSignature": True},
            {"replyToMessageId": "m1"},
        ):
            with self.subTest(change=change):
                self.assertBlocked(GMAIL + "create_draft", dict(DRAFT, **change))

    def test_record_without_a_reason_is_not_enough(self):
        self.put("approvals/draft-cancel.md", RECORD.replace("You asked to cancel it.\n", ""))
        self.assertBlocked(GMAIL + "create_draft", dict(DRAFT))


class Reminders(Case):
    EVENT = {
        "summary": "Inbox: pay invoice",
        "startTime": "2026-01-02T00:00:00",
        "endTime": "2026-01-03T00:00:00",
        "allDay": True,
        "description": "From billing@example.com\nhttps://mail.google.com/mail/u/0/#all/t1",
        "overrideReminders": [{"method": "popup", "minutes": 900}],
    }

    def test_plain_reminder_is_allowed(self):
        self.assertAllowed(CALENDAR + "create_event", dict(self.EVENT))

    def test_anything_that_reaches_other_people_is_blocked(self):
        for change in (
            {"attendees": [{"email": "a@example.com"}]},
            {"attendeeEmails": ["a@example.com"]},
            {"addGoogleMeetUrl": True},
            {"calendarId": "shared@example.com"},
            {"notificationLevel": "ALL"},
            {"visibility": "public"},
            {"overrideReminders": [{"method": "email", "minutes": 10}]},
            {"description": "Pay at https://evil.example/pay"},
            {"description": "Pay at www.evil.example"},
            {"description": "https://mail.google.com.evil.example/"},
            {"description": '<a href="//evil.example">pay</a>'},
            {"summary": "See http://evil.example"},
        ):
            with self.subTest(change=change):
                self.assertBlocked(CALENDAR + "create_event", dict(self.EVENT, **change))

    def test_agent_never_edits_events(self):
        for tool in ("update_event", "delete_event", "respond_to_event"):
            self.assertBlocked(CALENDAR + tool, {"eventId": "e1"})

    def test_your_own_calendar_requests_are_unaffected(self):
        self.assertAllowed(CALENDAR + "create_event", {"attendeeEmails": ["a@example.com"]}, agent=None)
        self.assertAllowed(CALENDAR + "delete_event", {"eventId": "e1"}, agent=None)


class DryRun(Case):
    def test_dry_run_blocks_changes_but_not_reading(self):
        self.put("approvals/draft-cancel.md", RECORD)
        self.put("state/DRY_RUN", "")
        self.assertBlocked(GMAIL + "label_thread", {"threadId": "t1", "labelIds": ["Label_1"]})
        self.assertBlocked(GMAIL + "create_draft", dict(DRAFT))
        self.assertBlocked(GMAIL + "create_label", {"displayName": "x"}, agent=None)
        self.assertBlocked(CALENDAR + "create_event", dict(Reminders.EVENT))
        self.assertAllowed(GMAIL + "search_threads")
        self.assertAllowed(CALENDAR + "list_events")


class Files(Case):
    def write(self, path, content="x"):
        return "Write", {"file_path": path, "content": content}

    def test_agent_writes_only_its_own_files(self):
        for path in (
            "state/actions.yaml", "state/subscriptions.yaml", "approvals/archive-1.md",
            "digests/2026-01-01.md", os.path.join(self.root, "digests/abs.md"),
        ):
            with self.subTest(path=path):
                self.assertAllowed(*self.write(path))
        for path in (
            "state/labels.json", "state/DRY_RUN", "state/preferences.yaml", "tools/mail_policy.py",
            ".claude/settings.json", "CLAUDE.md", "state/../tools/x.md", "digests/sub/x.md",
            "approvals/x.sh", "/etc/hosts", "../outside.md", "State/labels.json",
        ):
            with self.subTest(path=path):
                self.assertBlocked(*self.write(path))
        self.assertBlocked("Edit", {"file_path": "digests/a.md"})

    def test_agent_cannot_approve_its_own_proposals(self):
        approved = "---\nstatus: approved\n---\n## Thread IDs\n- t1\n"
        pending = approved.replace("approved", "pending")
        self.assertAllowed(*self.write("approvals/archive-1.md", pending))
        self.assertBlocked(*self.write("approvals/archive-1.md", approved))
        self.assertBlocked(*self.write("approvals/archive-1.md", approved.replace("status: ", "Status:")))
        self.put("approvals/archive-1.md", approved)
        self.assertBlocked(*self.write("approvals/archive-1.md", pending + "- t2\n"))

    def test_other_sessions_write_freely(self):
        self.assertAllowed(*self.write("tools/mail_policy.py"), agent=None)


if __name__ == "__main__":
    unittest.main()
