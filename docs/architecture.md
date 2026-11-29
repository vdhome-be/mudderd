# mudderd architecture

## Components

```
                 trust boundary: the MUD is untrusted
MUD server  <== telnet + GMCP ==>  MudSession (session.py)
                                     - ANSI stripped, prompts detected (idle partial line)
                                     - GMCP merged; Room.Info replaced per room
                                     - secrets sent with secret=True redacted from all input
                                     - room_listeners -> Mapper, close_listeners -> Hub reconnect
                                   Mapper (mapper.py)
                                     - SQLite per world: rooms, exits(src, dir, dst)
                                     - BFS routes, nearest unexplored, self-correcting exits
                                   Hub (daemon.py)
                                     - modes auto / advise, proposals, rate limit
                                     - walk with per-step checks
                                     - capabilities (self-advertised OPS table)
                                     - reconnect with backoff (transport only)
                 trust boundary: local processes holding the token
control port 127.0.0.1:<random>, JSON lines, token from ~/.mudder/<name>.json
      |                                   |
   mud CLI (cli.py)                 mudderd-mcp (mcp_server.py)
   human: start, send, approve,     agent: 7 tools, no human ops,
   watch, doctor, canary            no connect
                                          |
                 trust boundary: the model only sees the MCP tools
                                    any LLM via harness/adapters (MCP, claude-code, openai-compatible, shell-agent)
```

## Control protocol

One JSON object per connection: `{"token": ..., "op": ..., ...}` in, one JSON object out.
`dispatch()` never raises; every failure is `{"error": "<why and next step>"}`.
The authoritative op list is `daemon.OPS` and is served live by `op=capabilities`.

| op | role | purpose |
|---|---|---|
| capabilities | any | version, mode, policy, limits, ops |
| state | agent | compact GMCP state, mode, pending, reconnect |
| read / wait | agent | output since a seq / block on a regex |
| act | agent | one command (sent in auto, proposed in advise) |
| map / go | agent | map and routes / walk a route |
| pending | agent | proposals waiting |
| send / approve / reject / stop | human | human actions |

Two tokens: the agent token may call agent ops only (enforced in `dispatch`); human ops need the human
token. Adapters hold only the agent token. The shell adapter is for local test worlds only (see
[security.md](security.md)).

## Modes and policy (policy.py)

| host | default mode | auto allowed | reconnect default |
|---|---|---|---|
| localhost, 127.0.0.1, ::1 | auto | yes | on |
| other hosts | advise | with --mode auto | off |
| Iron Realms domains | advise | never | never |

## Files

| path | content |
|---|---|
| `~/.mudder/<name>.json` | control port, token, pid, host, mode (atomic write) |
| `~/.mudder/<name>.log` | timestamped text and GMCP, secrets redacted |
| `~/.mudder/<name>.err` | daemon crash reason |
| `~/.mudder/<name>.events.jsonl` | monitoring events: actions, outcomes, rooms, vitals (secrets redacted) |
| `~/.mudder/<name>.lock` | single-instance lock |
| `~/.mudder/maps/<host>_<port>.sqlite` | room graph |

## Health and self-healing

- `mud canary`: sandboxed end-to-end self-test (fake MUD, planted secret, policy, advise gate).
- `mud doctor [--fix]`: install, sessions, crash reports, maps, logs, billing, Evennia target; each problem has a next step.
- Self-healing: reconnect after a remote drop (localhost by default, never Iron Realms, never logs in; at most
  3 reconnects per 10 minutes; agent commands wait until a human logs in again);
  exits corrected when a walk lands elsewhere; `doctor --fix` removes stale sessions and repairs maps.

See [model.md](model.md) for the state model and invariants, [operations.md](operations.md) for runbooks,
and [security.md](security.md) for the security model.
