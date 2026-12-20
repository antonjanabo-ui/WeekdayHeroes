#!/usr/bin/env python3
"""PreToolUse hook around tools/mail_policy.py.

Exit 2 blocks the call and shows Claude the reason; exit 0 leaves it to the
normal permission prompts. Any error blocks the call (fail closed).
"""

import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)


def main():
    try:
        import mail_policy

        event = json.load(sys.stdin)
        reason = mail_policy.check(
            event["tool_name"],
            event.get("tool_input") or {},
            os.environ.get("CLAUDE_PROJECT_DIR") or os.path.dirname(HERE),
            event.get("agent_type"),
        )
    except Exception as error:
        reason = "the guard could not check this call (%s: %s)." % (type(error).__name__, error)
    if reason:
        print("Blocked by the inbox guard: " + reason, file=sys.stderr)
        sys.exit(2)


if __name__ == "__main__":
    main()
