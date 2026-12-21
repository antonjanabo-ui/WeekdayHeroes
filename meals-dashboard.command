#!/bin/sh
# Double-click in Finder: starts the Meal Planner dashboard on this computer and opens it.
# Close the window to stop it.
cd "$(dirname "$0")" || exit 1
(sleep 1; open http://localhost:8766/) &
exec python3 agents/meals/dashboard.py --serve
