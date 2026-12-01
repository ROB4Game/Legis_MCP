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
    assert set(tools) == {"search_acts", "find_act", "get_act_metadata", "list_versions", "get_outline",
                          "get_article", "get_articles", "search_in_act", "get_act_text", "list_issuers",
                          "export_act"}
    props = tools["search_acts"].input_schema["properties"]
    assert set(props) == {"query", "in_text", "types", "status", "number", "issuer", "date_from",
                          "date_to", "limit", "lang", "offset", "sort"}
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


async def test_annotations_and_structured_output(server):
    for t in await server.list_tools():
        # export_act scrie un fișier, deci nu e read-only; niciun tool nu e distructiv
        assert t.annotations.read_only_hint is (t.name != "export_act")
        assert t.annotations.open_world_hint is True
        assert t.annotations.destructive_hint is False
        assert t.title and t.output_schema["type"] == "object"
    r = await server.call_tool("get_article", {"doc_id": 155899, "article": "5 alin. (1) lit. b)"})
    assert r.structured_content["citation"] == "art. 5 alin. (1) lit. b) din Legea nr. 195/2024"


async def test_resources(server):
    templates = {t.uri_template for t in await server.list_resource_templates()}
    assert templates == {"legis://act/{doc_id}", "legis://act/{doc_id}/article/{article}"}
    contents = list(await server.read_resource("legis://act/155899/article/5"))
    data = json.loads(contents[0].content)
    assert data["text"].startswith("Articolul 5.")
    act = json.loads(list(await server.read_resource("legis://act/155899"))[0].content)
    assert act["name"] == "Legea nr. 195/2024" and act["text_start"].startswith("Republica Moldova")


async def test_prompts(server):
    names = {p.name for p in await server.list_prompts()}
    assert names == {"analizeaza_articol", "cerceteaza_subiect", "istoric_modificari"}
    r = await server.get_prompt("analizeaza_articol", {"act": "Legea nr. 195/2024", "articol": "5"})
    assert "find_act" in r.messages[0].content.text


def test_instructions_mention_workflow(server):
    assert "find_act" in server.instructions and "warnings" in server.instructions
