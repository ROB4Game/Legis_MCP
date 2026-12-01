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
    assert any(a["code"] == "LP160" for a in m["amendments"])


async def test_issuer_filter_and_ru_text(service):
    r = await service.search_acts("protectia datelor cu caracter personal", types=["lege"], issuer="guvernul")
    assert r["total"] == 0
    a = await service.get_article(155899, "5", lang="ru")
    assert a["text"].startswith("Статья 5.")


async def test_find_act_amendment_code(service):
    r = await service.find_act("LP160 din 30.07.26")
    assert r["doc_id"] == 155902
    r = await service.find_act("Legea nr. 195/2024")
    assert r["doc_id"] in (155899, 144681)


async def test_versions_and_outline(service):
    v = await service.list_versions(155899)
    assert {x["doc_id"] for x in v["versions"]} >= {155899, 144681}
    o = await service.get_outline(155899)
    assert {"kind": "articol", "label": "5", "title": "Principiile prelucrării"} in o["entries"]


async def test_subdivision_and_multiple_articles(service):
    r = await service.get_article(155899, "5 alin. (1) lit. b)")
    assert r["text"].startswith("b) colectate")
    assert r["citation"] == "art. 5 alin. (1) lit. b) din Legea nr. 195/2024"
    many = await service.get_articles(155899, "1-3")
    assert [a["article"] for a in many["articles"]] == ["1", "2", "3"]


async def test_search_paging(service):
    p1 = await service.search_acts("impozit", limit=10, sort="date_desc")
    p2 = await service.search_acts("impozit", limit=10, offset=10, sort="date_desc")
    assert p1["total"] > 20 and p1["next_offset"] == 10
    assert p1["results"][-1]["date"] >= p2["results"][0]["date"]


async def test_hotarare_points_and_annex(service):
    r = await service.get_article(152473, "pct. 2")
    assert r["text"].startswith("2. Prezenta hotărîre intră în vigoare")
    r = await service.get_article(154927, "anexa nr. 2 pct. 1")
    assert r["citation"] == "pct. 1 din anexa nr. 2 la Hotărârea nr. 693/2018"


async def test_export_pdf_and_markdown(service, tmp_path):
    r = await service.export_act(155899, "pdf", directory=str(tmp_path))
    data = (tmp_path / "Legea_nr_195_2024_155899.pdf").read_bytes()
    assert data.startswith(b"%PDF") and b"%%EOF" in data[-2048:]
    assert r["size_bytes"] > 100_000
    m = await service.export_act(155899, "markdown", directory=str(tmp_path))
    text = (tmp_path / "Legea_nr_195_2024_155899.md").read_text(encoding="utf-8")
    assert "### Articolul 5. Principiile prelucrării" in text and m["size_bytes"] > 100_000
