#!/usr/bin/env python3
"""Make the plan: run Claude's meal-planner agent for the saved request, then do the code steps.

  --run <request id>   the whole job, as the dashboard starts it when Request plan is pressed
  --status             print where the last run stands
  --stop               stop a run

The job is what the /meals skill does. The planner agent writes the plan; plan.py checks it (the agent gets
two goes at fixing errors); the prices join the price log; the recipe photos are fetched; store websites are
asked about rows without a price; and the shopping list and digest are written. Only the planning is Claude,
run as the restricted meal-planner agent: it can read the meal files, write its own plan files and fetch
Matpriskollen and the recipe sites (tools/meals_policy.py, applied by the guard hook). It gets no shell and
no connectors. Everything else is code.

state/meals/run.json says how far the job is and state/meals/run.log what happened. The running job holds a
lock on state/meals/run.lock, which is how a dead job is told from a slow one. Standard library only.
"""

import argparse
import contextlib
import fcntl
import glob
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import threading
import traceback
from datetime import date, datetime

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from agents.meals import plan as plan_module  # noqa: E402
from agents.meals import prices, recipes, storeweb  # noqa: E402

RUN = "state/meals/run.json"
LOG = "state/meals/run.log"
LOCK = "state/meals/run.lock"
STATE_LOCK = "state/meals/state.lock"
MODEL = "sonnet"
TOOLS = "Read,Write,WebSearch,WebFetch"
ALLOWED = "Write,WebSearch,WebFetch"  # reading the project's own files needs no permission; see READ_GUARD
AGENT_LIMIT = 90 * 60  # seconds one agent call may take
# The guard hook also checks what the agent reads in this unattended run.
READ_GUARD = {"hooks": {"PreToolUse": [{"matcher": "^Read$", "hooks": [{
    "type": "command", "command": "python3 \"$CLAUDE_PROJECT_DIR/tools/guard_hook.py\"", "timeout": 30,
    "onFailure": "block"}]}]}}
NOT_FOUND = "Claude Code was not found on this computer. Open Claude Code in this project and type /meals."


class RunError(Exception):
    """Why the job could not finish, in words for the dashboard."""


class Stopped(BaseException):
    """The Stop button."""


# --- Files and locks -------------------------------------------------------------------


def path_of(project, name):
    full = os.path.join(project, name)
    os.makedirs(os.path.dirname(full), exist_ok=True)
    return full


@contextlib.contextmanager
def state_lock(project):
    """Held while the shopping list and its neighbours are read and written, by the dashboard or by a run."""
    handle = os.open(path_of(project, STATE_LOCK), os.O_CREAT | os.O_RDWR, 0o600)
    try:
        fcntl.flock(handle, fcntl.LOCK_EX)
        yield
    finally:
        os.close(handle)


def take_run_lock(project):
    """The run lock's file descriptor, or None when a run holds it."""
    handle = os.open(path_of(project, LOCK), os.O_CREAT | os.O_RDWR, 0o600)
    try:
        fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        os.close(handle)
        return None
    return handle


def read_run(project):
    try:
        with open(os.path.join(project, RUN), encoding="utf-8") as handle:
            found = json.load(handle)
    except (OSError, ValueError):
        return {}
    return found if isinstance(found, dict) else {}


def write_run(project, **fields):
    data = dict(read_run(project), **fields)
    full = path_of(project, RUN)
    with open(full + ".tmp", "w", encoding="utf-8") as handle:
        json.dump(data, handle, ensure_ascii=False)
    os.replace(full + ".tmp", full)


def now_text():
    return datetime.now().replace(microsecond=0).isoformat()


def log(message):
    print("%s %s" % (datetime.now().strftime("%H:%M:%S"), message), flush=True)


def status(project):
    """{"state": idle|running|done|failed|stopped, "request_id", "step", "detail", "started_at", ...}."""
    found = read_run(project)
    out = {key: found.get(key) or "" for key in ("request_id", "step", "detail", "started_at", "finished_at",
                                                 "message")}
    out["state"] = found.get("state") or "idle"
    out["usage"] = found["usage"] if isinstance(found.get("usage"), dict) else None
    if out["state"] == "running":
        handle = take_run_lock(project)
        if handle is not None:  # nothing holds the lock: the job died without saying so
            os.close(handle)
            out.update(state="failed", message="The planner stopped before it finished (see %s)." % LOG)
    return out


# --- Claude ----------------------------------------------------------------------------


def version_of(path):
    """The version numbers in an app's path, for picking the newest."""
    found = re.search(r"/claude-code/(\d+(?:\.\d+)*)/", path)
    return tuple(int(part) for part in found.group(1).split(".")) if found else ()


def find_claude(env=None, home=None):
    """The claude command: MEALS_CLAUDE_BIN, the one on the PATH, else the one inside the Claude desktop app."""
    env = os.environ if env is None else env
    home = home or env.get("HOME") or os.path.expanduser("~")
    named = env.get("MEALS_CLAUDE_BIN")
    if named:
        return named if os.path.isfile(named) and os.access(named, os.X_OK) else None
    found = shutil.which("claude", path=env.get("PATH"))
    if found:
        return found
    support = os.path.join(home, "Library", "Application Support", "Claude")
    inside = os.path.join("claude.app", "Contents", "MacOS", "claude")
    for pattern in (os.path.join(home, ".claude", "local", "claude"),
                    os.path.join(glob.escape(support), "claude-code", "*", "*", inside),
                    os.path.join(glob.escape(support), "claude-code-fixed", "*", inside)):
        places = [path for path in glob.glob(pattern) if os.access(path, os.X_OK)]
        if places:
            return max(places, key=version_of)
    return None


def claude_env(env=None):
    """A plain environment: nothing of the session or shell that started the dashboard."""
    env = os.environ if env is None else env
    out = {key: env[key] for key in ("HOME", "USER", "LOGNAME", "LANG", "LC_ALL", "TMPDIR", "SHELL") if key in env}
    out["PATH"] = "/usr/bin:/bin:/usr/sbin:/sbin:/usr/local/bin:/opt/homebrew/bin"
    return out


def command(claude, prompt):
    return [claude, "-p", prompt, "--agent", "meal-planner", "--setting-sources", "project",
            "--settings", json.dumps(READ_GUARD), "--permission-mode", "dontAsk", "--tools", TOOLS,
            "--allowedTools", ALLOWED, "--strict-mcp-config", "--model", MODEL,
            "--output-format", "stream-json", "--verbose", "--no-session-persistence"]


def note_progress(event, seen):
    """Count what the agent is doing from one event of its stream. Returns a line for the log, or None."""
    if event.get("type") != "assistant":
        return None
    lines = []
    for block in (event.get("message") or {}).get("content") or []:
        if not isinstance(block, dict) or block.get("type") != "tool_use":
            continue
        name, args = block.get("name"), block.get("input") if isinstance(block.get("input"), dict) else {}
        if name == "WebFetch":
            seen["pages"] += 1
            lines.append("reads " + str(args.get("url", ""))[:200])
        elif name == "WebSearch":
            lines.append("searches " + str(args.get("query", ""))[:120])
        elif name in ("Read", "Write"):
            file = os.path.basename(str(args.get("file_path", "")))
            lines.append("%s %s" % (name.lower() + "s", file[:80]))
            if name == "Write" and plan_module.RECIPE_FILE.match(file):
                seen["meals"].add(file)
            elif name == "Write" and file == "plan.json":
                seen["plan"] = True
    return "; ".join(lines) or None


def progress_text(seen):
    parts = ["%d web page%s read" % (seen["pages"], "" if seen["pages"] == 1 else "s")] if seen["pages"] else []
    if seen["meals"]:
        parts.append("recipes written for %d meal%s" % (len(seen["meals"]), "" if len(seen["meals"]) == 1 else "s"))
    if seen["plan"]:
        parts.append("plan written")
    return ", ".join(parts)


def usage_of(event):
    """What one agent call used, from its result event: {"cost" (USD), "turns", "input", "output"} (tokens)."""
    def number(value):
        return value if isinstance(value, (int, float)) and not isinstance(value, bool) else 0

    counts = event.get("usage") if isinstance(event.get("usage"), dict) else {}
    return {"cost": round(number(event.get("total_cost_usd")), 4), "turns": int(number(event.get("num_turns"))),
            "input": int(sum(number(counts.get(key)) for key in
                             ("input_tokens", "cache_creation_input_tokens", "cache_read_input_tokens"))),
            "output": int(number(counts.get("output_tokens")))}


def run_agent(project, claude, prompt, report, popen=subprocess.Popen, limit=AGENT_LIMIT):
    """Run the meal-planner agent once. Returns {"ok", "message", "usage"}; report(detail) hears how far it is."""
    seen, result = {"pages": 0, "meals": set(), "plan": False}, {"ok": False, "message": "the planner gave no answer"}
    process = popen(command(claude, prompt), cwd=project, env=claude_env(), stdin=subprocess.DEVNULL,
                    stdout=subprocess.PIPE, stderr=sys.stderr, text=True)
    watchdog = threading.Timer(limit, process.kill)
    watchdog.daemon = True
    watchdog.start()
    try:
        for line in process.stdout:
            try:
                event = json.loads(line)
            except ValueError:
                log("claude: " + line.strip()[:300])
                continue
            if not isinstance(event, dict):
                continue
            done = note_progress(event, seen)
            if done:
                log(done)
                report(progress_text(seen))
            if event.get("type") == "result":
                text = str(event.get("result") or event.get("subtype") or "")[:600]
                used = usage_of(event)
                result = {"ok": not event.get("is_error"), "message": text, "usage": used}
                log("result (%s, cost %s, %d turns, %d tokens in, %d out): %s"
                    % (event.get("subtype"), event.get("total_cost_usd"), used["turns"], used["input"],
                       used["output"], text))
                for denied in event.get("permission_denials") or []:
                    log("refused: %s" % str(denied)[:200])
        process.wait()
    finally:
        watchdog.cancel()
        if process.poll() is None:
            process.kill()
    return result


# --- The job ---------------------------------------------------------------------------


def plan_prompt(today, request_id, where):
    return ("Mode: plan\nToday: %s\nRequest id: %s\nStores to read offers from (picked by the household): %s"
            % (today.isoformat(), request_id, json.dumps(where, ensure_ascii=False)))


def fix_prompt(errors):
    return "Mode: fix\nThe check found these errors:\n" + "\n".join("- " + error for error in errors[:60])


def plan_errors(project, request):
    plan, errors, _ = plan_module.load_plan(project)
    if not isinstance(plan, dict):
        return ["plan.json is missing or is not valid JSON"]
    try:
        return errors + plan_module.validate(plan, request)[0]
    except (TypeError, AttributeError, KeyError) as error:
        return errors + ["plan.json could not be checked (%s)" % error]


def drop_old_recipe_files(project, plan_id):
    """Delete the recipe files an earlier plan left, so they are not reported as strays."""
    folder = os.path.join(project, os.path.dirname(plan_module.PLAN))
    for name in os.listdir(folder):
        if not plan_module.RECIPE_FILE.match(name):
            continue
        part = plan_module.load_json(project, os.path.join(os.path.dirname(plan_module.PLAN), name))
        if isinstance(part, dict) and part.get("plan_id") != plan_id:
            os.remove(os.path.join(folder, name))


def plan_files(folder):
    """The files of a plan in a folder: plan.json, its recipe files and the prices the planner saw."""
    try:
        names = os.listdir(folder)
    except OSError:
        return []
    return sorted(name for name in names
                  if name in ("plan.json", "observed_prices.txt") or plan_module.RECIPE_FILE.match(name))


def stash_plan(project):
    """Put the last plan's files aside before the planner writes the next ones.

    The agent reads every file it is about to overwrite, so leaving the old plan in place makes it take in
    some twenty thousand tokens it has no use for (and copy from them). The dashboard shows the plan that was
    put aside until the new plan.json is written, and settle_plan puts it back when the run gives no plan.
    """
    live = os.path.join(project, os.path.dirname(plan_module.PLAN))
    aside = os.path.join(project, plan_module.PREVIOUS)
    prices.merge(project)  # prices a dead run saw but did not log yet are not lost with the file
    with state_lock(project):
        names = plan_files(live)
        if "plan.json" in names:  # a plan: it takes the place of the one put aside before
            shutil.rmtree(aside, ignore_errors=True)
            os.makedirs(aside)
            for name in names:
                os.replace(os.path.join(live, name), os.path.join(aside, name))
        else:  # recipe files of a run that never wrote its plan.json: the plan put aside, if any, is the last
            for name in names:
                if plan_module.RECIPE_FILE.match(name):
                    os.remove(os.path.join(live, name))


def settle_plan(project, request_id):
    """The run is over: keep the new plan if its plan.json is there, else put the old plan back."""
    live = os.path.join(project, os.path.dirname(plan_module.PLAN))
    aside = os.path.join(project, plan_module.PREVIOUS)
    if not os.path.isdir(aside):
        return
    found = plan_module.load_json(project, plan_module.PLAN)
    if not (isinstance(found, dict) and found.get("plan_id") == request_id):
        prices.merge(project)
        with state_lock(project):
            for name in plan_files(live):
                os.remove(os.path.join(live, name))
            for name in plan_files(aside):
                os.replace(os.path.join(aside, name), os.path.join(live, name))
    with state_lock(project):
        shutil.rmtree(aside, ignore_errors=True)


def fetch_photos(project, plan, photos):
    try:
        photos(project, plan, log=log)
    except Exception:  # a photo never stops the plan
        traceback.print_exc()


def run(project, request_id, claude, agent=run_agent, photos=recipes.fetch_all, fill=storeweb.fill, today=None):
    """The whole job for one request. Raises RunError with what went wrong."""
    from agents.meals import dashboard  # imported here: the dashboard imports this module

    today = today or date.today()
    spent = {"cost": 0.0, "turns": 0, "input": 0, "output": 0, "calls": 0}

    def report(step, detail=""):
        write_run(project, state="running", step=step, detail=detail)
        log(step + (" (%s)" % detail if detail else ""))

    def ask(step, prompt):
        report(step)
        answer = agent(project, claude, prompt, lambda detail: write_run(project, step=step, detail=detail))
        for key, value in (answer.get("usage") or {}).items():
            if key in spent:
                spent[key] += value
        spent["calls"] += 1
        write_run(project, usage=dict(spent, cost=round(spent["cost"], 4)))
        return answer

    request = plan_module.load_json(project, plan_module.REQUEST)
    if not isinstance(request, dict) or request.get("id") != request_id or request.get("status") != "requested":
        raise RunError("The request changed. Press Request plan again.")
    where = dashboard.area_settings(request, dashboard.load_prefs(project))
    try:
        prices.write_recent(project)
    except OSError:  # the planner reads the whole log instead
        traceback.print_exc()
    stash_plan(project)
    try:
        answer = ask("Planning the week (reading offers and recipes)", plan_prompt(today, request_id, where))
        plan = plan_module.load_plan(project)[0]
        if not isinstance(plan, dict) or plan.get("plan_id") != request_id:
            raise RunError("The planner did not write a plan: %s" % (answer["message"] or "no reason given"))
        errors = plan_errors(project, request)
        for _ in range(2):
            if not errors:
                break
            ask("Fixing %d problem%s in the plan" % (len(errors), "" if len(errors) == 1 else "s"),
                fix_prompt(errors))
            errors = plan_errors(project, request)
    finally:  # the new plan stays when it was written, otherwise the last one comes back (also after Stop)
        settle_plan(project, request_id)
    plan = plan_module.load_plan(project)[0]
    drop_old_recipe_files(project, request_id)
    report("Saving the prices")
    prices.merge(project)
    # The photos come from the recipe sites and the prices from a store site, so the two waits overlap.
    report("Fetching the recipe photos and looking up store prices")
    pictures = threading.Thread(target=fetch_photos, args=(project, plan, photos), daemon=True)
    pictures.start()
    try:
        with state_lock(project):
            dashboard.export(project)  # builds the shopping list from the new plan
        for line in fill(project):
            log(line)
    except Exception:  # the list keeps its estimates
        traceback.print_exc()
    pictures.join()
    report("Writing the shopping list")
    with state_lock(project):
        dashboard.export(project)
    return errors


def start(project, request_id, popen=subprocess.Popen, claude=None):
    """Start the job in the background. Raises ValueError when it cannot be started."""
    claude = claude or find_claude()
    if not claude:
        raise ValueError(NOT_FOUND)
    lock = take_run_lock(project)
    if lock is None:
        raise ValueError("a plan is being made already")
    try:
        write_run(project, state="running", request_id=request_id, step="Starting", detail="", message="",
                  started_at=now_text(), finished_at="", pid=None, usage=None)
        with open(path_of(project, LOG), "w", encoding="utf-8") as handle:
            popen([sys.executable, os.path.abspath(__file__), "--run", request_id, "--project", project,
                   "--claude", claude, "--lock-fd", str(lock)], cwd=project, stdin=subprocess.DEVNULL,
                  stdout=handle, stderr=handle, start_new_session=True, pass_fds=[lock])
    except OSError as error:
        write_run(project, state="failed", message="The planner could not be started (%s)." % error)
        raise
    finally:
        os.close(lock)  # the job holds its own copy


def stop(project, kill=os.killpg):
    """Stop the running job and the agent it started. Returns False when nothing runs."""
    found = read_run(project)
    if status(project)["state"] != "running" or not isinstance(found.get("pid"), int) or found["pid"] <= 1:
        return False
    try:
        kill(found["pid"], signal.SIGTERM)  # the job leads its own process group
    except OSError:
        return False
    write_run(project, state="stopped", finished_at=now_text(), message="Stopped. Press Try again to start over.")
    return True


def job(project, request_id, claude):
    """Run the job in this process and write down how it ended."""

    def stopped(*_):
        raise Stopped()

    signal.signal(signal.SIGTERM, stopped)
    write_run(project, pid=os.getpid())
    try:
        errors = run(project, request_id, claude)
    except Stopped:
        write_run(project, state="stopped", finished_at=now_text(), message="Stopped. Press Try again to start over.")
        return 1
    except RunError as error:
        write_run(project, state="failed", finished_at=now_text(), message=str(error))
        log(str(error))
        return 1
    except Exception:
        traceback.print_exc()
        write_run(project, state="failed", finished_at=now_text(), message="Something went wrong (see %s)." % LOG)
        return 1
    write_run(project, state="done", step="Done", detail="", finished_at=now_text(),
              message="%d problem(s) remain: see the banner on the plan." % len(errors) if errors else "")
    log("done")
    return 0


def main():
    parser = argparse.ArgumentParser(description="Make the meal plan")
    parser.add_argument("--run", metavar="REQUEST_ID", help="run the whole job for this request")
    parser.add_argument("--status", action="store_true", help="print where the last run stands")
    parser.add_argument("--stop", action="store_true", help="stop a run")
    parser.add_argument("--project", default=ROOT, help=argparse.SUPPRESS)
    parser.add_argument("--claude", help=argparse.SUPPRESS)
    parser.add_argument("--lock-fd", type=int, help=argparse.SUPPRESS)
    args = parser.parse_args()
    if args.status:
        print(json.dumps(status(args.project), ensure_ascii=False))
    elif args.stop:
        print("stopped" if stop(args.project) else "nothing is running")
    elif args.run:
        claude = args.claude or find_claude()
        if not claude:
            sys.exit(NOT_FOUND)
        if args.lock_fd is None and take_run_lock(args.project) is None:  # kept open until this process ends
            sys.exit("a plan is being made already")
        return job(args.project, args.run, claude)
    else:
        parser.print_help()
    return 0


if __name__ == "__main__":
    sys.exit(main())
