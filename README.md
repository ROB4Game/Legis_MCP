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

Alternativ, fără clonare manuală (necesită acces la repository):

```
uvx --from git+https://github.com/ROB4Game/Legis_MCP legis-md-mcp
```

## Configurare

`<cale>` este calea absolută către folderul proiectului (de ex. `E:\\legis_mcp` sau
`/Users/eu/Legis_MCP`).

### Claude Desktop: pachet `.mcpb` (instalare dintr-un clic)

1. Construiți pachetul (sau descărcați artefactul `legis-md-mcpb` din GitHub Actions):

   ```
   npm install -g @anthropic-ai/mcpb
   mcpb pack . dist/legis-md.mcpb
   ```

2. Deschideți `dist/legis-md.mcpb` cu dublu clic, sau din Claude Desktop:
   Settings → Extensions → instalare din fișier.

Pachetul conține doar codul (aproximativ 93 KB). Dependențele le instalează `uv` la prima
pornire, deci `uv` trebuie să fie instalat (vezi Cerințe). Pachetul nu e semnat.
Formatul (manifest v0.4, server de tip `uv`) a fost validat cu `mcpb validate`, iar pachetul
dezarhivat a fost pornit cu comanda din manifest. Instalarea efectivă în Claude Desktop
nu am testat-o.

### Claude Desktop: configurare manuală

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

Toate tool-urile sunt marcate read-only (`readOnlyHint`), deci clienții care respectă
adnotarea nu cer confirmare la fiecare apel.

## Cum se folosește (din conversație)

Exemple de cereri către Claude:

- „Ce prevede art. 5 alin. (1) lit. b) din Legea nr. 195/2024?”
- „Arată-mi cuprinsul Codului contravențional.”
- „Ce acte au modificat Legea 195/2024 și când au intrat în vigoare?”
- „Caută hotărârile Guvernului din 2025 despre impozite, cele mai recente primele.”

Serverul oferă și trei prompturi (în Claude Desktop: butonul „+” → legis-md):
`analizeaza_articol`, `cerceteaza_subiect`, `istoric_modificari`. Actele se pot atașa
ca resurse: `legis://act/155899`, `legis://act/155899/article/5`.

## Tool-uri

| Tool | Ce face |
|---|---|
| `search_acts(query, in_text, types, status, number, issuer, date_from, date_to, limit=30, lang, offset=0, sort="relevance")` | Caută acte; paginare cu `offset`/`next_offset`, sortare `date_desc` / `date_asc` |
| `find_act(reference)` | doc_id după referință: „Legea nr. 195/2024”, „LP195/2024”, „LP160 din 30.07.26”, „HG717 din 12.11.2025” |
| `get_act_metadata(doc_id, lang, all_amendments=False)` | Nume pentru citare, emitent, tip, număr, dată, titlu, publicare, statut, versiuni, modificări `{text, code, date, in_force, doc_id}` |
| `list_versions(doc_id)` | Versiunile pe ani (fiecare cu doc_id), cu cea curentă marcată |
| `get_outline(doc_id, lang, include_articles=True)` | Cuprins: cărți, titluri, capitole, secțiuni, articole |
| `get_article(doc_id, article, lang, alin, lit)` | Articol sau subdiviziune („5”, „5^1”, „5 alin. (1) lit. b)”, „pct. 3”, „anexa nr. 1 pct. 3”), cu citare formatată |
| `get_articles(doc_id, articles, lang)` | Mai multe articole: „1-5, 7, 12^1” (maximum 50) |
| `search_in_act(doc_id, keyword, context_chars=800, max_hits=5, lang)` | Fragmente cu context, articol și citare pentru fiecare apariție |
| `get_act_text(doc_id, offset=0, length=20000, lang)` | Text paginat (maximum 100 000 de caractere pe pagină) |
| `list_issuers(filter)` | Lista emitenților `{id, name}` |

Fiecare răspuns conține `source_url`; răspunsurile despre un act conțin și `retrieved_at`
și, unde e cazul, `warnings`:

- actul este ABROGAT;
- doc_id-ul cerut este o versiune veche (cu doc_id-ul versiunii curente);
- legis.md e inaccesibil și textul vine din cache (cu data descărcării).

Erorile sunt explicite: „act negăsit”, „articolul X nu a fost găsit în actul Y”,
„legis.md inaccesibil”, „formatul paginii actului nu a fost recunoscut”.

Rezultatele vin atât ca `structuredContent` (JSON), cât și ca text JSON.

### Comportament impus de site (detalii în `NOTES.md`)

- `types` acceptă nume („lege”, „cod”, „hotarare”, „Legea”, „Hotărârea”...) sau ID-uri.
  Un nume cu mai multe ID-uri pe site (de ex. HOTĂRÂRE 39352 și 348121) le include pe toate.
- `issuer` se caută aproximativ; emitentul ales apare în `issuer_matched`.
- `status`: legis.md ignoră acest filtru, așa că serverul filtrează local după statutul din
  rezultate. `amends` nu se poate verifica local și întoarce un avertisment.
- `date_from` / `date_to`: legis.md acceptă o singură dată, deci intervalul se aplică local.
- Versiunile: legis.md ține câte un doc_id pentru fiecare an în care actul s-a schimbat,
  inclusiv ani din viitor (modificări care intră în vigoare mai târziu). „Versiunea curentă”
  este cea cu anul cel mai mare care nu depășește anul curent.
- doc_id-ul unei modificări e completat direct doar pentru actul modificator legat în textul
  actului (de regulă cel mai recent). Pentru celelalte, `find_act` cu codul modificării.
- Hotărâri și regulamente (fără articole): punctele sunt „N.”, subpunctele „N)”. Numerotarea
  reîncepe în fiecare anexă, deci „pct. 3” înseamnă punctul din hotărâre, iar
  „anexa nr. 1 pct. 3” punctul din anexa 1. O anexă începe după semnătura hotărârii, la
  „Anexa nr. N” sau la „Aprobat ...” (regulament aprobat fără etichetă: „anexa pct. N”).
  Testat pe 5 hotărâri reale (`scripts/probe5.py`).
- Datele din răspunsuri sunt în format `YYYY-MM-DD`.

## Cache, rate limiting, loguri

- Cache SQLite în `~/.cache/legis_md_mcp/cache.sqlite` (configurabil prin
  `LEGIS_MD_CACHE_DIR`): textul actelor 24 h, listele 7 zile, căutările 1 h.
  Dacă legis.md e inaccesibil, se servește copia din cache chiar expirată, cu avertisment.
- Maximum o cerere pe secundă către legis.md. Retry cu backoff exponențial la 429, 5xx
  și erori de rețea (3 reîncercări). Timeout 30 s.
- Logurile merg pe stderr; stdout e rezervat protocolului MCP.

## Teste

```
uv run pytest                # teste unitare, fără rețea (fixture-uri în tests/fixtures/)
uv run pytest -m network     # teste de integrare pe legis.md real
```

Testele fără rețea rulează și în GitHub Actions (`.github/workflows/tests.yml`).
Testele de rețea trebuie rulate de pe o conexiune pe care legis.md nu o blochează;
rulate periodic, ele semnalează schimbările de format ale site-ului.

Inspectarea serverului:

```
npx @modelcontextprotocol/inspector uv --directory <cale> run legis-md-mcp
```

## Structură

- `src/legis_md_mcp/parsers.py`: parsere HTML/JSON pure
- `src/legis_md_mcp/client.py`: HTTP (sesiuni, rate limiting, retry, challenge, cache)
- `src/legis_md_mcp/cache.py`: cache pe disc
- `src/legis_md_mcp/service.py`: logica tool-urilor
- `src/legis_md_mcp/server.py`: serverul MCP (SDK-ul oficial `mcp` 2.x, `MCPServer`)
- `scripts/probe*.py`: scripturile de investigare a site-ului
- `NOTES.md`: rezultatele investigației
