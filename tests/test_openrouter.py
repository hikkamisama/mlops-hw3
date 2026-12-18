"""Contract tests exercise both default and configurable transports without a key."""

import asyncio
import json

import httpx
import pytest

from nimbus.providers.openrouter import OpenRouter, connection, token
from nimbus.streaming import scrub


@pytest.fixture(autouse=True)
def reset_config(monkeypatch):
    for name in ["API_KEY", "API_KEY_FILE", "BASE_URL", "EXTRA_HEADERS", "AUTH_SCHEME"]:
        monkeypatch.delenv("OPENROUTER_" + name, raising=False)


@pytest.mark.parametrize("override", [True, False])
def test_transport(monkeypatch, override):
    if override:
        monkeypatch.setenv("OPENROUTER_BASE_URL", "https://gateway.example/v1/")
        monkeypatch.setenv("OPENROUTER_AUTH_SCHEME", "Token")
        monkeypatch.setenv("OPENROUTER_EXTRA_HEADERS", '{"X-Project":""}')

    async def serve(r):
        if override:
            assert str(r.url) == "https://gateway.example/v1/chat/completions"
            assert r.headers["X-Project"] == ""
            assert r.headers["Authorization"] == "Token fixture"
        else:
            assert str(r.url) == "https://openrouter.ai/api/v1/chat/completions"
            assert "X-Project" not in r.headers
            assert r.headers["Authorization"] == "Bearer fixture"
        body = json.loads(r.content)
        assert body["stream"] and body["response_format"] == {"type": "json_object"}
        return httpx.Response(
            200,
            text='data: {"choices":[{"delta":{"content":"{}"}}]}\n\ndata: [DONE]\n\n',
        )

    async def check():
        client = OpenRouter("example/model", httpx.MockTransport(serve))
        trace = {"llm": []}
        async with client.client:
            assert [x async for x in client.stream("plan", {}, trace)] == ["{}"]
        assert not any(
            x in json.dumps(trace) for x in ["fixture", "X-Project", "gateway.example"]
        )

    asyncio.run(check())


def test_key_file(tmp_path, monkeypatch):
    path = tmp_path / "key"
    path.write_text("fixture-key-1\n")
    monkeypatch.setenv("OPENROUTER_API_KEY_FILE", str(path))
    assert token() == "fixture-key-1"
    monkeypatch.setenv("OPENROUTER_API_KEY", "fixture-key-2")
    assert token() == "fixture-key-2"
    assert token() not in scrub({"question": token()}, token())


@pytest.mark.parametrize(
    "param,value",
    [
        ("BASE_URL", "http://gateway.example"),
        ("BASE_URL", "https://user:pass@gateway.example"),
        ("EXTRA_HEADERS", '{"authorization":"a"}'),
        ("EXTRA_HEADERS", '{"Host":"a"}'),
        ("EXTRA_HEADERS", "[]"),
        ("AUTH_SCHEME", "Token"),
    ],
)
def test_invalid_config(monkeypatch, param, value):
    monkeypatch.setenv("OPENROUTER_" + param, value)
    with pytest.raises(ValueError):
        connection()
