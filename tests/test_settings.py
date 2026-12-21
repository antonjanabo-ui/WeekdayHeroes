"""The Claude Code wiring: hooks, deny rules and the mail-reading agent's tools."""

import json
import os
import re
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from agents.meals import plan as meal_plan  # noqa: E402
from tools import mail_policy as policy  # noqa: E402
from tools import meals_policy  # noqa: E402


def read(path):
    with open(os.path.join(ROOT, path), encoding="utf-8") as handle:
        return handle.read()


class Settings(unittest.TestCase):
    def setUp(self):
        self.settings = json.loads(read(".claude/settings.json"))
        self.guard = self.settings["hooks"]["PreToolUse"][0]

    def test_guard_runs_before_every_tool_it_has_rules_for(self):
        names = ["Write", "Edit", "NotebookEdit", "WebFetch", "WebSearch"]
        for server in policy.GMAIL_SERVERS:
            names += ["mcp__%s__%s" % (server, tool) for tool in policy.GMAIL_CHANGE | {"some_future_tool"}]
        for server in policy.CALENDAR_SERVERS:
            names += ["mcp__%s__%s" % (server, tool) for tool in policy.CALENDAR_CHANGE]
        for tool in policy.NEVER | (policy.GMAIL_ONLY - policy.GMAIL_READ) | policy.CALENDAR_CHANGE:
            names.append("mcp__some-new-id__" + tool)
        for name in names:
            with self.subTest(name=name):
                self.assertRegex(name, self.guard["matcher"])

    def test_a_broken_guard_blocks_instead_of_allowing(self):
        self.assertEqual(self.guard["hooks"][0]["onFailure"], "block")

    def test_deny_rules_cover_sending_and_deleting(self):
        deny = set(self.settings["permissions"]["deny"])
        for tool in ("reply", "forward", "trash_thread", "trash_message", "mark_thread_spam", "delete_label"):
            self.assertIn("mcp__*__" + tool, deny)
        for server in policy.GMAIL_SERVERS:
            self.assertIn("mcp__%s__send_message" % server, deny)
        # A wildcard here would also block Claude's own session messaging.
        self.assertNotIn("mcp__*__send_message", deny)

    def test_search_results_reach_the_sender_counter(self):
        matcher = self.settings["hooks"]["PostToolUse"][0]["matcher"]
        for server in policy.GMAIL_SERVERS:
            self.assertTrue(re.search(matcher, "mcp__%s__search_threads" % server))

    def test_mail_activity_reaches_the_dashboard_record(self):
        entry = self.settings["hooks"]["PostToolUse"][1]
        self.assertIn("agents/inbox/record.py", entry["hooks"][0]["command"])
        for server in policy.GMAIL_SERVERS:
            for tool in ("get_thread", "label_thread", "unlabel_thread", "create_draft", "list_labels"):
                self.assertTrue(re.search(entry["matcher"], "mcp__%s__%s" % (server, tool)))


class Agent(unittest.TestCase):
    def test_mail_reader_has_no_shell_web_or_send_tools(self):
        tools = [item.strip() for item in policy.front_matter(read(".claude/agents/inbox-assistant.md"))["tools"].split(",")]
        self.assertEqual({item for item in tools if not item.startswith("mcp__")}, {"Read", "Write"})
        self.assertEqual(
            {item.split("__")[-1] for item in tools if item.startswith("mcp__")},
            {
                "search_threads", "get_thread", "list_labels", "list_drafts", "label_thread",
                "unlabel_thread", "create_draft", "list_events", "search_events", "create_event",
            },
        )
        for item in tools:
            if item.startswith("mcp__"):
                self.assertIn(item.split("__")[1], policy.GMAIL_SERVERS | policy.CALENDAR_SERVERS)

    def test_meal_planner_has_no_shell_and_no_mail_tools(self):
        tools = [item.strip() for item in policy.front_matter(read(".claude/agents/meal-planner.md"))["tools"].split(",")]
        self.assertEqual(set(tools), {"Read", "Write", "WebSearch", "WebFetch"})

    def test_meal_planner_is_told_the_plan_format_the_checker_enforces(self):
        brief = read(".claude/agents/meal-planner.md")
        for key in meal_plan.REQUIRED:
            self.assertIn("`%s`" % key, brief)
        for aisle in meal_plan.AISLES:
            self.assertIn(aisle, brief)
        for name in meals_policy.WRITABLE:
            self.assertIn("state/meals/" + name, brief)

    def test_the_meals_command_runs_the_checks_before_showing_anything(self):
        skill = read(".claude/skills/meals/SKILL.md")
        for command in ("agents/meals/plan.py --check", "agents/meals/prices.py --merge",
                        "agents/meals/dashboard.py --export", "agents/meals/dashboard.py --serve"):
            self.assertIn(command, skill)


if __name__ == "__main__":
    unittest.main()
