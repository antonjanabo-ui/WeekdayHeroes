"""The two hook scripts, run the way Claude Code runs them. All data is made up."""

import json
import os
import subprocess
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from agents.inbox import senders  # noqa: E402

GMAIL = "mcp__df89fcda-56cb-42ba-841a-54f0ed1a9d3b__"


def run(script, stdin, project):
    return subprocess.run(
        [sys.executable, os.path.join(ROOT, script)],
        input=stdin,
        capture_output=True,
        text=True,
        env=dict(os.environ, CLAUDE_PROJECT_DIR=project),
    )


def message(ident, sender, when, *labels):
    return {"id": ident, "sender": sender, "date": when, "labelIds": list(labels)}


PAGE = {
    "threads": [
        {"id": "t1", "messages": [message("m1", "Shop <news@shop.example>", "2026-01-01T08:00:00Z", "UNREAD")]},
        {"id": "t2", "messages": [message("m2", "news@shop.example", "2026-01-08T08:00:00Z", "UNREAD", "TRASH")]},
        {"id": "t3", "messages": [message("m3", "Shop <news@shop.example>", "2026-01-15T08:00:00Z")]},
        {
            "id": "t4",
            "messages": [
                message("m4", "friend@example.org", "Thu, 15 Jan 2026 10:00:00 +0100", "INBOX"),
                message("m5", "me@example.org", "2026-01-15T11:00:00Z", "SENT"),
            ],
        },
    ]
}


class Guard(unittest.TestCase):
    def hook(self, stdin):
        with tempfile.TemporaryDirectory() as project:
            return run("tools/guard_hook.py", stdin, project)

    def test_blocked_call_exits_2_with_a_reason(self):
        result = self.hook(json.dumps({"tool_name": GMAIL + "trash_thread", "tool_input": {}}))
        self.assertEqual(result.returncode, 2)
        self.assertIn("Blocked by the inbox guard", result.stderr)

    def test_meal_planner_is_held_to_its_own_files_and_sites(self):
        write = lambda path, agent="meal-planner": json.dumps({  # noqa: E731
            "tool_name": "Write", "agent_type": agent, "tool_input": {"file_path": path, "content": "{}"}})
        fetch = lambda url: json.dumps({  # noqa: E731
            "tool_name": "WebFetch", "agent_type": "meal-planner", "tool_input": {"url": url}})
        blocked = self.hook(write("CLAUDE.md"))
        self.assertEqual(blocked.returncode, 2)
        self.assertIn("Blocked by the meal guard", blocked.stderr)
        self.assertEqual(self.hook(write("state/meals/plan.json")).returncode, 0)
        self.assertEqual(self.hook(write("CLAUDE.md", agent=None)).returncode, 0)
        self.assertEqual(self.hook(fetch("https://example.com/")).returncode, 2)
        self.assertEqual(self.hook(fetch("https://www.matspar.se/")).returncode, 2)
        store_page = "https://www.matpriskollen.se/butiker/willys-hemma-goteborg-heden--2cdf5af4"
        self.assertEqual(self.hook(fetch(store_page)).returncode, 0)
        self.assertEqual(self.hook(fetch("https://www.matpriskollen.se/mataffarer/willys/goteborg")).returncode, 0)
        self.assertEqual(self.hook(fetch("https://www.matpriskollen.se/sok?q=lax")).returncode, 2)
        # The front page and the offer list show the site's default area (Falkenberg), not the household's.
        for page in ("https://www.matpriskollen.se/", "https://www.matpriskollen.se/erbjudanden"):
            closed = self.hook(fetch(page))
            self.assertEqual(closed.returncode, 2, page)
            self.assertIn("default area", closed.stderr)

    def test_the_unattended_planner_reads_only_its_own_files(self):
        read = lambda path, agent="meal-planner": json.dumps({  # noqa: E731
            "tool_name": "Read", "agent_type": agent, "tool_input": {"file_path": path}})
        self.assertEqual(self.hook(read("state/meals/request.json")).returncode, 0)
        blocked = self.hook(read("state/actions.yaml"))
        self.assertEqual(blocked.returncode, 2)
        self.assertIn("Blocked by the meal guard", blocked.stderr)
        self.assertEqual(self.hook(read("state/actions.yaml", agent=None)).returncode, 0)

    def test_the_postcode_stays_out_of_searches_and_web_addresses(self):
        with tempfile.TemporaryDirectory() as project:
            os.makedirs(os.path.join(project, "state", "meals"))
            with open(os.path.join(project, "state", "meals", "request.json"), "w", encoding="utf-8") as handle:
                json.dump({"postcode": "413 18"}, handle)
            call = lambda tool, args, agent="meal-planner": run("tools/guard_hook.py", json.dumps({  # noqa: E731
                "tool_name": tool, "agent_type": agent, "tool_input": args}), project)
            blocked = call("WebSearch", {"query": "Willys butiker 413 18"})
            self.assertEqual(blocked.returncode, 2)
            self.assertIn("Blocked by the meal guard", blocked.stderr)
            self.assertIn("postcode", blocked.stderr)
            self.assertEqual(call("WebFetch", {"url": "https://www.matpriskollen.se/butiker/x?q=41318"}).returncode, 2)
            self.assertEqual(call("WebSearch", {"query": "koket.se kyckling curry recept"}).returncode, 0)
            self.assertEqual(call("WebSearch", {"query": "Willys butiker 413 18"}, agent=None).returncode, 0)
            self.assertEqual(call("Write", {"file_path": "state/meals/plan-recipes-2.json", "content": "{}"}).returncode, 0)

    def test_allowed_call_is_silent(self):
        result = self.hook(json.dumps({"tool_name": GMAIL + "search_threads", "tool_input": {}}))
        self.assertEqual((result.returncode, result.stdout, result.stderr), (0, "", ""))

    def test_agent_type_reaches_the_policy(self):
        event = {"tool_name": "Write", "tool_input": {"file_path": "tools/x.py"}}
        self.assertEqual(self.hook(json.dumps(event)).returncode, 0)
        event["agent_type"] = "inbox-assistant"
        self.assertEqual(self.hook(json.dumps(event)).returncode, 2)

    def test_unreadable_input_fails_closed(self):
        self.assertEqual(self.hook("not json").returncode, 2)


class Senders(unittest.TestCase):
    def test_finds_threads_in_any_wrapping(self):
        text = json.dumps(PAGE)
        for response in (PAGE, text, [{"type": "text", "text": text}], {"content": [{"type": "text", "text": text}]}):
            self.assertEqual(len(senders.threads_in(response)), 4)
        self.assertEqual(senders.threads_in("Output too large"), [])

    def test_ranks_by_never_opened_mail_and_ignores_sent(self):
        rows = senders.rank(dict(senders.messages_in(PAGE["threads"])))
        self.assertEqual([row["sender"] for row in rows], ["news@shop.example", "friend@example.org"])
        shop = rows[0]
        self.assertEqual(
            (shop["mails"], shop["unopened"], shop["share"], shop["binned_unread"], shop["every_days"]),
            (3, 2, 67, 1, 7),
        )
        self.assertEqual(shop["thread"], "t3")
        self.assertEqual(rows[1]["last"], "2026-01-15")

    def test_hook_merges_pages_without_double_counting(self):
        event = json.dumps({"tool_name": GMAIL + "search_threads", "tool_response": [{"type": "text", "text": json.dumps(PAGE)}]})
        with tempfile.TemporaryDirectory() as project:
            for _ in range(2):
                self.assertEqual(run("agents/inbox/senders.py", event, project).returncode, 0)
            with open(os.path.join(project, "state/cache/senders.md"), encoding="utf-8") as handle:
                table = handle.read()
        self.assertIn("4 messages from 2 senders", table)
        self.assertIn("| news@shop.example | 3 | 2 | 67 | 1 | 0 | 7 | 2026-01-15 | t3 |", table)

    def test_forwarded_mail_counts_for_the_original_sender(self):
        full = message("m9", "me.other@example.net", "2026-01-02T00:00:00Z", "UNREAD")
        full["snippet"] = "Från: Shop &lt;news@shop.example&gt; Skickat: fredag 2 januari"
        bare = message("m9", "me.other@example.net", "2026-01-02T00:00:00Z", "UNREAD")
        with tempfile.TemporaryDirectory() as project:
            senders.collect(project, [{"id": "t9", "messages": [full]}])
            senders.collect(project, [{"id": "t9", "messages": [bare]}])  # no snippet this time
            with open(os.path.join(project, "state/cache/senders.md"), encoding="utf-8") as handle:
                table = handle.read()
        self.assertIn("| news@shop.example | 1 | 1 | 100 | 0 | 1 |", table)
        self.assertNotIn("me.other@example.net", table)

    def test_unattributed_mail_from_a_forwarding_address_is_not_a_sender(self):
        def mail(ident, snippet=None):
            found = message(ident, "Me <Me.Other@example.net>", "2026-01-02T00:00:00Z", "UNREAD")
            if snippet:
                found["snippet"] = snippet
            return {"id": "t" + ident, "messages": [found]}

        with tempfile.TemporaryDirectory() as project:
            senders.collect(project, [mail("m8")])  # seen before the address is known to forward
            senders.collect(project, [mail("m9", "From: Shop <news@shop.example> Sent: Friday")])
            senders.collect(project, [mail("m9"), mail("m10")])  # views without snippets
            with open(os.path.join(project, "state/cache/senders.md"), encoding="utf-8") as handle:
                table = handle.read()
        self.assertIn("1 messages from 1 senders", table)
        self.assertNotIn("me.other@example.net", table)


if __name__ == "__main__":
    unittest.main()
