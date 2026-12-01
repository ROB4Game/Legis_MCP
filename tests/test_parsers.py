"""Teste unitare pe parsere, cu fixture-urile din pasul 0 (fără rețea)."""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path

import pytest

from legis_md_mcp.parsers import (
    clean_line,
    fold,
    html_to_lines,
    is_cloudflare_challenge,
    is_missing_act_page,
    is_no_session_error,
    iso_date,
    normalize_article_ref,
    parse_act,
    parse_list,
    parse_search_results,
    parse_total,
)

FIX = Path(__file__).parent / "fixtures"


def read(name: str) -> str:
    return (FIX / name).read_text(encoding="utf-8")


@lru_cache
def act(name: str, doc_id: int, lang: str = "ro"):
    return parse_act(read(name), doc_id, lang)


def lp195():
    return act("showdetails_155899.html", 155899)


def lp17():
    return act("showdetails_26030.html", 26030)


def lp195_ru():
    return act("showdetails_155899_ru.html", 155899, "ru")


def cod218():
    return act("showdetails_cod218.html", 157379)


# --- utilitare -------------------------------------------------------------


def test_clean_line_collapses_nbsp_and_newlines():
    assert clean_line("  a  b \n c\t") == "a b c"


def test_fold_keeps_length_and_strips_diacritics():
    s = "Protecția Datelor ŞI ţară Încălcare"
    assert fold(s) == "protectia datelor si tara incalcare"
    assert len(fold(s)) == len(s)


@pytest.mark.parametrize(
    "inp,out",
    [("25-07-2024", "2024-07-25"), ("23.08.2024", "2024-08-23"), ("1.2.2007", "2007-02-01"), ("-", None)],
)
def test_iso_date(inp, out):
    assert iso_date(inp) == out


@pytest.mark.parametrize(
    "ref,out",
    [
        ("5", "5"),
        (5, "5"),
        ("5^1", "5^1"),
        ("5 ^ 1", "5^1"),
        ("5¹", "5^1"),
        ("art. 5", "5"),
        ("Articolul 16^1.", "16^1"),
        ("Статья 5", "5"),
        ("ii", "II"),
        ("abc", None),
    ],
)
def test_normalize_article_ref(ref, out):
    assert normalize_article_ref(ref) == out


def test_html_to_lines_sup_entities_blocks():
    frag = "<p>Articolul 74<sup>1</sup>.&nbsp;Titlu</p><p>(1)  a&icirc;<br/>b)  x</p><p>&nbsp;</p>"
    assert html_to_lines(frag) == ["Articolul 74^1. Titlu", "(1) aî", "b) x"]


# --- detectare erori --------------------------------------------------------


def test_cloudflare_challenge_detected():
    assert is_cloudflare_challenge(403, {"cf-mitigated": "challenge"}, "")
    assert is_cloudflare_challenge(403, {}, read("cloudflare_challenge.html"))
    assert not is_cloudflare_challenge(200, {}, read("getAjaxContent_noparams.txt"))


def test_missing_act_page():
    assert is_missing_act_page(read("showdetails_missing.html"))
    assert not is_missing_act_page(read("showdetails_155899.html"))
    with pytest.raises(ValueError, match="act negăsit"):
        parse_act(read("showdetails_missing.html"), 999999999)


def test_no_session_error():
    assert is_no_session_error(read("getAjaxContent_nosession.html"))
    assert not is_no_session_error(read("getAjaxContent_noparams.txt"))


# --- rezultatele căutării ----------------------------------------------------


def test_search_results_basic():
    hits = parse_search_results(read("getAjaxContent_noparams.txt"))
    assert len(hits) == 8
    ids = [h.doc_id for h in hits]
    assert 155899 in ids
    h = hits[ids.index(155899)]
    assert h.code == "LP195/2024"
    assert h.date == "2024-07-25"
    assert h.title == "privind protecția datelor cu caracter personal"
    assert h.status == "MODIFICAT"
    assert h.url == "https://www.legis.md/cautare/getResults?doc_id=155899&lang=ro"


def test_search_results_status_values_and_multiline_titles():
    hits = {h.doc_id: h for h in parse_search_results(read("getAjaxContent_noparams.txt"))}
    assert hits[26030].status == "ABROGAT"
    assert hits[155902].status is None
    assert "\n" not in hits[2482].title and "  " not in hits[2482].title
    assert hits[155902].title.startswith("privind protecția datelor cu caracter personal prelucrate în scopul")


def test_search_results_large_no_header_rows():
    hits = parse_search_results(read("getAjaxContent_impozit.html"))
    assert len(hits) == 556  # = getTotal
    assert len({h.doc_id for h in hits}) == 556
    assert all(h.code and h.date for h in hits)


def test_search_results_empty():
    assert parse_search_results(read("getAjaxContent_nosession.html")) == []


def test_parse_total():
    assert parse_total(read("getTotal_noparams.txt")) == 8
    assert parse_total(" 556\n") == 556
    assert parse_total("<html>") is None


# --- liste --------------------------------------------------------------------


def test_parse_list_emitent():
    items = parse_list(read("getlist_emitent.json"))
    assert len(items) == 227
    assert {"id": "39344", "name": "PARLAMENTUL"} in items
    assert items[0] == {"id": "334032", "name": "ACADEMIA DE ȘTIINȚE"}


def test_parse_list_tip_and_ru():
    tip = parse_list(read("getlist_tip.json"))
    assert len(tip) == 110
    assert {"id": "39351", "name": "LEGE"} in tip
    ds = parse_list(read("getlist_document_status.json"), lang="ru")
    assert ds[4] == {"id": "4", "name": "Утратил силу"}


# --- actul: metadate ------------------------------------------------------------


def test_metadata_lp195():
    m = lp195().metadata()
    assert m["doc_id"] == 155899
    assert m["issuer"] == "PARLAMENTUL"
    assert m["type"] == "LEGE"
    assert m["number"] == "195"
    assert m["date"] == "2024-07-25"
    assert m["title"] == "privind protecția datelor cu caracter personal"
    assert m["publication"] == "Publicat : 23.08.2024 în MONITORUL OFICIAL Nr. 367-369 art. 574"
    assert m["status"] == "MODIFICAT"
    assert m["amendments"] == [{
        "text": "LP160 din 30.07.26, MO382-385/20.08.26 art.404; în vigoare 23.08.26",
        "code": "LP160", "prefix": "LP", "number": "160",
        "date": "2026-07-30", "in_force": "2026-08-23",
        "doc_id": 155902,  # linkul din antetul roșu al textului
    }]
    assert m["repeal_date"] is None
    assert m["in_force_date"] == "2024-08-23"
    assert m["url"] == "https://www.legis.md/cautare/getResults?doc_id=155899&lang=ro"
    assert m["pdf_url"] == "https://www.legis.md/cautare/downloadpdf/155899"


def test_metadata_repealed_lp17():
    a = lp17()
    assert a.status == "ABROGAT" and a.is_repealed
    assert a.repeal_date == "2012-04-14"
    assert a.title == "cu privire la protecţia datelor cu caracter personal"
    assert len(a.amendments) == 2
    assert a.amendments[0].startswith("LP133 din 08.07.11")


def test_metadata_ru():
    m = lp195_ru().metadata()
    assert m["issuer"] == "ПАРЛАМЕНТ"
    assert m["type"] == "ЗАКОН"
    assert m["number"] == "195"
    assert m["date"] == "2024-07-25"
    assert m["title"] == "о защите персональных данных"
    assert m["status"] == "MODIFICAT"
    assert m["amendments"][0]["text"].startswith("ЗП160 от 30.07.26")
    assert m["amendments"][0]["date"] == "2026-07-30"
    assert m["url"].endswith("lang=ru")


def test_metadata_cod218_many_amendments():
    a = cod218()
    assert a.type == "COD" and a.number == "218"
    assert a.title == "CODUL CONTRAVENŢIONAL AL REPUBLICII MOLDOVA*"
    assert len(a.amendments) == 297
    assert all("\n" not in x for x in a.amendments)


# --- actul: text și articole ----------------------------------------------------


def test_text_normalized():
    t = lp195().text
    assert " " not in t and "  " not in t and "\n\n" not in t
    assert "&nbsp;" not in t and "<" not in t
    assert t.startswith("Republica Moldova\nPARLAMENTUL\nLEGE Nr. 195")
    assert "Parlamentul adoptă prezenta lege organică." in t
    assert len(t) > 150_000


def test_articles_lp195():
    arts = lp195().articles
    assert [a.number for a in arts] == [str(i) for i in range(1, 91)]


def test_article_5_text():
    a = lp195()
    art = a.find_article("5")
    text = a.article_text(art)
    assert text.startswith("Articolul 5. Principiile prelucrării\n(1) Datele cu caracter personal sunt:\na) prelucrate")
    assert text.endswith("(principiul responsabilității).")
    assert "Articolul 6." not in text


def test_paragraph_structure_kept():
    text = lp195().article_text(lp195().find_article("1"))
    lines = text.split("\n")
    assert lines[1].startswith("(1) Prezenta lege stabilește")
    assert lines[2].startswith("a) protecția persoanelor fizice")
    assert lines[6].startswith("(2) Prezenta lege are drept scop")


def test_article_stops_before_next_chapter():
    a = lp195()
    # art. 4 e ultimul din cap. I, urmat de „Capitolul II”
    text = a.article_text(a.find_article("4"))
    assert "Capitolul II" not in text


def test_last_article_excludes_signature():
    a = lp195()
    text = a.article_text(a.articles[-1])
    assert "PREȘEDINTELE PARLAMENTULUI" not in text
    assert "Nr. 195. Chișinău" not in text


def test_article_not_found():
    assert lp195().find_article("999") is None
    assert lp195().find_article("5^1") is None


def test_superscript_articles_cod218():
    a = cod218()
    nums = [x.number for x in a.articles]
    assert len(nums) == len(set(nums))
    assert "16^1" in nums and "17^1" in nums
    art = a.find_article("16^1")
    assert a.article_text(art).startswith("Articolul 16^1. Răspunderea contravențională")
    assert a.find_article("16¹") is art


def test_superscript_article_old_act():
    a = lp17()
    assert [x.number for x in a.articles][:12] == [str(i) for i in range(1, 12)] + ["11^1"]


def test_articles_ru():
    a = lp195_ru()
    assert len(a.articles) == 90
    assert a.article_text(a.find_article("5")).startswith("Статья 5. Принципы обработки")


# --- căutare în act ---------------------------------------------------------------


def test_search_in_act_diacritics_insensitive():
    a = lp195()
    n1, hits = a.search("Principiile prelucrarii", context_chars=200, max_hits=5)
    assert n1 >= 1
    assert hits[0]["article"] == "5"
    assert "Principiile prelucrării" in hits[0]["fragment"]


def test_search_in_act_max_hits_and_context():
    a = lp195()
    total, hits = a.search("operatorul", context_chars=300, max_hits=2)
    assert total > 2
    assert len(hits) == 2
    for h in hits:
        assert len(h["fragment"]) <= 300 + len("operatorul") + 2
        assert "operatorul" in fold(h["fragment"])
        assert h["article"] is not None


def test_search_in_act_no_hits():
    assert lp195().search("xyzxyzxyz") == (0, [])
    assert lp195().search("   ") == (0, [])


def test_search_hit_before_first_article_has_no_article():
    total, hits = lp195().search("Republica Moldova", max_hits=1)
    assert total >= 1 and hits[0]["article"] is None


# --- titlu pe mai multe <strong>, verificare format -------------------------------


def test_title_spanning_several_strong_tags():
    a = act("showdetails_hg717.html", 151576)
    assert a.title.startswith("cu privire la aprobarea proiectului de lege pentru denunțarea Acordului")
    assert a.title.endswith("încheiat la Moscova la 25 noiembrie 1998")
    assert a.issuer == "GUVERNUL" and a.type == "HOTĂRÂRE" and a.articles == []


def test_unknown_format_raises():
    from legis_md_mcp.parsers import ActFormatError

    with pytest.raises(ActFormatError, match="formatul paginii"):
        parse_act('<div id="contentdoc"></div>', 1)


# --- modificări -------------------------------------------------------------------

from legis_md_mcp.parsers import (  # noqa: E402
    act_name,
    citation,
    extract_part,
    parse_amendment,
    parse_citation_ref,
)


@pytest.mark.parametrize(
    "raw,code,date,in_force",
    [
        ("LP160 din 30.07.26, MO382-385/20.08.26 art.404; în vigoare 23.08.26", "LP160", "2026-07-30", "2026-08-23"),
        ("LP141-XVI din 26.07.08, MO140-142/01.08.08 art.572; în vigoare 01.08.08", "LP141-XVI", "2008-07-26", "2008-08-01"),
        ("CUC434 din 28.12.23, MO41-44/30.01.24 art.61; în vigoare 30.01.25", "CUC434", "2023-12-28", "2025-01-30"),
        ("LP230 din 10,12,15, МО2-12/15.01.16 art.19", "LP230", "2015-12-10", None),
        ("LP16-XVI din 03.02.09, МО47-48/03.03.09 art.132", "LP16-XVI", "2009-02-03", None),
        ("ЗП160 от 30.07.26, MO382-385/20.08.26 ст.404; в силу с 23.08.26", "ЗП160", "2026-07-30", "2026-08-23"),
    ],
)
def test_parse_amendment(raw, code, date, in_force):
    a = parse_amendment(raw)
    assert (a["code"], a["date"], a["in_force"]) == (code, date, in_force)


def test_all_cod218_amendments_parse():
    details = cod218().amendment_details()
    assert len(details) == 297
    assert all(d["code"] and d["date"] for d in details)
    assert details[0]["doc_id"] == 157364  # LP255, linkul din antet


def test_repealing_act_linked():
    d = lp17().amendment_details()
    assert d[0]["code"] == "LP133" and d[0]["doc_id"] == 10607


# --- versiuni ------------------------------------------------------------------------


def test_versions_lp195():
    a = lp195()
    assert a.versions == [
        {"year": 2026, "doc_id": 155899, "active": True},
        {"year": 2024, "doc_id": 144681, "active": False},
    ]


def test_old_version_flags_current():
    old = act("showdetails_144681.html", 144681)
    assert old.amendments == []
    info = old.version_info()
    assert info["version_year"] == 2024
    assert info["is_current_version"] is False
    assert info["current_version"]["doc_id"] == 155899


def test_future_versions_cod218():
    info = cod218().version_info()
    assert info["is_current_version"] is True and info["version_year"] == 2026
    assert [v["year"] for v in info["future_versions"]] == [2027, 2028, 2030]
    fut = act("showdetails_154803.html", 154803)
    assert fut.version_info()["is_current_version"] is False


# --- cuprins -------------------------------------------------------------------------


def test_outline_lp195():
    o = lp195().outline()
    arts = [x for x in o if x["kind"] == "articol"]
    assert len(arts) == 90
    assert arts[4] == {"kind": "articol", "label": "5", "title": "Principiile prelucrării"}
    caps = [x for x in o if x["kind"] == "capitolul"]
    assert caps[0] == {"kind": "capitolul", "label": "Capitolul I", "title": "DISPOZIȚII GENERALE"}
    assert {"kind": "capitolul", "label": "Capitolul II", "title": "PRINCIPII"} in caps
    # ordinea: capitolul II apare înaintea articolului 5
    assert o.index(caps[1]) < o.index(arts[4])


def test_outline_cod218_levels():
    kinds = {x["kind"] for x in cod218().outline()}
    assert {"cartea", "titlul", "capitolul", "articol"} <= kinds


# --- citare, alineate, litere ----------------------------------------------------------


@pytest.mark.parametrize(
    "ref,out",
    [
        ("5", {"article": "5", "alin": None, "lit": None, "pct": None, "subpct": None, "annex": None}),
        ("5 alin. (1) lit. b)", {"article": "5", "alin": "1", "lit": "b", "pct": None, "subpct": None, "annex": None}),
        ("art. 16^1 alin. 2", {"article": "16^1", "alin": "2", "lit": None, "pct": None, "subpct": None, "annex": None}),
        ("art. 4 pct. 3)", {"article": "4", "alin": None, "lit": None, "pct": "3", "subpct": None, "annex": None}),
        ("pct. 7", {"article": None, "alin": None, "lit": None, "pct": "7", "subpct": None, "annex": None}),
        ("alin. (1)", None),
        ("cinci", None),
    ],
)
def test_parse_citation_ref(ref, out):
    assert parse_citation_ref(ref) == out


def test_extract_alin_lit():
    a = lp195()
    t = a.article_text(a.find_article("5"))
    alin1 = extract_part(t, alin="1")
    assert alin1.startswith("(1) Datele cu caracter personal sunt:")
    assert "(2) Operatorul" not in alin1
    b = extract_part(t, alin="1", lit="b")
    assert b.startswith("b) colectate în scopuri determinate")
    assert "\nc)" not in b
    assert extract_part(t, alin="2").startswith("(2) Operatorul este responsabil")
    assert extract_part(t, alin="9") is None
    assert extract_part(t, alin="1", lit="z") is None


def test_extract_pct_synthetic():
    t = "Guvernul HOTĂRĂȘTE:\n1. Se aprobă X.\na) detaliu\n2. Se abrogă Y.\n3. Controlul..."
    assert extract_part(t, pct="1", in_article=False) == "1. Se aprobă X.\na) detaliu"
    assert extract_part(t, pct="1", lit="a", in_article=False) == "a) detaliu"
    assert extract_part(t, pct="3", in_article=False) == "3. Controlul..."


def test_act_name_and_citation():
    assert lp195().name == "Legea nr. 195/2024"
    assert cod218().name == "Codul nr. 218/2008"
    assert act("showdetails_hg717.html", 151576).name == "Hotărârea nr. 717/2025"
    assert lp195_ru().name == "Закон № 195/2024"
    assert citation("Legea nr. 195/2024", "5", "1", "b") == "art. 5 alin. (1) lit. b) din Legea nr. 195/2024"
    assert act_name(None, None, None) == "Actul"


# --- hotărâri cu anexe și puncte (fixture-uri reale, probe5) -----------------------------


def hg697():
    return act("showdetails_hg_152473.html", 152473)


def hg693():
    return act("showdetails_hg_154927.html", 154927)


@pytest.mark.parametrize(
    "ref,out",
    [
        ("anexa nr. 1 pct. 3", {"article": None, "alin": None, "lit": None, "pct": "3", "subpct": None, "annex": "1"}),
        ("pct. 3 din anexa nr. 2^1", {"article": None, "alin": None, "lit": None, "pct": "3", "subpct": None, "annex": "2^1"}),
        ("pct. 1 subpct. 2)", {"article": None, "alin": None, "lit": None, "pct": "1", "subpct": "2", "annex": None}),
        ("anexa pct. 5 lit. a)", {"article": None, "alin": None, "lit": "a", "pct": "5", "subpct": None, "annex": ""}),
    ],
)
def test_parse_citation_ref_annex(ref, out):
    assert parse_citation_ref(ref) == out


def test_parts_unnumbered_annex():
    parts = hg697().parts()
    assert [p["annex"] for p in parts] == [None, ""]
    assert parts[1]["label"] == "Aprobat"
    assert parts[1]["title"].startswith("REGULAMENTUL")


def test_parts_numbered_annexes():
    parts = hg693().parts()
    assert [p["annex"] for p in parts] == [None, "1", "2", "2^1", "3", "4"]
    assert parts[1]["title"].startswith("REGULAMENT")


def test_hotarare_points_main_body():
    a = hg697()
    body = a.part_text(None)
    p2 = extract_part(body, pct="2", in_article=False)
    assert p2 == "2. Prezenta hotărîre intră în vigoare la 1 septembrie 2014."
    p3 = extract_part(body, pct="3", in_article=False)
    assert p3.startswith("3. Se abrogă:") and "PRIM-MINISTRU" not in p3


def test_regulation_points_in_annex():
    a = hg697()
    reg = a.part_text("")
    p1 = extract_part(reg, pct="1", in_article=False)
    assert p1.startswith("1. Obiectivul Regulamentului")
    assert "1^1." not in p1  # 1^1 e punct separat
    p11 = extract_part(reg, pct="1^1", in_article=False)
    assert p11.startswith("1^1. În sensul prezentului Regulament")
    # punctul se oprește înaintea capitolului următor
    last_cap1 = extract_part(reg, pct="2", in_article=False)
    assert "Capitolul II" not in last_cap1


def test_subpoints_in_hotarare():
    body = hg693().part_text(None)
    sub = extract_part(body, pct="1", subpct="2", in_article=False)
    assert sub.startswith("2) Regulamentul cu privire la determinarea obligaţiilor fiscale")
    assert "2^1)" not in sub


def test_annex_points_restart():
    a = hg693()
    a1 = extract_part(a.part_text("1"), pct="1", in_article=False)
    a2 = extract_part(a.part_text("2"), pct="1", in_article=False)
    assert a1 and a2 and a1 != a2


def test_outline_hotarare_points_and_annexes():
    o = hg693().outline()
    anexe = [e for e in o if e["kind"] == "anexa"]
    assert [e["annex"] for e in anexe] == ["1", "2", "2^1", "3", "4"]
    body_pts = [e for e in o if e["kind"] == "punct" and e["annex"] is None]
    assert [e["label"] for e in body_pts][:2] == ["1", "2"]


def test_citation_points_and_annex():
    assert citation("Hotărârea nr. 697/2014", None, pct="2") == "pct. 2 din Hotărârea nr. 697/2014"
    assert (citation("Hotărârea nr. 693/2018", None, pct="3", annex="1")
            == "pct. 3 din anexa nr. 1 la Hotărârea nr. 693/2018")
    assert citation("Legea nr. 1/2000", "4", pct="3") == "art. 4 pct. 3) din Legea nr. 1/2000"


# --- export Markdown -------------------------------------------------------------------------

from legis_md_mcp.parsers import act_to_markdown  # noqa: E402


def test_markdown_structure_lp195():
    md = act_to_markdown(lp195(), "2026-12-01T10:00:00+00:00")
    assert md.startswith("# Legea nr. 195/2024 privind protecția datelor cu caracter personal\n")
    assert "| Statut | MODIFICAT |" in md
    assert "| Descărcat la | 2026-12-01T10:00:00+00:00 |" in md
    assert "- LP160 din 30.07.26" in md
    assert "## Capitolul II — PRINCIPII\n\n### Articolul 5. Principiile prelucrării\n\n(1) Datele" in md
    assert md.count("\n### Articolul ") == 90
    assert "<" not in md.split("---", 1)[1]


def test_markdown_escapes_point_numbers_and_annexes():
    md = act_to_markdown(hg693())
    assert "\n2\\. Se abrogă unele hotărîri" in md  # „2.” nu devine listă renumerotată
    assert md.count("\n## Anexa nr. ") == 5


def test_markdown_repealed_act():
    md = act_to_markdown(lp17())
    assert "| Statut | ABROGAT |" in md and "| Data abrogării | 2012-04-14 |" in md
