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
    assert any("ABROGAT" in w and "2012-04-14" in w for w in r["warnings"])


async def test_get_article_not_found():
    with pytest.raises(ServiceError, match="articolul 999 nu a fost găsit în actul 155899"):
        await svc(FakeSite()).get_article(155899, "999")


async def test_get_article_invalid_ref():
    with pytest.raises(ServiceError, match="referință invalidă"):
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


# --- search_acts: paginare și sortare ----------------------------------------------------------


async def test_search_acts_offset_and_sort():
    s = svc(FakeSite(search_fixture="getAjaxContent_impozit.html"))
    p1 = await s.search_acts("impozit", limit=10)
    p2 = await s.search_acts("impozit", limit=10, offset=10)
    assert p1["next_offset"] == 10 and p2["offset"] == 10
    assert not {x["doc_id"] for x in p1["results"]} & {x["doc_id"] for x in p2["results"]}
    asc = await s.search_acts("impozit", limit=556, sort="date_asc")
    dates = [x["date"] for x in asc["results"]]
    assert dates == sorted(dates)
    desc = await s.search_acts("impozit", limit=5, sort="date_desc")
    assert desc["results"][0]["date"] == max(dates)
    last = await s.search_acts("impozit", limit=10, offset=550)
    assert last["returned"] == 6 and last["next_offset"] is None


async def test_search_cached_for_paging(tmp_path):
    from legis_md_mcp.cache import DiskCache

    site = FakeSite(search_fixture="getAjaxContent_impozit.html")
    s = LegisService(LegisClient(cache=DiskCache(tmp_path / "c.sqlite"), transport=site.transport(),
                                 min_interval=0, backoff=0))
    await s.search_acts("impozit", limit=10)
    n = len(site.requests)
    await s.search_acts("impozit", limit=10, offset=10)
    assert len(site.requests) == n


# --- find_act --------------------------------------------------------------------------------------

from legis_md_mcp.service import parse_reference  # noqa: E402


@pytest.mark.parametrize(
    "ref,out",
    [
        ("LP160 din 30.07.26", {"prefix": "LP", "type_word": None, "number": "160", "year": "2026", "date": "2026-07-30"}),
        ("LP195/2024", {"prefix": "LP", "type_word": None, "number": "195", "year": "2024", "date": None}),
        ("Legea nr. 195/2024", {"prefix": None, "type_word": "lege", "number": "195", "year": "2024", "date": None}),
        ("Codul 218 din 24.10.2008", {"prefix": None, "type_word": "cod", "number": "218", "year": "2008", "date": "2008-10-24"}),
        ("HG717 din 12.11.2025", {"prefix": "HG", "type_word": None, "number": "717", "year": "2025", "date": "2025-11-12"}),
        ("LP141-XVI din 26.07.08", {"prefix": "LP", "type_word": None, "number": "141-XVI", "year": "2008", "date": "2008-07-26"}),
    ],
)
def test_parse_reference(ref, out):
    assert parse_reference(ref) == out


def test_parse_reference_invalid():
    assert parse_reference("ceva fără număr") is None


async def test_find_act_by_code_and_year():
    site = FakeSite(search_fixture="search_nr195_notype.html")
    r = await svc(site).find_act("LP195/2026")
    assert r["doc_id"] == 156515
    assert sent(site)["nr_doc"] == ["195"]


async def test_find_act_by_date():
    site = FakeSite(search_fixture="search_nr160_date.html")
    r = await svc(site).find_act("LP160 din 30.07.26")
    assert r["doc_id"] == 155902
    assert sent(site)["datepicker1"] == ["30.07.2026"]


async def test_find_act_type_word_sends_type():
    site = FakeSite(search_fixture="search_nr195_notype.html")
    await svc(site).find_act("Hotărârea nr. 195/2026")
    q = sent(site)
    assert "39352" in q["tip[]"] and "348121" in q["tip[]"]


async def test_find_act_ambiguous_and_missing():
    s = svc(FakeSite(search_fixture="search_nr195_notype.html"))
    r = await s.find_act("195/2026")
    assert "doc_id" not in r and len(r["candidates"]) > 1 and "note" in r
    with pytest.raises(ServiceError, match="niciun act găsit"):
        await s.find_act("LP195/1066")


# --- versiuni, cuprins ---------------------------------------------------------------------------------


async def test_list_versions():
    r = await svc(FakeSite()).list_versions(157379)
    years = [v["year"] for v in r["versions"]]
    assert years == sorted(years, reverse=True) and 2030 in years
    cur = [v for v in r["versions"] if v["is_current"]]
    assert cur == [v for v in r["versions"] if v["doc_id"] == 157379]
    assert r["versions"][0]["url"].startswith("https://www.legis.md/cautare/getResults?doc_id=")


async def test_old_version_warning():
    r = await svc(FakeSite()).get_article(144681, "5")
    assert any("nu cea curentă" in w and "155899" in w for w in r["warnings"])
    assert r["act"]["version_year"] == 2024


async def test_get_outline():
    s = svc(FakeSite())
    r = await s.get_outline(155899)
    assert r["articles_count"] == 90
    assert {"kind": "articol", "label": "5", "title": "Principiile prelucrării"} in r["entries"]
    no_art = await s.get_outline(157379, include_articles=False)
    assert no_art["entries"] and all(e["kind"] != "articol" for e in no_art["entries"])


async def test_get_outline_act_without_articles():
    r = await svc(FakeSite()).get_outline(151576)
    assert r["articles_count"] == 0 and "pct. N" in r["note"]


# --- get_article: subdiviziuni și citare -------------------------------------------------------------


async def test_get_article_alin_lit_and_citation():
    s = svc(FakeSite())
    r = await s.get_article(155899, "5 alin. (1) lit. b)")
    assert r["text"].startswith("b) colectate în scopuri determinate")
    assert r["citation"] == "art. 5 alin. (1) lit. b) din Legea nr. 195/2024"
    assert r["article_heading"] == "Articolul 5. Principiile prelucrării"
    r2 = await s.get_article(155899, "5", alin="2")
    assert r2["text"].startswith("(2) Operatorul este responsabil")
    with pytest.raises(ServiceError, match="subdiviziunea nu a fost găsită"):
        await s.get_article(155899, "5 alin. (7)")


async def test_get_article_on_act_without_articles():
    with pytest.raises(ServiceError, match="actul nu are articole"):
        await svc(FakeSite()).get_article(151576, "1")


async def test_get_articles_ranges_and_missing():
    r = await svc(FakeSite()).get_articles(157379, "16-17^1, 74, 9999")
    nums = [a["article"] for a in r["articles"]]
    assert nums[:4] == ["16", "16^1", "17", "17^1"] and nums[-1] == "74"
    assert r["not_found"] == ["9999"]
    assert r["articles"][1]["citation"] == "art. 16^1 din Codul nr. 218/2008"


async def test_get_articles_limit():
    with pytest.raises(ServiceError, match="prea multe articole"):
        await svc(FakeSite()).get_articles(157379, "1-100")


async def test_search_in_act_has_citation():
    r = await svc(FakeSite()).search_in_act(155899, "principiile prelucrarii")
    assert r["hits"][0]["citation"] == "art. 5 din Legea nr. 195/2024"


async def test_metadata_has_name_and_version_info():
    m = await svc(FakeSite()).get_act_metadata(155899)
    assert m["name"] == "Legea nr. 195/2024"
    assert m["is_current_version"] is True and m["version_year"] == 2026
    assert m["articles_count"] == 90


# --- cache expirat ca rezervă --------------------------------------------------------------------------


async def test_stale_cache_served_when_site_down(tmp_path, monkeypatch):
    import time as _t

    from legis_md_mcp import cache as cm
    from legis_md_mcp.cache import DiskCache

    site = FakeSite()
    cache = DiskCache(tmp_path / "c.sqlite")
    client = LegisClient(cache=cache, transport=site.transport(), min_interval=0, backoff=0, max_retries=0,
                         challenge_retry_delay=0)
    await LegisService(client).get_article(155899, "5")
    real = _t.time()
    monkeypatch.setattr(cm.time, "time", lambda: real + 3 * 24 * 3600)  # cache expirat
    site.fail_next = ["challenge", "challenge"]
    r = await LegisService(client).get_article(155899, "5")
    assert r["text"].startswith("Articolul 5.")
    assert any("inaccesibil" in w and "cache" in w for w in r["warnings"])


# --- puncte și anexe în hotărâri (fixture-uri reale) ----------------------------------------


async def test_get_article_hotarare_point():
    r = await svc(FakeSite()).get_article(152473, "pct. 2")
    assert r["text"] == "2. Prezenta hotărîre intră în vigoare la 1 septembrie 2014."
    assert r["citation"] == "pct. 2 din Hotărârea nr. 697/2014"


async def test_get_article_annex_point_and_subpoint():
    s = svc(FakeSite())
    r = await s.get_article(152473, "anexa pct. 1^1")
    assert r["text"].startswith("1^1. În sensul prezentului Regulament")
    assert r["citation"] == "pct. 1^1 din anexa la Hotărârea nr. 697/2014"
    r2 = await s.get_article(154927, "anexa nr. 2 pct. 1")
    assert r2["annex"] == "2" and r2["citation"] == "pct. 1 din anexa nr. 2 la Hotărârea nr. 693/2018"
    r3 = await s.get_article(154927, "pct. 1 subpct. 2)")
    assert r3["text"].startswith("2) Regulamentul cu privire la determinarea")


async def test_get_article_missing_annex():
    with pytest.raises(ServiceError, match=r"anexa nr. 9 nu a fost găsită .*anexe detectate: \['1', '2', '2\^1', '3', '4'\]"):
        await svc(FakeSite()).get_article(154927, "anexa nr. 9 pct. 1")


async def test_outline_hotarare():
    r = await svc(FakeSite()).get_outline(154927)
    kinds = {e["kind"] for e in r["entries"]}
    assert {"anexa", "punct", "capitolul"} <= kinds


async def test_outline_hotarare_in_text_order():
    r = await svc(FakeSite()).get_outline(154927)
    e = r["entries"]
    # corpul hotărârii (punctele 1, 2...) vine primul, apoi anexa 1 și capitolele ei
    assert e[0] == {"kind": "punct", "label": "1", "title": "Se aprobă:", "annex": None}
    first_annex = next(i for i, x in enumerate(e) if x["kind"] == "anexa")
    assert all(x["annex"] is None for x in e[:first_annex])
    assert e[first_annex]["annex"] == "1"
    assert e[first_annex + 1]["kind"] in ("capitolul", "punct") and e[first_annex + 1]["annex"] == "1"
    caps = [x for x in e if x["kind"] == "capitolul"]
    assert caps[0]["annex"] == "1" and caps[-1]["annex"] in ("3", "4")
    # fiecare intrare apare după anexa căreia îi aparține
    seen = [None]
    for x in e:
        if x["kind"] == "anexa":
            seen.append(x["annex"])
        else:
            assert x["annex"] == seen[-1]


# --- export_act -------------------------------------------------------------------------------


async def test_export_markdown(tmp_path):
    r = await svc(FakeSite()).export_act(155899, "markdown", directory=str(tmp_path), return_content=True)
    assert r["path"] == str((tmp_path / "Legea_nr_195_2024_155899.md").resolve())
    text = (tmp_path / "Legea_nr_195_2024_155899.md").read_text(encoding="utf-8")
    assert text.startswith("# Legea nr. 195/2024")
    assert r["content"] == text[:100_000] and r["content_truncated"] is True  # textul are ~183 000
    assert r["size_bytes"] == len(text.encode("utf-8"))
    assert r["file_uri"].startswith("file://") and r["source_url"].endswith("doc_id=155899&lang=ro")


async def test_export_pdf_strips_prefix(tmp_path):
    site = FakeSite()
    r = await svc(site).export_act(155899, "pdf", directory=str(tmp_path))
    data = (tmp_path / "Legea_nr_195_2024_155899.pdf").read_bytes()
    assert data.startswith(b"%PDF-1.4") and b"fake text" in data
    assert r["source_url"] == "https://www.legis.md/cautare/downloadpdf/155899"
    f = await svc(site).export_act(155899, "pdf", directory=str(tmp_path), pdf_kind="fisa")
    assert f["path"].endswith("_155899_fisa.pdf")
    assert (tmp_path / "Legea_nr_195_2024_155899_fisa.pdf").read_bytes().startswith(b"%PDF")
    assert f["source_url"].endswith("/downloadpdf_act/155899")


async def test_export_default_dir_env(tmp_path, monkeypatch):
    monkeypatch.setenv("LEGIS_MD_EXPORT_DIR", str(tmp_path / "exp"))
    r = await svc(FakeSite()).export_act(26030, "md")
    assert r["path"].startswith(str((tmp_path / "exp").resolve()))
    assert any("ABROGAT" in w for w in r["warnings"])


async def test_export_errors(tmp_path):
    s = svc(FakeSite())
    with pytest.raises(ServiceError, match="format necunoscut"):
        await s.export_act(155899, "docx", directory=str(tmp_path))
    with pytest.raises(ServiceError, match="folderul nu există"):
        await s.export_act(155899, "md", directory=str(tmp_path / "nu-exista"))
    with pytest.raises(ServiceError, match="doar pentru lang"):
        await s.export_act(155899, "pdf", lang="ru", directory=str(tmp_path))
    with pytest.raises(ServiceError, match="act negăsit"):
        await s.export_act(999999999, "md", directory=str(tmp_path))


async def test_pdf_without_header_is_error(tmp_path):
    import httpx

    from legis_md_mcp.client import LegisUnavailable

    def handler(request):
        return httpx.Response(200, content=b"<html>nu e pdf</html>")

    c = LegisClient(transport=httpx.MockTransport(handler), min_interval=0, backoff=0)
    with pytest.raises(LegisUnavailable, match="PDF valid"):
        await c.pdf(155899)


def test_slug():
    from legis_md_mcp.service import _slug

    assert _slug("Hotărârea nr. 693/2018") == "Hotararea_nr_693_2018"
    assert _slug("Закон № 195/2024") == "Zakon_195_2024"
