# Changelog

Every version has a section; its release notes are that section. Changes land as fragments in `changelog.d/` and
are folded in by `python tools/changelog.py release X.Y.Z` (Keep a Changelog sections).

## [Unreleased]

## [0.2.0] - 2026-11-29

### Added
- `mud bench`, the playtest bench: run a model (any OpenAI-compatible endpoint) or a scripted baseline against
  a world on a goal, in its own session, and get a scored report (checks, steps, rooms, failed and refused
  commands, time). Three built-in scenarios.
- Failed-action memory: failure replies are recorded per room, `mud state` lists them as failed_here, agents
  get a warning on a repeat and a refusal on the third try; a command that later works is forgotten.
- CI runs ruff; any lint warning fails the build.
- The README shows the OpenSSF Best Practices badge (passing).
- A Remote Control relay (`harness/adapters/claude-code/relay.ps1`): play from your phone through a Haiku
  Claude Code session that forwards your own commands verbatim and shows the game's reply.
- `mud tui`, the terminal co-pilot (extra `mudderd[tui]`): a GMCP status bar (room, exits, HP/MP, balance, idle time),
  the game text with prompt lines folded away, the agent's proposals with Ctrl+Y / Ctrl+N, the event log, and
  a masked password prompt (F2).

### Changed
- `mud help` tells installed users to run `mud`; `uv run mud` is for source checkouts.
- The release workflow drops its unused pre-release path; the public text check no longer cancels a running
  check when the text is edited.
- The test world's generated credentials are written owner-only.

### Security
- The bundled Evennia test world runs on Twisted 26.10, Django REST framework 3.18.3 and autobahn 26.11.2,
  past the versions Evennia 6.1 caps, which have known vulnerabilities.
- The public text check fetches pull-request commits in a read-only job; labelling runs in a separate job
  without access to pull-request code.

## [0.1.2] - 2026-11-29

### Fixed
- 0.1.1 was tagged but not released either: the SLSA generator's own internal actions were not on the allowed
  list yet. 0.1.2 is the first published release; its code is the 0.1.0 code.

## [0.1.1] - 2026-11-29

### Fixed
- 0.1.0 was tagged but never released: the release workflow could not start because the SLSA provenance
  generator was not on the organisation's list of allowed workflows. 0.1.1 is the first release; its code is the
  0.1.0 code.

## [0.1.0] - 2026-11-29

### Added
- The first release: the session daemon (telnet and GMCP), the `mud` CLI and the seven agent tools (MCP,
  OpenAI-compatible, Claude Code and shell adapters), the command guard and two-token roles, advise and auto modes
  with the Iron Realms pin, secret masking, the map and travel tools, monitoring (`mud monitor`, `mud stats`),
  `mud doctor`, `mud canary` and the built-in help, with a local Evennia test world.

