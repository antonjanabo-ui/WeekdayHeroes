"""The activity record and the dashboard. All data is made up."""

import copy
import http.client
import json
import os
import subprocess
import sys
import tempfile
import threading
import unittest
from datetime import date

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from agents.inbox import dashboard, record  # noqa: E402

GMAIL = "mcp__df89fcda-56cb-42ba-841a-54f0ed1a9d3b__"
STOP = "https://shop.example/u/unsubscribe?id=Ab_9-xY&s=1"
TRACKED = "https://click.shop.example/f/a/Ab_9-xY~~/1"  # says nothing by itself, so the text decides


def plain(body):
    return record.unsubscribe_link({"plaintextBody": body})


def opened(ident, sender, body, snippet="", when="2026-01-02T00:00:00Z"):
    return {"id": ident, "viewUrl": "https://mail.google.com/mail/#all/" + ident, "messages": [{
        "id": "m" + ident, "sender": sender, "date": when, "snippet": snippet, "plaintextBody": body,
        "addressDisplayNames": [{"emailAddress": sender, "displayName": "Shop"}], "labelIds": ["INBOX"]}]}


class Unsubscribe(unittest.TestCase):
    def test_reads_the_usual_layouts(self):
        for body in (
            "View online<https://shop.example/view> | Unsubscribe<%s> | Privacy<https://shop.example/privacy>",
            "[View](https://shop.example/view) [Unsubscribe](%s) [Privacy](https://shop.example/privacy)",
            "Read more: https://shop.example/view\nTo unsubscribe, visit: %s\nPrivacy: https://shop.example/p",
            "Se i webbläsaren<https://shop.example/view>\nVill du inte längre få utskick? Klicka här<%s>",
            "Klicka här<%s> för att avregistrera dig.",
            "Avtalet gäller tills vidare. %s Avregistrera dig här",
            "[Avsluta bevakningar](%s)",
            "Klicka här<%s> för att avsluta eller avregistrera dig. | Mina sidor<https://shop.example/me>",
        ):
            with self.subTest(body=body):
                self.assertEqual(plain(body % TRACKED)[:2], (TRACKED, "unsubscribe"))

    def test_a_neighbouring_label_is_not_taken_for_unsubscribe(self):
        self.assertIsNone(plain(
            "Integritetspolicy<https://shop.example/p>\nVill du inte längre få utskick? Avregistrera här"))

    def test_copies_the_url_exactly_from_html(self):
        markup = '<p><a href="https://shop.example/view">View</a></p><a href="https://x.example/c?a=1&amp;b=2">Avregistrera</a>'
        self.assertEqual(record.unsubscribe_link({"htmlBody": markup})[0], "https://x.example/c?a=1&b=2")

    def test_preferences_are_named_as_such_and_other_links_are_not_offered(self):
        self.assertEqual(plain("Manage your preferences<https://x.example/p>")[1], "preferences")
        self.assertIsNone(plain("Big sale<https://shop.example/sale> Privacy<https://shop.example/privacy>"))
        self.assertIsNone(plain("No links here, unsubscribe by replying."))


class Activity(unittest.TestCase):
    def test_hook_records_labels_archive_and_the_original_sender_of_forwards(self):
        forwarded = opened("t1", "me.other@example.net", "Från: Shop Nu <news@shop.example>\nUnsubscribe<%s>" % STOP,
                           "Från: Shop Nu &lt;news@shop.example&gt; Skickat: fredag")
        calls = [
            (GMAIL + "label_thread", {"threadId": "t1", "labelIds": ["L10"]}, ""),
            (GMAIL + "unlabel_thread", {"threadId": "t1", "labelIds": ["INBOX"]}, ""),
            (GMAIL + "get_thread", {"threadId": "t1"}, [{"type": "text", "text": json.dumps(forwarded)}]),
            (GMAIL + "list_labels", {}, json.dumps({"labels": [
                {"name": "Type/Newsletters", "threadsTotal": 2, "messagesTotal": 3},
                {"name": "Kvitton", "threadsTotal": 9, "messagesTotal": 9}]})),
        ]
        with tempfile.TemporaryDirectory() as project:
            for tool, data, response in calls:
                event = json.dumps({"tool_name": tool, "tool_input": data, "tool_response": response})
                result = subprocess.run(
                    [sys.executable, os.path.join(ROOT, "agents/inbox/record.py")], input=event, text=True,
                    capture_output=True, env=dict(os.environ, CLAUDE_PROJECT_DIR=project))
                self.assertEqual((result.returncode, result.stderr), (0, ""))
            with open(os.path.join(project, "state/activity.json"), encoding="utf-8") as handle:
                state = json.load(handle)
        self.assertEqual(state["threads"]["t1"], {"labels": ["L10"], "archived": True})
        self.assertEqual(state["gmail"], {"Type/Newsletters": {"conversations": 2, "emails": 3}})
        sender = state["senders"]["news@shop.example"]
        self.assertEqual((sender["name"], sender["unsubscribe"]), ("Shop Nu", STOP))


class Saved(unittest.TestCase):
    def test_reads_an_oversized_result_from_the_file_named_in_the_note(self):
        with tempfile.TemporaryDirectory() as folder:
            os.mkdir(os.path.join(folder, "tool-results"))
            for name in ("tool-results/big.txt", "elsewhere.txt"):
                with open(os.path.join(folder, name), "w", encoding="utf-8") as handle:
                    json.dump(opened("t1", "news@shop.example", "hi"), handle)
            note = "Error: result exceeds maximum allowed tokens. Output has been saved to %s.\nFormat: JSON"
            self.assertEqual(len(record.find_threads(note % os.path.join(folder, "tool-results/big.txt"))), 1)
            self.assertEqual(record.find_threads(note % os.path.join(folder, "elsewhere.txt")), [])


class Backfill(unittest.TestCase):
    def test_newest_result_wins_even_when_logged_twice(self):
        def use(ident):
            return {"message": {"content": [
                {"type": "tool_use", "id": ident, "name": GMAIL + "list_labels", "input": {}}]}}

        def result(ident, total, stamp=None):
            text = json.dumps({"labels": [{"name": "Type/Newsletters", "threadsTotal": total, "messagesTotal": total}]})
            event = {"message": {"content": [{"type": "tool_result", "tool_use_id": ident, "content": text}]}}
            return dict(event, timestamp=stamp) if stamp else event

        events = [use("a"), result("a", 13, "2026-01-01T10:00"), use("b"), result("b", 367),
                  result("b", 367, "2026-01-01T11:00")]
        with tempfile.TemporaryDirectory() as folder:
            with open(os.path.join(folder, "s.jsonl"), "w", encoding="utf-8") as handle:
                handle.write("\n".join(json.dumps(event) for event in events))
            state = record.update(folder, record.transcript_calls(folder))
        self.assertEqual(state["gmail"]["Type/Newsletters"]["emails"], 367)


class Page(unittest.TestCase):
    DATA = {
        "labels": {"Type/Newsletters": "L10", "Action/1 Today": "L2"},
        "extra": {},
        "subscriptions": [{"kind": "paid", "vendor": "Gym", "amount_sek": "100", "cadence": "monthly"}],
        "actions": [
            {"thread": "t9", "title": "Later thing", "priority": "later", "due": None, "status": "open"},
            {"thread": "t1", "title": "Pay <now>", "priority": "today", "due": "2026-01-02",
             "link": "javascript:alert(1)", "status": "open"},
        ],
        "activity": {
            "gmail": {"Type/Newsletters": {"conversations": 3, "emails": 3}},
            "threads": {
                "t1": {"labels": ["L10"], "archived": True, "sender": "news@shop.example"},
                "t2": {"labels": ["L10"], "archived": False, "sender": "news@shop.example"},
            },
            "senders": {"news@shop.example": {"name": '<script>alert("x")</script>', "unsubscribe": "javascript:alert(2)"}},
            "drafts": {"d1": {"thread": "t1", "to": ["a@example.org"], "subject": "Re: hi",
                              "view": "https://mail.google.com/mail/#all/t1"}},
        },
    }

    def test_counts_and_others_additions(self):
        row = next(r for r in dashboard.label_counts(self.DATA) if r["name"] == "Type/Newsletters")
        self.assertEqual((row["count"], row["archived"], row["others"], row["emails"]), (2, 1, 1, 2))

    def test_mail_text_and_links_cannot_inject(self):
        page = dashboard.render(self.DATA, date(2026, 1, 2))
        self.assertNotIn("<script>alert", page)
        self.assertNotIn("javascript:", page)
        self.assertIn("Pay &lt;now&gt;", page)
        self.assertIn("No link in the mail", page)

    def test_todos_are_ordered_coloured_and_linked_to_drafts(self):
        count, rows = dashboard.todo_rows(self.DATA, date(2026, 1, 2))
        self.assertEqual(count, 2)
        self.assertLess(rows.index("p-today"), rows.index("p-later"))
        self.assertIn("Due today", rows)
        self.assertIn("Review draft", rows)

    def test_done_todos_are_crossed_off_and_their_drafts_dropped(self):
        data = copy.deepcopy(self.DATA)
        data["actions"][1]["status"] = "done"
        count, rows = dashboard.todo_rows(data, date(2026, 1, 2))
        self.assertEqual(count, 1)
        self.assertIn('class="todo p-today done"', rows)
        self.assertLess(rows.index("Later thing"), rows.index("Pay &lt;now&gt;"))
        self.assertIn("No drafts waiting.", dashboard.render(data, date(2026, 1, 2)))

    def test_reads_the_assistants_list_format(self):
        items = dashboard.parse_list('- thread: t1\n  title: Pay: now\n  link: "https://x.example/#a"\n  due: null\n')
        self.assertEqual(items, [{"thread": "t1", "title": "Pay: now", "link": "https://x.example/#a", "due": None}])


class Ticks(unittest.TestCase):
    ACTIONS = ("- thread: t1\n  title: Pay\n  priority: today\n  status: open\n"
               "- thread: t2\n  title: Answer\n  priority: week\n  status: open\n")

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.project = temp.name
        dashboard.write(self.project, "state/actions.yaml", self.ACTIONS)
        dashboard.write(self.project, "state/labels.json", json.dumps({"Action/1 Today": "L2", "Type/Newsletters": "L10"}))
        dashboard.write(self.project, "state/activity.json", json.dumps({"threads": {
            "t1": {"labels": ["L2"]}, "t3": {"labels": ["L10"], "sender": "news@shop.example"}}}))

    def statuses(self):
        return [action["status"] for action in dashboard.load(self.project)["actions"]]

    def test_a_tick_changes_only_that_todo_and_can_be_undone(self):
        dashboard.set_mark(self.project, "todo", "t1", True)
        self.assertEqual(self.statuses(), ["done", "open"])
        self.assertEqual(dashboard.pending_sync(dashboard.load(self.project)), [("t1", True, "today")])
        dashboard.set_mark(self.project, "todo", "t1", False)
        self.assertEqual(self.statuses(), ["open", "open"])
        self.assertEqual(dashboard.pending_sync(dashboard.load(self.project)), [])  # the label never left
        dashboard.write(self.project, "state/activity.json", json.dumps({"threads": {"t1": {"labels": []}}}))
        self.assertEqual(dashboard.pending_sync(dashboard.load(self.project)), [("t1", False, "today")])

    def test_unsubscribed_senders_are_remembered(self):
        dashboard.set_mark(self.project, "unsubscribed", "news@shop.example", True)
        self.assertTrue(dashboard.newsletter_senders(dashboard.load(self.project))[0]["unsubscribed"])
        self.assertIn('<tr class="unsub"', dashboard.read(self.project, "digests/dashboard.html"))
        dashboard.set_mark(self.project, "unsubscribed", "news@shop.example", False)
        self.assertNotIn('<tr class="unsub"', dashboard.read(self.project, "digests/dashboard.html"))
        with self.assertRaises(KeyError):
            dashboard.set_mark(self.project, "unsubscribed", "stranger@example.net", True)

    def test_server_saves_ticks_only_from_its_own_page(self):
        server = dashboard.make_server(self.project, 0)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        port = server.server_address[1]

        def call(method, path, body=None, **headers):
            connection = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
            connection.request(method, path, body, {key.replace("_", "-"): value for key, value in headers.items()})
            status = connection.getresponse().status
            connection.close()
            return status

        tick = json.dumps({"kind": "todo", "id": "t1", "done": True})
        own = "http://127.0.0.1:%d" % port
        self.assertEqual(call("GET", "/"), 200)
        self.assertEqual(call("GET", "/", Host="evil.example"), 403)
        self.assertEqual(call("POST", "/mark", tick, Content_Type="application/json", Origin="http://evil.example"), 403)
        self.assertEqual(call("POST", "/mark", tick, Content_Type="text/plain", Origin=own), 403)
        self.assertEqual(self.statuses(), ["open", "open"])
        self.assertEqual(call("POST", "/mark", tick.replace("t1", "t9"), Content_Type="application/json"), 400)
        self.assertEqual(call("POST", "/mark", tick, Content_Type="application/json", Origin=own), 204)
        self.assertEqual(self.statuses(), ["done", "open"])


if __name__ == "__main__":
    unittest.main()
