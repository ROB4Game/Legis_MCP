"""Logica tool-urilor MCP, independentă de protocol (testabilă direct)."""

from __future__ import annotations

import difflib
import os
import re
from pathlib import Path
from collections import OrderedDict
from collections.abc import Sequence

from .client import LegisClient, LegisError, search_form, search_url
from .parsers import (
    Act,
    ActFormatError,
    act_to_markdown,
    pdf_url,
    act_url,
    citation,
    clean_line,
    extract_part,
    fold,
    iso_date,
    normalize_article_ref,
    parse_act,
    parse_citation_ref,
)

STATUS_CODES = {
    "all": 0, "toate": 0,
    "unmodified": 1, "nemodificat": 1,
    "modified": 2, "modificat": 2,
    "amends": 3, "modifica": 3, "modifica/abroga": 3,
    "repealed": 4, "abrogat": 4,
}
# statutul din rândul rezultatului, pentru filtrarea locală (document_status nu filtrează pe site)
LOCAL_STATUS = {1: None, 2: "MODIFICAT", 4: "ABROGAT"}
SORTS = ("relevance", "date_desc", "date_asc")

DEFAULT_AMENDMENTS = 20
MAX_TEXT_LENGTH = 100_000
MAX_ARTICLES = 50

# forma articulată din citări → numele tipului de pe legis.md
_TYPE_ARTICLED = {
    "legea": "lege", "codul": "cod", "hotararea": "hotarare", "decretul": "decret",
    "ordinul": "ordin", "decizia": "decizie", "regulamentul": "regulament",
    "ordonanta": "ordonanta", "dispozitia": "dispozitie", "constitutia": "constitutia",
}


def _annex_label(annex: str | None) -> str:
    return "anexa" if not annex else f"anexa nr. {annex}"


def default_export_dir() -> Path:
    """LEGIS_MD_EXPORT_DIR, altfel ~/Downloads/legis_md (dacă există Downloads), altfel ~/legis_md."""
    env = os.environ.get("LEGIS_MD_EXPORT_DIR")
    if env:
        return Path(env).expanduser()
    downloads = Path.home() / "Downloads"
    return (downloads if downloads.is_dir() else Path.home()) / "legis_md"


_CYR = dict(zip(
    "абвгдеёжзийклмнопрстуфхцчшщъыьэюя",
    ["a", "b", "v", "g", "d", "e", "e", "zh", "z", "i", "i", "k", "l", "m", "n", "o", "p", "r", "s",
     "t", "u", "f", "h", "ts", "ch", "sh", "sch", "", "y", "", "e", "yu", "ya"],
))


def _slug(s: str) -> str:
    """„Legea nr. 195/2024” → „Legea_nr_195_2024” (fără diacritice, cu majusculele păstrate)."""
    import unicodedata

    plain = "".join(c for c in unicodedata.normalize("NFD", s) if not unicodedata.combining(c))
    plain = "".join(_CYR.get(c.lower(), c).capitalize() if c.isupper() and c.lower() in _CYR
                    else _CYR.get(c, c) for c in plain)
    return re.sub(r"_+", "_", re.sub(r"[^A-Za-z0-9]+", "_", plain)).strip("_")


class ServiceError(Exception):
    """Mesaj de eroare pentru model (devine ToolError)."""


def _norm(s: str) -> str:
    return clean_line(fold(s)).strip(" .*")


def _to_iso(s: str | None, field: str) -> str | None:
    if not s:
        return None
    if re.fullmatch(r"\d{4}-\d{2}-\d{2}", s.strip()):
        return s.strip()
    d = iso_date(s)
    if d is None:
        raise ServiceError(f"{field}: dată invalidă „{s}”; folosiți YYYY-MM-DD sau DD.MM.YYYY")
    return d


def parse_reference(ref: str) -> dict | None:
    """'LP160 din 30.07.26', 'LP195/2024', 'Legea nr. 195/2024', 'HG717 din 12.11.2025',
    'Codul 218 din 24.10.2008' → {prefix, type_word, number, year, date}."""
    s = clean_line(ref)
    m = re.match(
        r"^(?:(?P<word>[A-Za-zĂÂÎȘŞȚŢăâîșşțţ]{4,})\s+)?(?:nr\.?\s*)?(?P<prefix>[A-ZА-Я]{1,8})?\s*"
        r"(?P<number>\d+(?:-[A-Z]+)?)\s*(?:/\s*(?P<year>\d{4})|(?:din|от)\s+(?P<date>\d{1,2}[.,]\d{1,2}[.,]\d{2,4}))?",
        s,
    )
    if not m:
        return None
    word = m.group("word")
    date = None
    if m.group("date"):
        from .parsers import parse_amendment

        a = parse_amendment(f"X{m.group('number')} din {m.group('date')}")
        date = a["date"] if a else None
    year = m.group("year") or (date[:4] if date else None)
    return {
        "prefix": m.group("prefix"),
        "type_word": _TYPE_ARTICLED.get(fold(word), fold(word)) if word else None,
        "number": m.group("number"),
        "year": year,
        "date": date,
    }


class LegisService:
    def __init__(self, client: LegisClient, parsed_cache_size: int = 8):
        self.client = client
        self._acts: OrderedDict[tuple[int, str], Act] = OrderedDict()
        self._size = parsed_cache_size

    # -- utilitare -----------------------------------------------------------

    async def _act(self, doc_id: int, lang: str = "ro") -> Act:
        if lang not in ("ro", "ru"):
            raise ServiceError("lang trebuie să fie „ro” sau „ru”")
        key = (int(doc_id), lang)
        if key in self._acts and not getattr(self._acts[key], "stale", False):
            self._acts.move_to_end(key)
            return self._acts[key]
        try:
            page = await self.client.act_page(int(doc_id), lang)
        except LegisError as e:
            raise ServiceError(str(e)) from e
        try:
            act = parse_act(page.text, int(doc_id), lang)
        except ActFormatError as e:
            raise ServiceError(str(e)) from e
        act.fetched_at = page.fetched_at  # type: ignore[attr-defined]
        act.stale = page.stale  # type: ignore[attr-defined]
        self._acts[key] = act
        if len(self._acts) > self._size:
            self._acts.popitem(last=False)
        return act

    async def _list(self, name: str) -> list[dict]:
        try:
            return await self.client.get_list(name)
        except LegisError as e:
            raise ServiceError(str(e)) from e

    def _warnings(self, act: Act) -> list[str]:
        w = []
        if act.is_repealed:
            w.append(f"ATENȚIE: actul este ABROGAT (data abrogării: {act.repeal_date}); textul nu mai este în vigoare")
        vi = act.version_info()
        if not vi["is_current_version"] and vi["current_version"]:
            cv = vi["current_version"]
            w.append(
                f"ATENȚIE: aceasta este versiunea din {vi['version_year']}, nu cea curentă; "
                f"versiunea curentă: {cv['year']} (doc_id {cv['doc_id']})"
            )
        if getattr(act, "stale", False):
            w.append(f"legis.md e inaccesibil acum; textul provine din cache, descărcat la {act.fetched_at}")
        return w

    def _basic(self, act: Act) -> dict:
        return {
            "doc_id": act.doc_id,
            "name": act.name,
            "type": act.type,
            "number": act.number,
            "date": act.date,
            "title": act.title,
            "status": act.status,
            "repeal_date": act.repeal_date,
            "version_year": act.version_info()["version_year"],
        }

    def _finish(self, out: dict, act: Act) -> dict:
        w = self._warnings(act)
        if w:
            out["warnings"] = w
        out["retrieved_at"] = getattr(act, "fetched_at", None)
        out["source_url"] = act.url
        return out

    async def resolve_types(self, types: Sequence[str]) -> list[str]:
        """Nume („lege”, „hotarare”...) sau ID-uri → toate ID-urile cu acel nume."""
        items = await self._list("tip")
        by_name: dict[str, list[str]] = {}
        for it in items:
            by_name.setdefault(_norm(it["name"]), []).append(it["id"])
        known_ids = {it["id"] for it in items}
        out: list[str] = []
        for t in types:
            t = str(t).strip()
            if t.isdigit():
                if t not in known_ids:
                    raise ServiceError(f"tip necunoscut: ID {t}")
                ids = [t]
            else:
                key = _TYPE_ARTICLED.get(_norm(t), _norm(t))
                ids = by_name.get(key)
                if not ids:
                    close = difflib.get_close_matches(key, list(by_name), n=3, cutoff=0.6)
                    hint = f"; poate: {', '.join(close)}" if close else ""
                    raise ServiceError(f"tip necunoscut: „{t}”{hint}")
            out += [i for i in ids if i not in out]
        return out

    async def resolve_issuer(self, issuer: str) -> dict:
        """Potrivire aproximativă în lista de emitenți: exact > conține > similaritate."""
        items = await self._list("emitent")
        q = _norm(issuer)
        if not q:
            raise ServiceError("issuer gol")
        exact = [it for it in items if _norm(it["name"]) == q]
        if exact:
            return exact[0]
        contains = [it for it in items if q in _norm(it["name"])]
        if len(contains) == 1:
            return contains[0]
        pool = contains or items
        scored = sorted(
            pool, key=lambda it: difflib.SequenceMatcher(None, q, _norm(it["name"])).ratio(), reverse=True
        )
        best = scored[0]
        if not contains and difflib.SequenceMatcher(None, q, _norm(best["name"])).ratio() < 0.6:
            raise ServiceError(f"emitent negăsit: „{issuer}”; folosiți list_issuers pentru lista completă")
        return best

    # -- tool-uri ---------------------------------------------------------------

    async def list_issuers(self, filter: str | None = None) -> dict:
        items = await self._list("emitent")
        if filter:
            q = _norm(filter)
            items = [it for it in items if q in _norm(it["name"])]
        return {"count": len(items), "issuers": items, "source_url": "https://www.legis.md/emitent/getlist"}

    async def search_acts(
        self,
        query: str = "",
        in_text: bool = False,
        types: Sequence[str] | None = None,
        status: str = "all",
        number: str | None = None,
        issuer: str | None = None,
        date_from: str | None = None,
        date_to: str | None = None,
        limit: int = 30,
        lang: str = "ro",
        offset: int = 0,
        sort: str = "relevance",
    ) -> dict:
        query = clean_line(query or "")
        if not (query or types or number or issuer or date_from or date_to):
            raise ServiceError("specificați cel puțin un criteriu: query, types, number, issuer sau date")
        if lang not in ("ro", "ru"):
            raise ServiceError("lang trebuie să fie „ro” sau „ru”")
        if sort not in SORTS:
            raise ServiceError(f"sort necunoscut: „{sort}”; valori: {', '.join(SORTS)}")
        code = STATUS_CODES.get(_norm(status or "all"))
        if code is None:
            raise ServiceError(
                f"status necunoscut: „{status}”; valori: all, unmodified, modified, amends, repealed"
            )
        d_from = _to_iso(date_from, "date_from")
        d_to = _to_iso(date_to, "date_to")
        warnings: list[str] = []

        tips = await self.resolve_types(types) if types else []
        emitents: list[str] = []
        matched_issuer = None
        if issuer:
            matched_issuer = await self.resolve_issuer(issuer)
            emitents = [matched_issuer["id"]]
        datepicker = ""
        if d_from and d_from == d_to:
            y, m, d = d_from.split("-")
            datepicker = f"{d}.{m}.{y}"

        params = search_form(
            search_string=query,
            search_type=2 if in_text else 1,
            document_status=code,
            tips=tips,
            emitents=emitents,
            nr_doc=(number or "").strip(),
            datepicker1=datepicker,
            lang=lang,
        )
        try:
            hits, site_total = await self.client.search(params, lang)
        except LegisError as e:
            raise ServiceError(str(e)) from e

        if code in LOCAL_STATUS:
            want = LOCAL_STATUS[code]
            hits = [h for h in hits if h.status == want]
        elif code == 3:
            warnings.append(
                "filtrul „amends” (modifică/abrogă alt act) nu e aplicat de legis.md și nu se poate "
                "verifica local; rezultatele nu sunt filtrate după statut"
            )
        if d_from or d_to:
            hits = [
                h for h in hits
                if h.date and (not d_from or h.date >= d_from) and (not d_to or h.date <= d_to)
            ]
        if sort != "relevance":
            dated = [h for h in hits if h.date]
            dated.sort(key=lambda h: h.date, reverse=(sort == "date_desc"))
            hits = dated + [h for h in hits if not h.date]
        limit = max(1, min(int(limit), 1000))
        offset = max(0, int(offset))
        page = hits[offset : offset + limit]
        result = {
            "total": len(hits),
            "site_total": site_total,
            "offset": offset,
            "returned": len(page),
            "next_offset": offset + limit if offset + limit < len(hits) else None,
            "results": [h.to_dict() for h in page],
            "source_url": search_url(params),
        }
        if matched_issuer:
            result["issuer_matched"] = matched_issuer
        if tips:
            result["type_ids"] = tips
        if warnings:
            result["warnings"] = warnings
        return result

    async def find_act(self, reference: str, lang: str = "ro") -> dict:
        """Găsește doc_id-ul pentru o referință ca „LP160 din 30.07.26” sau „Legea nr. 195/2024”."""
        ref = parse_reference(reference or "")
        if ref is None:
            raise ServiceError(
                f"referință nerecunoscută: „{reference}”; exemple: „LP195/2024”, "
                "„Legea nr. 195/2024”, „LP160 din 30.07.26”, „HG717 din 12.11.2025”"
            )
        tips = await self.resolve_types([ref["type_word"]]) if ref["type_word"] else []
        datepicker = ""
        if ref["date"]:
            y, m, d = ref["date"].split("-")
            datepicker = f"{d}.{m}.{y}"
        params = search_form(nr_doc=ref["number"], tips=tips, datepicker1=datepicker, lang=lang)
        try:
            hits, _ = await self.client.search(params, lang)
        except LegisError as e:
            raise ServiceError(str(e)) from e

        def code_parts(code: str) -> tuple[str, str, str]:
            m = re.match(r"^(\D*?)(\d+(?:-[A-Z]+)?)/(\d{4})$", code)
            return m.groups() if m else ("", "", "")

        cands = []
        for h in hits:
            pre, num, yr = code_parts(h.code)
            if num != ref["number"]:
                continue
            if ref["year"] and yr != ref["year"]:
                continue
            if ref["prefix"] and fold(pre) != fold(ref["prefix"]):
                continue
            cands.append(h.to_dict())
        out = {"reference": reference, "parsed": ref, "candidates": cands, "source_url": search_url(params)}
        if len(cands) == 1:
            out["doc_id"] = cands[0]["doc_id"]
        elif not cands:
            raise ServiceError(f"niciun act găsit pentru „{reference}” — {search_url(params)}")
        else:
            out["note"] = "mai mulți candidați; precizați anul, data sau prefixul (de ex. LP, HG)"
        return out

    async def get_act_metadata(self, doc_id: int, lang: str = "ro", all_amendments: bool = False) -> dict:
        act = await self._act(doc_id, lang)
        md = act.metadata()
        md["name"] = act.name
        total = len(act.amendments)
        md["amendments_total"] = total
        if not all_amendments and total > DEFAULT_AMENDMENTS:
            md["amendments"] = md["amendments"][:DEFAULT_AMENDMENTS]
            md["amendments_note"] = (
                f"primele {DEFAULT_AMENDMENTS} din {total}, în ordinea de pe legis.md; "
                "all_amendments=true pentru lista completă; find_act găsește doc_id-ul unei modificări"
            )
        vi = act.version_info()
        md.update(vi)
        md["articles_count"] = len(act.articles)
        return self._finish(md, act)

    async def list_versions(self, doc_id: int) -> dict:
        act = await self._act(doc_id)
        vi = act.version_info()
        versions = [
            {**v, "url": act_url(v["doc_id"]), "is_current": bool(vi["current_version"]) and v["doc_id"] == vi["current_version"]["doc_id"]}
            for v in sorted(act.versions, key=lambda v: v["year"], reverse=True)
        ]
        out = {
            "act": self._basic(act),
            "versions": versions,
            "current_version": vi["current_version"],
            "note": (
                "versiunile sunt cele afișate de legis.md, pe ani; anii din viitor corespund "
                "modificărilor care intră în vigoare mai târziu"
            ),
        }
        return self._finish(out, act)

    async def get_outline(self, doc_id: int, lang: str = "ro", include_articles: bool = True) -> dict:
        act = await self._act(doc_id, lang)
        entries = act.outline()
        if not include_articles:
            entries = [e for e in entries if e["kind"] != "articol"]
        out = {
            "act": self._basic(act),
            "articles_count": len(act.articles),
            "entries": entries,
        }
        if not act.articles:
            out["note"] = "actul nu are articole; folosiți get_act_text sau get_article cu „pct. N”"
        return self._finish(out, act)

    async def get_article(
        self,
        doc_id: int,
        article: str,
        lang: str = "ro",
        alin: str | None = None,
        lit: str | None = None,
    ) -> dict:
        ref = parse_citation_ref(article)
        if ref is None:
            raise ServiceError(
                f"referință invalidă: „{article}” (exemple: „5”, „5^1”, „5 alin. (1) lit. b)”, "
                "„pct. 3”, „anexa nr. 1 pct. 3”, „pct. 1 subpct. 2)”)"
            )
        alin = clean_line(str(alin)).strip("()") if alin else ref["alin"]
        lit = clean_line(str(lit)).strip(")") if lit else ref["lit"]
        pct, subpct, annex = ref["pct"], ref["subpct"], ref["annex"]
        act = await self._act(doc_id, lang)
        if ref["article"] is not None:
            art = act.find_article(ref["article"])
            if art is None:
                hint = "; actul nu are articole (încercați „pct. N” sau get_act_text)" if not act.articles else ""
                raise ServiceError(
                    f"articolul {ref['article']} nu a fost găsit în actul {doc_id} "
                    f"({act.name}, {len(act.articles)} articole detectate){hint} — {act.url}"
                )
            full = act.article_text(art)
            number = art.number
        else:
            full = act.part_text(annex)
            if full is None:
                existing = [p["annex"] for p in act.parts() if p["annex"] is not None]
                raise ServiceError(
                    f"{_annex_label(annex)} nu a fost găsită în actul {doc_id} ({act.name}); "
                    f"anexe detectate: {existing or 'niciuna'} — {act.url}"
                )
            number = None
        cite = citation(act.name, number, alin, lit, pct, lang, subpct=subpct, annex=annex)
        text = full
        if alin or lit or pct or subpct:
            text = extract_part(full, alin=alin, lit=lit, pct=pct, subpct=subpct, in_article=number is not None)
            if text is None:
                raise ServiceError(f"{cite}: subdiviziunea nu a fost găsită în textul actului {doc_id} — {act.url}")
        out = {
            "article": number,
            "alin": alin,
            "lit": lit,
            "pct": pct,
            "subpct": subpct,
            "annex": annex,
            "citation": cite,
            "text": text,
            "act": self._basic(act),
        }
        if text is not full and number is not None:
            out["article_heading"] = full.split("\n", 1)[0]
        return self._finish(out, act)

    async def get_articles(self, doc_id: int, articles: str | Sequence[str], lang: str = "ro") -> dict:
        act = await self._act(doc_id, lang)
        specs = articles if isinstance(articles, (list, tuple)) else re.split(r"[,;]", str(articles))
        nums = [a.number for a in act.articles]
        wanted: list[str] = []
        not_found: list[str] = []
        for spec in specs:
            spec = clean_line(str(spec))
            if not spec:
                continue
            if re.search(r"\d\s*[-–]\s*\d", spec):
                lo, hi = [normalize_article_ref(x) for x in re.split(r"\s*[-–]\s*", spec, maxsplit=1)]
                if lo in nums and hi in nums and nums.index(lo) <= nums.index(hi):
                    wanted += nums[nums.index(lo) : nums.index(hi) + 1]
                else:
                    not_found.append(spec)
            else:
                k = normalize_article_ref(spec)
                if k in nums:
                    wanted.append(k)
                else:
                    not_found.append(spec)
        wanted = list(dict.fromkeys(wanted))
        if len(wanted) > MAX_ARTICLES:
            raise ServiceError(f"prea multe articole ({len(wanted)}); maximum {MAX_ARTICLES} pe apel")
        items, size, truncated = [], 0, []
        for n in wanted:
            t = act.article_text(act.find_article(n))
            if size + len(t) > MAX_TEXT_LENGTH:
                truncated.append(n)
                continue
            size += len(t)
            items.append({"article": n, "citation": citation(act.name, n, lang=lang), "text": t})
        out = {"act": self._basic(act), "articles": items, "not_found": not_found}
        if truncated:
            out["omitted_size_limit"] = truncated
        return self._finish(out, act)

    async def search_in_act(
        self, doc_id: int, keyword: str, context_chars: int = 800, max_hits: int = 5, lang: str = "ro"
    ) -> dict:
        if not clean_line(keyword or ""):
            raise ServiceError("keyword gol")
        act = await self._act(doc_id, lang)
        context_chars = max(50, min(int(context_chars), 5000))
        max_hits = max(1, min(int(max_hits), 50))
        total, hits = act.search(keyword, context_chars, max_hits)
        for h in hits:
            if h["article"]:
                h["citation"] = citation(act.name, h["article"], lang=lang)
        out = {
            "keyword": keyword,
            "total_hits": total,
            "returned": len(hits),
            "hits": hits,
            "act": self._basic(act),
        }
        return self._finish(out, act)

    async def get_act_text(self, doc_id: int, offset: int = 0, length: int = 20000, lang: str = "ro") -> dict:
        act = await self._act(doc_id, lang)
        total = len(act.text)
        offset = max(0, int(offset))
        length = max(1, min(int(length), MAX_TEXT_LENGTH))
        if offset >= total and total > 0:
            raise ServiceError(f"offset {offset} depășește lungimea textului ({total} caractere)")
        end = min(total, offset + length)
        out = {
            "offset": offset,
            "length": end - offset,
            "total_length": total,
            "next_offset": end if end < total else None,
            "text": act.text[offset:end],
            "act": self._basic(act),
        }
        return self._finish(out, act)

    async def export_act(
        self,
        doc_id: int,
        format: str = "markdown",
        lang: str = "ro",
        directory: str | None = None,
        pdf_kind: str = "text",
        return_content: bool = False,
    ) -> dict:
        fmt = {"md": "markdown", "markdown": "markdown", "pdf": "pdf"}.get(_norm(format or ""))
        if fmt is None:
            raise ServiceError(f"format necunoscut: „{format}”; valori: markdown, pdf")
        if pdf_kind not in ("text", "fisa"):
            raise ServiceError("pdf_kind trebuie să fie „text” (textul actului) sau „fisa” (fișa actului)")
        if fmt == "pdf" and lang != "ro":
            raise ServiceError("PDF-ul e disponibil doar pentru lang=„ro” (varianta rusă nu a fost verificată)")
        if directory:
            folder = Path(directory).expanduser()
            if not folder.is_dir():
                raise ServiceError(f"folderul nu există: {folder}")
        else:
            folder = default_export_dir()
            folder.mkdir(parents=True, exist_ok=True)

        act = await self._act(doc_id, lang)
        base = f"{_slug(act.name)}_{act.doc_id}" + (f"_{lang}" if lang != "ro" else "")
        out = {"format": fmt, "act": self._basic(act)}
        if fmt == "markdown":
            content = act_to_markdown(act, getattr(act, "fetched_at", None))
            path = folder / f"{base}.md"
            path.write_text(content, encoding="utf-8")
            if return_content:
                out["content"] = content[:MAX_TEXT_LENGTH]
                out["content_truncated"] = len(content) > MAX_TEXT_LENGTH
            source = act.url
        else:
            try:
                data = await self.client.pdf(act.doc_id, pdf_kind)
            except LegisError as e:
                raise ServiceError(str(e)) from e
            path = folder / (f"{base}_fisa.pdf" if pdf_kind == "fisa" else f"{base}.pdf")
            path.write_bytes(data)
            out["pdf_kind"] = pdf_kind
            source = pdf_url(act.doc_id) if pdf_kind == "text" else pdf_url(act.doc_id).replace(
                "/downloadpdf/", "/downloadpdf_act/"
            )
        out["path"] = str(path.resolve())
        out["file_uri"] = path.resolve().as_uri()
        out["size_bytes"] = path.stat().st_size
        res = self._finish(out, act)
        res["source_url"] = source
        return res
