# Mudder

**Start here:** `uv sync` then `uv run mud help` (and `uv run mud help next`). Agents: see [AGENTS.md](AGENTS.md).

Let any LLM agent play a MUD from the command line, with a human able to watch and approve.
The core is model- and harness-agnostic; see [harness/README.md](harness/README.md) for adapters (MCP clients,
Claude Code, OpenAI-compatible endpoints such as Ollama, shell agents).

```
MUD (telnet + GMCP)  <->  mudderd daemon (one per session, background)
                             - telnetlib3 connection, ANSI stripped, prompts detected
                             - GMCP state merged (Room.Info, Char.Vitals, ...)
                             - local control port (127.0.0.1, random token)
                          <->  mud CLI        (human: start, watch, approve)
                          <->  mudderd-mcp    (agent: mud_help, mud_state, mud_read, mud_act, mud_map, mud_go, mud_pending)
```

## Modes

| mode | agent's `mud_act` | default for |
|---|---|---|
| `auto` | sent to the MUD (rate-limited: 30/min, 0.5 s apart) | localhost |
| `advise` | queued as a proposal; a human approves with `y` in `mud watch` | any remote host |

Iron Realms games (Achaea, Aetolia, Imperian, Lusternia, Starmourn, ironrealms.com) are pinned to `advise`; `--mode auto` is refused.
These games do not allow automated play without the player, so Mudder keeps every action there yours.
Even advise mode is not explicitly allowed by their rules: ask Achaea staff before using it on a real character.

## Quick start

The `mud` commands run anywhere. The helper scripts (`play.ps1`, `deploy/*.ps1`) need PowerShell 7 (`pwsh`), which also runs on Linux and macOS.

```powershell
uv sync
uv run python -m mudderd.fakemud 4000         # terminal 1: a tiny local MUD
uv run mud start 127.0.0.1 4000              # terminal 2: connect (human)
uv run mud send yourname
uv run mud watch                             # optional: live view + approvals
./harness/adapters/claude-code/play.ps1 "find the rat and kill it" # terminal 3: Haiku plays
```

CLI: `mud help|version|start|stop|status|read|wait|state|act|map|go|pending|monitor|stats|doctor|canary|capabilities|send|approve|reject|watch`; `--json` for machine output, `--name` for parallel sessions.
`mud send --secret` prompts without echo and masks the line in logs, so passwords never reach the agent.
Logs: `~/.mudder/<name>.log` (text and GMCP, timestamped).

## Monitoring

`mud monitor --level summary|actions|full|debug` shows what the agent is doing, live or replayed from
`~/.mudder/<name>.events.jsonl`; `mud stats` gives counters. See [docs/operations.md](docs/operations.md).

## Map and travel

Every GMCP `Room.Info` is stored in SQLite (`~/.mudder/maps/<host>_<port>.sqlite`): rooms, visits, and exits with
destination numbers, so neighbours are known before they are visited. Routing is BFS in code, not in the model.

- `mud_map()`: current room, exits marked visited or not, nearest unexplored rooms with their steps.
- `mud_go(target)`: walk to a room number, a name fragment, or `unexplored`. Each step must produce the room the
  map expects; otherwise it stops and returns the failed step, where it ended up and the last output lines.
- In advise mode a route is one proposal; approving it walks the whole route with the same checks.

## Local Evennia target (real GMCP)

`servers/evennia/` is a separate uv project (Evennia 6.1, Python 3.12) with a small world, Testland:
five rooms, three respawning creatures, `kill`, `rest` and `vitals` commands. Its Character pushes
IRE-shaped GMCP (`Room.Info`, `Char.Vitals`, `Char.Status`), so the harness sees what it would see on Achaea.
Telnet only, bound to 127.0.0.1:4100; web server off.

```powershell
cd servers/evennia; uv run python up.py      # credentials, migrate, start, build world, player account
cd ../..; uv run mud start 127.0.0.1 4100
uv run mud wait "connect <username>"
uv run mud send --secret-file servers/evennia/.login   # logs in as 'tester', masked
./harness/adapters/claude-code/play.ps1 "kill the boar in the forest, then rest to full"
cd servers/evennia; uv run python up.py stop
```

Credentials are generated locally into `servers/evennia/.local-credentials.json` and `.login` (gitignored).

## Linux pod

`./deploy/pod.ps1` builds the image and runs Evennia plus a runner in a Podman pod: canary, full test suite,
and an end-to-end daemon/CLI check against Evennia. 

## Where the boundary is

The agent runs with only the seven MCP tools (`--tools ""`, `--strict-mcp-config`): no shell, no files, no web.
That is what stops it from sending as a human, approving its own proposals or opening connections.
Human commands also need a real terminal; see [docs/security.md](docs/security.md) for the limits.

## Tests

`uv run pytest -q`: map learning, routing, walk-and-stop, advise routes, Evennia GMCP round trip (skipped when the target is down), session, GMCP merge, prompt detection, secret masking, advise queue and policy, against `tests/fakemud.py`.

## Status

0.1.0, early: for local test worlds and supervised play, not yet for production use. Supported line: 0.1.x.
Tested with Claude Haiku (MCP and a subagent) and qwen3.5:4b on local Ollama, against the bundled Evennia
test world. Next: a terminal co-pilot client and a playtest bench.

## How it is tested

`uv run pytest -q && uv run mud help --audit && uv run mud canary` on every change: unit and integration tests,
property-based fuzzing ([FUZZING.md](FUZZING.md)), a state-model walker ([docs/model.md](docs/model.md)), the
Evennia GMCP round trip, the help gate and the end-to-end canary. Security model: [docs/security.md](docs/security.md).

## Verifying a release

Each GitHub release attaches the wheel and sdist, a `SHA256SUMS` file, an SBOM, a Sigstore bundle and SLSA
provenance. Check a download with `sha256sum -c SHA256SUMS` and
`gh attestation verify <file> --repo vdhome-be/mudderd`. PyPI releases are published from the same workflow with
trusted publishing. The package gives the `mud` and `mudderd-mcp` commands; the harness files, test world and
docs are in a clone of the repository, so repository-only checks (`mud help --audit`, `mud doctor`) skip with a note
when run from the package.

## Contributing and AI use

See [CONTRIBUTING.md](CONTRIBUTING.md). Outside contributions are accepted under the contributor licence
agreement in [CLA.md](CLA.md) once it is in force. AI use: human-designed, AI-coded: the maintainer designs,
decides and reviews; an assistant writes much of the code. Commits made with an assistant say so.

## Related work

Mudder builds on [telnetlib3](https://github.com/jquast/telnetlib3) (telnet and GMCP),
[Evennia](https://github.com/evennia/evennia) (the bundled test world) and the
[Model Context Protocol](https://modelcontextprotocol.io) SDK, and learned from
[telix](https://github.com/jquast/telix), [Mudlet](https://github.com/Mudlet/Mudlet),
[Blightmud](https://github.com/Blightmud/Blightmud), TextWorld, Jericho and BALROG, and from write-ups of
coding agents playing text adventures.

## Licence

European Union Public Licence, version 1.2 or later (EUPL-1.2, [LICENSE](LICENSE)). The brand files in `brand/` are not EUPL: see [TRADEMARK.md](TRADEMARK.md).
Copyright 2026 VDHome and the Mudder contributors.
