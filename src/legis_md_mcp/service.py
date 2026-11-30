"""Logica tool-urilor MCP, independentă de protocol (testabilă direct)."""

from __future__ import annotations

import difflib
import re
from collections import OrderedDict
from collections.abc import Sequence

from .client import LegisClient, LegisError, search_form, search_url
from .parsers import Act, clean_line, fold, iso_date, normalize_article_ref, parse_act

STATUS_CODES = {
    "all": 0, "toate": 0,
    "unmodified": 1, "nemodificat": 1,
    "modified": 2, "modificat": 2,
    "amends": 3, "modifica": 3, "modifica/abroga": 3,
    "repealed": 4, "abrogat": 4,
}
# statutul din rândul rezultatului, pentru filtrarea locală (document_status nu filtrează pe site)
LOCAL_STATUS = {1: None, 2: "MODIFICAT", 4: "ABROGAT"}

DEFAULT_AMENDMENTS = 20
MAX_TEXT_LENGTH = 100_000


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
        if key in self._acts:
            self._acts.move_to_end(key)
            return self._acts[key]
        try:
            html = await self.client.act_html(int(doc_id), lang)
        except LegisError as e:
            raise ServiceError(str(e)) from e
        act = parse_act(html, int(doc_id), lang)
        self._acts[key] = act
        if len(self._acts) > self._size:
            self._acts.popitem(last=False)
        return act

    async def _list(self, name: str) -> list[dict]:
        try:
            return await self.client.get_list(name)
        except LegisError as e:
            raise ServiceError(str(e)) from e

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
                ids = by_name.get(_norm(t))
                if not ids:
                    close = difflib.get_close_matches(_norm(t), list(by_name), n=3, cutoff=0.6)
                    hint = f"; poate: {', '.join(close)}" if close else ""
                    raise ServiceError(f"tip necunoscut: „{t}”{hint}")
            out += [i for i in ids if i not in out]
        return out

    async def resolve_issuer(self, issuer: str) -> dict:
        """Potrivire fuzzy în lista de emitenți: exact > conține > similaritate."""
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
    ) -> dict:
        query = clean_line(query or "")
        if not (query or types or number or issuer or date_from or date_to):
            raise ServiceError("specificați cel puțin un criteriu: query, types, number, issuer sau date")
        if lang not in ("ro", "ru"):
            raise ServiceError("lang trebuie să fie „ro” sau „ru”")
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
        limit = max(1, min(int(limit), 1000))
        result = {
            "total": len(hits),
            "site_total": site_total,
            "returned": min(limit, len(hits)),
            "results": [h.to_dict() for h in hits[:limit]],
            "source_url": search_url(params),
        }
        if matched_issuer:
            result["issuer_matched"] = matched_issuer
        if tips:
            result["type_ids"] = tips
        if warnings:
            result["warnings"] = warnings
        return result

    async def get_act_metadata(self, doc_id: int, lang: str = "ro", all_amendments: bool = False) -> dict:
        act = await self._act(doc_id, lang)
        md = act.metadata()
        total = len(act.amendments)
        md["amendments_total"] = total
        if not all_amendments and total > DEFAULT_AMENDMENTS:
            md["amendments"] = act.amendments[:DEFAULT_AMENDMENTS]
            md["amendments_note"] = (
                f"primele {DEFAULT_AMENDMENTS} din {total}, în ordinea de pe legis.md; "
                "all_amendments=true pentru lista completă"
            )
        md["source_url"] = act.url
        return md

    def _basic(self, act: Act) -> dict:
        return {
            "doc_id": act.doc_id,
            "type": act.type,
            "number": act.number,
            "date": act.date,
            "title": act.title,
            "status": act.status,
            "repeal_date": act.repeal_date,
        }

    async def get_article(self, doc_id: int, article: str | int, lang: str = "ro") -> dict:
        key = normalize_article_ref(article)
        if key is None:
            raise ServiceError(f"referință de articol invalidă: „{article}” (exemple: „5”, „5^1”)")
        act = await self._act(doc_id, lang)
        art = act.find_article(key)
        if art is None:
            raise ServiceError(
                f"articolul {key} nu a fost găsit în actul {doc_id} "
                f"({act.type or ''} {act.number or ''}, {len(act.articles)} articole detectate) — {act.url}"
            )
        out = {
            "article": art.number,
            "text": act.article_text(art),
            "act": self._basic(act),
            "source_url": act.url,
        }
        if act.is_repealed:
            out["warning"] = f"ATENȚIE: actul este ABROGAT (data abrogării: {act.repeal_date}); textul nu mai este în vigoare"
        return out

    async def search_in_act(self, doc_id: int, keyword: str, context_chars: int = 800, max_hits: int = 5) -> dict:
        if not clean_line(keyword or ""):
            raise ServiceError("keyword gol")
        act = await self._act(doc_id)
        context_chars = max(50, min(int(context_chars), 5000))
        max_hits = max(1, min(int(max_hits), 50))
        total, hits = act.search(keyword, context_chars, max_hits)
        out = {
            "keyword": keyword,
            "total_hits": total,
            "returned": len(hits),
            "hits": hits,
            "act": self._basic(act),
            "source_url": act.url,
        }
        if act.is_repealed:
            out["warning"] = f"ATENȚIE: actul este ABROGAT (data abrogării: {act.repeal_date})"
        return out

    async def get_act_text(self, doc_id: int, offset: int = 0, length: int = 20000) -> dict:
        act = await self._act(doc_id)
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
            "source_url": act.url,
        }
        if act.is_repealed:
            out["warning"] = f"ATENȚIE: actul este ABROGAT (data abrogării: {act.repeal_date})"
        return out
