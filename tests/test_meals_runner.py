"""The job the dashboard starts when Request plan is pressed. Claude is never run for real here: the agent, the
photo fetching and the store websites are all stood in for. All data is made up."""

import io
import json
import os
import signal
import subprocess
import sys
import threading
import unittest
from contextlib import redirect_stderr
from datetime import date
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from agents.meals import dashboard, prices, runner  # noqa: E402
from agents.meals import plan as plan_module  # noqa: E402
from tests import fixtures_meals as fx  # noqa: E402
from tests.test_meals_dashboard import Project  # noqa: E402

TODAY = date(2026, 12, 21)
ID = "req-20261220-100000"


def executable(path):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w") as handle:
        handle.write("#!/bin/sh\n")
    os.chmod(path, 0o755)
    return path


class Finding(Project):
    def app(self, version, folder="abc123"):
        return executable(os.path.join(self.project, "Library/Application Support/Claude/claude-code", version, folder,
                                       "claude.app/Contents/MacOS/claude"))

    def find(self, **env):
        return runner.find_claude(env=dict({"HOME": self.project, "PATH": ""}, **env), home=self.project)

    def test_the_newest_claude_in_the_desktop_app_is_used(self):
        self.app("2.1.9")
        newest = self.app("2.1.10")
        self.assertEqual(self.find(), newest)  # 10 is newer than 9, though "9" sorts after "10" as text

    def test_a_named_claude_wins_and_a_missing_one_is_not_replaced(self):
        self.app("2.1.9")
        mine = executable(os.path.join(self.project, "bin/claude"))
        self.assertEqual(self.find(MEALS_CLAUDE_BIN=mine), mine)
        self.assertIsNone(self.find(MEALS_CLAUDE_BIN=os.path.join(self.project, "bin/none")))

    def test_claude_on_the_path_comes_before_the_app(self):
        self.app("2.1.9")
        mine = executable(os.path.join(self.project, "bin/claude"))
        self.assertEqual(self.find(PATH=os.path.dirname(mine)), mine)

    def test_nothing_found_is_none(self):
        self.assertIsNone(self.find())

    def test_the_agent_gets_a_plain_environment_without_keys(self):
        found = runner.claude_env({"HOME": "/h", "USER": "u", "LANG": "sv_SE.UTF-8", "ANTHROPIC_API_KEY": "secret",
                                   "GITHUB_TOKEN": "t", "PATH": "/somewhere/else", "CLAUDE_PROJECT_DIR": "/p"})
        self.assertEqual(found, {"HOME": "/h", "USER": "u", "LANG": "sv_SE.UTF-8",
                                 "PATH": "/usr/bin:/bin:/usr/sbin:/sbin:/usr/local/bin:/opt/homebrew/bin"})


class Command(unittest.TestCase):
    def test_the_agent_is_the_restricted_meal_planner_with_no_shell_and_no_connectors(self):
        found = runner.command("/claude", "Mode: plan")
        self.assertEqual(found[:3], ["/claude", "-p", "Mode: plan"])
        for pair in (("--agent", "meal-planner"), ("--permission-mode", "dontAsk"), ("--setting-sources", "project"),
                     ("--tools", "Read,Write,WebSearch,WebFetch"), ("--allowedTools", "Write,WebSearch,WebFetch")):
            self.assertEqual(found[found.index(pair[0]) + 1], pair[1], pair[0])
        self.assertIn("--strict-mcp-config", found)
        self.assertIn("--no-session-persistence", found)
        self.assertNotIn("Bash", " ".join(found))

    def test_what_the_agent_reads_goes_through_the_guard_too(self):
        settings = json.loads(runner.command("/claude", "x")[runner.command("/claude", "x").index("--settings") + 1])
        hook = settings["hooks"]["PreToolUse"][0]
        self.assertEqual(hook["matcher"], "^Read$")
        self.assertIn("tools/guard_hook.py", hook["hooks"][0]["command"])
        self.assertEqual(hook["hooks"][0]["onFailure"], "block")


class Process:
    """A stand-in for the claude process: it just has its output lines."""

    def __init__(self, lines):
        self.stdout, self.code, self.killed = iter(lines), None, False

    def wait(self):
        self.code = 0

    def poll(self):
        return self.code

    def kill(self):
        self.killed = True


def event(**fields):
    return json.dumps(fields) + "\n"


def uses(name, **args):
    return event(type="assistant", message={"content": [{"type": "tool_use", "name": name, "input": args}]})


class Agent(Project):
    def run_agent(self, lines):
        said, calls = [], []

        def popen(args, **kwargs):
            calls.append((args, kwargs))
            return Process(lines)

        with mock.patch.object(runner, "log", lambda text: said.append(text)):
            result = runner.run_agent(self.project, "/claude", "Mode: plan", calls.append, popen=popen)
        return result, said, calls

    def test_what_the_agent_does_is_followed_and_its_answer_is_kept(self):
        lines = [uses("WebFetch", url="https://matpriskollen.se/butiker/x"),
                 "this is not json\n", event(type="system"), "[1]\n",
                 uses("Write", file_path="/p/state/meals/plan-recipes-1.json"),
                 uses("Write", file_path="/p/state/meals/plan.json"),
                 event(type="result", subtype="success", is_error=False, result="Plan ready: 1500 kr",
                       total_cost_usd=0.5, num_turns=7, permission_denials=[{"tool_name": "Write"}],
                       usage={"input_tokens": 10, "cache_creation_input_tokens": 20,
                              "cache_read_input_tokens": 300, "output_tokens": 40})]
        result, said, calls = self.run_agent(lines)
        self.assertEqual(result, {"ok": True, "message": "Plan ready: 1500 kr",
                                  "usage": {"cost": 0.5, "turns": 7, "input": 330, "output": 40}})
        self.assertTrue(any("cost 0.5, 7 turns, 330 tokens in, 40 out" in text for text in said), said)
        self.assertIn("1 web page read, recipes written for 1 meal, plan written", calls)
        self.assertTrue(any("claude: this is not json" in text for text in said), said)
        self.assertTrue(any(text.startswith("refused:") for text in said), said)
        args = next(call for call in calls if isinstance(call, tuple))
        self.assertEqual((args[1]["cwd"], args[1]["env"]), (self.project, runner.claude_env()))
        self.assertEqual(args[1]["stdin"], subprocess.DEVNULL)

    def test_an_agent_that_reports_an_error_or_says_nothing_is_not_ok(self):
        result = self.run_agent([event(type="result", subtype="error_max_turns", is_error=True, result="")])[0]
        self.assertEqual(result, {"ok": False, "message": "error_max_turns",
                                  "usage": {"cost": 0, "turns": 0, "input": 0, "output": 0}})
        self.assertEqual(self.run_agent([])[0], {"ok": False, "message": "the planner gave no answer"})

    def test_what_a_call_used_is_read_from_its_result_and_odd_values_count_as_nothing(self):
        nothing = {"cost": 0, "turns": 0, "input": 0, "output": 0}
        self.assertEqual(runner.usage_of({}), nothing)
        self.assertEqual(runner.usage_of({"total_cost_usd": "a lot", "num_turns": True, "usage": "none"}), nothing)
        self.assertEqual(runner.usage_of({"total_cost_usd": 1.19874190001, "num_turns": 19.0,
                                          "usage": {"input_tokens": 5, "output_tokens": 7, "cache_read_input_tokens": None}}),
                         {"cost": 1.1987, "turns": 19, "input": 5, "output": 7})

    def test_progress_is_counted_from_the_stream(self):
        seen = {"pages": 0, "meals": set(), "plan": False}
        self.assertIsNone(runner.note_progress({"type": "user"}, seen))
        self.assertEqual(runner.progress_text(seen), "")
        for name, args in (("WebFetch", {"url": "https://a"}), ("WebFetch", {"url": "https://b"}),
                           ("WebSearch", {"query": "koket.se curry"}), ("Read", {"file_path": "/p/README.md"}),
                           ("Write", {"file_path": "/p/state/meals/plan-recipes-1.json"}),
                           ("Write", {"file_path": "/p/state/meals/plan-recipes-2.json"})):
            self.assertTrue(runner.note_progress(json.loads(uses(name, **args)), seen))
        self.assertEqual(runner.progress_text(seen), "2 web pages read, recipes written for 2 meals")


class Job(Project):
    def setUp(self):
        super().setUp()
        self.put("state/meals/request.json", fx.request(id=ID, store_pages=[fx.WILLYS], area="Göteborg"))
        self.script, self.prompts, self.photos, self.filled = [], [], [], []

    def good(self):
        return lambda project: dashboard.write_json(project, "state/meals/plan.json", fx.plan())

    def bad(self):
        plan = fx.plan()
        plan["meals_to_cook"][0]["dinner"] = "Fläskfilé"
        return lambda project: dashboard.write_json(project, "state/meals/plan.json", plan)

    def agent(self, project, claude, prompt, report):
        self.prompts.append(prompt)
        action = self.script.pop(0) if self.script else (lambda project: None)
        action(project)
        return {"ok": True, "message": "the agent's last words",
                "usage": {"cost": 0.25, "turns": 4, "input": 100, "output": 10}}

    def run_job(self, **more):
        def fill(project):
            self.filled.append(project)
            yield "Ägg: 33.00 kr at Hemköp"

        kinds = dict(agent=self.agent, photos=lambda project, plan, log: self.photos.append(plan["plan_id"]),
                     fill=fill, today=TODAY)
        kinds.update(more)
        with mock.patch.object(runner, "log", lambda text: None):
            return runner.run(self.project, ID, "/claude", **kinds)

    def test_a_good_plan_goes_through_every_step(self):
        self.script = [self.good()]
        self.assertEqual(self.run_job(), [])
        self.assertEqual(len(self.prompts), 1)
        self.assertTrue(self.prompts[0].startswith("Mode: plan\nToday: 2026-12-21\nRequest id: %s\n" % ID))
        self.assertEqual(json.loads(self.prompts[0].split("household): ")[1]),
                         {"area": "Göteborg", "stores": [fx.WILLYS]})
        self.assertEqual((self.photos, self.filled), ([ID], [self.project]))
        self.assertEqual(dashboard.read_json(self.project, "state/meals/shopping.json")["plan_id"], ID)
        self.assertTrue(os.path.exists(os.path.join(self.project, "digests/meals-2026-12-21.md")))
        self.assertEqual(runner.read_run(self.project)["step"], "Writing the shopping list")
        self.assertEqual(runner.read_run(self.project)["usage"],
                         {"cost": 0.25, "turns": 4, "input": 100, "output": 10, "calls": 1})

    def test_a_plan_with_problems_is_sent_back_and_then_checked_again(self):
        self.script = [self.bad(), self.good()]
        self.assertEqual(self.run_job(), [])
        self.assertEqual(len(self.prompts), 2)
        self.assertTrue(self.prompts[1].startswith("Mode: fix\nThe check found these errors:\n- "))
        self.assertIn("red meat", self.prompts[1])
        self.assertEqual(runner.status(self.project)["usage"],  # both calls are counted
                         {"cost": 0.5, "turns": 8, "input": 200, "output": 20, "calls": 2})

    def test_a_plan_that_stays_wrong_is_given_two_goes_and_then_reported(self):
        self.script = [self.bad(), self.bad(), self.bad()]
        errors = self.run_job()
        self.assertEqual([prompt.split("\n")[0] for prompt in self.prompts], ["Mode: plan", "Mode: fix", "Mode: fix"])
        self.assertTrue(any("red meat" in error for error in errors), errors)
        self.assertTrue(os.path.exists(os.path.join(self.project, "digests/meals-2026-12-21.md")))  # the rest still runs

    def test_no_plan_is_a_failure_with_the_agents_words(self):
        with self.assertRaisesRegex(runner.RunError, "did not write a plan: the agent's last words"):
            self.run_job()
        self.script = [lambda project: dashboard.write_json(project, "state/meals/plan.json", fx.plan(plan_id="other"))]
        with self.assertRaisesRegex(runner.RunError, "did not write a plan"):
            self.run_job()

    def test_a_request_that_changed_is_not_planned(self):
        self.put("state/meals/request.json", fx.request(id="req-newer"))
        with self.assertRaisesRegex(runner.RunError, "request changed"):
            self.run_job()
        self.assertEqual(self.prompts, [])
        self.put("state/meals/request.json", dict(fx.request(id=ID), status="draft"))
        with self.assertRaisesRegex(runner.RunError, "request changed"):
            self.run_job()

    def test_photos_and_store_prices_never_stop_the_plan(self):
        def broken(*args, **kwargs):
            raise OSError("no network")

        self.script = [self.good()]
        with redirect_stderr(io.StringIO()):
            self.assertEqual(self.run_job(photos=broken, fill=broken), [])
        self.assertTrue(os.path.exists(os.path.join(self.project, "digests/meals-2026-12-21.md")))

    def test_recipe_files_of_another_plan_are_removed(self):
        def work(project):  # the planner wrote a file under the wrong plan id
            self.put("state/meals/plan-recipes-1.json", {"plan_id": "req-typo", "recipes": []})
            self.put("state/meals/plan-recipes-2.json", {"plan_id": ID, "recipes": []})
            self.good()(project)

        self.script = [work]
        self.run_job()
        self.assertFalse(self.live("plan-recipes-1.json"))
        self.assertTrue(self.live("plan-recipes-2.json"))

    # --- Last week's plan is put aside while the agent works ---

    def live(self, name):
        return os.path.exists(os.path.join(self.project, "state/meals", name))

    def aside(self):
        return os.path.join(self.project, "state/meals/previous")

    def old_plan(self):
        """A finished plan of an earlier week, as the planner left it."""
        self.put("state/meals/plan.json", fx.plan(plan_id="req-old"))
        self.put("state/meals/plan-recipes-1.json", {"plan_id": "req-old", "recipes": []})
        with open(os.path.join(self.project, "state/meals/observed_prices.txt"), "w", encoding="utf-8") as handle:
            handle.write("2026-12-14 | Willys | Kycklingfilé 620 g | 79,90 kr/frp (kampanj, Göteborg)\n")

    def plan_id(self):
        return plan_module.load_json(self.project, "state/meals/plan.json")["plan_id"]

    def test_last_weeks_files_are_put_aside_so_the_agent_has_nothing_to_read_and_the_dashboard_keeps_showing_them(self):
        self.old_plan()
        seen = {}

        def work(project):
            seen["live"] = [name for name in ("plan.json", "plan-recipes-1.json", "observed_prices.txt") if self.live(name)]
            seen["aside"] = sorted(os.listdir(self.aside()))
            seen["shown"] = plan_module.load_shown_plan(project)[0]["plan_id"]
            seen["status"] = dashboard.api_state(project, TODAY)["plan"]["plan_id"]
            self.good()(project)

        self.script = [work]
        self.run_job()
        self.assertEqual(seen, {"live": [], "aside": ["observed_prices.txt", "plan-recipes-1.json", "plan.json"],
                                "shown": "req-old", "status": "req-old"})
        self.assertEqual(self.plan_id(), ID)
        self.assertFalse(os.path.exists(self.aside()))
        self.assertFalse(self.live("plan-recipes-1.json"))  # last week's recipes went with last week's plan

    def test_the_prices_last_week_saw_are_in_the_log_before_the_file_is_put_aside(self):
        self.old_plan()
        self.script = [self.good()]
        self.run_job()
        self.assertEqual([(entry["store"], entry["sek"]) for entry in prices.load_log(self.project)], [("Willys", 79.9)])

    def test_the_last_plan_comes_back_when_the_agent_writes_no_plan(self):
        self.old_plan()
        with self.assertRaisesRegex(runner.RunError, "did not write a plan"):
            self.run_job()
        self.assertEqual(self.plan_id(), "req-old")
        self.assertTrue(self.live("plan-recipes-1.json") and self.live("observed_prices.txt"))
        self.assertFalse(os.path.exists(self.aside()))

    def test_stopping_brings_the_last_plan_back_and_drops_what_the_agent_had_written(self):
        self.old_plan()

        def stopped(project):
            self.put("state/meals/plan-recipes-1.json", {"plan_id": ID, "recipes": [{"id": "r1"}]})
            raise runner.Stopped()

        self.script = [stopped]
        with self.assertRaises(runner.Stopped):
            self.run_job()
        self.assertEqual(self.plan_id(), "req-old")
        self.assertEqual(plan_module.load_json(self.project, "state/meals/plan-recipes-1.json"),
                         {"plan_id": "req-old", "recipes": []})
        self.assertFalse(os.path.exists(self.aside()))

    def test_a_plan_that_was_written_stays_when_the_run_is_stopped_later(self):
        self.old_plan()
        self.script = [self.good()]

        def fill(project):
            raise runner.Stopped()
            yield

        with self.assertRaises(runner.Stopped):
            self.run_job(fill=fill)
        self.assertEqual(self.plan_id(), ID)
        self.assertFalse(os.path.exists(self.aside()))

    def test_recipe_files_a_run_left_without_a_plan_are_cleared_and_the_plan_put_aside_before_stays(self):
        self.old_plan()
        runner.stash_plan(self.project)  # a run that put the plan aside and died...
        self.put("state/meals/plan-recipes-3.json", {"plan_id": "req-dead", "recipes": []})  # ...after some recipes
        seen = {}

        def work(project):
            seen["left"] = self.live("plan-recipes-3.json")
            seen["aside"] = sorted(os.listdir(self.aside()))
            self.good()(project)

        self.script = [work]
        self.run_job()
        self.assertEqual(seen, {"left": False, "aside": ["observed_prices.txt", "plan-recipes-1.json", "plan.json"]})

    def test_with_no_plan_before_there_is_nothing_to_put_aside_or_bring_back(self):
        seen = {}

        def work(project):
            seen["aside"] = os.path.exists(self.aside())
            self.good()(project)

        self.script = [work]
        self.run_job()
        self.assertEqual((seen, self.plan_id()), ({"aside": False}, ID))

    def test_the_short_price_list_is_written_before_the_agent_runs(self):
        with open(os.path.join(self.project, "state/meals/price_log.txt"), "w", encoding="utf-8") as handle:
            handle.write("2026-12-07 | Willys | Kycklingfilé 620 g | 89,90 kr/frp (kampanj)\n"
                         "2026-12-14 | Willys | Kycklingfilé 620 g | 79,90 kr/frp (kampanj)\n"
                         "2026-12-14 | ICA | Ägg 12-pack | 42 kr/frp\n")
        seen = {}

        def work(project):
            with open(os.path.join(project, "state/meals/price_recent.txt"), encoding="utf-8") as handle:
                seen["recent"] = handle.read()
            self.good()(project)

        self.script = [work]
        self.run_job()
        self.assertEqual(seen["recent"], prices.RECENT_HEADER + "\n"
                                         "2026-12-14 | Willys | Kycklingfilé 620 g | 79.9 kr/frp (kampanj; 1 earlier price 89.9 kr)\n"
                                         "2026-12-14 | ICA | Ägg 12-pack | 42 kr/frp\n")

    def test_the_photos_and_the_store_prices_are_fetched_side_by_side(self):
        running, met = {"photos": threading.Event(), "fill": threading.Event()}, {}

        def photos(project, plan, log):
            running["photos"].set()
            met["photos"] = running["fill"].wait(5)  # only true when the other step runs at the same time

        def fill(project):
            running["fill"].set()
            met["fill"] = running["photos"].wait(5)
            return iter(())

        self.script = [self.good()]
        self.run_job(photos=photos, fill=fill)
        self.assertEqual(met, {"photos": True, "fill": True})


class Starting(Project):
    def setUp(self):
        super().setUp()
        self.held, self.calls = [], []

    def tearDown(self):
        for handle in self.held:
            os.close(handle)
        super().tearDown()

    def popen(self, args, **kwargs):
        """The job keeps the run lock by keeping its file open: a copy of the descriptor does the same."""
        self.calls.append((args, kwargs))
        self.held.append(os.dup(int(args[args.index("--lock-fd") + 1])))
        return object()

    def test_the_job_is_started_on_its_own_and_holds_the_lock(self):
        runner.start(self.project, ID, popen=self.popen, claude="/claude")
        args, kwargs = self.calls[0]
        self.assertEqual(args[0], sys.executable)
        self.assertEqual(args[2:8], ["--run", ID, "--project", self.project, "--claude", "/claude"])
        self.assertTrue(kwargs["start_new_session"])
        self.assertEqual(kwargs["pass_fds"], [int(args[-1])])
        self.assertEqual(kwargs["stdin"], subprocess.DEVNULL)
        found = runner.status(self.project)
        self.assertEqual((found["state"], found["request_id"], found["step"]), ("running", ID, "Starting"))

    def test_a_second_job_is_not_started_beside_the_first(self):
        runner.start(self.project, ID, popen=self.popen, claude="/claude")
        with self.assertRaisesRegex(ValueError, "being made already"):
            runner.start(self.project, "req-2", popen=self.popen, claude="/claude")
        self.assertEqual(len(self.calls), 1)

    def test_a_job_that_died_without_saying_so_is_reported_as_failed(self):
        runner.start(self.project, ID, popen=self.popen, claude="/claude")
        os.close(self.held.pop())  # the job is gone
        found = runner.status(self.project)
        self.assertEqual(found["state"], "failed")
        self.assertIn("run.log", found["message"])
        runner.start(self.project, "req-2", popen=self.popen, claude="/claude")  # and another can start
        self.assertEqual(runner.status(self.project)["request_id"], "req-2")

    def test_claude_not_being_found_is_said_in_words(self):
        with mock.patch.object(runner, "find_claude", return_value=None):
            with self.assertRaisesRegex(ValueError, "Claude Code was not found"):
                runner.start(self.project, ID, popen=self.popen)
        self.assertEqual(self.calls, [])

    def test_a_job_that_cannot_be_started_leaves_the_lock_free(self):
        def broken(args, **kwargs):
            raise OSError("no such file")

        with self.assertRaises(OSError):
            runner.start(self.project, ID, popen=broken, claude="/claude")
        found = runner.status(self.project)
        self.assertEqual(found["state"], "failed")
        self.assertIn("could not be started", found["message"])
        runner.start(self.project, ID, popen=self.popen, claude="/claude")

    def test_nothing_has_run_before_the_first_request(self):
        self.assertEqual(runner.status(self.project)["state"], "idle")


class Stopping(Project):
    def setUp(self):
        super().setUp()
        self.killed = []
        self.lock = runner.take_run_lock(self.project)  # as the running job holds it

    def tearDown(self):
        os.close(self.lock)
        super().tearDown()

    def kill(self, pid, sent):
        self.killed.append((pid, sent))

    def test_the_job_and_its_agent_are_stopped_together(self):
        runner.write_run(self.project, state="running", pid=4242)
        self.assertTrue(runner.stop(self.project, kill=self.kill))
        self.assertEqual(self.killed, [(4242, signal.SIGTERM)])
        self.assertEqual(runner.status(self.project)["state"], "stopped")

    def test_a_process_group_that_is_not_the_jobs_is_never_signalled(self):
        for pid in (0, 1, -1, True, "4242", None):
            runner.write_run(self.project, state="running", pid=pid)
            self.assertFalse(runner.stop(self.project, kill=self.kill), pid)
        self.assertEqual(self.killed, [])

    def test_nothing_is_stopped_when_nothing_runs(self):
        runner.write_run(self.project, state="done", pid=4242)
        self.assertFalse(runner.stop(self.project, kill=self.kill))
        self.assertEqual(self.killed, [])

    def test_a_job_that_is_already_gone_is_not_an_error(self):
        runner.write_run(self.project, state="running", pid=4242)

        def gone(pid, sent):
            raise ProcessLookupError()

        self.assertFalse(runner.stop(self.project, kill=gone))


class Ending(Project):
    def setUp(self):
        super().setUp()
        original = signal.getsignal(signal.SIGTERM)
        self.addCleanup(signal.signal, signal.SIGTERM, original)  # job() takes SIGTERM over for itself

    def job(self, **how):
        with mock.patch.object(runner, "run", **how), mock.patch.object(runner, "log", lambda text: None), \
                redirect_stderr(io.StringIO()):
            code = runner.job(self.project, ID, "/claude")
        return code, runner.read_run(self.project)

    def test_a_finished_job_says_so(self):
        code, found = self.job(return_value=[])
        self.assertEqual((code, found["state"], found["step"], found["message"]), (0, "done", "Done", ""))
        self.assertEqual(found["pid"], os.getpid())

    def test_problems_that_remain_are_counted(self):
        found = self.job(return_value=["a", "b"])[1]
        self.assertEqual((found["state"], found["message"]), ("done", "2 problem(s) remain: see the banner on the plan."))

    def test_each_way_to_fail_is_told_in_words(self):
        code, found = self.job(side_effect=runner.RunError("The planner did not write a plan."))
        self.assertEqual((code, found["state"], found["message"]), (1, "failed", "The planner did not write a plan."))
        found = self.job(side_effect=ValueError("boom"))[1]
        self.assertEqual((found["state"], found["message"]), ("failed", "Something went wrong (see state/meals/run.log)."))
        found = self.job(side_effect=runner.Stopped())[1]
        self.assertEqual(found["state"], "stopped")


class CommandLine(Project):
    def run_main(self, *args):
        return subprocess.run([sys.executable, os.path.join(ROOT, "agents/meals/runner.py"), "--project", self.project]
                              + list(args), capture_output=True, text=True)

    def test_status_and_stop_can_be_asked_for_by_hand(self):
        found = self.run_main("--status")
        self.assertEqual((found.returncode, json.loads(found.stdout)["state"]), (0, "idle"))
        self.assertEqual(self.run_main("--stop").stdout.strip(), "nothing is running")


if __name__ == "__main__":
    unittest.main()
