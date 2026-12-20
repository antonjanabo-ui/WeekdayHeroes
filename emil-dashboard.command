#!/bin/sh
# Double-click in Finder: starts Emil's dashboard on this computer and opens it.
# Close the window to stop it.
cd "$(dirname "$0")" || exit 1
(sleep 1; open http://localhost:8765/) &
exec python3 agents/inbox/dashboard.py --serve
