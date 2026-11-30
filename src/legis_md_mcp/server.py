"""Serverul MCP (stdio) pentru legis.md."""

from __future__ import annotations

import functools
import inspect
import logging
import sys
from typing import Any

from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError

from .cache import DiskCache
from .client import LegisClient
from .service import LegisService, ServiceError

log = logging.getLogger("legis_md_mcp")

INSTRUCTIONS = (
    "Acces la Registrul de stat al actelor juridice al Republicii Moldova (legis.md). "
    "Flux tipic: search_acts → doc_id → get_act_metadata / get_article / search_in_act / get_act_text. "
    "Fiecare răspuns conține source_url; citați-l. Nu completați textul legal din memorie: "
    "dacă un tool întoarce eroare, raportați eroarea."
)


def _s(v: Any) -> str | None:
    """Clienții MCP (de ex. Inspector --cli) pot trimite „195” ca număr."""
    return None if v is None else str(v)


def build_server(service: LegisService | None = None) -> MCPServer:
    if service is None:
        service = LegisService(LegisClient(cache=DiskCache()))
    mcp = MCPServer("legis-md", instructions=INSTRUCTIONS)

    def tool(fn):
        @functools.wraps(fn)
        async def wrapper(*args: Any, **kwargs: Any) -> dict:
            try:
                return await fn(*args, **kwargs)
            except ServiceError as e:
                raise ToolError(str(e)) from e

        mcp.tool(description=inspect.cleandoc(fn.__doc__ or ""))(wrapper)
        return wrapper

    @tool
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
    ) -> dict:
        """Caută acte juridice pe legis.md.

        Args:
            query: termeni de căutare (diacriticele sunt opționale).
            in_text: false = caută în titlu; true = caută în textul actului.
            types: tipuri de act, ca nume („lege”, „cod”, „hotarare”, „decret”, „ordin”, „decizie”,
                „regulament”, „ordonanta”, „dispozitie”, „constitutia”) sau ID-uri numerice.
            status: all | unmodified | modified | amends | repealed (sau nemodificat/modificat/abrogat).
            number: numărul actului (de ex. „195”).
            issuer: emitentul, căutat aproximativ în lista de emitenți (de ex. „Parlamentul”, „Guvernul”).
            date_from: data adoptării minimă, YYYY-MM-DD sau DD.MM.YYYY.
            date_to: data adoptării maximă.
            limit: numărul maxim de rezultate întoarse (total le numără pe toate).
            lang: ro | ru.

        Returns: {total, site_total, returned, results: [{doc_id, code, date, title, status, url}], source_url}.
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
        )

    @tool
    async def get_act_metadata(doc_id: int, lang: str = "ro", all_amendments: bool = False) -> dict:
        """Metadatele unui act: emitent, tip, număr, dată, titlu, publicare în Monitorul Oficial,
        statut (NEMODIFICAT / MODIFICAT / ABROGAT), lista actelor modificatoare, URL și PDF.

        Lista de modificări e limitată la primele 20 (ordinea de pe legis.md);
        all_amendments=true o întoarce completă.
        """
        return await service.get_act_metadata(doc_id, lang, all_amendments)

    @tool
    async def get_article(doc_id: int, article: str | int, lang: str = "ro") -> dict:
        """Textul unui articol („5”, „5^1”, „art. 12”), cu metadatele de bază ale actului
        și un avertisment explicit dacă actul este abrogat."""
        return await service.get_article(doc_id, str(article), lang)

    @tool
    async def search_in_act(doc_id: int, keyword: str | int, context_chars: int = 800, max_hits: int = 5) -> dict:
        """Caută un cuvânt sau o expresie în textul unui act (fără diacritice/majuscule).
        Întoarce fragmente cu context și articolul în care se află fiecare apariție."""
        return await service.search_in_act(doc_id, str(keyword), context_chars, max_hits)

    @tool
    async def get_act_text(doc_id: int, offset: int = 0, length: int = 20000) -> dict:
        """Textul integral al actului, paginat: offset și length în caractere (maxim 100000).
        next_offset indică următoarea pagină; null la final."""
        return await service.get_act_text(doc_id, offset, length)

    @tool
    async def list_issuers(filter: str | int | None = None) -> dict:
        """Lista emitenților de pe legis.md ({id, name}), opțional filtrată după un fragment de nume."""
        return await service.list_issuers(_s(filter))

    return mcp


def main() -> None:
    logging.basicConfig(
        stream=sys.stderr,
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )
    logging.getLogger("httpx").setLevel(logging.WARNING)
    build_server().run("stdio")
