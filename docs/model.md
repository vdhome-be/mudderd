# mudderd state model

The executable model is `src/mudderd/model.py`. The simulator in `tests/model/test_state_walk.py`
walks random event sequences against the real Hub and a fake MUD and checks every step against it.

## Abstract state

`(conn, mode, pending)`

- conn: `prelogin` (connected, no Room.Info), `in_world` (Room.Info known), `closed` (remote dropped us)
- mode: `auto` or `advise`, fixed for the session
- pending: 0, 1, or 2 meaning two or more proposals

18 states and 180 (state, event) transitions are reachable from the two initial states (`model.reachable()`).

## Events and outcomes

Events: `room_info, agent_act, agent_go, agent_read, agent_state, agent_map, human_send, approve, reject, remote_close`.
Outcomes classified from Hub responses: `sent, proposed, walked, rejected, data, error`. `error` includes commands the guard refuses.

| event | prelogin / in_world | closed |
|---|---|---|
| agent_act | auto: sent, error (refused by the guard) or proposed (+1, gated to a human); advise: proposed (+1) or error | error |
| agent_go | in_world only: auto walked or error; advise proposed (+1), error, or walked (already there) | error |
| agent_read, agent_state | data | data |
| agent_map | data or error (unknown target) | data or error |
| human_send, room_info | sent | error |
| approve | pending 0: error; else sent, walked or error (pending -1) | error (pending -1) |
| reject | rejected, pending 0 | same |
| remote_close | sent, then closed | error |

Allowed deviation: a send at a login prompt may log in (`prelogin` to `in_world`).
Not modelled: self-healing reconnect (`closed` back to `prelogin`). The walker runs with reconnect off; reconnect
is covered by tests/test_selfheal.py.

## Invariants

| id | invariant | checked by |
|---|---|---|
| I1 | advise mode: agent events never put a command on the wire | simulator, fuzz, canary |
| I2 | a secret sent with secret=True never appears in lines, logs, map or responses, even when the server echoes it | simulator, canary |
| I3 | seq is monotonic; read(since) returns only seq > since | simulator, fuzz |
| I4 | every exit destination exists as a room row; visits >= 0 | simulator, fuzz, doctor |
| I5 | no control request raises; every response is a JSON-serialisable dict | fuzz, simulator, canary |
| I6 | Iron Realms hosts never resolve to auto mode or reconnect | fuzz, canary, unit tests |

## Running

The test asserts that random walks cover at least 35 percent of the transitions; deeper walks cover more.

```
uv run pytest -q tests/model -s                                   # prints transition coverage
MUDDER_SIM_SEEDS=40 MUDDER_SIM_STEPS=80 uv run pytest tests/model -s   # deeper walk
uv run pytest -q tests/fuzz                                       # property-based fuzzing
```
