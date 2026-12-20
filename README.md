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

### What it cannot do

`tools/guard_hook.py` and `.claude/settings.json` block sending, deleting, marking as spam and archiving without your approval. The rules are in `tools/mail_policy.py`; how mail is judged is in `agents/inbox/RULES.md`.

If you reconnect Gmail or Calendar, the connector gets a new id. Update it in `tools/mail_policy.py`, `.claude/settings.json` and `.claude/agents/inbox-assistant.md`.

## Tests

```bash
python3 -m unittest discover -s tests -t .
```
