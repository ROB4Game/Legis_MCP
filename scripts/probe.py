"""Pasul 0: investigarea legis.md cu un client HTTP simplu (httpx), fără browser.

Rulare (din rădăcina proiectului):
    uv run python scripts/probe.py

Salvează răspunsurile brute în tests/fixtures/ și un rezumat în
tests/fixtures/probe_report.txt. Respectă ~1 cerere/secundă.
"""

from __future__ import annotations

import asyncio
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
FIX = Path(__file__).resolve().parent.parent / "tests" / "fixtures"
SEARCH_PARAMS = [
    ("search_string", "protectia datelor cu caracter personal"),
    ("tip[]", "39351"),
    ("search_type", "1"),
    ("document_status", "0"),
    ("lang", "ro"),
]

report: list[str] = []


def log(msg: str = "") -> None:
    print(msg)
    report.append(msg)


def save(name: str, r: httpx.Response) -> None:
    (FIX / name).write_bytes(r.content)


def describe(label: str, r: httpx.Response) -> None:
    log(f"--- {label}")
    log(f"URL final: {r.url}")
    log(f"Status: {r.status_code}  Content-Type: {r.headers.get('content-type')}  "
        f"Lungime: {len(r.content)}")
    if r.headers.get("cf-mitigated"):
        log(f"ATENȚIE: cf-mitigated={r.headers['cf-mitigated']} (challenge Cloudflare)")
    if r.history:
        log("Redirecturi: " + " -> ".join(f"{h.status_code} {h.url}" for h in r.history))
    sc = r.headers.get_list("set-cookie")
    if sc:
        log("Set-Cookie: " + " | ".join(c.split(";")[0].split("=")[0] for c in sc))


def doc_ids(text: str) -> list[str]:
    return list(dict.fromkeys(re.findall(r"doc_id=(\d+)", text)))


def js_context(js: str, needle: str, width: int = 700) -> list[str]:
    out = []
    for m in re.finditer(re.escape(needle), js):
        s = max(0, m.start() - width)
        out.append(js[s : m.end() + width])
    return out


async def main() -> int:
    FIX.mkdir(parents=True, exist_ok=True)
    async with httpx.AsyncClient(
        headers=HEADERS, timeout=30, follow_redirects=True, http2=False
    ) as c:

        async def get(url: str, **kw) -> httpx.Response:
            r = await c.get(url, **kw)
            await asyncio.sleep(1.1)
            return r

        # 1. Căutarea
        r = await get(f"{BASE}/cautare/getResults", params=SEARCH_PARAMS)
        describe("1. getResults (căutare)", r)
        save("search_getResults.html", r)
        ids = doc_ids(r.text)
        log(f"doc_id-uri în HTML: {len(ids)} -> {ids[:20]}")
        log(f"155899 prezent: {'155899' in ids}")
        log(f"Cookie-uri în client după căutare: {dict(c.cookies)}")

        # 2. JS-ul paginii
        r = await get(f"{BASE}/cautare/justicejs")
        describe("2. justicejs", r)
        save("justicejs.js", r)
        js = r.text
        for needle in ("getAjaxContent", "getTotal", "getval", "changePagination"):
            ctx = js_context(js, needle)
            log(f"'{needle}' apare de {len(ctx)} ori")
            for i, snippet in enumerate(ctx[:3]):
                log(f"  [{needle} #{i}]\n{snippet}\n")

        # 2b. Încercări AJAX fără parametri (aceeași sesiune/cookie-uri).
        # Parametrii exacți se stabilesc după citirea justicejs.js.
        for ep in ("getAjaxContent", "getTotal"):
            r = await get(
                f"{BASE}/cautare/{ep}",
                headers={"X-Requested-With": "XMLHttpRequest",
                         "Referer": f"{BASE}/cautare/getResults"},
            )
            describe(f"2b. {ep} fără parametri (aceeași sesiune)", r)
            save(f"{ep}_noparams.txt", r)
            ids = doc_ids(r.text)
            log(f"doc_id-uri: {len(ids)}; început răspuns: {r.text[:300]!r}")

        # 3. Pagina actului
        r = await get(f"{BASE}/cautare/getResults", params={"doc_id": "155899", "lang": "ro"})
        describe("3. doc_id=155899", r)
        save("act_155899.html", r)
        t = r.text
        log(f"'Articolul 5.' prezent: {'Articolul 5.' in t}")
        log(f"'Principiile prelucr' prezent: {'Principiile prelucr' in t}")
        log(f"'MODIFICAT' prezent: {'MODIFICAT' in t}")
        log(f"'LP160' prezent: {'LP160' in t}")
        log(f"'Monitorul Oficial' prezent: {'Monitorul Oficial' in t}")

        # 4. Pagina principală (lista de emitenți)
        r = await get(f"{BASE}/")
        describe("4. pagina principală", r)
        save("home.html", r)
        m = re.search(r'<select[^>]*name="emitent\[\]"[^>]*>(.*?)</select>', r.text, re.S)
        log(f"<select name=\"emitent[]\"> găsit: {bool(m)}; "
            f"opțiuni: {len(re.findall(r'<option', m.group(1))) if m else 0}")

        # 5. PDF (doar antetul)
        for ep in ("downloadpdf", "downloadpdf_act"):
            r = await get(f"{BASE}/cautare/{ep}/155899")
            describe(f"5. {ep}/155899", r)
            log(f"Începe cu %PDF: {r.content[:4] == b'%PDF'}")

        # 6. Rate limiting: 5 cereri la 1 s
        codes = []
        for _ in range(5):
            r = await get(f"{BASE}/cautare/getResults", params={"doc_id": "155899", "lang": "ro"})
            codes.append(r.status_code)
        log(f"--- 6. 5 cereri succesive la ~1 s: {codes}")

        # 7. UA non-browser
        async with httpx.AsyncClient(timeout=30) as c2:
            r = await c2.get(f"{BASE}/cautare/getResults",
                             params={"doc_id": "155899", "lang": "ro"})
        describe("7. User-Agent implicit httpx", r)

    (FIX / "probe_report.txt").write_text("\n".join(report), encoding="utf-8")
    print(f"\nRaport salvat în {FIX / 'probe_report.txt'}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
