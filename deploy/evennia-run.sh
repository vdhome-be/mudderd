#!/usr/bin/env bash
# Evennia container: bring the test target up, then stay in the foreground on its logs.
set -euo pipefail
cd /app/servers/evennia
uv run --frozen python up.py
exec tail -F testgame/server/logs/server.log testgame/server/logs/portal.log
