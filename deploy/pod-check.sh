#!/usr/bin/env bash
# Runner container: full-stack checks against the Evennia container in the same pod (shared localhost).
set -uo pipefail
cd /app
export MUDDER_ASSUME_HUMAN=1
fail=0
step() { echo; echo "=== $*"; }
run() { "$@" || { echo "!!! FAILED: $*"; fail=1; }; }

step "wait for Evennia on 127.0.0.1:4100 and its login file"
for i in $(seq 1 120); do
  if [ -f /shared/.login ] && (exec 3<>/dev/tcp/127.0.0.1/4100) 2>/dev/null; then echo "up after ${i}s"; break; fi
  sleep 1
done

step "platform";       uname -sr; uv run --frozen python -c "import platform; print(platform.platform())"
step "canary";         run uv run --frozen mud canary
step "tests (incl. Evennia integration, state walk, fuzz)"
run uv run --frozen pytest -q -p no:cacheprovider

step "end to end: daemon + CLI against Evennia"
run uv run --frozen mud start 127.0.0.1 4100
run uv run --frozen mud wait "connect <username>" --timeout 15
run uv run --frozen mud send --secret-file /shared/.login
run uv run --frozen mud wait "^Exits:" --timeout 15
for i in 1 2 3 4 5 6 7; do uv run --frozen mud --json go unexplored | head -c 160; echo; done
run uv run --frozen mud go "Village Square"
uv run --frozen mud --json map | head -c 300; echo
step "secret never in the log"
if grep -F -e "$(cut -d' ' -f3 /shared/.login)" "$MUDDER_HOME/default.log" >/dev/null; then echo "!!! password in log"; fail=1; else echo "ok: not in log"; fi
step "doctor";         uv run --frozen mud doctor; true
run uv run --frozen mud stop

step "result"
if [ "$fail" = 0 ]; then echo "POD CHECK OK"; else echo "POD CHECK FAILED"; fi
exit $fail
