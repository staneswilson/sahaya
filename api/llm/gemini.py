"""Google Gemini (generateContent REST API) provider."""

from typing import Any

import httpx

from api.llm.base import LLMError, LLMResponse, Message, ToolCall, ToolSpec

GEMINI_URL = "https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"

# Gemini accepts an OpenAPI subset of JSON schema; drop keys it rejects
# (MCP tool schemas carry "title", "additionalProperties", "$schema", ...).
_ALLOWED_SCHEMA_KEYS = {
    "type",
    "format",
    "description",
    "nullable",
    "enum",
    "properties",
    "required",
    "items",
    "minItems",
    "maxItems",
    "minimum",
    "maximum",
    "anyOf",
}


def clean_schema(schema: Any) -> Any:
    if isinstance(schema, list):
        return [clean_schema(s) for s in schema]
    if not isinstance(schema, dict):
        return schema
    out: dict[str, Any] = {}
    for key, value in schema.items():
        if key not in _ALLOWED_SCHEMA_KEYS:
            continue
        if key == "properties":
            out[key] = {name: clean_schema(prop) for name, prop in value.items()}
        else:
            out[key] = clean_schema(value)
    return out


def to_gemini_request(
    messages: list[Message], tools: list[ToolSpec] | None, temperature: float
) -> dict[str, Any]:
    system = "\n\n".join(m.content for m in messages if m.role == "system")
    contents: list[dict[str, Any]] = []
    for m in messages:
        if m.role == "system":
            continue
        if m.role == "user":
            contents.append({"role": "user", "parts": [{"text": m.content}]})
        elif m.role == "assistant":
            parts: list[dict[str, Any]] = []
            if m.content:
                parts.append({"text": m.content})
            parts.extend(
                {"functionCall": {"name": c.name, "args": c.arguments}} for c in m.tool_calls
            )
            contents.append({"role": "model", "parts": parts})
        elif m.role == "tool":
            part = {"functionResponse": {"name": m.name, "response": {"content": m.content}}}
            # Consecutive tool results belong in one turn.
            if contents and contents[-1].get("_tool_turn"):
                contents[-1]["parts"].append(part)
            else:
                contents.append({"role": "user", "parts": [part], "_tool_turn": True})
    for c in contents:
        c.pop("_tool_turn", None)

    body: dict[str, Any] = {
        "contents": contents,
        "generationConfig": {"temperature": temperature},
    }
    if system:
        body["systemInstruction"] = {"parts": [{"text": system}]}
    if tools:
        body["tools"] = [
            {
                "functionDeclarations": [
                    {
                        "name": t.name,
                        "description": t.description,
                        "parameters": clean_schema(t.parameters),
                    }
                    for t in tools
                ]
            }
        ]
    return body


def parse_gemini_response(data: dict[str, Any]) -> LLMResponse:
    candidates = data.get("candidates") or []
    if not candidates:
        reason = data.get("promptFeedback", {}).get("blockReason", "no candidates")
        raise LLMError(f"gemini returned no answer: {reason}")
    parts = candidates[0].get("content", {}).get("parts", [])
    text = "".join(p.get("text", "") for p in parts if "text" in p)
    calls = [
        ToolCall(
            id=f"call_{i}",
            name=p["functionCall"]["name"],
            arguments=p["functionCall"].get("args") or {},
        )
        for i, p in enumerate(parts)
        if "functionCall" in p
    ]
    return LLMResponse(text=text, tool_calls=calls)


class GeminiLLM:
    def __init__(self, api_key: str, model: str, *, timeout: float = 30.0) -> None:
        self.name = f"gemini:{model}"
        self._url = GEMINI_URL.format(model=model)
        self._client = httpx.AsyncClient(headers={"x-goog-api-key": api_key}, timeout=timeout)

    async def complete(
        self,
        messages: list[Message],
        *,
        tools: list[ToolSpec] | None = None,
        temperature: float = 0.0,
    ) -> LLMResponse:
        body = to_gemini_request(messages, tools, temperature)
        try:
            response = await self._client.post(self._url, json=body)
            response.raise_for_status()
        except httpx.HTTPError as exc:
            raise LLMError(f"gemini request failed: {exc}") from exc
        return parse_gemini_response(response.json())
