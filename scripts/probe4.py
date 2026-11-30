"""Runda 4: versiunile actelor, găsirea unui act după cod, structura unei hotărâri de Guvern.

Rulare:  uv run python scripts/probe4.py
Rezultate: tests/fixtures/probe4_report.txt + fixture-uri. ~1 cerere/secundă.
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


def log(msg: str = "") -> None:
    print(msg)
    report.append(msg)


def form(**kw) -> list[tuple[str, str]]:
    d = {"search_string": "", "search_type": "1", "document_status": "0", "nr_doc": "",
         "datepicker1": "", "publication_status": "0", "nr": "", "publish_date": "", "lang": "ro"}
    tips = kw.pop("tips", [])
    d.update(kw)
    return list(d.items()) + [("tip[]", t) for t in tips]


def fisa_summary(t: str) -> str:
    rows = re.findall(r"<td width=\"70%\">(.*?)</td>", t, re.S)
    rows = [re.sub(r"<[^>]+>", " ", r) for r in rows]
    rows = [re.sub(r"\s+", " ", r).strip()[:120] for r in rows]
    return " | ".join(rows[:10])


def versions(t: str) -> list:
    return re.findall(r'<li class="([^"]*)" id="year(\d+)">\s*<a href="#" onclick="showDetails\(null, \'(\d+)\'\)">', t)


async def main() -> int:
    async def get(c, url, **kw):
        r = await c.get(url, **kw)
        await asyncio.sleep(1.1)
        return r

    kw = dict(headers=HEADERS, timeout=30, follow_redirects=True)

    # 1. Versiuni
    for doc_id, save in (("144681", True), ("154803", True), ("146254", False), ("26028", False)):
        async with httpx.AsyncClient(**kw) as c:
            r = await get(c, f"{BASE}/cautare/showdetails/{doc_id}", headers=XHR)
        t = r.text
        if save:
            (FIX / f"showdetails_{doc_id}.html").write_bytes(r.content)
        red = re.findall(r'color:#EE0000;">(?:<[^>]+>)*([^<]{3,200})', t)[:3]
        log(f"--- 1. showdetails/{doc_id}: {r.status_code}, {len(r.content)} B")
        log(f"  versiuni (class, an, doc_id): {versions(t)[:8]}")
        log(f"  fișa: {fisa_summary(t)}")
        log(f"  primele linii roșii: {red}")
        log(f"  'Articolul 5.' {t.count('Articolul 5.')}, 'Articolul 16<sup>1</sup>' {t.count('Articolul 16<sup>1</sup>')}")

    # 2. Găsirea unui act după cod (fără tip, cu număr și dată)
    cases = [
        ("2a LP160 din 30.07.26", dict(nr_doc="160", datepicker1="30.07.2026"), "search_nr160_date.html"),
        ("2b nr 195 fără dată, fără tip", dict(nr_doc="195"), "search_nr195_notype.html"),
        ("2c LP255 din 29.10.26", dict(nr_doc="255", datepicker1="29.10.2026"), None),
        ("2d LP133 din 08.07.11", dict(nr_doc="133", datepicker1="08.07.2011"), None),
        ("2e HG717 din 12.11.2025", dict(nr_doc="717", datepicker1="12.11.2025"), None),
        ("2f Constituția (tip 39367)", dict(tips=["39367"]), "search_constitutia.html"),
    ]
    for label, params, save in cases:
        async with httpx.AsyncClient(**kw) as c:
            await get(c, f"{BASE}/cautare/getResults", params=form(**params))
            r = await get(c, f"{BASE}/cautare/getAjaxContent", headers=XHR)
            tot = (await get(c, f"{BASE}/cautare/getTotal", headers=XHR)).text.strip()
        rows = re.findall(r"<td>\(([^)]*)\)<br/>([\d-]+).*?doc_id=(\d+)", r.text, re.S)
        log(f"--- {label}: total {tot!r}, primele: {rows[:6]}")
        if save:
            (FIX / save).write_bytes(r.content)

    # 3. Hotărâre de Guvern (puncte în loc de articole)
    async with httpx.AsyncClient(**kw) as c:
        r = await get(c, f"{BASE}/cautare/showdetails/151576", headers=XHR)
    (FIX / "showdetails_hg717.html").write_bytes(r.content)
    t = r.text
    plain = re.sub(r"<[^>]+>", "", t)
    n_points = len(re.findall(r"(?m)^\s*\d+\.\s", plain))
    log(f"--- 3. showdetails/151576 (HG717/2025): {r.status_code}, {len(r.content)} B, "
        f"'Articolul' {t.count('Articolul')}, linii '1.' la început: {n_points}")
    log(f"  fișa: {fisa_summary(t)}")

    (FIX / "probe4_report.txt").write_text("\n".join(report), encoding="utf-8")
    print(f"\nRaport salvat în {FIX / 'probe4_report.txt'}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
