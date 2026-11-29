# Claude Code relay over Remote Control: you type game commands on your phone (claude.ai or the Claude app),
# a Haiku session forwards them verbatim to the running mudderd session and shows the game's reply.
# It never invents commands: its only tools are a handful of exact `uv run mud` command patterns, and
# --permission-mode dontAsk silently denies everything else.
#
# Remote Control needs your claude.ai login, so this clears ANTHROPIC_API_KEY for its own process only.
# Start a session first (uv run mud start <host> <port>, log in), then:  ./harness/adapters/claude-code/relay.ps1
param([string]$Model = "haiku", [string]$Name = "mudder-relay")

$root = Split-Path -Parent (Split-Path -Parent (Split-Path -Parent $PSScriptRoot))
Set-Location $root
$env:ANTHROPIC_API_KEY = $null
Remove-Item Env:ANTHROPIC_API_KEY -ErrorAction SilentlyContinue
$env:MUDDER_ASSUME_HUMAN = "1"   # the relay sends as you: every command is typed by you
$allowed = @(
  "Bash(uv run mud --json send *)",
  "Bash(uv run mud --json read *)",
  "Bash(uv run mud --json state)",
  "Bash(uv run mud --json pending)",
  "Bash(uv run mud --json approve *)",
  "Bash(uv run mud --json reject *)"
)
claude --model $Model `
  --remote-control $Name `
  --system-prompt-file "$root\harness\adapters\claude-code\relay.md" `
  --strict-mcp-config `
  --tools "Bash" `
  --allowedTools @allowed `
  --permission-mode dontAsk `
  "Ready. Tell the operator in one line that the relay is connected, then show the current state with mud state."
