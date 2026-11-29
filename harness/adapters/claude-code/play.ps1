# Claude Code adapter: launch Claude Code as the MUD player.
# The agent gets ONLY the mudderd MCP tools: no shell, no files, no web.
# That restriction is what keeps it from sending as a human or approving its own proposals.
# Billing: uses ANTHROPIC_API_KEY if set, otherwise your claude.ai login.
#
# Usage: start a session first (`uv run mud start <host> <port>`), optionally `uv run mud watch`
# in a second terminal, then:  ./harness/adapters/claude-code/play.ps1 "explore and find the rat"
param([string]$Goal = "Explore and report what you find.", [string]$Model = "haiku", [switch]$Interactive)

$root = Split-Path -Parent (Split-Path -Parent (Split-Path -Parent $PSScriptRoot))
$env:MUDDER_PROJECT = $root
$tools = "mud_help mud_state mud_read mud_act mud_map mud_go mud_pending".Split(" ") | ForEach-Object { "mcp__mudder__$_" }
$mode = if ($Interactive) { @() } else { @("-p") }  # headless by default; -Interactive to steer
claude @mode --model $Model `
  --system-prompt-file "$root\harness\player.md" `
  --strict-mcp-config --mcp-config "$root\harness\adapters\mcp\mudder.mcp.json" `
  --tools "" `
  --allowedTools @tools `
  $Goal
