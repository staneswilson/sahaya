import json

import httpx
import pytest

from api.llm.base import Message, ToolCall, ToolSpec
from api.llm.gemini import GeminiLLM, clean_schema, to_gemini_request
from api.llm.groq import GroqLLM, to_openai_messages

TOOL = ToolSpec(
    name="get_district_alerts",
    description="Current alert for a Kerala district",
    parameters={
        "type": "object",
        "title": "Args",
        "additionalProperties": False,
        "properties": {"district": {"type": "string", "title": "District"}},
        "required": ["district"],
    },
)

CONVERSATION = [
    Message("system", "Answer from sources."),
    Message("user", "Red alert in Thrissur?"),
    Message(
        "assistant",
        tool_calls=[ToolCall("c1", "get_district_alerts", {"district": "Thrissur"})],
    ),
    Message("tool", '{"level": "red"}', tool_call_id="c1", name="get_district_alerts"),
]


def test_openai_messages_round_trip_tool_calls() -> None:
    out = to_openai_messages(CONVERSATION)
    assert out[2]["tool_calls"][0]["function"] == {
        "name": "get_district_alerts",
        "arguments": json.dumps({"district": "Thrissur"}),
    }
    assert out[3] == {"role": "tool", "tool_call_id": "c1", "content": '{"level": "red"}'}


@pytest.mark.anyio
async def test_groq_parses_tool_calls() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        assert body["tools"][0]["function"]["name"] == "get_district_alerts"
        return httpx.Response(
            200,
            json={
                "choices": [
                    {
                        "message": {
                            "content": None,
                            "tool_calls": [
                                {
                                    "id": "x",
                                    "type": "function",
                                    "function": {
                                        "name": "get_district_alerts",
                                        "arguments": '{"district": "Idukki"}',
                                    },
                                }
                            ],
                        }
                    }
                ]
            },
        )

    llm = GroqLLM("k", "m")
    llm._client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    response = await llm.complete(CONVERSATION[:2], tools=[TOOL])
    assert response.text == ""
    assert response.tool_calls == [ToolCall("x", "get_district_alerts", {"district": "Idukki"})]


def test_gemini_request_shape() -> None:
    body = to_gemini_request(CONVERSATION, [TOOL], 0.0)
    assert body["systemInstruction"] == {"parts": [{"text": "Answer from sources."}]}
    assert [c["role"] for c in body["contents"]] == ["user", "model", "user"]
    assert body["contents"][1]["parts"][0]["functionCall"]["args"] == {"district": "Thrissur"}
    assert body["contents"][2]["parts"][0]["functionResponse"]["name"] == "get_district_alerts"
    params = body["tools"][0]["functionDeclarations"][0]["parameters"]
    assert "title" not in params and "additionalProperties" not in params
    assert params["properties"]["district"] == {"type": "string"}


def test_clean_schema_keeps_property_named_like_a_dropped_key() -> None:
    schema = {"type": "object", "properties": {"title": {"type": "string", "title": "T"}}}
    assert clean_schema(schema) == {"type": "object", "properties": {"title": {"type": "string"}}}


@pytest.mark.anyio
async def test_gemini_parses_text_and_calls() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.headers["x-goog-api-key"] == "k"
        return httpx.Response(
            200,
            json={
                "candidates": [
                    {
                        "content": {
                            "parts": [
                                {"text": "Checking. "},
                                {"functionCall": {"name": "get_river_levels", "args": {}}},
                            ]
                        }
                    }
                ]
            },
        )

    llm = GeminiLLM("k", "m")
    llm._client = httpx.AsyncClient(
        transport=httpx.MockTransport(handler), headers=llm._client.headers
    )
    response = await llm.complete([Message("user", "hi")])
    assert response.text == "Checking. "
    assert response.tool_calls[0].name == "get_river_levels"
