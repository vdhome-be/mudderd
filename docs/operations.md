# mudderd operations

## Before a session

```
uv run mud canary      # 10 sandboxed checks, exit 0 = harness healthy
uv run mud doctor      # environment, sessions, maps; every problem has a next step
```

## Start, play, stop

```
uv run mud start <host> <port> [--mode advise]
uv run mud send --secret            # password prompt, never echoed or logged
uv run mud watch                    # live view; y / n approves agent proposals
./harness/adapters/claude-code/play.ps1 "<goal>"         # Haiku with only the mudderd tools
uv run mud stop
```

## Monitoring the agent

Every op from any adapter (agent or human), its outcome, room changes and health changes become events,
kept in memory and appended to `~/.mudder/<name>.events.jsonl` (secrets redacted, polls not written).

```
uv run mud monitor --level summary   # one status line: room, hp, mode, pending, actions/min, errors, reconnects
uv run mud monitor --level actions   # each action and outcome, room entries, hp changes (default)
uv run mud monitor --level full      # actions interleaved with game text
uv run mud monitor --level debug     # also polls (read/state/...) and every GMCP package
uv run mud monitor --file ~/.mudder/default.events.jsonl --level actions   # replay, no daemon needed
uv run mud stats                     # counters; add --json for dashboards or other tools
```

`--once` prints the current backlog and exits; `--json` streams raw events for any other UI.

## Symptoms and fixes

| symptom | check | fix |
|---|---|---|
| "no running session" | `mud doctor` | `mud start` |
| session file but no answer | doctor shows `session X: fail` | `mud doctor --fix`, then `mud start` |
| `*.err` reported | doctor shows the crash reason | read it, `mud doctor --fix` clears it |
| agent gets "not connected: reconnecting" | `mud state` shows `reconnect.attempts` | wait; then log in again with `mud send --secret` |
| agent gets "not connected" (no reconnect) | remote host or Iron Realms | `mud stop`, `mud start`, log in |
| `mud go` stops with "map expected" | the map learned the real exit already | run the same `mud go` again |
| map looks wrong | `mud doctor` map line | `mud doctor --fix`; or delete the map file, it rebuilds |
| play runs billed to the API | doctor `billing: warn` | unset `ANTHROPIC_API_KEY` |
| human command refused (no TTY) | running from a script | run it from a real terminal |

## Reaching the pod's game from the host

The test world binds to `127.0.0.1` inside its container. To publish its port, set `MUD_TELNET_BIND=0.0.0.0` in the
container (the default is `127.0.0.1`) and publish `127.0.0.1:4100:4100` on the pod (`podman pod create -p
127.0.0.1:4100:4100`). Keep the host side on `127.0.0.1`.

## Iron Realms games

Advise mode only and no reconnect, both enforced in code. These games do not allow automation
that plays without you; ask staff in writing before any use.
