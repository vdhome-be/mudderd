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

## The co-pilot (`mud tui`)

`uv run mud tui` (needs the `tui` extra: `uv sync --extra tui`, or `pip install "mudderd[tui]"`) shows the
session in one window: status bar (room, exits, HP/MP bars, balance and equilibrium, mode, idle time and a
warning after 15 minutes without game output, pending proposals), game text with prompt lines folded away,
agent proposals, and the event log. Keys: type a game command and Enter; select a proposal and Ctrl+Y / Ctrl+N
(or `/y <id>`, `/n <id>`); F2 sends a password masked; Ctrl+Q quits. It is a client of the daemon: quitting it
leaves the session running.

## Playing from your phone (Remote Control relay)

`harness/adapters/claude-code/relay.ps1` starts a Haiku Claude Code session with Remote Control, on your
claude.ai subscription (it clears ANTHROPIC_API_KEY for its own process). In the Claude app or on claude.ai,
open the `mudder-relay` session and type game commands: the relay sends them verbatim with your human token
and shows the reply plus a status line. `y <id>` / `n <id>` approve or reject agent proposals, `?` shows state,
`more` shows further output. Its only tools are six exact `uv run mud --json` commands (send, read, state,
pending, approve, reject); everything else is denied without a prompt. It never invents commands, so every
action is still typed by you: keep it that way on games with rules about automation.

1. Start and log in to a session on your computer (`mud start`, `mud send --secret`).
2. `./harness/adapters/claude-code/relay.ps1` in a new terminal.
3. Claude app: Code, then the `mudder-relay` session.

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
