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
            "amendments": self.amendments,
            "in_force_date": self.in_force_date,
            "repeal_date": self.repeal_date,
            "url": self.url,
            "pdf_url": self.pdf_url,
        }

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
        strong = ft.css_first("strong")
        if strong is not None:
            title = clean_line(strong.text(separator=" "))
        m = re.search(r"(?:Nr\.|№)\s*([^\s]+)\s+(?:din|от)\s", ft.text())
        if m:
            number = m.group(1)

    amendments: list[str] = []
    am = fisa.get("amendments")
    if am is not None:
        amendments = [x for x in html_to_lines(am.html or "") if x != "-"]

    doc = tree.css_first("#contentdoc")
    text = "\n".join(html_to_lines(doc.html or "")) if doc is not None else ""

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
    )
