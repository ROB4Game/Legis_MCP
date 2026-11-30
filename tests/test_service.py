"""Teste pentru logica tool-urilor, peste site-ul simulat (fără rețea)."""

from __future__ import annotations

from urllib.parse import parse_qs

import pytest

from legis_md_mcp.client import LegisClient
from legis_md_mcp.service import LegisService, ServiceError

from .fake_site import FakeSite


def svc(site: FakeSite) -> LegisService:
    return LegisService(LegisClient(transport=site.transport(), min_interval=0, backoff=0))


def sent(site: FakeSite) -> dict:
    """Parametrii trimiși la ultimul getResults de căutare."""
    r = [x for x in site.requests if x.url.path == "/cautare/getResults"][-1]
    return parse_qs(r.url.query.decode(), keep_blank_values=True)


# --- list_issuers --------------------------------------------------------------


async def test_list_issuers_all_and_filter():
    s = svc(FakeSite())
    all_ = await s.list_issuers()
    assert all_["count"] == 227
    f = await s.list_issuers("parlament")
    assert {"id": "39344", "name": "PARLAMENTUL"} in f["issuers"]
    assert all("parlament" in i["name"].lower() for i in f["issuers"])
    assert (await s.list_issuers("ştiinţe"))["count"] >= 1  # diacritice vechi/noi


# --- search_acts -------------------------------------------------------------------


async def test_search_acts_basic():
    site = FakeSite()
    r = await svc(site).search_acts("protectia datelor cu caracter personal", types=["lege"])
    assert r["total"] == 8 and r["site_total"] == 8
    assert 155899 in [x["doc_id"] for x in r["results"]]
    first = r["results"][0]
    assert set(first) == {"doc_id", "code", "date", "title", "status", "url"}
    q = sent(site)
    assert q["tip[]"] == ["39351"] and q["search_type"] == ["1"] and q["datepicker1"] == [""]
    assert r["source_url"].startswith("https://www.legis.md/cautare/getResults?search_string=protectia")


async def test_search_acts_type_names_map_to_all_ids():
    site = FakeSite()
    await svc(site).search_acts("x", types=["hotarare", "Decizie"])
    assert sent(site)["tip[]"] == ["39352", "348121", "39373", "328655", "348119"]


async def test_search_acts_unknown_type():
    with pytest.raises(ServiceError, match="tip necunoscut: „legee”; poate: lege"):
        await svc(FakeSite()).search_acts("x", types=["legee"])


async def test_search_acts_in_text_number_issuer():
    site = FakeSite()
    r = await svc(site).search_acts("x", in_text=True, number="195", issuer="parlamentul")
    q = sent(site)
    assert q["search_type"] == ["2"] and q["nr_doc"] == ["195"] and q["emitent[]"] == ["39344"]
    assert r["issuer_matched"] == {"id": "39344", "name": "PARLAMENTUL"}


async def test_issuer_fuzzy():
    s = svc(FakeSite())
    assert (await s.resolve_issuer("Guvernul"))["name"] == "GUVERNUL"
    assert (await s.resolve_issuer("guvernu"))["name"] == "GUVERNUL"
    assert "ACADEMIA" in (await s.resolve_issuer("academia de stiinte"))["name"]
    with pytest.raises(ServiceError, match="emitent negăsit"):
        await s.resolve_issuer("qwertyuiop zxcv")


async def test_search_acts_status_filtered_locally():
    s = svc(FakeSite())
    rep = await s.search_acts("protectia datelor", status="repealed")
    assert {x["status"] for x in rep["results"]} == {"ABROGAT"} and rep["total"] == 2
    mod = await s.search_acts("protectia datelor", status="modificat")
    assert {x["doc_id"] for x in mod["results"]} == {155899, 148996}
    unm = await s.search_acts("protectia datelor", status="unmodified")
    assert unm["total"] == 4 and all(x["status"] is None for x in unm["results"])
    am = await s.search_acts("protectia datelor", status="amends")
    assert am["total"] == 8 and "warnings" in am


async def test_search_acts_bad_status():
    with pytest.raises(ServiceError, match="status necunoscut"):
        await svc(FakeSite()).search_acts("x", status="vechi")


async def test_search_acts_date_range_local():
    site = FakeSite()
    r = await svc(site).search_acts("protectia datelor", date_from="2011-01-01", date_to="31.12.2024")
    assert {x["doc_id"] for x in r["results"]} == {155899, 122295, 48716, 2482, 148996}
    assert sent(site)["datepicker1"] == [""]


async def test_search_acts_single_date_sent_to_site():
    site = FakeSite()
    await svc(site).search_acts("", types=["lege"], date_from="2024-07-25", date_to="2024-07-25")
    assert sent(site)["datepicker1"] == ["25.07.2024"]


async def test_search_acts_bad_date():
    with pytest.raises(ServiceError, match="date_from: dată invalidă"):
        await svc(FakeSite()).search_acts("x", date_from="ieri")


async def test_search_acts_limit():
    site = FakeSite(search_fixture="getAjaxContent_impozit.html")
    r = await svc(site).search_acts("impozit", limit=30)
    assert r["total"] == 556 and r["returned"] == 30 and len(r["results"]) == 30


async def test_search_acts_requires_criterion():
    with pytest.raises(ServiceError, match="cel puțin un criteriu"):
        await svc(FakeSite()).search_acts("  ")


# --- get_act_metadata ----------------------------------------------------------------


async def test_get_act_metadata():
    m = await svc(FakeSite()).get_act_metadata(155899)
    for k in ("doc_id", "issuer", "type", "number", "date", "title", "publication", "status",
              "amendments", "url", "pdf_url"):
        assert k in m
    assert m["status"] == "MODIFICAT"
    assert any(a["code"] == "LP160" and a["doc_id"] == 155902 for a in m["amendments"])
    assert m["amendments_total"] == 1 and "amendments_note" not in m
    assert m["source_url"] == m["url"]


async def test_get_act_metadata_truncates_amendments():
    s = svc(FakeSite())
    m = await s.get_act_metadata(157379)
    assert m["amendments_total"] == 297 and len(m["amendments"]) == 20
    assert "all_amendments" in m["amendments_note"]
    full = await s.get_act_metadata(157379, all_amendments=True)
    assert len(full["amendments"]) == 297


async def test_get_act_metadata_not_found():
    with pytest.raises(ServiceError, match="act negăsit"):
        await svc(FakeSite()).get_act_metadata(999999999)


async def test_get_act_metadata_ru():
    m = await svc(FakeSite()).get_act_metadata(155899, lang="ru")
    assert m["type"] == "ЗАКОН" and m["url"].endswith("lang=ru")


# --- get_article -----------------------------------------------------------------------


async def test_get_article():
    r = await svc(FakeSite()).get_article(155899, "5")
    assert r["text"].startswith("Articolul 5. Principiile prelucrării")
    assert r["act"]["status"] == "MODIFICAT" and "warning" not in r
    assert r["source_url"].endswith("doc_id=155899&lang=ro")


async def test_get_article_superscript():
    r = await svc(FakeSite()).get_article(157379, "16^1")
    assert r["article"] == "16^1"
    assert r["text"].startswith("Articolul 16^1.")


async def test_get_article_repealed_warning():
    r = await svc(FakeSite()).get_article(26030, "1")
    assert "ABROGAT" in r["warning"] and "2012-04-14" in r["warning"]


async def test_get_article_not_found():
    with pytest.raises(ServiceError, match="articolul 999 nu a fost găsit în actul 155899"):
        await svc(FakeSite()).get_article(155899, "999")


async def test_get_article_invalid_ref():
    with pytest.raises(ServiceError, match="referință de articol invalidă"):
        await svc(FakeSite()).get_article(155899, "cinci")


async def test_parsed_act_cached_in_memory():
    site = FakeSite()
    s = svc(site)
    await s.get_article(155899, "5")
    n = len(site.requests)
    await s.get_article(155899, "6")
    assert len(site.requests) == n


# --- search_in_act ------------------------------------------------------------------------


async def test_search_in_act():
    r = await svc(FakeSite()).search_in_act(155899, "principiile prelucrarii", context_chars=200)
    assert r["total_hits"] >= 1
    assert r["hits"][0]["article"] == "5"
    assert r["source_url"].endswith("doc_id=155899&lang=ro")


async def test_search_in_act_limits():
    r = await svc(FakeSite()).search_in_act(155899, "operator", max_hits=3)
    assert r["returned"] == 3 and r["total_hits"] > 3


async def test_search_in_act_empty_keyword():
    with pytest.raises(ServiceError, match="keyword gol"):
        await svc(FakeSite()).search_in_act(155899, " ")


# --- get_act_text ---------------------------------------------------------------------------


async def test_get_act_text_pagination():
    s = svc(FakeSite())
    p1 = await s.get_act_text(155899, 0, 20000)
    assert p1["length"] == 20000 and p1["next_offset"] == 20000
    assert p1["text"].startswith("Republica Moldova")
    total = p1["total_length"]
    p2 = await s.get_act_text(155899, p1["next_offset"], 20000)
    assert p2["text"] == (await s.get_act_text(155899, 20000, 20000))["text"]
    last = await s.get_act_text(155899, total - 100, 20000)
    assert last["length"] == 100 and last["next_offset"] is None


async def test_get_act_text_length_capped_and_bad_offset():
    s = svc(FakeSite())
    r = await s.get_act_text(155899, 0, 10_000_000)
    assert r["length"] == 100_000
    with pytest.raises(ServiceError, match="depășește lungimea"):
        await s.get_act_text(155899, 10_000_000)
