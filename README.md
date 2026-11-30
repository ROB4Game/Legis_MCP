# legis-md-mcp

Server MCP local (stdio) care interoghează direct [legis.md](https://www.legis.md),
Registrul de stat al actelor juridice al Republicii Moldova, fără browser.
Se folosește din Claude Desktop sau Claude Code.

## Cerințe

- Python 3.11+
- [uv](https://docs.astral.sh/uv/)
  - Windows (PowerShell): `powershell -ExecutionPolicy ByPass -c "irm https://astral.sh/uv/install.ps1 | iex"`
  - macOS / Linux: `curl -LsSf https://astral.sh/uv/install.sh | sh`
- O conexiune pe care legis.md nu o blochează. De pe IP-uri de datacenter (servere cloud),
  Cloudflare răspunde cu un challenge și serverul întoarce „legis.md inaccesibil”.
  De pe o conexiune obișnuită (acasă, birou) funcționează. Detalii în `NOTES.md`.

## Instalare

```
git clone https://github.com/ROB4Game/Legis_MCP.git
cd Legis_MCP
uv sync
```

## Configurare

`<cale>` este calea absolută către folderul proiectului (de ex. `E:\\legis_mcp` sau
`/Users/eu/Legis_MCP`).

### Claude Desktop

În `claude_desktop_config.json` (Settings → Developer → Edit Config):

```json
{
  "mcpServers": {
    "legis-md": {
      "command": "uv",
      "args": ["--directory", "<cale>", "run", "legis-md-mcp"]
    }
  }
}
```

Pe Windows, în JSON, backslash-urile se dublează: `"E:\\legis_mcp"`. Dacă Claude Desktop
nu găsește `uv`, folosiți calea completă (de ex. `C:\\Users\\<user>\\.local\\bin\\uv.exe`).
Reporniți Claude Desktop după modificare.

### Claude Code

```
claude mcp add legis-md -- uv --directory <cale> run legis-md-mcp
```

## Tool-uri

| Tool | Ce face |
|---|---|
| `search_acts(query, in_text=False, types=None, status="all", number=None, issuer=None, date_from=None, date_to=None, limit=30, lang="ro")` | Caută acte. Întoarce `{total, site_total, returned, results: [{doc_id, code, date, title, status, url}], source_url}` |
| `get_act_metadata(doc_id, lang="ro", all_amendments=False)` | Emitent, tip, număr, dată, titlu, publicare, statut, modificări, URL, PDF |
| `get_article(doc_id, article, lang="ro")` | Textul articolului („5”, „5^1”), cu avertisment dacă actul e abrogat |
| `search_in_act(doc_id, keyword, context_chars=800, max_hits=5)` | Fragmente cu context și articolul fiecărei apariții |
| `get_act_text(doc_id, offset=0, length=20000)` | Text paginat (maxim 100 000 de caractere pe pagină) |
| `list_issuers(filter=None)` | Lista emitenților `{id, name}` |

Fiecare răspuns include `source_url`. Erorile sunt explicite: „act negăsit”,
„articolul X nu a fost găsit în actul Y”, „legis.md inaccesibil”.

Note de comportament, impuse de site (detalii în `NOTES.md`):

- `types` acceptă nume („lege”, „cod”, „hotarare”, „decret”, „ordin”, „decizie”...)
  sau ID-uri. Un nume cu mai multe ID-uri pe site (de ex. HOTĂRÂRE 39352 și 348121)
  le include pe toate.
- `issuer` se caută aproximativ; emitentul ales apare în `issuer_matched`.
- `status`: `all`, `unmodified`, `modified`, `amends`, `repealed` (sau `nemodificat`,
  `modificat`, `abrogat`). legis.md ignoră acest filtru, așa că serverul filtrează local
  după statutul din rezultate. `amends` nu se poate verifica local și întoarce un avertisment.
- `date_from` / `date_to` (data adoptării, `YYYY-MM-DD` sau `DD.MM.YYYY`): legis.md
  acceptă doar o singură dată, așa că intervalul se aplică local. Dacă cele două date
  sunt egale, data se trimite și site-ului.
- Toate datele din răspunsuri sunt în format `YYYY-MM-DD`.
- `get_act_metadata` întoarce primele 20 de modificări, plus `amendments_total`.
  Cu `all_amendments=true` întoarce lista completă.

## Cache, rate limiting, loguri

- Cache SQLite în `~/.cache/legis_md_mcp/cache.sqlite` (configurabil prin
  `LEGIS_MD_CACHE_DIR`): textul actelor 24 h, listele (emitenți, tipuri) 7 zile.
- Maximum o cerere pe secundă către legis.md. Retry cu backoff exponențial la 429, 5xx
  și erori de rețea (3 reîncercări). Timeout 30 s.
- Logurile merg pe stderr; stdout e rezervat protocolului MCP.

## Teste

```
uv run pytest                # teste unitare, fără rețea (fixture-uri în tests/fixtures/)
uv run pytest -m network     # teste de integrare pe legis.md real
```

Inspectarea serverului:

```
npx @modelcontextprotocol/inspector uv --directory <cale> run legis-md-mcp
```

## Structură

- `src/legis_md_mcp/parsers.py`: parsere HTML/JSON pure
- `src/legis_md_mcp/client.py`: HTTP (sesiuni, rate limiting, retry, detectarea challenge-ului)
- `src/legis_md_mcp/cache.py`: cache pe disc
- `src/legis_md_mcp/service.py`: logica tool-urilor
- `src/legis_md_mcp/server.py`: serverul MCP (SDK-ul oficial `mcp`, `MCPServer`)
- `scripts/probe*.py`: scripturile de investigare din pasul 0
- `NOTES.md`: rezultatele investigației
