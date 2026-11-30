# NOTES: investigarea legis.md (pasul 0)

## Stare: NEFINALIZAT

Pasul 0 nu s-a putut finaliza din mediul cloud în care a fost scris proiectul.
Concluziile despre endpoint-uri, parametri și formatul răspunsurilor lipsesc
până la rularea `scripts/probe.py` de pe o conexiune care trece de Cloudflare.

## Ce s-a verificat (30.11.2026, dintr-un container cloud, IP de datacenter, Cloudflare POP `IAD`)

Toate cererile către `www.legis.md` și `legis.md` primesc **HTTP 403** cu
antetul `cf-mitigated: challenge` și pagina „Just a moment...” (Cloudflare
managed challenge, `cType: 'managed'`). Exemplu brut: `tests/fixtures/cloudflare_challenge.html`.

| Cerere | Rezultat |
|---|---|
| `GET /` | 403, challenge |
| `GET /robots.txt` | 403, challenge |
| `GET /cautare/getResults?search_string=...&tip[]=39351&search_type=1&document_status=0&lang=ro` | 403, challenge, 0 linkuri `doc_id` |
| `GET /cautare/justicejs` | 403, challenge |
| `GET /cautare/getAjaxContent`, `GET /cautare/getTotal` | 403, challenge |
| `GET /cautare/getResults?doc_id=155899&lang=ro` | 403, challenge |
| `GET /cautare/downloadpdf/155899`, `/downloadpdf_act/155899` | 403, challenge |

Clienți încercați, toți cu același rezultat:
- curl cu User-Agent Chrome 130, `Accept`, `Accept-Language: ro-RO`
- httpx cu aceleași antete, apoi cu User-Agent-ul implicit httpx
- Chromium headless (Playwright), așteptare 30 s: pagina rămâne „Just a moment...”

Challenge-ul se aplică pe toată zona, inclusiv `robots.txt`, deci nu depinde de
endpoint sau de user-agent. Cel mai probabil depinde de reputația IP-ului
(datacenter). Asta e o deducție, nu un fapt verificat.

Necunoscut încă:
- dacă legis.md aplică challenge-ul și IP-urilor rezidențiale sau din Moldova
  pentru clienți non-browser (verificarea ta din browser nu răspunde la asta: un
  browser real rezolvă challenge-ul automat, adesea fără să-l vezi);
- toate punctele din secțiunea „Ce NU știu” a specificației.

## Pasul următor

De rulat pe mașina pe care va funcționa serverul MCP:

```
uv sync
uv run python scripts/probe.py
```

Scriptul salvează în `tests/fixtures/`:
`search_getResults.html`, `justicejs.js`, `getAjaxContent_noparams.txt`,
`getTotal_noparams.txt`, `act_155899.html`, `home.html`, `probe_report.txt`.

Interpretare:
- Dacă `probe_report.txt` conține `cf-mitigated=challenge`, legis.md blochează
  și clienții HTTP simpli de pe acea conexiune. Atunci o abordare fără browser nu
  funcționează, iar decizia (browser automatizat sau altă sursă) e a ta.
- Dacă statusurile sunt 200, fișierele salvate sunt baza pentru parsere și
  pentru restul acestui document.
