# Shell-agent adapter

For agents that can run shell commands but cannot load MCP tools. Run from the repo root:

```
uv run mud --json <subcommand>
```

Allowed for agents: `capabilities, state, read --since N --wait 2, act "<cmd>" --reason "<why>", map [target], go <target>, pending`.
Human only: `start, stop, send, approve, reject, watch, doctor`.

Boundary: weaker than the MCP adapters, so use this only for local test worlds (Evennia, fakemud), never for
games with rules on automation such as Iron Realms (see docs/security.md). Prefer
`adapters/claude-code/mud-player.md` for a subagent.
