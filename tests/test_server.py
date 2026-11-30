"""Teste pentru stratul MCP: schemele tool-urilor și maparea erorilor."""

from __future__ import annotations

import json

import pytest
from mcp.server.mcpserver.exceptions import ToolError

from legis_md_mcp.client import LegisClient
from legis_md_mcp.server import build_server
from legis_md_mcp.service import LegisService

from .fake_site import FakeSite


@pytest.fixture
def server():
    return build_server(LegisService(LegisClient(transport=FakeSite().transport(), min_interval=0, backoff=0)))


async def test_tools_listed_with_params(server):
    tools = {t.name: t for t in await server.list_tools()}
    assert set(tools) == {"search_acts", "get_act_metadata", "get_article", "search_in_act",
                          "get_act_text", "list_issuers"}
    props = tools["search_acts"].input_schema["properties"]
    assert set(props) == {"query", "in_text", "types", "status", "number", "issuer", "date_from",
                          "date_to", "limit", "lang"}
    assert tools["get_article"].input_schema["required"] == ["doc_id", "article"]
    assert "Caută acte juridice" in tools["search_acts"].description
    assert "\n        " not in tools["get_act_text"].description


async def test_call_tool_ok(server):
    r = await server.call_tool("get_article", {"doc_id": 155899, "article": "5"})
    assert not r.is_error
    data = json.loads(r.content[0].text)
    assert data["text"].startswith("Articolul 5. Principiile prelucrării")
    assert data["source_url"] == "https://www.legis.md/cautare/getResults?doc_id=155899&lang=ro"


async def test_call_tool_error_message(server):
    with pytest.raises(ToolError, match="articolul 999 nu a fost găsit în actul 155899"):
        await server.call_tool("get_article", {"doc_id": 155899, "article": "999"})
    with pytest.raises(ToolError, match="act negăsit"):
        await server.call_tool("get_act_metadata", {"doc_id": 999999999})


async def test_get_article_accepts_int_article(server):
    # MCP Inspector --cli (și unele modele) trimit „5” ca număr
    r = await server.call_tool("get_article", {"doc_id": 155899, "article": 5})
    assert json.loads(r.content[0].text)["article"] == "5"
    r = await server.call_tool("get_article", {"doc_id": 157379, "article": "16^1"})
    assert json.loads(r.content[0].text)["article"] == "16^1"


async def test_numeric_args_accepted(server):
    r = await server.call_tool("search_acts", {"query": "protectia datelor", "number": 195, "types": [39351]})
    assert not r.is_error
    r = await server.call_tool("search_in_act", {"doc_id": 155899, "keyword": 133, "max_hits": 1})
    assert json.loads(r.content[0].text)["total_hits"] >= 1  # „Legea nr. 133/2011”
    r = await server.call_tool("list_issuers", {"filter": 1})
    assert not r.is_error
