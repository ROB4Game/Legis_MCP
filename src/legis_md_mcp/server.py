"""Serverul MCP (stdio) pentru legis.md."""

from __future__ import annotations

import functools
import inspect
import json
import logging
import sys
from typing import Any

from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ResourceError, ToolError
from mcp_types import ToolAnnotations

from .cache import DiskCache
from .client import LegisClient
from .service import LegisService, ServiceError

log = logging.getLogger("legis_md_mcp")

INSTRUCTIONS = """\
Acces la Registrul de stat al actelor juridice al Republicii Moldova (legis.md).

Flux recomandat:
1. Găsiți actul: find_act pentru o referință exactă („Legea nr. 195/2024”, „LP160 din 30.07.26”),
   search_acts pentru căutare după termeni, tip, emitent sau dată.
2. Orientați-vă în act: get_outline (cuprins), get_act_metadata (statut, modificări, versiuni).
3. Citiți: get_article („5”, „5 alin. (1) lit. b)”, „pct. 3”), get_articles („1-5, 12^1”),
   search_in_act (unde apare un termen), get_act_text (text integral paginat).

Reguli:
- Citați textul exact întors de tool-uri și folosiți câmpul „citation”; includeți source_url.
- Respectați câmpul „warnings”: act ABROGAT, versiune care nu e cea curentă, text din cache.
- Nu completați textul legal din memorie. Dacă un tool întoarce eroare, raportați eroarea.
"""

READ_ONLY = ToolAnnotations(readOnlyHint=True, destructiveHint=False, idempotentHint=True, openWorldHint=True)
# export_act scrie un fișier local (nu șterge și nu modifică nimic altceva)
WRITES_FILE = ToolAnnotations(readOnlyHint=False, destructiveHint=False, idempotentHint=True, openWorldHint=True)


def _s(v: Any) -> str | None:
    """Clienții MCP (de ex. Inspector --cli) pot trimite „195” ca număr."""
    return None if v is None else str(v)


def build_server(service: LegisService | None = None) -> MCPServer:
    if service is None:
        service = LegisService(LegisClient(cache=DiskCache()))
    mcp = MCPServer("legis-md", instructions=INSTRUCTIONS)

    def tool(title: str, annotations: ToolAnnotations = READ_ONLY):
        def deco(fn):
            @functools.wraps(fn)
            async def wrapper(*args: Any, **kwargs: Any) -> dict[str, Any]:
                try:
                    return await fn(*args, **kwargs)
                except ServiceError as e:
                    raise ToolError(str(e)) from e

            mcp.tool(
                title=title,
                description=inspect.cleandoc(fn.__doc__ or ""),
                annotations=annotations,
                structured_output=True,
            )(wrapper)
            return wrapper

        return deco

    @tool("Caută acte juridice")
    async def search_acts(
        query: str | int = "",
        in_text: bool = False,
        types: list[str | int] | None = None,
        status: str = "all",
        number: str | int | None = None,
        issuer: str | None = None,
        date_from: str | None = None,
        date_to: str | None = None,
        limit: int = 30,
        lang: str = "ro",
        offset: int = 0,
        sort: str = "relevance",
    ) -> dict[str, Any]:
        """Caută acte juridice pe legis.md.

        Args:
            query: termeni de căutare (diacriticele sunt opționale).
            in_text: false = caută în titlu; true = caută în textul actului.
            types: tipuri de act, ca nume („lege”, „cod”, „hotarare”, „decret”, „ordin”, „decizie”,
                „regulament”, „ordonanta”, „dispozitie”, „constitutia”) sau ID-uri numerice.
            status: all | unmodified | modified | amends | repealed (sau nemodificat/modificat/abrogat).
            number: numărul actului (de ex. „195”).
            issuer: emitentul, căutat aproximativ (de ex. „Parlamentul”, „Guvernul”).
            date_from: data adoptării minimă, YYYY-MM-DD sau DD.MM.YYYY.
            date_to: data adoptării maximă.
            limit: rezultate pe pagină (total le numără pe toate).
            lang: ro | ru.
            offset: de la al câtelea rezultat (paginare; next_offset indică pagina următoare).
            sort: relevance (ordinea legis.md) | date_desc | date_asc.

        Returns: {total, site_total, offset, returned, next_offset,
                  results: [{doc_id, code, date, title, status, url}], source_url}.
        """
        return await service.search_acts(
            _s(query) or "",
            in_text,
            [str(t) for t in types] if types else None,
            status,
            _s(number),
            _s(issuer),
            _s(date_from),
            _s(date_to),
            limit,
            lang,
            offset,
            sort,
        )

    @tool("Găsește actul după referință")
    async def find_act(reference: str, lang: str = "ro") -> dict[str, Any]:
        """Găsește doc_id-ul unui act după referința lui: „Legea nr. 195/2024”, „LP195/2024”,
        „LP160 din 30.07.26” (forma din lista de modificări), „HG717 din 12.11.2025”,
        „Codul 218 din 24.10.2008”. Întoarce doc_id dacă rezultatul e unic, altfel candidates."""
        return await service.find_act(str(reference), lang)

    @tool("Metadatele actului")
    async def get_act_metadata(doc_id: int, lang: str = "ro", all_amendments: bool = False) -> dict[str, Any]:
        """Metadatele unui act: nume pentru citare, emitent, tip, număr, dată, titlu, publicare în
        Monitorul Oficial, statut (NEMODIFICAT / MODIFICAT / ABROGAT), versiuni, număr de articole și
        actele modificatoare ({text, code, date, in_force, doc_id}).

        Lista de modificări e limitată la primele 20 (ordinea de pe legis.md);
        all_amendments=true o întoarce completă. doc_id-ul unei modificări fără doc_id se află cu find_act.
        """
        return await service.get_act_metadata(doc_id, lang, all_amendments)

    @tool("Versiunile actului")
    async def list_versions(doc_id: int) -> dict[str, Any]:
        """Versiunile pe ani ale unui act (doc_id diferit pentru fiecare an), cu versiunea curentă marcată.
        Anii din viitor corespund modificărilor care intră în vigoare mai târziu."""
        return await service.list_versions(doc_id)

    @tool("Cuprinsul actului")
    async def get_outline(doc_id: int, lang: str = "ro", include_articles: bool = True) -> dict[str, Any]:
        """Cuprinsul actului: cărți, titluri, capitole, secțiuni și articole (număr + denumire).
        Pentru coduri mari, include_articles=false întoarce doar structura."""
        return await service.get_outline(doc_id, lang, include_articles)

    @tool("Articol")
    async def get_article(
        doc_id: int, article: str | int, lang: str = "ro", alin: str | int | None = None, lit: str | None = None
    ) -> dict[str, Any]:
        """Textul unui articol sau al unei subdiviziuni: „5”, „5^1”, „art. 12”, „5 alin. (1) lit. b)”.
        Pentru hotărâri și alte acte fără articole: „pct. 3”, „pct. 1 subpct. 2)”, „anexa nr. 1 pct. 3”,
        „anexa pct. 5” (anexa fără număr, de ex. regulamentul aprobat). alin și lit se pot da și separat.
        Întoarce textul, citarea formatată („art. 5 alin. (1) lit. b) din Legea nr. 195/2024”),
        metadatele de bază și avertismente (act abrogat, versiune care nu e cea curentă)."""
        return await service.get_article(doc_id, str(article), lang, _s(alin), _s(lit))

    @tool("Mai multe articole")
    async def get_articles(doc_id: int, articles: str | list[str | int], lang: str = "ro") -> dict[str, Any]:
        """Mai multe articole într-un apel: „1-5, 7, 12^1” sau o listă. Maximum 50 de articole
        și 100000 de caractere; not_found listează referințele inexistente."""
        arts = [str(a) for a in articles] if isinstance(articles, list) else str(articles)
        return await service.get_articles(doc_id, arts, lang)

    @tool("Caută în act")
    async def search_in_act(
        doc_id: int, keyword: str | int, context_chars: int = 800, max_hits: int = 5, lang: str = "ro"
    ) -> dict[str, Any]:
        """Caută un cuvânt sau o expresie în textul unui act (fără diacritice/majuscule).
        Întoarce fragmente cu context, articolul și citarea pentru fiecare apariție."""
        return await service.search_in_act(doc_id, str(keyword), context_chars, max_hits, lang)

    @tool("Textul actului")
    async def get_act_text(doc_id: int, offset: int = 0, length: int = 20000, lang: str = "ro") -> dict[str, Any]:
        """Textul integral al actului, paginat: offset și length în caractere (maxim 100000).
        next_offset indică următoarea pagină; null la final."""
        return await service.get_act_text(doc_id, offset, length, lang)

    @tool("Descarcă actul (PDF / Markdown)", annotations=WRITES_FILE)
    async def export_act(
        doc_id: int,
        format: str = "markdown",
        lang: str = "ro",
        directory: str | None = None,
        pdf_kind: str = "text",
        return_content: bool = False,
    ) -> dict[str, Any]:
        """Salvează actul pe calculatorul utilizatorului și întoarce calea fișierului.

        Args:
            doc_id: actul.
            format: markdown (generat din textul actului: metadate, titluri pentru capitole,
                articole și anexe) | pdf (PDF-ul oficial de pe legis.md).
            lang: ro | ru (ru doar pentru markdown).
            directory: folderul de destinație (trebuie să existe). Implicit LEGIS_MD_EXPORT_DIR,
                altfel ~/Downloads/legis_md.
            pdf_kind: text (textul actului) | fisa (fișa actului juridic).
            return_content: pentru markdown, întoarce și conținutul (maximum 100000 de caractere).

        Returns: {path, file_uri, size_bytes, format, act, source_url}.
        """
        return await service.export_act(doc_id, format, lang, _s(directory), pdf_kind, return_content)

    @tool("Emitenți")
    async def list_issuers(filter: str | int | None = None) -> dict[str, Any]:
        """Lista emitenților de pe legis.md ({id, name}), opțional filtrată după un fragment de nume."""
        return await service.list_issuers(_s(filter))

    # -- resurse: actele pot fi atașate direct în conversație --------------------

    async def _resource(coro) -> str:
        try:
            return json.dumps(await coro, ensure_ascii=False, indent=2)
        except ServiceError as e:
            raise ResourceError(str(e)) from e

    @mcp.resource(
        "legis://act/{doc_id}",
        name="act",
        title="Act juridic (metadate + început de text)",
        mime_type="application/json",
    )
    async def act_resource(doc_id: str) -> str:
        """Metadatele actului și primele 20000 de caractere din text."""

        async def both():
            md = await service.get_act_metadata(int(doc_id))
            md["text_start"] = (await service.get_act_text(int(doc_id), 0, 20000))["text"]
            return md

        return await _resource(both())

    @mcp.resource(
        "legis://act/{doc_id}/article/{article}",
        name="article",
        title="Articol dintr-un act juridic",
        mime_type="application/json",
    )
    async def article_resource(doc_id: str, article: str) -> str:
        """Un articol (de ex. legis://act/155899/article/5)."""
        return await _resource(service.get_article(int(doc_id), article))

    # -- prompturi: fluxuri gata făcute ---------------------------------------------

    @mcp.prompt(title="Analizează un articol")
    def analizeaza_articol(act: str, articol: str) -> str:
        """Analiza unui articol dintr-un act, cu verificarea statutului și citare."""
        return (
            f"Găsește actul „{act}” pe legis.md (find_act, sau search_acts dacă referința nu e exactă). "
            f"Citește articolul {articol} cu get_article și verifică statutul și versiunea actului. "
            "Explică ce prevede articolul, pe alineate, citând textul exact. Menționează modificările "
            "relevante din get_act_metadata și orice avertisment (abrogat, versiune veche). "
            "Încheie cu citarea formatată și source_url. Nu adăuga text legal din memorie."
        )

    @mcp.prompt(title="Ce spune legislația despre un subiect")
    def cerceteaza_subiect(subiect: str) -> str:
        """Cercetare: actele în vigoare relevante pentru un subiect și prevederile cheie."""
        return (
            f"Cercetează legislația Republicii Moldova despre: {subiect}. "
            "Folosește search_acts (în titlu, apoi in_text=true dacă e nevoie), exclude actele abrogate, "
            "apoi search_in_act și get_article pentru prevederile relevante. Prezintă actele găsite "
            "(nume, statut) și prevederile cheie cu citare exactă și source_url. "
            "Spune explicit ce nu ai găsit; nu completa din memorie."
        )

    @mcp.prompt(title="Istoricul modificărilor unui act")
    def istoric_modificari(act: str) -> str:
        """Ce acte au modificat un act și când au intrat în vigoare."""
        return (
            f"Pentru actul „{act}”: găsește-l (find_act), apoi get_act_metadata cu all_amendments=true "
            "și list_versions. Prezintă modificările în ordine cronologică (cod, dată, intrare în vigoare); "
            "pentru cele mai recente, deschide actul modificator (doc_id sau find_act cu codul modificării) "
            "și rezumă ce schimbă, cu citare și source_url."
        )

    return mcp


def main() -> None:
    logging.basicConfig(
        stream=sys.stderr,
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )
    logging.getLogger("httpx").setLevel(logging.WARNING)
    build_server().run("stdio")
