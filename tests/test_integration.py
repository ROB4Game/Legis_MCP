"""Teste de integrare pe legis.md real. Rulare:  uv run pytest -m network

Necesită o conexiune pe care Cloudflare nu o blochează (vezi NOTES.md).
"""

from __future__ import annotations

import pytest

from legis_md_mcp.client import LegisClient
from legis_md_mcp.service import LegisService

pytestmark = pytest.mark.network


@pytest.fixture
def service():
    return LegisService(LegisClient(cache=None))


async def test_search_acts_finds_lp195(service):
    r = await service.search_acts("protectia datelor cu caracter personal", types=["lege"])
    assert 155899 in [x["doc_id"] for x in r["results"]]


async def test_get_article_5(service):
    r = await service.get_article(155899, "5")
    assert r["text"].startswith("Articolul 5. Principiile prelucrării")


async def test_get_act_metadata_status_and_lp160(service):
    m = await service.get_act_metadata(155899)
    assert m["status"] == "MODIFICAT"
    assert any(a.startswith("LP160") for a in m["amendments"])


async def test_issuer_filter_and_ru_text(service):
    r = await service.search_acts("protectia datelor cu caracter personal", types=["lege"], issuer="guvernul")
    assert r["total"] == 0
    a = await service.get_article(155899, "5", lang="ru")
    assert a["text"].startswith("Статья 5.")
