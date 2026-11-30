"""Teste pentru client (rate limiting, retry, sesiuni, cache), fără rețea."""

from __future__ import annotations

import time

import pytest

from legis_md_mcp.cache import DiskCache
from legis_md_mcp.client import ActNotFound, LegisClient, LegisUnavailable, search_form

from .fake_site import FakeSite


@pytest.fixture
def site():
    return FakeSite()


@pytest.fixture
def cache(tmp_path):
    c = DiskCache(tmp_path / "c.sqlite")
    yield c
    c.close()


def make(site, cache=None, interval=0.0, **kw):
    kw.setdefault("challenge_retry_delay", 0.0)
    return LegisClient(cache=cache, transport=site.transport(), min_interval=interval, backoff=0.0, **kw)


async def test_search_flow_uses_session(site):
    c = make(site)
    hits, total = await c.search(search_form("protectia datelor cu caracter personal", tips=["39351"]))
    assert total == 8
    assert 155899 in [h.doc_id for h in hits]
    paths = [r.url.path for r in site.requests]
    assert paths == ["/cautare/getResults", "/cautare/getAjaxContent", "/cautare/getTotal"]


async def test_each_search_uses_new_session(site):
    c = make(site)
    await c.search(search_form("a", datepicker1="25.07.2024"))
    await c.search(search_form("b"))
    assert len(site.sessions) == 2


def test_search_form_sends_all_fields():
    p = dict(search_form("x"))
    for k in ("search_string", "search_type", "document_status", "nr_doc", "datepicker1",
              "publication_status", "nr", "publish_date", "lang"):
        assert k in p
    multi = search_form("x", tips=["1", "2"], emitents=["3"])
    assert multi.count(("tip[]", "1")) == 1 and ("tip[]", "2") in multi and ("emitent[]", "3") in multi


async def test_act_ro_and_ru(site):
    c = make(site)
    ro = await c.act_html(155899)
    ru = await c.act_html(155899, "ru")
    assert "Articolul 5." in ro
    assert "Статья 5." in ru
    # ru: getResults?doc_id&lang=ru, apoi showdetails în aceeași sesiune
    assert [r.url.path for r in site.requests][-2:] == ["/cautare/getResults", "/cautare/showdetails/155899"]


async def test_act_not_found(site):
    with pytest.raises(ActNotFound, match="act negăsit"):
        await make(site).act_html(999999999)


async def test_act_cache(site, cache):
    c = make(site, cache)
    a = await c.act_html(155899)
    n = len(site.requests)
    b = await make(site, cache).act_html(155899)
    assert a == b
    assert len(site.requests) == n  # din cache


async def test_cache_ttl(cache, monkeypatch):
    cache.set("k", "v")
    assert cache.get("k", 10) == "v"
    import legis_md_mcp.cache as cm

    real = time.time()
    monkeypatch.setattr(cm.time, "time", lambda: real + 11)
    assert cache.get("k", 10) is None


async def test_list_cache(site, cache):
    c = make(site, cache)
    em = await c.get_list("emitent")
    assert {"id": "39344", "name": "PARLAMENTUL"} in em
    n = len(site.requests)
    await c.get_list("emitent")
    assert len(site.requests) == n


async def test_retry_on_5xx_and_429(site):
    site.fail_next = [503, 429]
    hits, total = await make(site).search(search_form("x"))
    assert total == 8


async def test_retry_on_transport_error(site):
    site.fail_next = ["error"]
    assert "Articolul 5." in await make(site).act_html(155899)


async def test_gives_up_after_retries(site):
    site.fail_next = [503] * 10
    with pytest.raises(LegisUnavailable, match="legis.md inaccesibil: HTTP 503"):
        await make(site, max_retries=2).act_html(155899)
    assert len(site.requests) == 3


async def test_transient_challenge_retried_once(site):
    site.fail_next = ["challenge"]
    assert "Articolul 5." in await make(site).act_html(155899)
    assert len(site.requests) == 2


async def test_persistent_challenge_reported_after_one_retry(site):
    site.fail_next = ["challenge"] * 5
    with pytest.raises(LegisUnavailable, match="Cloudflare"):
        await make(site).act_html(155899)
    assert len(site.requests) == 2


async def test_rate_limit(site):
    c = make(site, interval=0.2)
    t0 = time.monotonic()
    await c.search(search_form("x"))  # 3 cereri
    assert time.monotonic() - t0 >= 0.4


async def test_list_needs_session_warmup(site):
    import httpx

    async with httpx.AsyncClient(transport=site.transport()) as raw:
        assert (await raw.get("https://www.legis.md/tip/getlist")).status_code == 404
    site.requests.clear()
    items = await make(site).get_list("tip")
    assert len(items) == 110
    assert [r.url.path for r in site.requests] == ["/", "/tip/getlist"]
