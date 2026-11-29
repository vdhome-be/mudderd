# Harness adapters

The core (daemon, JSON control protocol, `mud --json` CLI, tool spec in `src/mudderd/protocol.py`) has no
model or vendor in it. Each adapter below is a thin layer that exposes the same seven agent tools:
`mud_help, mud_state, mud_read, mud_act, mud_map, mud_go, mud_pending`. All adapters use the agent token only.

| adapter | for | boundary | how |
|---|---|---|---|
| `adapters/mcp/` | any MCP client: Claude Code, Claude Desktop, Cursor, opencode, Codex, ... | the 7 tools only | point the client at `mudderd-mcp` (stdio); config in `mudder.mcp.json` |
| `adapters/claude-code/play.ps1` | Claude Code headless (`claude -p`) | `--tools ""` + strict MCP: 7 tools only | API key if set, else claude.ai login |
| `adapters/claude-code/mud-player.md` | a subagent inside an interactive Claude Code session (subscription) | agent definition limited to the 7 MCP tools | copy to `.claude/agents/`, add `.mcp.json`, restart |
| `adapters/openai-compatible/` | any `/chat/completions` endpoint with tool calling: Ollama, vLLM, LM Studio, OpenAI | the 7 tools only (stdlib loop, no SDK) | `uv run python -m mudderd.brain --base-url ... --model ... "<goal>"` |
| `adapters/claude-code/relay.ps1` | you, from your phone: a Claude Code session on Remote Control (subscription) | relays your own commands verbatim; only six exact `uv run mud` commands allowed, everything else denied | start a session, then run `relay.ps1` and open the `mudder-relay` session in the Claude app |
| `adapters/shell-agent/` | any agent that can only run shell commands | weaker: the agent has a shell | `uv run mud --json <agent subcommand>` with the allowlist in its README |

`player.md` is the model-neutral system prompt shared by the adapters that take one.


