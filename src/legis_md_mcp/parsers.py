"""Parsere pure (fără rețea) pentru răspunsurile legis.md.

Formatele sunt documentate în NOTES.md și acoperite de fixture-urile din tests/fixtures/.
"""

from __future__ import annotations

import bisect
import html as htmllib
import json
import re
import unicodedata
from dataclasses import dataclass, field

from selectolax.lexbor import LexborHTMLParser

BASE_URL = "https://www.legis.md"


def act_url(doc_id: int | str, lang: str = "ro") -> str:
    return f"{BASE_URL}/cautare/getResults?doc_id={doc_id}&lang={lang}"


def pdf_url(doc_id: int | str) -> str:
    return f"{BASE_URL}/cautare/downloadpdf/{doc_id}"


# ---------------------------------------------------------------------------
# Normalizare
# ---------------------------------------------------------------------------

_WS = re.compile(r"[ \t\n\r\f\v\u00a0\u2000-\u200b\u202f\u205f\u3000]+")


def clean_line(s: str) -> str:
    """Spații multiple (inclusiv &nbsp;) → un spațiu; fără spații la capete."""
    return _WS.sub(" ", s).strip()


def fold_char(c: str) -> str:
    """Un caracter → un caracter: minuscule, fără diacritice (ș→s, ă→a, ţ→t...)."""
    low = c.lower()
    if len(low) != 1:
        low = c
    d = unicodedata.normalize("NFD", low)[0]
    return d


def fold(s: str) -> str:
    """Pliere 1:1 (aceeași lungime ca intrarea), ca pozițiile să rămână valide."""
    return "".join(fold_char(c) for c in s)


def iso_date(s: str) -> str | None:
    """'25-07-2024' sau '25.07.2024' → '2024-07-25'; altfel None."""
    m = re.search(r"(\d{1,2})[.\-/](\d{1,2})[.\-/](\d{4})", s or "")
    if not m:
        return None
    d, mth, y = m.groups()
    return f"{y}-{int(mth):02d}-{int(d):02d}"


# ---------------------------------------------------------------------------
# Detectare erori
# ---------------------------------------------------------------------------


def is_cloudflare_challenge(status: int, headers: dict | None, text: str) -> bool:
    h = {k.lower(): v for k, v in (headers or {}).items()}
    if h.get("cf-mitigated", "").lower() == "challenge":
        return True
    return status in (403, 503) and "<title>Just a moment...</title>" in text[:3000]


# ---------------------------------------------------------------------------
# Rezultatele căutării (getAjaxContent)
# ---------------------------------------------------------------------------


@dataclass
class SearchHit:
    doc_id: int
    code: str
    date: str | None
    title: str
    status: str | None  # "MODIFICAT", "ABROGAT" sau None
    url: str

    def to_dict(self) -> dict:
        return {
            "doc_id": self.doc_id,
            "code": self.code,
            "date": self.date,
            "title": self.title,
            "status": self.status,
            "url": self.url,
        }


def parse_search_results(html: str, lang: str = "ro") -> list[SearchHit]:
    tree = LexborHTMLParser(html)
    hits: list[SearchHit] = []
    seen: set[int] = set()
    for tr in tree.css("tr"):
        tds = tr.css("td")
        if len(tds) < 2:
            continue
        a = tds[1].css_first("a")
        if a is None:
            continue
        m = re.search(r"doc_id=(\d+)", a.attributes.get("href") or "")
        if not m:
            continue
        doc_id = int(m.group(1))
        if doc_id in seen:
            continue
        seen.add(doc_id)
        first = tds[0]
        font = first.css_first("font")
        status = clean_line(font.text()).upper() if font is not None else None
        first_text = first.text(separator=" ")
        cm = re.search(r"\(([^)]*)\)", first_text)
        hits.append(
            SearchHit(
                doc_id=doc_id,
                code=clean_line(cm.group(1)) if cm else "",
                date=iso_date(first_text),
                title=clean_line(a.text(separator=" ")),
                status=status or None,
                url=act_url(doc_id, lang),
            )
        )
    return hits


def parse_total(text: str) -> int | None:
    m = re.fullmatch(r"\s*(\d+)\s*", text or "")
    return int(m.group(1)) if m else None


def is_no_session_error(html: str) -> bool:
    return "A PHP Error was encountered" in html and "search_type" in html


# ---------------------------------------------------------------------------
# Listele JSON (emitent, tip, ...)
# ---------------------------------------------------------------------------


def parse_list(text: str, lang: str = "ro") -> list[dict]:
    data = json.loads(text)
    out = []
    for item in data.get("results", []):
        name = item.get(f"name_{lang}") or item.get("name_ro") or ""
        out.append({"id": str(item["id"]), "name": clean_line(name)})
    return out


# ---------------------------------------------------------------------------
# Actul (showdetails)
# ---------------------------------------------------------------------------

# Rândurile fișei apar mereu în această ordine (verificat ro și ru).
_FISA_KEYS = [
    "full_title",
    "previous_title",
    "type",
    "adoption_date",
    "publication_date",
    "publication",
    "in_force_date",
    "amendments",
    "repeal_date",
    "issuer",
]

_BLOCK_END = re.compile(r"</(?:p|div|h[1-6]|tr|li|table|ul|ol|blockquote)\s*>", re.I)
_BR = re.compile(r"<br\s*/?>", re.I)
_SUP = re.compile(r"<sup[^>]*>(.*?)</sup>", re.I | re.S)
_TAG = re.compile(r"<[^>]+>")
_DROP = re.compile(r"<(script|style)[^>]*>.*?</\1>", re.I | re.S)


def html_to_lines(fragment: str) -> list[str]:
    """HTML → linii de text: un bloc (p, div, h4, tr...) sau <br> = o linie.

    <sup>1</sup> devine ^1. Entitățile sunt decodate, spațiile normalizate,
    liniile goale eliminate.
    """
    s = _DROP.sub("", fragment)

    def sup(m: re.Match) -> str:
        inner = clean_line(htmllib.unescape(_TAG.sub("", m.group(1))))
        return f"^{inner}" if inner else ""

    s = _SUP.sub(sup, s)
    s = _BR.sub("\n", s)
    s = _BLOCK_END.sub("\n", s)
    s = re.sub(r"</td\s*>", " ", s, flags=re.I)
    s = _TAG.sub("", s)
    s = htmllib.unescape(s)
    lines = (clean_line(x) for x in s.split("\n"))
    return [x for x in lines if x]


@dataclass
class Article:
    number: str  # "5", "5^1", "I"
    heading: str  # prima linie, ex. "Articolul 5. Principiile prelucrării"
    start: int  # poziție în Act.text
    end: int


@dataclass
class Act:
    doc_id: int
    lang: str
    issuer: str | None
    type: str | None
    number: str | None
    date: str | None
    title: str | None
    publication: str | None
    publication_date: str | None
    in_force_date: str | None
    repeal_date: str | None
    amendments: list[str]
    status: str  # "ABROGAT" | "MODIFICAT" | "NEMODIFICAT"
    text: str
    articles: list[Article] = field(default_factory=list)
    versions: list[dict] = field(default_factory=list)  # [{year, doc_id, active}]
    links: list[dict] = field(default_factory=list)  # linkuri doc_id din text: [{doc_id, text}]

    @property
    def url(self) -> str:
        return act_url(self.doc_id, self.lang)

    @property
    def pdf_url(self) -> str:
        return pdf_url(self.doc_id)

    @property
    def is_repealed(self) -> bool:
        return self.status == "ABROGAT"

    def metadata(self) -> dict:
        return {
            "doc_id": self.doc_id,
            "issuer": self.issuer,
            "type": self.type,
            "number": self.number,
            "date": self.date,
            "title": self.title,
            "publication": self.publication,
            "status": self.status,
            "amendments": self.amendment_details(),
            "in_force_date": self.in_force_date,
            "repeal_date": self.repeal_date,
            "url": self.url,
            "pdf_url": self.pdf_url,
        }

    @property
    def name(self) -> str:
        """Numele scurt pentru citare: „Legea nr. 195/2024”."""
        return act_name(self.type, self.number, self.date, self.lang)

    def amendment_details(self) -> list[dict]:
        linked = {}
        for ln in self.links:
            a = parse_amendment(ln["text"], anywhere=True)
            if a:
                linked[(a["code"], a["date"])] = ln["doc_id"]
        out = []
        for raw in self.amendments:
            a = parse_amendment(raw) or {"code": None, "date": None, "in_force": None}
            a = {"text": raw, **a, "doc_id": linked.get((a["code"], a["date"]))}
            out.append(a)
        return out

    def version_info(self) -> dict:
        """Versiunea curentă (anul cel mai mare ≤ anul curent) și dacă acesta e actul cerut."""
        import datetime as _dt

        this_year = _dt.date.today().year
        vs = sorted(self.versions, key=lambda v: v["year"])
        past = [v for v in vs if v["year"] <= this_year]
        current = past[-1] if past else (vs[0] if vs else None)
        mine = next((v for v in vs if v["doc_id"] == self.doc_id), None)
        return {
            "version_year": mine["year"] if mine else None,
            "current_version": current,
            "is_current_version": current is None or current["doc_id"] == self.doc_id,
            "future_versions": [v for v in vs if v["year"] > this_year],
        }

    # -- părți: corpul actului și anexele ---------------------------------

    def parts(self) -> list[dict]:
        """[{annex, label, title, start, end}]: corpul (annex None) până la semnătură, apoi anexele.

        O anexă începe după semnătură, la „Anexa nr. N” sau „Aprobat ...” (regulament aprobat
        fără etichetă de anexă). Fără semnătură, actul are o singură parte.
        """
        lines = self.text.split("\n")
        offs, pos = [], 0
        for ln in lines:
            offs.append(pos)
            pos += len(ln) + 1
        sig = next((i for i, ln in enumerate(lines) if _SIGNATURE.match(ln)), None)
        if sig is None:
            return [{"annex": None, "label": None, "title": None, "start": 0, "end": len(self.text)}]
        out = [{"annex": None, "label": None, "title": None, "start": 0, "end": offs[sig]}]
        last_start = -10
        unnumbered = 0
        for i in range(sig + 1, len(lines)):
            ln = lines[i]
            m = re.match(r"^(?:Anexa|ANEXA)(?:\s+nr\.?\s*(\d+(?:\^\d+)?))?\b", ln)
            ap = re.match(r"^(?:Aprobat|APROBAT)\b", ln)
            if not (m or ap) or (ap and i - last_start < 6):
                continue
            if m and m.group(1):
                key = m.group(1)
            else:
                unnumbered += 1
                key = "" if unnumbered == 1 else str(unnumbered)
            title = None
            for j in range(i + 1, min(i + 10, len(lines))):
                t = lines[j]
                if t.isupper() and len(t) > 3 and not re.match(r"^(?:ANEXA|APROBAT)\b", t):
                    nxt = lines[j + 1] if j + 1 < len(lines) else ""
                    title = t if (not nxt or nxt.isupper() or _SECTION.match(nxt)) else f"{t} {nxt}"
                    break
            if out[-1]["annex"] is not None:  # corpul rămâne încheiat la semnătură
                out[-1]["end"] = offs[i]
            out.append({"annex": key, "label": ln, "title": title, "start": offs[i], "end": len(self.text)})
            last_start = i
        return out

    def part_text(self, annex: str | None) -> str | None:
        for p in self.parts():
            if p["annex"] == annex:
                return self.text[p["start"] : p["end"]].rstrip()
        if annex == "":
            anns = [p for p in self.parts() if p["annex"] is not None]
            if len(anns) == 1:  # „anexa” când există o singură anexă, numerotată
                return self.text[anns[0]["start"] : anns[0]["end"]].rstrip()
        return None

    # -- cuprins -----------------------------------------------------------

    def outline(self) -> list[dict]:
        """Cuprinsul, în ordinea din text. La actele fără articole include anexele și punctele
        („N.”), iar fiecare intrare are câmpul annex (None = corpul hotărârii)."""
        lines = self.text.split("\n")
        art_by_start = {a.start: a for a in self.articles}
        parts = self.parts() if not self.articles else []
        annex_starts = {p["start"]: p for p in parts if p["annex"] is not None}

        def annex_at(pos: int) -> str | None:
            for p in parts:
                if p["start"] <= pos < p["end"]:
                    return p["annex"]
            return None

        out: list[dict] = []
        pos = 0
        for i, line in enumerate(lines):
            start = pos
            pos += len(line) + 1
            if start in art_by_start:
                a = art_by_start[start]
                title = _ART_HEAD.sub("", a.heading).strip()
                out.append({"kind": "articol", "label": a.number, "title": title or None})
                continue
            if start in annex_starts:
                p = annex_starts[start]
                out.append({"kind": "anexa", "label": p["label"], "title": p["title"], "annex": p["annex"]})
                continue
            if _SECTION.match(line) and len(line) <= 60 and not _ANNEX_LIKE.match(line):
                nxt = lines[i + 1] if i + 1 < len(lines) else ""
                title = None
                if nxt and not _ART_HEAD.match(nxt) and not _SECTION.match(nxt) and len(nxt) <= 200:
                    title = nxt
                entry = {"kind": fold(line.split()[0]), "label": line, "title": title}
                if parts:
                    entry["annex"] = annex_at(start)
                out.append(entry)
                continue
            if parts:
                m = re.match(r"^(\d+(?:\^\d+)?)\.\s+(.*)", line)
                if m and any(p["start"] <= start < p["end"] for p in parts):
                    out.append({"kind": "punct", "label": m.group(1), "title": m.group(2)[:100],
                                "annex": annex_at(start)})
        return out

    # -- articole ---------------------------------------------------------

    def find_article(self, ref: str) -> Article | None:
        key = normalize_article_ref(ref)
        if key is None:
            return None
        for a in self.articles:
            if a.number.upper() == key.upper():
                return a
        return None

    def article_text(self, art: Article) -> str:
        return self.text[art.start : art.end].rstrip()

    def article_at(self, pos: int) -> Article | None:
        starts = [a.start for a in self.articles]
        i = bisect.bisect_right(starts, pos) - 1
        if i < 0:
            return None
        a = self.articles[i]
        return a if pos < a.end else None

    # -- căutare în text ---------------------------------------------------

    def search(self, keyword: str, context_chars: int = 800, max_hits: int = 5) -> tuple[int, list[dict]]:
        """Caută keyword (fără diacritice, fără majuscule). Întoarce (total, fragmente)."""
        needle = fold(clean_line(keyword))
        if not needle:
            return 0, []
        hay = fold(self.text)
        positions = []
        i = hay.find(needle)
        while i != -1:
            positions.append(i)
            i = hay.find(needle, i + len(needle))
        half = max(0, context_chars) // 2
        hits = []
        for pos in positions[: max(0, max_hits)]:
            s = max(0, pos - half)
            e = min(len(self.text), pos + len(needle) + half)
            art = self.article_at(pos)
            hits.append(
                {
                    "position": pos,
                    "article": art.number if art else None,
                    "article_heading": art.heading if art else None,
                    "fragment": ("…" if s > 0 else "") + self.text[s:e] + ("…" if e < len(self.text) else ""),
                }
            )
        return len(positions), hits


_SUPERSCRIPTS = str.maketrans("⁰¹²³⁴⁵⁶⁷⁸⁹", "0123456789")
_ART_HEAD = re.compile(
    r"^(?:Articolul|ARTICOLUL|Статья|СТАТЬЯ)\s+"
    r"(\d+(?:\s*\^\s*\d+)?|[IVXLCDM]+)\s*\.(?:\s|$)"
)
# Linii care închid un articol: subdiviziuni structurale scurte și semnătura.
_SECTION = re.compile(
    r"^(?:Capitolul|CAPITOLUL|Secţiunea|Secțiunea|SECŢIUNEA|SECȚIUNEA|Titlul|TITLUL|"
    r"Cartea|CARTEA|Partea|PARTEA|Anexa|ANEXA|Глава|ГЛАВА|Раздел|РАЗДЕЛ|Приложение)\b"
)
_SIGNATURE = re.compile(
    r"^(?:PREŞEDINTELE|PREȘEDINTELE|PRIM-MINISTRU|ПРЕДСЕДАТЕЛЬ|ПРЕМЬЕР-МИНИСТР)\b"
    r"|^(?:Nr|№)\.?\s*[\w\-/]+\.\s*(?:Chişinău|Chișinău|Кишинэу)"
)


_ANNEX_LIKE = re.compile(r"^(?:Anexa|ANEXA|Приложение)\b")

_TYPE_WORD_RO = {
    "LEGE": "Legea", "COD": "Codul", "HOTĂRÂRE": "Hotărârea", "HOTARARE": "Hotărârea",
    "DECRET": "Decretul", "ORDIN": "Ordinul", "DECIZIE": "Decizia", "REGULAMENT": "Regulamentul",
    "ORDONANŢĂ": "Ordonanța", "ORDONANȚĂ": "Ordonanța", "DISPOZIŢIE": "Dispoziția",
    "DISPOZIȚIE": "Dispoziția", "CONSTITUŢIA": "Constituția", "CONSTITUȚIA": "Constituția",
}


def act_name(type_: str | None, number: str | None, date: str | None, lang: str = "ro") -> str:
    year = date[:4] if date else None
    t = clean_line(type_ or "")
    if lang == "ru":
        word = t.capitalize() or "Акт"
        return f"{word} № {number}/{year}" if number and year else word
    word = _TYPE_WORD_RO.get(t.upper(), t.capitalize() or "Actul")
    return f"{word} nr. {number}/{year}" if number and year else word


_AMEND = re.compile(
    r"^\s*([A-ZА-ЯĂÂÎȘŞȚŢ]+)\s*(\d+[\w\-]*)\s+(?:din|от)\s+(\d{1,2})[.,](\d{1,2})[.,](\d{2,4})"
)
_AMEND_ANY = re.compile(_AMEND.pattern.replace("^\\s*", "\\b", 1))
_IN_FORCE = re.compile(r"(?:în vigoare|în aplicare|в силу с)\s*(?:din\s*)?(\d{1,2})\.(\d{1,2})\.(\d{2,4})")


def _year4(y: str) -> int:
    import datetime as _dt

    n = int(y)
    if len(y) == 4:
        return n
    return 2000 + n if n <= (_dt.date.today().year % 100) + 5 else 1900 + n


def parse_amendment(s: str, anywhere: bool = False) -> dict | None:
    """'LP160 din 30.07.26, MO382-385/20.08.26 art.404; în vigoare 23.08.26' →
    {code: 'LP160', prefix: 'LP', number: '160', date: '2026-07-30', in_force: '2026-08-23'}."""
    m = (_AMEND_ANY.search if anywhere else _AMEND.match)(s or "")
    if not m:
        return None
    prefix, number, d, mth, y = m.groups()
    out = {
        "code": f"{prefix}{number}",
        "prefix": prefix,
        "number": number,
        "date": f"{_year4(y)}-{int(mth):02d}-{int(d):02d}",
        "in_force": None,
    }
    f = _IN_FORCE.search(s)
    if f:
        d2, m2, y2 = f.groups()
        out["in_force"] = f"{_year4(y2)}-{int(m2):02d}-{int(d2):02d}"
    return out


_ALIN = re.compile(r"(?i)\balin\.?\s*\(?\s*(\d+(?:\s*\^\s*\d+)?)\s*\)?")
_LIT = re.compile(r"(?i)\blit\.?\s*([a-z](?:\s*\^\s*\d+)?)\s*\)?")
_SUBPCT = re.compile(r"(?i)\bsubpct\.?\s*(\d+(?:\s*\^\s*\d+)?)\s*\)?")
_PCT = re.compile(r"(?i)\bpct\.?\s*(\d+(?:\s*\^\s*\d+)?)\s*[.)]?")
_ANEXA = re.compile(r"(?i)\b(?:din\s+|la\s+)?anexa\s*(?:nr\.?\s*)?(\d+(?:\s*\^\s*\d+)?)?")


def parse_citation_ref(ref: str | int) -> dict | None:
    """'5', '5 alin. (1) lit. b)', 'art. 16^1 alin. 2', 'pct. 3', 'anexa nr. 1 pct. 3',
    'pct. 3 subpct. 2)' → {article, alin, lit, pct, subpct, annex}.
    annex: None (fără anexă), '' (anexa fără număr) sau numărul ('1', '2^1')."""
    s = str(ref).strip()
    s = re.sub(r"(\d)([⁰¹²³⁴⁵⁶⁷⁸⁹]+)", lambda m: m.group(1) + "^" + m.group(2).translate(_SUPERSCRIPTS), s)
    parts: dict = {"article": None, "alin": None, "lit": None, "pct": None, "subpct": None, "annex": None}
    m = _ANEXA.search(s)
    if m:
        parts["annex"] = re.sub(r"\s+", "", m.group(1) or "")
        s = s[: m.start()] + " " + s[m.end() :]
    for key, rx in (("alin", _ALIN), ("lit", _LIT), ("subpct", _SUBPCT), ("pct", _PCT)):
        m = rx.search(s)
        if m:
            parts[key] = re.sub(r"\s+", "", m.group(1))
            s = s[: m.start()] + " " + s[m.end() :]
    s = s.strip(" ,;")
    if s:
        parts["article"] = normalize_article_ref(s)
        if parts["article"] is None:
            return None
    elif parts["pct"] is None:
        return None
    return parts


def _part_bounds(lines: list[str], start_rx: str, stop_rx: str) -> tuple[int, int] | None:
    rx, stop = re.compile(start_rx), re.compile(stop_rx)
    for i, ln in enumerate(lines):
        if rx.match(ln):
            j = i + 1
            while j < len(lines) and not stop.match(lines[j]):
                j += 1
            return i, j
    return None


_ALIN_LINE = r"^\(\d+(?:\^\d+)?\)\s"
_LIT_LINE = r"^[a-z](?:\^\d+)?\)\s"
_PAREN_PT_LINE = r"^\d+(?:\^\d+)?\)\s"  # „1)” : punct în articol / subpunct în hotărâre
_DOT_PT_LINE = r"^\d+(?:\^\d+)?\.\s"  # „1.” : punct în hotărâre / regulament
_STRUCT_LINE = (
    r"^(?:Capitolul|CAPITOLUL|Secţiunea|Secțiunea|SECŢIUNEA|SECȚIUNEA|Titlul|TITLUL|Anexa|ANEXA)\b"
    r"|^[IVXLC]+\.\s"
)


def extract_part(
    text: str,
    alin: str | None = None,
    lit: str | None = None,
    pct: str | None = None,
    subpct: str | None = None,
    in_article: bool = True,
) -> str | None:
    """Alineatul, punctul, subpunctul, litera dintr-un articol sau din textul unui act fără articole.

    alin „(n)” se termină la următorul „(m)”. În articol, punctul este „n)”; în actele fără
    articole (hotărâri, regulamente) punctul este „n.”, iar subpunctul „n)”. Un punct se termină
    la următorul punct de același fel sau la un capitol/secțiune/anexă. Litera „x)” se termină la
    următoarea literă, subpunct sau alineat.
    """
    lines = text.split("\n")

    def cut(start_rx: str, stop_rx: str) -> bool:
        nonlocal lines
        b = _part_bounds(lines, start_rx, stop_rx)
        if b is None:
            return False
        lines = lines[b[0] : b[1]]
        return True

    if alin and not cut(rf"^\({re.escape(alin)}\)\s", _ALIN_LINE):
        return None
    if pct:
        if in_article:
            ok = cut(rf"^{re.escape(pct)}\)\s", f"{_PAREN_PT_LINE}|{_ALIN_LINE}")
        else:
            ok = cut(rf"^{re.escape(pct)}\.\s", f"{_DOT_PT_LINE}|{_STRUCT_LINE}")
        if not ok:
            return None
    if subpct and not cut(rf"^{re.escape(subpct)}\)\s", f"{_PAREN_PT_LINE}|{_DOT_PT_LINE}"):
        return None
    if lit and not cut(rf"^{re.escape(lit)}\)\s", f"{_LIT_LINE}|{_PAREN_PT_LINE}|{_ALIN_LINE}|{_DOT_PT_LINE}"):
        return None
    return "\n".join(lines)


def _annex_phrase(annex: str | None) -> str:
    if annex is None:
        return ""
    return f"anexa nr. {annex}" if annex else "anexa"


def citation(
    act_name_: str, article: str | None, alin=None, lit=None, pct=None, lang: str = "ro",
    subpct=None, annex: str | None = None,
) -> str:
    if lang == "ru":
        parts = [f"ст. {article}"] if article else []
        parts += [f"ч. ({alin})"] if alin else []
        parts += [f"п. {pct}"] if pct else []
        parts += [f"пп. {subpct})"] if subpct else []
        parts += [f"п. {lit})"] if lit else []
        tail = f" приложения {annex}" if annex else (" приложения" if annex == "" else "")
        return " ".join(parts) + tail + f" — {act_name_}"
    parts = [f"art. {article}"] if article else []
    parts += [f"alin. ({alin})"] if alin else []
    if pct:
        parts += [f"pct. {pct})" if article else f"pct. {pct}"]
    parts += [f"subpct. {subpct})"] if subpct else []
    parts += [f"lit. {lit})"] if lit else []
    head = " ".join(parts)
    if annex is not None:
        return f"{head} din {_annex_phrase(annex)} la {act_name_}"
    return f"{head} din {act_name_}"


def normalize_article_ref(ref: str | int) -> str | None:
    """'5', 'art. 5', 'Articolul 5^1', '5¹', '5 ^ 1', 'I' → '5', '5^1', 'I'; altfel None."""
    s = str(ref)
    s = re.sub(r"(\d)([⁰¹²³⁴⁵⁶⁷⁸⁹]+)",
               lambda m: m.group(1) + "^" + m.group(2).translate(_SUPERSCRIPTS), s)
    s = re.sub(r"(?i)^\s*(?:articolul|art\.?|статья|ст\.?)\s*", "", s)
    s = s.strip().rstrip(".").strip()
    m = re.fullmatch(r"(\d+)\s*(?:\^\s*(\d+))?", s)
    if m:
        return m.group(1) if m.group(2) is None else f"{m.group(1)}^{m.group(2)}"
    if re.fullmatch(r"[IVXLCDMivxlcdm]+", s):
        return s.upper()
    return None


def split_articles(text: str) -> list[Article]:
    arts: list[Article] = []
    pos = 0
    open_art: dict | None = None
    for line in text.split("\n"):
        start = pos
        pos += len(line) + 1
        m = _ART_HEAD.match(line)
        if m:
            if open_art:
                arts.append(Article(end=start, **open_art))
            num = re.sub(r"\s+", "", m.group(1))
            open_art = {"number": num, "heading": line, "start": start}
        elif open_art and (_SECTION.match(line) and len(line) <= 60 or _SIGNATURE.match(line)):
            arts.append(Article(end=start, **open_art))
            open_art = None
    if open_art:
        arts.append(Article(end=len(text), **open_art))
    return arts


class ActFormatError(ValueError):
    """Pagina actului există, dar structura HTML nu e cea cunoscută."""


def is_missing_act_page(html: str) -> bool:
    """showdetails/<id inexistent> redirecționează la pagina principală (fără #contentdoc)."""
    return 'id="contentdoc"' not in html


def _fisa(tree: LexborHTMLParser) -> dict:
    box = tree.css_first("#contentdoc_act")
    rows = box.css("tr") if box is not None else []
    out: dict = {}
    for key, tr in zip(_FISA_KEYS, rows):
        tds = tr.css("td")
        if len(tds) < 2:
            continue
        out[key] = tds[1]
    return out


def parse_act(html: str, doc_id: int, lang: str = "ro") -> Act:
    if is_missing_act_page(html):
        raise ValueError(f"act negăsit: {doc_id}")
    tree = LexborHTMLParser(html)
    fisa = _fisa(tree)

    def val(key: str) -> str | None:
        node = fisa.get(key)
        if node is None:
            return None
        v = clean_line(htmllib.unescape(_TAG.sub(" ", node.html or "")))
        return None if v in ("", "-") else v

    number = title = None
    ft = fisa.get("full_title")
    if ft is not None:
        strongs = ft.css("strong")
        if strongs:
            title = clean_line(" ".join(x.text(separator=" ") for x in strongs))
        m = re.search(r"(?:Nr\.|№)\s*([^\s]+)\s+(?:din|от)\s", ft.text())
        if m:
            number = m.group(1)

    amendments: list[str] = []
    am = fisa.get("amendments")
    if am is not None:
        amendments = [x for x in html_to_lines(am.html or "") if x != "-"]

    doc = tree.css_first("#contentdoc")
    text = "\n".join(html_to_lines(doc.html or "")) if doc is not None else ""
    if not text or not fisa:
        raise ActFormatError(
            f"formatul paginii actului {doc_id} nu a fost recunoscut (text sau fișă lipsă); "
            "legis.md și-a schimbat probabil structura"
        )

    versions = []
    for li in tree.css("ul.list-years li"):
        a = li.css_first("a")
        m = re.search(r"showDetails\(null,\s*'(\d+)'\)", (a.attributes.get("onclick") or "") if a else "")
        ym = re.search(r"\d{4}", li.attributes.get("id") or "")
        if m and ym:
            versions.append({
                "year": int(ym.group(0)),
                "doc_id": int(m.group(1)),
                "active": "active" in (li.attributes.get("class") or ""),
            })

    links = []
    for a in doc.css("a"):
        m = re.search(r"doc_id=(\d+)", a.attributes.get("href") or "")
        if m:
            links.append({"doc_id": int(m.group(1)), "text": clean_line(a.text(separator=""))})

    repeal = val("repeal_date")
    if repeal:
        status = "ABROGAT"
    elif amendments:
        status = "MODIFICAT"
    else:
        status = "NEMODIFICAT"

    return Act(
        doc_id=int(doc_id),
        lang=lang,
        issuer=val("issuer"),
        type=val("type"),
        number=number,
        date=iso_date(val("adoption_date") or ""),
        title=title,
        publication=val("publication"),
        publication_date=iso_date(val("publication_date") or ""),
        in_force_date=iso_date(val("in_force_date") or ""),
        repeal_date=iso_date(repeal) if repeal else None,
        amendments=amendments,
        status=status,
        text=text,
        articles=split_articles(text),
        versions=versions,
        links=links,
    )


# ---------------------------------------------------------------------------
# Export Markdown
# ---------------------------------------------------------------------------

_MD_ESCAPE = re.compile(r"^(\d+(?:\^\d+)?)\.(\s)|^([#>*+\-|])")


def _md_line(line: str) -> str:
    """Neutralizează sintaxa Markdown de la început de linie („1.” ar deveni listă renumerotată)."""
    line = line.replace("|", "\\|") if line.startswith("|") else line
    return _MD_ESCAPE.sub(lambda m: f"{m.group(1)}\\.{m.group(2)}" if m.group(1) else f"\\{m.group(3)}", line)


def act_to_markdown(act: Act, retrieved_at: str | None = None) -> str:
    """Actul ca document Markdown: titlu, metadate, apoi textul cu titluri pentru
    cărți/titluri/capitole/secțiuni (##), articole (###) și anexe (##). Alineatele rămân paragrafe."""
    md = act.metadata()
    title = f"{act.name} {act.title}" if act.title else act.name
    out = [f"# {title}", ""]
    rows = [
        ("Emitent", md["issuer"]),
        ("Tip", md["type"]),
        ("Număr", md["number"]),
        ("Data adoptării", md["date"]),
        ("Publicare", md["publication"]),
        ("Data intrării în vigoare", md["in_force_date"]),
        ("Statut", md["status"]),
        ("Data abrogării", md["repeal_date"]),
        ("Versiunea", str(act.version_info()["version_year"] or "")),
        ("Sursa", md["url"]),
        ("PDF oficial", md["pdf_url"]),
    ]
    if retrieved_at:
        rows.append(("Descărcat la", retrieved_at))
    out += ["| Câmp | Valoare |", "|---|---|"]
    out += [f"| {k} | {str(v).replace('|', '/')} |" for k, v in rows if v]
    if act.amendments:
        out += ["", f"**Modificări** ({len(act.amendments)}):", ""]
        out += [f"- {a}" for a in act.amendments]
    out += ["", "---", ""]

    lines = act.text.split("\n")
    art_starts = {a.start for a in act.articles}
    annex_starts = {p["start"]: p for p in act.parts() if p["annex"] is not None}
    pos = 0
    skip_next = False
    for i, line in enumerate(lines):
        start = pos
        pos += len(line) + 1
        if skip_next:
            skip_next = False
            continue
        if start in annex_starts:
            out += [f"## {line}", ""]
        elif start in art_starts:
            out += [f"### {line}", ""]
        elif _SECTION.match(line) and len(line) <= 60 and not _ANNEX_LIKE.match(line):
            nxt = lines[i + 1] if i + 1 < len(lines) else ""
            if nxt and not _ART_HEAD.match(nxt) and not _SECTION.match(nxt) and len(nxt) <= 200:
                out += [f"## {line} — {nxt}", ""]
                skip_next = True
            else:
                out += [f"## {line}", ""]
        else:
            out += [_md_line(line), ""]
    return "\n".join(out).rstrip() + "\n"
