# NOTES: investigarea legis.md (pasul 0)

## Stare: runda 1 făcută, runda 2 de rulat (`scripts/probe2.py`)

## Accesul

- Dintr-un container cloud (IP de datacenter, Cloudflare POP `IAD`), toate
  cererile primesc 403 `cf-mitigated: challenge`, inclusiv `robots.txt` și
  Chromium headless. Fixture: `tests/fixtures/cloudflare_challenge.html`.
- De pe conexiunea utilizatorului (runda 1, `tests/fixtures/probe_report.txt`):
  - httpx cu User-Agent Chrome și antete `Accept` / `Accept-Language`: **200**.
  - httpx cu User-Agent-ul implicit: **403 challenge**. Concluzie: un UA de browser e obligatoriu.
  - 5 cereri la ~1 s: toate 200, fără 429.
- Serverul trebuie să detecteze challenge-ul (`cf-mitigated` sau titlul
  „Just a moment...”) și să întoarcă eroarea „legis.md inaccesibil”.

## Căutarea (confirmat, runda 1)

Fluxul e bazat pe sesiune (CodeIgniter, cookie `ci_session`):

1. `GET /cautare/getResults?search_string=...&tip[]=...&search_type=...&document_status=...&lang=ro`
   → 200, setează `ci_session` și `__cf_bm`. HTML-ul **nu** conține rezultate (0 linkuri `doc_id`).
2. `GET /cautare/getAjaxContent` (fără parametri, același client/cookie-uri)
   → fragment HTML `<table class="table d1">` cu rezultatele căutării din sesiune.
   Pentru căutarea de test: 8 rezultate, inclusiv 155899.
   JS-ul trimite și `filter_title`, `filtru`, `f0..f20`, `mi`, `ag`, `al` (filtre
   secundare); fără ei răspunsul e complet.
3. `GET /cautare/getTotal` → text simplu cu numărul total (`8`).

Formatul unui rând (`tests/fixtures/getAjaxContent_noparams.txt`):

```html
<tr>
  <td>(LP195/2024)<br/>25-07-2024<div><font color="#00FF7F">Modificat</font></div></td>
  <td><a href="https://www.legis.md//cautare/getResults?doc_id=155899&lang=ro" target="_blank">privind protecția datelor cu caracter personal</a></td>
</tr>
```

- cod `(LP195/2024)`, data `DD-MM-YYYY`, statut opțional (`Modificat`, `Abrogat`) în `<div><font>`.
- titlul poate conține entități HTML (`&icirc;`, `&nbsp;`) și rânduri noi.
- URL-ul are `//` dublu.

## Pagina actului (confirmat, runda 1)

`GET /cautare/getResults?doc_id=155899&lang=ro` întoarce doar un schelet de
6 KB (`<title>LP195/2024</title>`) care apelează `showDetails(null, 155899)`.
Textul nu e în HTML-ul inițial. Din `justicejs.js`, `showDetails` încarcă:

- `GET /cautare/showdetails/<id>` → HTML-ul cu antetul și textul actului (**de verificat în runda 2**).

## Listele (din `justicejs.js`, de verificat în runda 2)

`<select name="emitent[]">` de pe pagina principală e gol în HTML; opțiunile
vin din JSON, de forma `{results: [{id, name_ro, ...}]}`:

- `GET /emitent/getlist`
- `GET /tip/getlist`
- `GET /document_status/getlist`
- `GET /search_type/getlist`
- `GET /publication_status/getlist`

## PDF (runda 1)

`/cautare/downloadpdf/155899` (269 434 octeți) și `/cautare/downloadpdf_act/155899`
(37 406 octeți) răspund 200 `application/pdf`, dar conținutul nu începe cu `%PDF`.
Cauza e de aflat în runda 2.

## Deschis (runda 2)

- conținutul `showdetails/<id>`: antet, statut, modificări, articole, act abrogat, id inexistent, `lang=ru`
- formatul listelor JSON
- dacă `getAjaxContent` întoarce toate rezultatele pentru căutări mari („impozit”, 556 după spec)
- dacă `getAjaxContent` fără sesiune întoarce ceva
- formatul filtrelor `nr_doc`, `datepicker1`, `document_status=4`, `search_type=2`
- primii octeți ai PDF-urilor
