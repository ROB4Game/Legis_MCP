"""Simulare locală a legis.md peste fixture-uri, pentru httpx.MockTransport.

Reproduce comportamentul observat la pasul 0:
- getResults setează cookie-ul ci_session și salvează căutarea în sesiune;
- getAjaxContent/getTotal fără sesiune → eroarea PHP;
- limba se reține în sesiune (getResults?doc_id=..&lang=ru);
- showdetails/<id inexistent> → redirect la /index.php;
- /<name>/getlist fără cookie de sesiune → 404.
"""

from __future__ import annotations

import itertools
from pathlib import Path
from urllib.parse import parse_qs

import httpx

FIX = Path(__file__).parent / "fixtures"


def _read(name: str) -> bytes:
    return (FIX / name).read_bytes()


ACTS = {
    ("ro", "155899"): "showdetails_155899.html",
    ("ru", "155899"): "showdetails_155899_ru.html",
    ("ro", "26030"): "showdetails_26030.html",
    ("ro", "157379"): "showdetails_cod218.html",
    ("ro", "144681"): "showdetails_144681.html",
    ("ro", "154803"): "showdetails_154803.html",
    ("ro", "151576"): "showdetails_hg717.html",
    ("ro", "152473"): "showdetails_hg_152473.html",
    ("ro", "154927"): "showdetails_hg_154927.html",
}


class FakeSite:
    def __init__(self, search_fixture: str = "getAjaxContent_noparams.txt"):
        self.sessions: dict[str, dict] = {}
        self._ids = itertools.count(1)
        self.requests: list[httpx.Request] = []
        self.search_fixture = search_fixture
        self.fail_next: list[int | str] = []  # statusuri sau "error" / "challenge" de servit întâi

    def transport(self) -> httpx.MockTransport:
        return httpx.MockTransport(self.handle)

    def _session(self, request: httpx.Request) -> tuple[str | None, dict | None]:
        cookie = request.headers.get("cookie", "")
        for part in cookie.split(";"):
            k, _, v = part.strip().partition("=")
            if k == "ci_session" and v in self.sessions:
                return v, self.sessions[v]
        return None, None

    def handle(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        if self.fail_next:
            f = self.fail_next.pop(0)
            if f == "error":
                raise httpx.ConnectError("conexiune refuzată", request=request)
            if f == "challenge":
                return httpx.Response(
                    403, headers={"cf-mitigated": "challenge"}, content=_read("cloudflare_challenge.html")
                )
            return httpx.Response(int(f), headers={"retry-after": "0"}, content=b"err")

        path = request.url.path
        q = parse_qs(request.url.query.decode(), keep_blank_values=True)
        sid, sess = self._session(request)
        had_session = sess is not None
        headers = {}
        if sess is None:
            sid = f"s{next(self._ids)}"
            sess = self.sessions[sid] = {"lang": "ro", "search": {}}
            headers["set-cookie"] = f"ci_session={sid}; Path=/"

        if path == "/cautare/getResults":
            if "lang" in q:
                sess["lang"] = q["lang"][0]
            if "doc_id" not in q:
                # filtrele se combină cu cele vechi (persistență observată la pasul 0)
                sess["search"].update(q)
                sess["search"]["_set"] = True
            return httpx.Response(200, headers=headers, content=_read("search_getResults.html"))
        if path == "/cautare/getAjaxContent":
            if not sess["search"].get("_set"):
                return httpx.Response(200, headers=headers, content=_read("getAjaxContent_nosession.html"))
            return httpx.Response(200, headers=headers, content=_read(self.search_fixture))
        if path == "/cautare/getTotal":
            if not sess["search"].get("_set"):
                return httpx.Response(200, headers=headers, content=b"0")
            import re as _re

            n = len(set(_re.findall(rb"doc_id=(\d+)", _read(self.search_fixture))))
            return httpx.Response(200, headers=headers, content=str(n).encode())
        if path.startswith("/cautare/downloadpdf"):
            # ca pe site: 46 de octeți înaintea antetului %PDF (pasul 0, runda 2)
            junk = b"q 10.500 0 0 12.000 0 0 cm BT /F1 1 Tf ET Q\n"[:46].ljust(46, b" ")
            kind = b"fisa" if "downloadpdf_act" in path else b"text"
            body = b"%PDF-1.4\n% fake " + kind + b"\n1 0 obj<<>>endobj\ntrailer<<>>\n%%EOF\n"
            return httpx.Response(200, headers={**headers, "content-type": "application/pdf"}, content=junk + body)
        if path.startswith("/cautare/showdetails/"):
            doc_id = path.rsplit("/", 1)[1]
            name = ACTS.get((sess["lang"], doc_id))
            if name is None:
                return httpx.Response(302, headers={**headers, "location": "https://www.legis.md/index.php"})
            return httpx.Response(200, headers=headers, content=_read(name))
        if path == "/index.php":
            return httpx.Response(200, headers=headers, content=_read("showdetails_missing.html"))
        if path == "/":
            return httpx.Response(200, headers=headers, content=_read("home.html"))
        if path.endswith("/getlist"):
            if not had_session:
                # comportament real: 404 nginx fără cookie de sesiune
                return httpx.Response(404, headers=headers, content=b"<html>404 Not Found</html>")
            name = path.strip("/").split("/")[0]
            return httpx.Response(200, headers=headers, content=_read(f"getlist_{name}.json"))
        return httpx.Response(404, headers=headers, content=b"not found")
