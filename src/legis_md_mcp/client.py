"""Client HTTP pentru legis.md: rate limiting, retry, sesiune nouă pe operație, cache.

Detalii despre flux în NOTES.md:
- căutarea e bazată pe sesiune (cookie ci_session), iar filtrele persistă în sesiune,
  deci fiecare operație folosește un httpx.AsyncClient nou și trimite toate câmpurile;
- limba textului se setează în sesiune prin getResults?doc_id=..&lang=..;
- fără User-Agent de browser, Cloudflare răspunde cu challenge (403).
"""

from __future__ import annotations

import asyncio
import datetime as dt
import json
import logging
import time
from dataclasses import dataclass
from collections.abc import Sequence
from urllib.parse import urlencode

import httpx

from .cache import ACT_TTL, LIST_TTL, SEARCH_TTL, DiskCache
from .parsers import (
    BASE_URL,
    SearchHit,
    is_cloudflare_challenge,
    is_missing_act_page,
    is_no_session_error,
    parse_list,
    parse_search_results,
    parse_total,
)

log = logging.getLogger("legis_md_mcp")

HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/130.0.0.0 Safari/537.36"
    ),
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "ro-RO,ro;q=0.9,en;q=0.8",
}
XHR = {"X-Requested-With": "XMLHttpRequest", "Referer": f"{BASE_URL}/cautare/getResults"}

LIST_NAMES = ("emitent", "tip", "document_status", "search_type", "publication_status")


class LegisError(Exception):
    """Eroare cu mesaj destinat utilizatorului."""


class LegisUnavailable(LegisError):
    pass


class ActNotFound(LegisError):
    pass


@dataclass
class Page:
    """Un răspuns, cu proveniența lui (pentru avertismente despre cache expirat)."""

    text: str
    fetched_at: str  # ISO 8601, UTC
    stale: bool = False  # True: legis.md inaccesibil, servit din cache expirat


def _iso(ts: float) -> str:
    return dt.datetime.fromtimestamp(ts, dt.timezone.utc).isoformat(timespec="seconds")


class RateLimiter:
    """Cel mult o cerere la `interval` secunde, pentru toate operațiile."""

    def __init__(self, interval: float = 1.0):
        self.interval = interval
        self._lock = asyncio.Lock()
        self._last = 0.0

    async def wait(self) -> None:
        async with self._lock:
            now = time.monotonic()
            delay = self._last + self.interval - now
            if delay > 0:
                await asyncio.sleep(delay)
            self._last = time.monotonic()


def search_form(
    search_string: str = "",
    search_type: int = 1,
    document_status: int = 0,
    tips: Sequence[str] = (),
    emitents: Sequence[str] = (),
    nr_doc: str = "",
    datepicker1: str = "",
    lang: str = "ro",
) -> list[tuple[str, str]]:
    """Toți parametrii formularului, inclusiv cei goi (resetează filtrele din sesiune)."""
    params = [
        ("search_string", search_string),
        ("search_type", str(search_type)),
        ("document_status", str(document_status)),
        ("nr_doc", nr_doc),
        ("datepicker1", datepicker1),
        ("publication_status", "0"),
        ("nr", ""),
        ("publish_date", ""),
        ("lang", lang),
    ]
    params += [("tip[]", str(t)) for t in tips]
    params += [("emitent[]", str(e)) for e in emitents]
    return params


def search_url(params: list[tuple[str, str]]) -> str:
    return f"{BASE_URL}/cautare/getResults?{urlencode(params)}"


class LegisClient:
    def __init__(
        self,
        cache: DiskCache | None = None,
        transport: httpx.AsyncBaseTransport | None = None,
        min_interval: float = 1.0,
        timeout: float = 30.0,
        max_retries: int = 3,
        backoff: float = 1.0,
        challenge_retry_delay: float = 5.0,
    ):
        self.cache = cache
        self.transport = transport
        self.limiter = RateLimiter(min_interval)
        self.timeout = timeout
        self.max_retries = max_retries
        self.backoff = backoff
        self.challenge_retry_delay = challenge_retry_delay

    # -- HTTP --------------------------------------------------------------

    def _session(self) -> httpx.AsyncClient:
        return httpx.AsyncClient(
            headers=HEADERS,
            timeout=self.timeout,
            follow_redirects=True,
            transport=self.transport,
        )

    async def _get(self, c: httpx.AsyncClient, url: str, **kw) -> httpx.Response:
        last_err = ""
        challenged = False
        attempt = 0
        while attempt <= self.max_retries:
            await self.limiter.wait()
            try:
                r = await c.get(url, **kw)
            except httpx.HTTPError as e:
                last_err = f"{type(e).__name__}: {e}"
                log.warning("cerere eșuată %s (%s), încercarea %d", url, last_err, attempt + 1)
            else:
                if is_cloudflare_challenge(r.status_code, dict(r.headers), r.text):
                    # observat ocazional după o rafală de cereri și dispărut imediat după:
                    # o singură reîncercare, după o pauză
                    if not challenged:
                        challenged = True
                        log.warning("challenge Cloudflare pentru %s; reîncerc o dată", url)
                        await asyncio.sleep(self.challenge_retry_delay)
                        continue
                    raise LegisUnavailable(
                        "legis.md inaccesibil: Cloudflare a cerut verificare (challenge) pentru această conexiune"
                    )
                if r.status_code == 429 or r.status_code >= 500:
                    last_err = f"HTTP {r.status_code}"
                    log.warning("%s pentru %s, încercarea %d", last_err, url, attempt + 1)
                    if attempt < self.max_retries:
                        ra = r.headers.get("retry-after", "")
                        wait = float(ra) if ra.isdigit() else self.backoff * 2**attempt
                        await asyncio.sleep(min(wait, 60))
                    attempt += 1
                    continue
                if r.status_code >= 400:
                    raise LegisUnavailable(f"legis.md inaccesibil: HTTP {r.status_code} pentru {url}")
                return r
            if attempt < self.max_retries:
                await asyncio.sleep(self.backoff * 2**attempt)
            attempt += 1
        raise LegisUnavailable(f"legis.md inaccesibil: {last_err} ({url})")

    # -- operații ----------------------------------------------------------

    async def search(
        self, params: list[tuple[str, str]], lang: str = "ro"
    ) -> tuple[list[SearchHit], int | None]:
        key = "search:" + urlencode(params)
        cached = self.cache.get(key, SEARCH_TTL) if self.cache else None
        if cached is not None:
            data = json.loads(cached)
            return parse_search_results(data["html"], lang), data["total"]
        async with self._session() as c:
            await self._get(c, f"{BASE_URL}/cautare/getResults", params=params)
            r = await self._get(c, f"{BASE_URL}/cautare/getAjaxContent", headers=XHR)
            if is_no_session_error(r.text):
                raise LegisUnavailable("legis.md a răspuns cu o eroare de sesiune la căutare")
            t = await self._get(c, f"{BASE_URL}/cautare/getTotal", headers=XHR)
        total = parse_total(t.text)
        if self.cache:
            self.cache.set(key, json.dumps({"html": r.text, "total": total}))
        return parse_search_results(r.text, lang), total

    async def act_html(self, doc_id: int, lang: str = "ro") -> str:
        return (await self.act_page(doc_id, lang)).text

    async def act_page(self, doc_id: int, lang: str = "ro") -> Page:
        key = f"act:{lang}:{doc_id}"
        if self.cache:
            got = self.cache.get_with_time(key, ACT_TTL)
            if got is not None:
                return Page(got[0], _iso(got[1]))
        try:
            async with self._session() as c:
                if lang != "ro":
                    # limba se reține în sesiune
                    await self._get(c, f"{BASE_URL}/cautare/getResults", params={"doc_id": doc_id, "lang": lang})
                r = await self._get(c, f"{BASE_URL}/cautare/showdetails/{doc_id}", headers=XHR)
        except LegisUnavailable:
            old = self.cache.get_with_time(key, None) if self.cache else None
            if old is None:
                raise
            log.warning("legis.md inaccesibil; servesc %s din cache expirat", key)
            return Page(old[0], _iso(old[1]), stale=True)
        if r.history or is_missing_act_page(r.text):
            raise ActNotFound(f"act negăsit: doc_id {doc_id} nu există pe legis.md")
        if self.cache:
            self.cache.set(key, r.text)
        return Page(r.text, _iso(time.time()))

    async def pdf(self, doc_id: int, kind: str = "text") -> bytes:
        """PDF-ul oficial: kind="text" (/cautare/downloadpdf) sau "fisa" (/cautare/downloadpdf_act).

        legis.md pune câțiva octeți înaintea antetului %PDF (46 la verificarea din pasul 0);
        se elimină, iar un răspuns fără %PDF e tratat ca eroare.
        """
        ep = {"text": "downloadpdf", "fisa": "downloadpdf_act"}[kind]
        url = f"{BASE_URL}/cautare/{ep}/{doc_id}"
        async with self._session() as c:
            r = await self._get(c, url)
        i = r.content.find(b"%PDF")
        if i < 0 or i > 4096:
            raise LegisUnavailable(f"legis.md nu a întors un PDF valid pentru {url}")
        if i:
            log.info("PDF %s: eliminat %d octeți înaintea antetului %%PDF", url, i)
        return r.content[i:]

    async def get_list(self, name: str, lang: str = "ro") -> list[dict]:
        if name not in LIST_NAMES:
            raise ValueError(name)
        key = f"list:{name}"
        text = self.cache.get(key, LIST_TTL) if self.cache else None
        if text is None:
            try:
                async with self._session() as c:
                    # fără cookie de sesiune, /<name>/getlist răspunde 404 (verificat de pe
                    # conexiunea utilizatorului); o cerere la pagina principală setează sesiunea
                    await self._get(c, f"{BASE_URL}/")
                    r = await self._get(c, f"{BASE_URL}/{name}/getlist", headers=XHR)
            except LegisUnavailable:
                old = self.cache.get_with_time(key, None) if self.cache else None
                if old is None:
                    raise
                log.warning("legis.md inaccesibil; lista %s din cache expirat", name)
                return parse_list(old[0], lang)
            text = r.text
            try:
                parse_list(text)
            except ValueError as e:
                raise LegisUnavailable(f"legis.md a întors o listă invalidă pentru {name}") from e
            if self.cache:
                self.cache.set(key, text)
        return parse_list(text, lang)
