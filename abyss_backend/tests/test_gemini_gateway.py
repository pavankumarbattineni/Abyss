"""Gemini through a gateway (ABYSS_CONFIG.LLM.gemini_gateway, utils/llm_providers.py).

Google refuses Gemini to callers in locations it doesn't support, by IP; the
gateway sends the same request from its own network. These tests check that a
model built with the setting really sends its request there: the Gemini path
after the gateway's address, the Gemini key, and the gateway's own token.
"""
import json
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest
from langchain_core.messages import HumanMessage

from utils import llm_providers

_REPLY = {
    "candidates": [{"content": {"role": "model", "parts": [{"text": "hello"}]}, "finishReason": "STOP"}],
    "usageMetadata": {"promptTokenCount": 3, "candidatesTokenCount": 1, "totalTokenCount": 4},
}


@pytest.fixture
def gateway():
    """A local stand-in for the gateway, recording each request it gets."""
    seen: list[dict] = []

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            body = self.rfile.read(int(self.headers.get("content-length") or 0))
            seen.append({"path": self.path, "headers": {k.lower(): v for k, v in self.headers.items()},
                         "body": json.loads(body or b"{}")})
            data = json.dumps(_REPLY).encode()
            self.send_response(200)
            self.send_header("content-type", "application/json")
            self.send_header("content-length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def log_message(self, *args):
            pass

    server = HTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{server.server_port}/v1/acct/abyss-gemini/google-ai-studio", seen
    server.shutdown()


def _configure(monkeypatch, gateway_cfg):
    monkeypatch.setattr(llm_providers, "config", {"LLM": {"gemini_gateway": gateway_cfg} if gateway_cfg is not None else {}})


def test_no_gateway_means_google_directly(monkeypatch):
    _configure(monkeypatch, None)
    assert llm_providers._gemini_route() == {}
    _configure(monkeypatch, {"base_url": "  ", "token": "t"})
    assert llm_providers._gemini_route() == {}  # a blank address is no gateway


def test_route_trims_the_address_and_adds_the_token(monkeypatch):
    _configure(monkeypatch, {"base_url": " https://gw.example/v1/a/g/google-ai-studio/ ", "token": " tok "})
    assert llm_providers._gemini_route() == {
        "base_url": "https://gw.example/v1/a/g/google-ai-studio",
        "headers": {"cf-aig-authorization": "Bearer tok"},
    }
    _configure(monkeypatch, {"base_url": "https://gw.example/x"})  # an unauthenticated gateway
    assert llm_providers._gemini_route() == {"base_url": "https://gw.example/x"}


@pytest.mark.parametrize("native_reasoning, effort", [(False, None), (True, None), (False, "low"), (True, "high")])
async def test_every_gemini_build_calls_the_gateway(monkeypatch, gateway, native_reasoning, effort):
    """Plain, thinking and effort builds alike (agents, titles, summaries)."""
    url, seen = gateway
    _configure(monkeypatch, {"base_url": url, "token": "gw-token"})
    llm = llm_providers._build_google("gemini-3.5-flash", "gemini-key", native_reasoning, effort)

    reply = await llm.ainvoke([HumanMessage("hi")])

    assert reply.text == "hello"
    [request] = seen
    assert request["path"].startswith("/v1/acct/abyss-gemini/google-ai-studio/v1beta/models/gemini-3.5-flash:")
    assert request["headers"]["x-goog-api-key"] == "gemini-key"
    assert request["headers"]["cf-aig-authorization"] == "Bearer gw-token"


def test_streaming_calls_the_gateway_too(monkeypatch, gateway):
    url, seen = gateway
    _configure(monkeypatch, {"base_url": url})
    llm = llm_providers._build_google("gemini-3.5-flash", "gemini-key", False)
    try:
        list(llm.stream([HumanMessage("hi")]))
    except Exception:
        pass  # the stand-in answers with plain JSON, not an event stream; only where it went matters
    assert seen and seen[0]["path"].startswith("/v1/acct/abyss-gemini/google-ai-studio/")
    assert "cf-aig-authorization" not in seen[0]["headers"]


def test_key_check_goes_through_the_gateway(monkeypatch):
    """Checking a user's Gemini key (BYOK) is a Gemini call as well."""
    captured = {}

    class FakeClient:
        def __init__(self, api_key, http_options=None):
            captured.update(api_key=api_key, http_options=http_options)
            self.models = type("M", (), {"list": staticmethod(lambda: [])})()

    from google import genai
    monkeypatch.setattr(genai, "Client", FakeClient)

    _configure(monkeypatch, {"base_url": "https://gw.example/g", "token": "tok"})
    llm_providers._validate_google_key("user-key")
    assert captured["api_key"] == "user-key"
    assert captured["http_options"].base_url == "https://gw.example/g"
    assert captured["http_options"].headers == {"cf-aig-authorization": "Bearer tok"}

    _configure(monkeypatch, None)
    llm_providers._validate_google_key("user-key")
    assert captured["http_options"] is None
