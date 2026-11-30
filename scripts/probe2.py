"""Pasul 0, runda 2: endpoint-urile descoperite în justicejs.js.

Rulare (din rădăcina proiectului):
    uv run python scripts/probe2.py
sau, fără uv:
    python scripts/probe2.py

Salvează răspunsurile brute în tests/fixtures/ și rezumatul în
tests/fixtures/probe2_report.txt. ~1 cerere/secundă.
"""

from __future__ import annotations

import asyncio
import json
import re
import sys
from pathlib import Path

import httpx

BASE = "https://www.legis.md"
UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/130.0.0.0 Safari/537.36"
)
HEADERS = {
    "User-Agent": UA,
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "ro-RO,ro;q=0.9,en;q=0.8",
}
XHR = {"X-Requested-With": "XMLHttpRequest", "Referer": f"{BASE}/cautare/getResults"}
FIX = Path(__file__).resolve().parent.parent / "tests" / "fixtures"

report: list[str] = []


def log(msg: str = "") -> None:
    print(msg)
    report.append(msg)


def describe(label: str, r: httpx.Response) -> None:
    log(f"--- {label}")
    log(f"URL: {r.url}")
    log(f"Status: {r.status_code}  Content-Type: {r.headers.get('content-type')}  "
        f"Lungime: {len(r.content)}")
    if r.headers.get("cf-mitigated"):
        log(f"ATENȚIE: cf-mitigated={r.headers['cf-mitigated']}")


def doc_ids(text: str) -> list[str]:
    return list(dict.fromkeys(re.findall(r"doc_id=(\d+)", text)))


async def main() -> int:
    FIX.mkdir(parents=True, exist_ok=True)
    async with httpx.AsyncClient(headers=HEADERS, timeout=30, follow_redirects=True) as c:

        async def get(url: str, **kw) -> httpx.Response:
            r = await c.get(url, **kw)
            await asyncio.sleep(1.1)
            return r

        # A. Textul actului
        r = await get(f"{BASE}/cautare/showdetails/155899", headers=XHR)
        describe("A. showdetails/155899", r)
        (FIX / "showdetails_155899.html").write_bytes(r.content)
        t = r.text
        for s in ("Articolul 5.", "Principiile prelucr", "Articolul 1.", "MODIFICAT",
                  "LP160", "Monitorul Oficial", "Publicat", "^1"):
            log(f"  '{s}' prezent: {s in t} (de {t.count(s)} ori)")

        # A2. Act abrogat (LP17/2007, doc_id 26030 din rezultatele rundei 1)
        r = await get(f"{BASE}/cautare/showdetails/26030", headers=XHR)
        describe("A2. showdetails/26030 (LP17/2007, marcat Abrogat)", r)
        (FIX / "showdetails_26030.html").write_bytes(r.content)
        log(f"  'ABROGAT' prezent: {'ABROGAT' in r.text}")

        # A3. doc_id inexistent
        r = await get(f"{BASE}/cautare/showdetails/999999999", headers=XHR)
        describe("A3. showdetails/999999999 (inexistent)", r)
        (FIX / "showdetails_missing.html").write_bytes(r.content)
        log(f"  început: {r.text[:300]!r}")

        # A4. versiunea rusă
        r = await get(f"{BASE}/cautare/showdetails/155899", params={"lang": "ru"},
                      headers=XHR)
        describe("A4. showdetails/155899?lang=ru", r)
        log(f"  'Статья' prezent: {'Статья' in r.text}; 'Articolul' prezent: "
            f"{'Articolul' in r.text}")

        # B. Listele JSON
        for name in ("emitent", "tip", "document_status", "search_type",
                     "publication_status"):
            r = await get(f"{BASE}/{name}/getlist", headers=XHR)
            describe(f"B. {name}/getlist", r)
            (FIX / f"getlist_{name}.json").write_bytes(r.content)
            try:
                data = r.json()
                res = data.get("results", [])
                log(f"  chei top: {list(data)}; nr. elemente: {len(res)}; "
                    f"primul: {json.dumps(res[0], ensure_ascii=False) if res else None}")
            except Exception as e:  # noqa: BLE001
                log(f"  nu e JSON: {e}; început: {r.text[:200]!r}")

        # C. Căutare mare: getAjaxContent returnează tot sau paginat?
        r = await get(f"{BASE}/cautare/getResults",
                      params=[("search_string", "impozit"), ("search_type", "1"),
                              ("document_status", "0"), ("lang", "ro")])
        describe("C1. getResults impozit", r)
        r = await get(f"{BASE}/cautare/getAjaxContent", headers=XHR)
        describe("C2. getAjaxContent după căutarea 'impozit'", r)
        (FIX / "getAjaxContent_impozit.html").write_bytes(r.content)
        log(f"  doc_id-uri: {len(doc_ids(r.text))}; <tr>: {r.text.count('<tr')}")
        r = await get(f"{BASE}/cautare/getTotal", headers=XHR)
        describe("C3. getTotal", r)
        log(f"  total: {r.text.strip()!r}")

        # C4. Parametrii trimiși de JS (filter_title/filtru goale)
        params = {"filter_title": "", "filtru": ""}
        params.update({f"f{i}": "" for i in range(21)})
        params.update({"mi": "", "ag": "", "al": ""})
        r = await get(f"{BASE}/cautare/getAjaxContent", params=params, headers=XHR)
        describe("C4. getAjaxContent cu parametrii JS goi", r)
        log(f"  doc_id-uri: {len(doc_ids(r.text))}")

        # D. Filtre: număr, dată, status, emitent, căutare în text
        cases = {
            "D1 nr_doc=195 tip=lege": [("search_string", ""), ("nr_doc", "195"),
                                       ("tip[]", "39351"), ("search_type", "1"),
                                       ("document_status", "0"), ("lang", "ro")],
            "D2 datepicker1=25.07.2024 tip=lege": [("search_string", ""),
                                                   ("datepicker1", "25.07.2024"),
                                                   ("tip[]", "39351"), ("search_type", "1"),
                                                   ("document_status", "0"), ("lang", "ro")],
            "D3 status=4 abrogat": [("search_string", "protectia datelor"),
                                    ("tip[]", "39351"), ("search_type", "1"),
                                    ("document_status", "4"), ("lang", "ro")],
            "D4 in text (search_type=2)": [("search_string", "operator de date"),
                                           ("tip[]", "39351"), ("search_type", "2"),
                                           ("document_status", "0"), ("lang", "ro")],
            "D5 fara diacritice vs cu": [("search_string", "protecția datelor"),
                                         ("tip[]", "39351"), ("search_type", "1"),
                                         ("document_status", "0"), ("lang", "ro")],
        }
        for label, p in cases.items():
            await get(f"{BASE}/cautare/getResults", params=p)
            r = await get(f"{BASE}/cautare/getAjaxContent", headers=XHR)
            ids = doc_ids(r.text)
            tot = (await get(f"{BASE}/cautare/getTotal", headers=XHR)).text.strip()
            log(f"--- {label}: status {r.status_code}, doc_id-uri {len(ids)}, "
                f"total {tot!r}, 155899 prezent: {'155899' in ids}")
            if label.startswith("D1"):
                (FIX / "getAjaxContent_nr195.html").write_bytes(r.content)

    # E. Sesiune: getAjaxContent dintr-un client nou, fără getResults înainte
    async with httpx.AsyncClient(headers=HEADERS, timeout=30) as c2:
        r = await c2.get(f"{BASE}/cautare/getAjaxContent", headers=XHR)
        describe("E. getAjaxContent cu client nou (fără sesiune)", r)
        (FIX / "getAjaxContent_nosession.html").write_bytes(r.content)
        log(f"  doc_id-uri: {len(doc_ids(r.text))}; început: {r.text[:200]!r}")
        await asyncio.sleep(1.1)

        # F. PDF: primii octeți
        for ep in ("downloadpdf", "downloadpdf_act"):
            r = await c2.get(f"{BASE}/cautare/{ep}/155899")
            describe(f"F. {ep}/155899", r)
            log(f"  primii 16 octeți: {r.content[:16]!r}; "
                f"Content-Disposition: {r.headers.get('content-disposition')}; "
                f"'%PDF' la poziția: {r.content.find(b'%PDF')}")
            await asyncio.sleep(1.1)

    (FIX / "probe2_report.txt").write_text("\n".join(report), encoding="utf-8")
    print(f"\nRaport salvat în {FIX / 'probe2_report.txt'}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
