# OpenAI-compatible adapter

`src/mudderd/brain.py`: a stdlib-only tool-calling loop for any endpoint that speaks `/chat/completions`
with `tools` (Ollama, vLLM, LM Studio, llama.cpp server, OpenAI and compatible services).

```
uv run python -m mudderd.brain --base-url http://localhost:11434/v1 --model qwen3.5:4b "go to the Old Well"
MUDDER_LLM_URL=http://localhost:8000/v1 MUDDER_LLM_MODEL=qwen3-coder uv run python -m mudderd.brain "explore"
```

- Tools come from `protocol.AGENT_TOOLS`; results are clipped to 6000 chars per call.
- Keys: set the env var named by `--api-key-env` (default `MUDDER_LLM_KEY`); never pass keys as arguments.
- System prompt: `harness/player.md`.
- Unknown tool names (for example a model inventing `send`) are refused and reported back to the model.


