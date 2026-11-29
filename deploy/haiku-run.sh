#!/usr/bin/env bash
# Haiku plays the Evennia target inside the pod, with only the mudderd MCP tools.
set -uo pipefail
cd /app
export MUDDER_ASSUME_HUMAN=1
GOAL="${GOAL:-Explore every room you can reach (mud_go unexplored until nothing is left), kill the boar, rest to full, then go to the Village Square. Report rooms visited, kills and HP in 3 lines max.}"

for i in $(seq 1 120); do
  if [ -f /shared/.login ] && (exec 3<>/dev/tcp/127.0.0.1/4100) 2>/dev/null; then break; fi
  sleep 1
done
[ -n "${ANTHROPIC_API_KEY:-}" ] || { echo "!!! no ANTHROPIC_API_KEY in the container"; exit 2; }
echo "claude: $(claude --version 2>&1 | head -1)"

uv run --frozen mud start 127.0.0.1 4100
uv run --frozen mud wait "connect <username>" --timeout 15 >/dev/null
uv run --frozen mud send --secret-file /shared/.login >/dev/null
uv run --frozen mud wait "^Exits:" --timeout 15 >/dev/null

claude -p --model haiku \
  --system-prompt-file harness/player.md \
  --strict-mcp-config --mcp-config harness/adapters/mcp/mudder.mcp.json \
  --tools "" \
  --allowedTools mcp__mudder__mud_help mcp__mudder__mud_state mcp__mudder__mud_read mcp__mudder__mud_act \
                 mcp__mudder__mud_map mcp__mudder__mud_go mcp__mudder__mud_pending \
  --output-format json "$GOAL" > /tmp/haiku.json 2>/tmp/haiku.err
code=$?
uv run --frozen python - <<'EOF'
import json
raw = open("/tmp/haiku.json", encoding="utf-8").read()
raw = raw[raw.find("{"):] if "{" in raw else "{}"
d = json.loads(raw)
print("HAIKU RESULT:", d.get("result"))
print("HAIKU STATS:", {k: d.get(k) for k in ("num_turns", "total_cost_usd", "duration_ms", "is_error")})
EOF
[ $code -eq 0 ] || { echo "claude exit $code"; head -c 600 /tmp/haiku.err; }
echo "--- commands Haiku sent:"
grep -E " in " "$MUDDER_HOME/default.log" | sed 's/^.\{20\}//' | tr '\n' ' '; echo
uv run --frozen mud --json map | head -c 200; echo
uv run --frozen mud stop >/dev/null
exit $code
