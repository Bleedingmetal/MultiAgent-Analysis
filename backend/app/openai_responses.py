"""OpenAI reasoning models (gpt-5 onwards, o-series) through the Responses API.

On /v1/chat/completions these models refuse function tools while reasoning ("Function
tools with reasoning_effort are not supported ... use /v1/responses or set
reasoning_effort to 'none'"). Turning reasoning off would run them handicapped against
every other model, so tool runs use /v1/responses instead, where they keep reasoning.

Requests are stateless (store=False): the conversation is sent each time, and within a
tool loop the model's reasoning is passed back encrypted (include
reasoning.encrypted_content), as OpenAI requires when nothing is stored.
"""

from __future__ import annotations

import json
import uuid
from typing import Any, Callable

STATELESS: dict[str, Any] = {"store": False, "include": ["reasoning.encrypted_content"]}


def _usage(resp: Any) -> tuple[int, int, int]:
    """(input, output, cached input) tokens; output includes reasoning tokens."""
    u = getattr(resp, "usage", None)
    if not u:
        return 0, 0, 0
    details = getattr(u, "input_tokens_details", None)
    cached = getattr(details, "cached_tokens", 0) if details else 0
    return u.input_tokens or 0, u.output_tokens or 0, cached or 0


def _cut_off(resp: Any) -> bool:
    details = getattr(resp, "incomplete_details", None)
    return getattr(resp, "status", "") == "incomplete" and getattr(details, "reason", "") == "max_output_tokens"


def _calls(resp: Any) -> list[Any]:
    return [item for item in resp.output or [] if getattr(item, "type", "") == "function_call"]


def _args(raw: str | None) -> dict[str, Any]:
    try:
        parsed = json.loads(raw or "{}")
        return parsed if isinstance(parsed, dict) else {}
    except json.JSONDecodeError:
        return {}


def tool_loop(client, model: str, system: str, user: str, tools: list, tool_executor: Callable | None,
              max_tool_steps: int, before_call: Callable | None, max_tokens: int, final_round_note: str):
    """app.llm.complete for an OpenAI reasoning model: runs the tool loop to an answer."""
    from app.llm import LLMResult, ToolCallRecord

    items: list[Any] = [{"role": "user", "content": user}]
    kwargs: dict[str, Any] = {"model": model, "instructions": system, "max_output_tokens": max_tokens, **STATELESS}
    if tools:
        kwargs["tools"] = [
            {"type": "function", "name": t.name, "description": t.description, "parameters": t.parameters}
            for t in tools
        ]
    out = LLMResult(text="", calls=0)
    for step in range(max_tool_steps + 1):
        if tools and step == max_tool_steps:
            # Last round: no more tools, and say so (see app.llm.FINAL_ROUND_NOTE)
            kwargs["tool_choice"] = "none"
            items.append({"role": "user", "content": final_round_note})
        if before_call:
            before_call()
        resp = client.responses.create(input=items, **kwargs)
        out.calls += 1
        prompt, completion, cached = _usage(resp)
        out.prompt_tokens += prompt
        out.completion_tokens += completion
        out.cache_read_tokens += cached
        calls = _calls(resp)
        if not calls:
            out.text = (resp.output_text or "").strip()
            out.cut_off = _cut_off(resp)
            return out
        # The model's own output (reasoning and calls) goes back in, then each result
        items.extend(resp.output)
        for c in calls:
            args = _args(c.arguments)
            result = tool_executor(c.name, args)  # type: ignore[misc]
            out.tool_calls.append(ToolCallRecord(c.name, args, result))
            items.append({"type": "function_call_output", "call_id": c.call_id, "output": result})
    return out


def chat_turn(client, model: str, system: str, messages: list[dict[str, Any]], tools: list[dict[str, Any]],
              max_tokens: int, trailer: str | None):
    """app.llm_turn.chat_turn for an OpenAI reasoning model: one round trip over the
    chat-style history ({role, content, tool_calls}, {role: tool, tool_call_id})."""
    from app.llm_turn import TurnResult, TurnToolCall

    items: list[dict[str, Any]] = []
    for m in messages:
        if m["role"] == "assistant":
            if m.get("content"):
                items.append({"role": "assistant", "content": m["content"]})
            for c in m.get("tool_calls") or []:
                items.append({"type": "function_call", "call_id": c["id"], "name": c["name"],
                              "arguments": json.dumps(c["arguments"])})
        elif m["role"] == "tool":
            items.append({"type": "function_call_output", "call_id": m["tool_call_id"],
                          "output": m.get("content") or ""})
        else:
            items.append({"role": "user", "content": m.get("content") or ""})
    if trailer:
        # After the conversation, so the history stays a cached prefix
        items.append({"role": "developer", "content": trailer})
    kwargs: dict[str, Any] = {"model": model, "instructions": system, "input": items,
                              "max_output_tokens": max_tokens, **STATELESS}
    if tools:
        # Chat-style {"type": "function", "function": {...}} -> Responses' flat form
        kwargs["tools"] = [{"type": "function", **t["function"]} if "function" in t else t for t in tools]
    resp = client.responses.create(**kwargs)
    prompt, completion, cached = _usage(resp)
    return TurnResult(
        text=(resp.output_text or "").strip(),
        tool_calls=[TurnToolCall(id=c.call_id or f"call_{uuid.uuid4().hex[:8]}", name=c.name, arguments=_args(c.arguments))
                    for c in _calls(resp)],
        prompt_tokens=prompt,
        completion_tokens=completion,
        cache_read_tokens=cached,
    )
