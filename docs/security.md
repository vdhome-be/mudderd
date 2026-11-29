# Security model

What Mudder protects, from whom, and how. Reporting a vulnerability: see [SECURITY.md](../SECURITY.md).

## Trust

| party | trusted for | not trusted for |
|---|---|---|
| the MUD server | delivering a game | anything it says: text and GMCP are data, never instructions |
| the agent (any LLM) | proposing and sending game commands within limits | human actions, secrets, leaving the game |
| the operator (human) | everything: starting sessions, logins, approvals | |
| other local processes | nothing, beyond what file permissions allow | |

## What the design does

- **Two tokens.** The daemon issues an agent token and a human token. The agent token cannot start sessions,
  send as the human, approve proposals or stop the daemon. Agent adapters (MCP, OpenAI-compatible) hold the
  agent token only.
- **Modes.** In advise mode every agent command is a proposal a human approves by id. Hosts of games whose rules
  forbid automation (Iron Realms) are pinned to advise mode, after normalising the host name.
- **Command guard, for every model.** Agent commands that carry a secret the harness holds, chain commands,
  use non-ASCII characters, are too long, or are human-only actions (quitting, giving everything away, passwords)
  are refused. A command copied from game text or GMCP becomes a proposal for a human, even in auto mode. The
  same command three times in a row is refused. These checks do not depend on the model behaving.
- **Secrets.** Logins go through `--secret` or `--secret-file`; what was sent is masked in output, logs, events and
  the map, including when the server echoes it back.
- **Bounded input.** Lines, GMCP strings, state output, proposals, the room map and control requests have size
  limits; control and escape characters are stripped before anything reaches an agent or a terminal.
- **Local only.** The control port listens on 127.0.0.1 with random tokens; the test world binds to 127.0.0.1.
- **Self-checks.** `mud canary` runs the safety properties end to end in a sandbox; `mud doctor` diagnoses an
  installation; a help gate keeps documentation true to the code.

## Limits you should know

- The shell adapter gives an agent a shell; use it only on local test worlds. Prefer the MCP or OpenAI-compatible
  adapters, which expose the agent tools only.
- No harness makes a language model immune to persuasion. The guard limits what a manipulated agent can do; it
  does not stop it from playing badly. Keep advise mode for anything that matters.
- Follow each game's rules on automation. Mudder does not decide what a game allows.

How it is tested: unit and integration tests, property-based fuzzing ([FUZZING.md](../FUZZING.md)), a state-model
walker, the canary, and adversarial reviews before each release.
