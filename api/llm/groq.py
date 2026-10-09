"""Groq (OpenAI-compatible chat completions) provider."""

import json
from typing import Any

import httpx

from api.llm.base import LLMError, LLMResponse, Message, ToolCall, ToolSpec

GROQ_URL = "https://api.groq.com/openai/v1/chat/completions"


def to_openai_messages(messages: list[Message]) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for m in messages:
        if m.role == "tool":
            out.append({"role": "tool", "tool_call_id": m.tool_call_id, "content": m.content})
        elif m.role == "assistant" and m.tool_calls:
            out.append(
                {
                    "role": "assistant",
                    "content": m.content or None,
                    "tool_calls": [
                        {
                            "id": c.id,
                            "type": "function",
                            "function": {"name": c.name, "arguments": json.dumps(c.arguments)},
                        }
                        for c in m.tool_calls
                    ],
                }
            )
        else:
            out.append({"role": m.role, "content": m.content})
    return out


def parse_openai_response(data: dict[str, Any]) -> LLMResponse:
    try:
        message = data["choices"][0]["message"]
    except (KeyError, IndexError) as exc:
        raise LLMError(f"malformed response: {data!r:.200}") from exc
    calls = []
    for c in message.get("tool_calls") or []:
        try:
            args = json.loads(c["function"].get("arguments") or "{}")
        except json.JSONDecodeError:
            args = {}
        calls.append(ToolCall(id=c["id"], name=c["function"]["name"], arguments=args))
    return LLMResponse(text=message.get("content") or "", tool_calls=calls)


class GroqLLM:
    def __init__(self, api_key: str, model: str, *, timeout: float = 30.0) -> None:
        self.name = f"groq:{model}"
        self._model = model
        self._client = httpx.AsyncClient(
            headers={"Authorization": f"Bearer {api_key}"}, timeout=timeout
        )

    async def complete(
        self,
        messages: list[Message],
        *,
        tools: list[ToolSpec] | None = None,
        temperature: float = 0.0,
    ) -> LLMResponse:
        body: dict[str, Any] = {
            "model": self._model,
            "messages": to_openai_messages(messages),
            "temperature": temperature,
        }
        if tools:
            body["tools"] = [
                {
                    "type": "function",
                    "function": {
                        "name": t.name,
                        "description": t.description,
                        "parameters": t.parameters,
                    },
                }
                for t in tools
            ]
        try:
            response = await self._client.post(GROQ_URL, json=body)
            response.raise_for_status()
        except httpx.HTTPError as exc:
            raise LLMError(f"groq request failed: {exc}") from exc
        return parse_openai_response(response.json())
