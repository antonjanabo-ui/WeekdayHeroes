# Vardagsagenterna

Household agents run by Claude Code. Built so far: the Inbox Assistant. The Meal Planner is not built yet.

## Inbox Assistant

Open this folder in a new Claude Code session (so the command and agent load), with the Gmail and Google Calendar connectors on, and type:

| Command | What it does |
|---|---|
| `/inbox preview` | Reads the newest 25 threads and shows what it would do. Changes nothing. |
| `/inbox` | Labels new mail, updates to-dos and reminders, writes `digests/<date>.md` |
| `/inbox backlog` | One-time cleanup: subscription report and archive proposal |
| `/inbox apply` | Archives what you approve |

It uses its own `Action/…` and `Type/…` labels and leaves your other labels alone.

### Emil's dashboard

The assistant is called Emil. His dashboard shows emails per label, a color-coded to-do list, drafts to review, paid subscriptions, and every newsletter sender with the unsubscribe link from their mail (listed, never opened). To open it, double-click `emil-dashboard.command`, or run:

```bash
python3 agents/inbox/dashboard.py --serve
```

and go to http://localhost:8765. There you can mark a to-do complete and a newsletter unsubscribed, and undo either. Your ticks are saved in `state/` and only this computer can reach the page. Gmail's labels follow on Emil's next run; calendar reminders stay, since he may not delete events.

After each run Emil also writes `digests/dashboard.html`, a read-only copy that opens without the program running.

It is a local file holding private mail data; `state/` and `digests/` are kept out of git. A hook (`agents/inbox/record.py`) records what Emil does. To rebuild that record from past sessions, run it with `--backfill <this project's folder under ~/.claude/projects>`.

### What it cannot do

`tools/guard_hook.py` and `.claude/settings.json` block sending, deleting, marking as spam and archiving without your approval. The rules are in `tools/mail_policy.py`; how mail is judged is in `agents/inbox/RULES.md`.

If you reconnect Gmail or Calendar, the connector gets a new id. Update it in `tools/mail_policy.py`, `.claude/settings.json` and `.claude/agents/inbox-assistant.md`.

## Tests

```bash
python3 -m unittest discover -s tests -t .
```
