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
    assert m["amendments"] == ["LP160 din 30.07.26, MO382-385/20.08.26 art.404; în vigoare 23.08.26"]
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
    assert m["amendments"][0].startswith("ЗП160 от 30.07.26")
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
