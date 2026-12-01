# legis-md-mcp

Server MCP local (stdio) care interoghează direct [legis.md](https://www.legis.md),
Registrul de stat al actelor juridice al Republicii Moldova, fără browser.
Se folosește din Claude Desktop sau Claude Code.

## Instalare de la zero

Repository-ul este privat: pentru varianta B aveți nevoie de acces pe GitHub (colaborator)
sau de o arhivă cu codul; pentru varianta A, de fișierul `.mcpb`.

### 1. Ce trebuie instalat înainte

- **Claude Desktop** sau **Claude Code**.
- **[uv](https://docs.astral.sh/uv/)**, care instalează Python-ul potrivit și dependențele.

  Windows (PowerShell):

  ```
  powershell -ExecutionPolicy ByPass -c "irm https://astral.sh/uv/install.ps1 | iex"
  ```

  macOS / Linux (Terminal):

  ```
  curl -LsSf https://astral.sh/uv/install.sh | sh
  ```

  Închideți terminalul, deschideți altul și verificați cu `uv --version`.
- **O conexiune obișnuită** (acasă, birou). De pe servere cloud (IP-uri de datacenter),
  Cloudflare blochează legis.md și serverul răspunde „legis.md inaccesibil”. Detalii în `NOTES.md`.

### 2. Varianta A: pachetul `.mcpb` (doar Claude Desktop)

1. Obțineți `legis-md.mcpb`: artefactul `legis-md-mcpb` din GitHub Actions, sau construiți-l din cod:

   ```
   npm install -g @anthropic-ai/mcpb
   mcpb pack . dist/legis-md.mcpb
   ```

2. Deschideți fișierul cu dublu clic, sau din Claude Desktop: Settings → Extensions → instalare din fișier.
3. La prima pornire, `uv` descarcă dependențele (poate dura un minut).

Pachetul conține doar codul (aproximativ 95 KB) și nu e semnat. Formatul (manifest v0.4, server
de tip `uv`) e validat cu `mcpb validate`, iar pachetul dezarhivat pornește cu comanda din manifest.
Instalarea efectivă în Claude Desktop nu a fost testată; dacă nu merge, folosiți varianta B.

### 3. Varianta B: din cod (Claude Desktop sau Claude Code)

Descărcați și pregătiți proiectul:

```
git clone https://github.com/ROB4Game/Legis_MCP.git
cd Legis_MCP
uv sync
```

Fără git: pe GitHub, Code → Download ZIP, dezarhivați, apoi rulați `uv sync` în folder.
Rețineți calea completă a folderului (de ex. `E:\legis_mcp` sau `/Users/nume/Legis_MCP`);
mai jos ea apare ca `<cale>`.

**Claude Desktop**: Settings → Developer → Edit Config deschide `claude_desktop_config.json`.
Adăugați:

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

- Pe Windows, în JSON, backslash-ul se scrie dublu: `"E:\\legis_mcp"`.
- Dacă fișierul are deja alte servere, adăugați doar blocul `"legis-md": {...}` în `mcpServers`.
- Închideți complet Claude Desktop și redeschideți-l.

**Claude Code**: o singură comandă în terminal:

```
claude mcp add legis-md -- uv --directory <cale> run legis-md-mcp
```

Alternativă netestată, fără clonare manuală (necesită acces la repository):
`uvx --from git+https://github.com/ROB4Game/Legis_MCP legis-md-mcp`.

### 4. Verificare

- În Claude Desktop, `legis-md` apare printre conectori, cu 10 tool-uri. În Claude Code,
  comanda `/mcp` îl arată conectat.
- Test: întrebați „Ce prevede art. 5 din Legea nr. 195/2024?”. Răspunsul trebuie să înceapă cu
  „Articolul 5. Principiile prelucrării” și să conțină linkul spre legis.md.

Toate tool-urile sunt marcate read-only (`readOnlyHint`), deci clienții care respectă adnotarea
nu cer confirmare la fiecare apel.

### 5. Utilizare

Scrieți normal, în română; Claude alege tool-urile potrivite.

| Ce vreți | Exemplu de întrebare |
|---|---|
| Un articol sau o subdiviziune | „Citează art. 5 alin. (1) lit. b) din Legea 195/2024.” |
| Un punct dintr-o hotărâre | „Ce spune pct. 3 din anexa nr. 1 la HG 693/2018?” |
| Cuprinsul unui act | „Arată-mi structura Codului contravențional.” |
| Căutare | „Caută hotărârile Guvernului din 2025 despre impozite, cele mai noi primele.” |
| Modificări | „Ce acte au modificat Legea 195/2024 și când au intrat în vigoare?” |
| Versiuni | „Ce prevedea art. 5 în versiunea din 2024?” |
| Unde apare un termen | „În ce articole din Legea 195/2024 apare «consimțământ»?” |
| Descărcare | „Descarcă Legea 195/2024 în PDF.” / „Salvează Codul contravențional ca Markdown.” |

În Claude Desktop există și trei prompturi gata făcute (butonul „+” → legis-md):
`analizeaza_articol`, `cerceteaza_subiect`, `istoric_modificari`. Actele se pot atașa ca
resurse: `legis://act/155899`, `legis://act/155899/article/5`.

Fiecare răspuns conține:

- textul exact de pe legis.md (nu reformulat din memorie);
- citarea formatată (de ex. „art. 5 alin. (1) lit. b) din Legea nr. 195/2024”);
- linkul sursă;
- avertismente, dacă actul e abrogat, dacă e o versiune veche sau dacă textul vine din cache
  pentru că legis.md e inaccesibil.

### 6. Probleme frecvente

- **„uv nu este recunoscut”**: redeschideți terminalul. În config-ul Claude Desktop, folosiți
  calea completă la `uv` (de ex. `C:\\Users\\<nume>\\.local\\bin\\uv.exe`).
- **„legis.md inaccesibil: Cloudflare...”**: conexiunea e blocată (VPN, server cloud);
  încercați de pe altă rețea.
- **Serverul nu apare în Claude Desktop**: verificați JSON-ul (virgule, backslash dublu) și
  reporniți complet aplicația.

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
| `export_act(doc_id, format="markdown", lang, directory, pdf_kind="text", return_content=False)` | Salvează actul pe calculator: `markdown` (generat din text, cu metadate și titluri pentru capitole, articole, anexe) sau `pdf` (PDF-ul oficial; `pdf_kind="fisa"` pentru fișa actului) |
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

## Export PDF și Markdown

- Fișierele se salvează în `LEGIS_MD_EXPORT_DIR`, altfel în `~/Downloads/legis_md`
  (sau `~/legis_md`, dacă nu există `Downloads`), ori în folderul dat prin `directory`
  (trebuie să existe). Numele: `Legea_nr_195_2024_155899.md`, `..._155899.pdf`, `..._155899_fisa.pdf`.
- PDF-ul e cel oficial de pe legis.md. Fișierele de pe site au câțiva octeți înaintea antetului
  `%PDF` (46 la verificare); serverul îi elimină, iar un răspuns fără `%PDF` e raportat ca eroare.
  PDF-ul e disponibil doar în română (varianta rusă nu a fost verificată).
- Markdown-ul e generat din același text pe care îl folosesc celelalte tool-uri; numerele de punct
  („1.”) sunt escapate, ca să nu fie renumerotate ca liste.
- `export_act` e singurul tool care nu e read-only (scrie un fișier), deci clientul poate cere
  confirmare înainte de apel.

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
