"""Generic agent loop for any OpenAI-compatible chat endpoint (Ollama, vLLM, LM Studio, OpenAI...).

    uv run python -m mudderd.brain --base-url http://localhost:11434/v1 --model qwen3.5:4b "explore"

Same seven tools as the MCP adapter (from protocol.AGENT_TOOLS), agent token only, no shell.
Stdlib only: no SDK dependency, so any endpoint that speaks /chat/completions with tools works.
API keys come from the environment variable named by --api-key-env (never from arguments).
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any, Callable

from .control import NoSession, call
from .protocol import AGENT_TOOLS, PLAYBOOK, tool_args_to_request

PROMPT_FILE = Path(__file__).resolve().parents[2] / "harness" / "player.md"
MAX_RESULT_CHARS = 6000
MAX_CALLS_PER_TURN = 5


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    """Never follow redirects: the Authorization header must not travel to another origin."""

    def redirect_request(self, *args, **kwargs):  # type: ignore[no-untyped-def]
        return None


def tool_schemas() -> list[dict[str, Any]]:
    return [
        {
            "type": "function",
            "function": {
                "name": name,
                "description": desc,
                "parameters": {"type": "object", "properties": props, "required": req},
            },
        }
        for name, (_op, desc, props, req) in AGENT_TOOLS.items()
    ]


def run_tool(session: str, name: str, args: dict[str, Any]) -> dict[str, Any]:
    if name not in AGENT_TOOLS:
        return {"error": f"unknown tool {name!r}; tools: {', '.join(AGENT_TOOLS)}"}
    try:
        op, req = tool_args_to_request(name, args)
    except (TypeError, ValueError, OverflowError) as exc:
        return {"error": f"bad arguments for {name}: {exc}"}
    try:
        out = call(session, op, agent_only=True, **req)
    except NoSession as exc:
        return {"error": str(exc)}
    if name == "mud_help":
        out.pop("ops", None)
        out["tools"] = list(AGENT_TOOLS)
        out["playbook"] = PLAYBOOK
    return out


def http_chat(base_url: str, api_key: str | None) -> Callable[[dict[str, Any]], dict[str, Any]]:
    url = base_url.rstrip("/") + "/chat/completions"

    def post(body: dict[str, Any]) -> dict[str, Any]:
        req = urllib.request.Request(url, data=json.dumps(body).encode(), method="POST",
                                     headers={"Content-Type": "application/json"})
        if api_key:
            req.add_header("Authorization", f"Bearer {api_key}")
        try:
            with urllib.request.build_opener(_NoRedirect).open(req, timeout=300) as r:
                return json.loads(r.read())
        except urllib.error.HTTPError as exc:
            if 300 <= exc.code < 400:
                raise RuntimeError(f"endpoint {url} redirected ({exc.code}); refusing to follow so the API key "
                                   "never reaches another origin. Point --base-url at the final address.") from None
            raise

    return post


def loop(goal: str, model: str, chat: Callable[[dict[str, Any]], dict[str, Any]], session: str = "default",
         max_steps: int = 40, system: str | None = None, log: Callable[[str], None] = print) -> dict[str, Any]:
    system = system or (PROMPT_FILE.read_text(encoding="utf-8") if PROMPT_FILE.is_file() else "\n".join(PLAYBOOK))
    messages: list[dict[str, Any]] = [{"role": "system", "content": system}, {"role": "user", "content": goal}]
    tools = tool_schemas()
    calls = 0
    for step in range(max_steps):
        resp = chat({"model": model, "messages": messages, "tools": tools, "temperature": 0.2})
        msg = resp["choices"][0]["message"]
        messages.append({k: v for k, v in msg.items() if k in ("role", "content", "tool_calls")})
        tcs = msg.get("tool_calls") or []
        if not tcs:
            return {"result": msg.get("content") or "", "steps": step + 1, "tool_calls": calls}
        if len(tcs) > MAX_CALLS_PER_TURN:
            for tc in tcs[MAX_CALLS_PER_TURN:]:
                messages.append({"role": "tool", "tool_call_id": tc.get("id", ""),
                                 "content": json.dumps({"error": f"at most {MAX_CALLS_PER_TURN} tool calls per turn"})})
            tcs = tcs[:MAX_CALLS_PER_TURN]
        for tc in tcs:
            fn = tc.get("function", {})
            try:
                args = json.loads(fn.get("arguments") or "{}")
            except json.JSONDecodeError:
                args = {}
            out = run_tool(session, fn.get("name", ""), args if isinstance(args, dict) else {})
            calls += 1
            log(f"[{step}] {fn.get('name')}({json.dumps(args)[:120]}) -> {json.dumps(out)[:160]}")
            messages.append({"role": "tool", "tool_call_id": tc.get("id", ""), "content": json.dumps(out)[:MAX_RESULT_CHARS]})
    return {"result": "step limit reached", "steps": max_steps, "tool_calls": calls}


def main() -> None:
    ap = argparse.ArgumentParser(prog="mudderd.brain", description="Play a mudderd session with any OpenAI-compatible model.")
    ap.add_argument("goal")
    ap.add_argument("--base-url", default=os.environ.get("MUDDER_LLM_URL", "http://localhost:11434/v1"))
    ap.add_argument("--model", default=os.environ.get("MUDDER_LLM_MODEL", "qwen3.5:4b"))
    ap.add_argument("--api-key-env", default="MUDDER_LLM_KEY", help="name of the env var holding the key, if any")
    ap.add_argument("--session", default=os.environ.get("MUDDER_SESSION", "default"))
    ap.add_argument("--max-steps", type=int, default=40)
    a = ap.parse_args()
    out = loop(a.goal, a.model, http_chat(a.base_url, os.environ.get(a.api_key_env)), a.session, a.max_steps)
    print(json.dumps(out, ensure_ascii=False))
    sys.exit(0)


if __name__ == "__main__":
    main()
