"""MCP servers without an API key (public servers): the key is optional, and
no x-api-key header is sent when there is none (utils/mcp_client.mcp_headers)."""

from schemas.mcp import MCPConnectionCreate
from utils.encryption import encrypt_value
from utils.mcp_client import mcp_headers


def test_api_key_is_optional_and_blank_means_none():
    assert MCPConnectionCreate(name="docs", url="https://example.com/mcp").api_key == ""
    assert MCPConnectionCreate(name="docs", url="https://example.com/mcp", api_key="   ").api_key == ""
    assert MCPConnectionCreate(name="docs", url="https://example.com/mcp", api_key=None).api_key == ""
    assert MCPConnectionCreate(name="docs", url="https://example.com/mcp", api_key=" k1 ").api_key == "k1"


def test_no_key_sends_no_header():
    assert mcp_headers("") == {}
    assert mcp_headers(None) == {}
    assert mcp_headers(raw_api_key="") == {}


def test_a_key_is_sent_as_x_api_key():
    assert mcp_headers(encrypt_value("secret-1")) == {"x-api-key": "secret-1"}
    assert mcp_headers(raw_api_key="secret-2") == {"x-api-key": "secret-2"}
