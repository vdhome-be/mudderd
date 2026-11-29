# Changelog

Every version has a section; its release notes are that section. Changes land as fragments in `changelog.d/` and
are folded in by `python tools/changelog.py release X.Y.Z` (Keep a Changelog sections).

## [Unreleased]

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

