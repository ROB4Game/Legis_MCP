"""Pasul 0, runda 3: persistența filtrelor în sesiune, articole N^1, emitent, lang=ru.

Rulare:  uv run python scripts/probe3.py   (sau: python scripts/probe3.py)
Rezultate: tests/fixtures/probe3_report.txt + fixture-uri. ~1 cerere/secundă.
"""

from __future__ import annotations

import asyncio
import re
import sys
from pathlib import Path

import httpx

BASE = "https://www.legis.md"
HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/130.0.0.0 Safari/537.36"
    ),
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "ro-RO,ro;q=0.9,en;q=0.8",
}
XHR = {"X-Requested-With": "XMLHttpRequest", "Referer": f"{BASE}/cautare/getResults"}
FIX = Path(__file__).resolve().parent.parent / "tests" / "fixtures"
report: list[str] = []

# toate câmpurile formularului, goale
FULL = {
    "search_string": "", "search_type": "1", "document_status": "0", "nr_doc": "",
    "datepicker1": "", "publication_status": "0", "nr": "", "publish_date": "",
    "lang": "ro",
}


def log(msg: str = "") -> None:
    print(msg)
    report.append(msg)


def ids_in(text: str) -> list[str]:
    return list(dict.fromkeys(re.findall(r"doc_id=(\d+)", text)))


def form(extra: dict, tips=(), emitents=()) -> list[tuple[str, str]]:
    d = dict(FULL)
    d.update(extra)
    p = list(d.items())
    p += [("tip[]", t) for t in tips]
    p += [("emitent[]", e) for e in emitents]
    return p


async def main() -> int:
    async def get(c, url, **kw):
        r = await c.get(url, **kw)
        await asyncio.sleep(1.1)
        return r

    async def search(c, params, label, save=None):
        r0 = await get(c, f"{BASE}/cautare/getResults", params=params)
        r = await get(c, f"{BASE}/cautare/getAjaxContent", headers=XHR)
        tot = (await get(c, f"{BASE}/cautare/getTotal", headers=XHR)).text.strip()
        ids = ids_in(r.text)
        log(f"--- {label}: getResults {r0.status_code}, getAjaxContent {r.status_code}, "
            f"doc_id-uri {len(ids)}, total {tot!r}, primele {ids[:5]}")
        if save:
            (FIX / save).write_bytes(r.content)
        return ids, r.text

    kw = dict(headers=HEADERS, timeout=30, follow_redirects=True)

    # 1. Persistență: aceeași sesiune, al doilea getResults fără datepicker1
    async with httpx.AsyncClient(**kw) as c:
        await search(c, [("search_string", ""), ("datepicker1", "25.07.2024"),
                         ("tip[]", "39351"), ("search_type", "1"),
                         ("document_status", "0"), ("lang", "ro")],
                     "1a. sesiune A: datepicker1=25.07.2024")
        await search(c, [("search_string", "protectia datelor"), ("tip[]", "39351"),
                         ("search_type", "1"), ("document_status", "0"), ("lang", "ro")],
                     "1b. sesiune A: 'protectia datelor' fără datepicker1 (persistă data?)")
        await search(c, form({"search_string": "protectia datelor"}, tips=["39351"]),
                     "1c. sesiune A: același, cu TOATE câmpurile trimise goale")

    # 2. Aceleași căutări din clienți noi
    for label, extra in {
        "2a. client nou: 'protectia datelor' lege, status=0": {"search_string": "protectia datelor"},
        "2b. client nou: 'protectia datelor' lege, status=4 (abrogat)": {
            "search_string": "protectia datelor", "document_status": "4"},
        "2c. client nou: 'protectia datelor' lege, status=2 (modificat)": {
            "search_string": "protectia datelor", "document_status": "2"},
        "2d. client nou: 'operator' lege, search_type=2 (în text)": {
            "search_string": "operator", "search_type": "2"},
    }.items():
        async with httpx.AsyncClient(**kw) as c:
            await search(c, form(extra, tips=["39351"]), label)

    async with httpx.AsyncClient(**kw) as c:
        # 3. Codul contravențional 218/2008 (articole cu exponent, ex. 74^1)
        ids, html = await search(c, form({"nr_doc": "218"}, tips=["39350"]),
                                 "3a. cod nr_doc=218", save="getAjaxContent_cod218.html")
        m = re.search(r"\(([^)]*218/2008)\)[\s\S]*?doc_id=(\d+)", html)
        cid = m.group(2) if m else (ids[0] if ids else None)
        log(f"  doc_id Codul contravențional: {cid}")
        if cid:
            r = await get(c, f"{BASE}/cautare/showdetails/{cid}", headers=XHR)
            (FIX / "showdetails_cod218.html").write_bytes(r.content)
            t = r.text
            heads = re.findall(r"Articolul\s*(?:<[^>]+>|\s|&nbsp;)*\d+(?:<[^>]+>|\s|&nbsp;)*"
                               r"<sup>[^<]*</sup>", t)
            log(f"--- 3b. showdetails/{cid}: {r.status_code}, {len(r.content)} B, "
                f"<sup>: {t.count('<sup>')}, antete articol cu <sup>: {len(heads)}")
            for h in heads[:5]:
                log(f"  {h!r}")
            for s in ("Articolul 74", "^1"):
                log(f"  '{s}' de {t.count(s)} ori")

        # 4. Filtru emitent: PARLAMENTUL
        import json
        em = json.loads((FIX / "getlist_emitent.json").read_text(encoding="utf-8"))["results"]
        parl = [e["id"] for e in em if e["name_ro"].strip().upper() == "PARLAMENTUL"]
        log(f"--- 4. id PARLAMENTUL: {parl}")
        if parl:
            await search(c, form({"search_string": "protectia datelor"}, tips=["39351"],
                                 emitents=parl[:1]),
                         "4a. 'protectia datelor' lege emitent=PARLAMENTUL")
            gov = [e["id"] for e in em if e["name_ro"].strip().upper() == "GUVERNUL"]
            if gov:
                await search(c, form({"search_string": "protectia datelor"}, tips=["39351"],
                                     emitents=gov[:1]),
                             f"4b. același cu emitent=GUVERNUL {gov[:1]} (așteptat 0)")

    # 5. lang=ru prin sesiune
    async with httpx.AsyncClient(**kw) as c:
        r = await get(c, f"{BASE}/cautare/getResults", params={"doc_id": "155899", "lang": "ru"})
        log(f"--- 5a. getResults doc_id=155899&lang=ru: {r.status_code}")
        r = await get(c, f"{BASE}/cautare/showdetails/155899", headers=XHR)
        log(f"--- 5b. showdetails după lang=ru: {r.status_code}, {len(r.content)} B, "
            f"'Статья' {r.text.count('Статья')}, 'Articolul' {r.text.count('Articolul')}")
        r = await get(c, f"{BASE}/languages/index/ru")
        log(f"--- 5c. /languages/index/ru: {r.status_code} -> {r.url}")
        r = await get(c, f"{BASE}/cautare/showdetails/155899", headers=XHR)
        log(f"--- 5d. showdetails după /languages/index/ru: {len(r.content)} B, "
            f"'Статья' {r.text.count('Статья')}, 'Articolul' {r.text.count('Articolul')}")
        if r.text.count("Статья"):
            (FIX / "showdetails_155899_ru.html").write_bytes(r.content)
        await search(c, form({"search_string": "защите персональных данных", "lang": "ru"},
                             tips=["39351"]), "5e. căutare în rusă, lang=ru")

    (FIX / "probe3_report.txt").write_text("\n".join(report), encoding="utf-8")
    print(f"\nRaport salvat în {FIX / 'probe3_report.txt'}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
