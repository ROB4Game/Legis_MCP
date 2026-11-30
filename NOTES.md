# NOTES: investigarea legis.md (pasul 0)

Stare: **finalizat**. Trei runde: `scripts/probe.py`, `probe2.py`, `probe3.py`;
rapoarte în `tests/fixtures/probe_report.txt`, `probe2_report.txt`, `probe3_report.txt`.

Toate fixture-urile din `tests/fixtures/` au fost descărcate de pe conexiunea
utilizatorului (IP rezidențial), cu httpx.

## 1. Accesul

- Din cloud (IP de datacenter, Cloudflare POP `IAD`): 403 `cf-mitigated: challenge`
  pe tot domeniul, cu orice client, inclusiv Chromium headless.
  Fixture: `cloudflare_challenge.html`.
- De pe conexiunea utilizatorului:
  - httpx cu User-Agent Chrome + `Accept` + `Accept-Language`: 200 pe toate endpoint-urile.
  - httpx cu User-Agent implicit: **403 challenge**. User-Agent-ul de browser e obligatoriu.
  - 5 cereri la ~1 s: toate 200, fără 429.
- Detectarea challenge-ului: antetul `cf-mitigated: challenge` sau `<title>Just a moment...</title>`.
  Serverul răspunde atunci cu „legis.md inaccesibil”.

## 2. Căutarea

Bazată pe sesiune (CodeIgniter, cookie `ci_session`). Fluxul, cu **același** client:

1. `GET /cautare/getResults?<parametrii formularului>` → 200, setează `ci_session`.
   HTML-ul nu conține rezultate.
2. `GET /cautare/getAjaxContent` (fără parametri) → fragment HTML cu **toate**
   rezultatele, fără paginare: „impozit” → 556 linkuri `doc_id` (220 KB).
   Parametrii trimiși de JS (`filter_title`, `filtru`, `f0..f20`, `mi`, `ag`, `al`) nu schimbă nimic.
3. `GET /cautare/getTotal` → text simplu cu totalul (`556`).

Fără sesiune, `getAjaxContent` întoarce o notă PHP („Undefined index: search_type”)
și „Nu exista rezultate” (`getAjaxContent_nosession.html`).

Parametrii formularului `getResults` (din `home.html`): `search_string`,
`search_type` (1 titlu, 2 text), `document_status`, `tip[]`, `emitent[]`, `nr_doc`,
`datepicker1` (data adoptării, `DD.MM.YYYY`), `publication_status`, `nr`
(nr. Monitorului), `publish_date`, `lang`.
**Nu există interval de date.** `date_from`/`date_to` se pot aplica doar local,
pe data din rezultate. Dacă sunt egale, se poate trimite `datepicker1`.

**Filtrele persistă în sesiune** (runda 3): după o căutare cu `datepicker1`, o căutare
nouă fără `datepicker1` în aceeași sesiune păstrează data (1b: 1 rezultat). Trimițând
toate câmpurile, inclusiv cele goale, filtrele se resetează (1c: 8). Concluzie: **fiecare
operație folosește un client nou** (cookie jar nou) și trimite toate câmpurile.

Filtre verificate:
- `nr_doc=195&tip[]=39351` → 17 rezultate, inclusiv 155899
- `datepicker1=25.07.2024&tip[]=39351` → 11 (sesiune curată)
- `emitent[]=39344` (PARLAMENTUL) → 8; `emitent[]=39303` (GUVERNUL) → 0. Funcționează.
- `search_type=2` („operator”, lege) → 631. Funcționează.
- `nr_doc=218&tip[]=39350` → 1 (Codul contravențional, doc_id 157379)
- **`document_status` nu are efect**: 0, 2 și 4 întorc aceleași 8 rezultate (2a–2c).
  Serverul MCP îl trimite totuși, dar filtrează și local după statutul din rând
  (`Modificat` / `Abrogat` / lipsă). Valoarea 3 (modifică/abrogă alt act) nu se poate
  filtra local; se returnează un avertisment.
- `lang=ru` cu un termen rusesc („защите персональных данных”) întoarce aceleași 8
  rezultate ca în română. Nu e clar dacă căutarea în rusă funcționează diferit.

Formatul unui rând:

```html
<tr>
  <td>(LP195/2024)<br/>25-07-2024<div><font color="#00FF7F">Modificat</font></div></td>
  <td><a href="https://www.legis.md//cautare/getResults?doc_id=155899&lang=ro" target="_blank">privind protecția datelor cu caracter personal</a></td>
</tr>
```

Codul e între paranteze, data e `DD-MM-YYYY`, statutul opțional (`Modificat` / `Abrogat`)
e într-un `<div><font>`. Titlul conține entități HTML și rânduri noi.

## 3. Actul

- `GET /cautare/getResults?doc_id=<id>&lang=ro` → schelet de 6 KB, fără text;
  apelează `showDetails(null, id)`.
- `GET /cautare/showdetails/<id>` → tot actul (155899: 418 KB). Conține:
  - **„Fişa actului juridic”**: un `<table>` în `#contentdoc_act` cu rânduri
    eticheta/valoare: `Denumirea deplină actuală`, `TIPUL: ACT/DOCUMENT`,
    `Data adoptării`, `Data publicării`, `Modalitatea de publicare`
    (`Publicat : 23.08.2024 în MONITORUL OFICIAL Nr. 367-369 art. 574`),
    `Data intrării în vigoare`, `Data modificării/...` (o modificare pe linie, de forma
    `LP160 din 30.07.26, MO382-385/20.08.26 art.404; în vigoare 23.08.26`),
    `Data abrogării` (`-` sau o dată), `Autoritatea emitentă`. Aceasta e sursa
    principală pentru metadate.
  - Versiuni pe ani: `<ul class="list-years">` cu `showDetails(null, '<alt id>')`
    (155899: 2026 → 155899, 2024 → 144681).
  - Textul: `<div id="contentdoc">`; antet în `<h4>` (emitent, `LEGE Nr. 195 din 25-07-2024`,
    titlu, `Publicat : ...`), apoi câte un `<p>` pe alineat.
  - Primele `<p>` (roșii) conțin statutul: actul în vigoare modificat are
    `MODIFICAT`, apoi modificările; actul abrogat (26030) are
    `Abrogată prin LP133 din 08.07.11, ...`. Cuvântul `ABROGAT` nu apare în 26030;
    statutul se deduce din `Data abrogării` ≠ `-`.
  - Articolele: `Articolul 5.` în `<strong>`, urmat de `&nbsp;Principiile prelucrării`.
    Textul extras: `Articolul 5. Principiile prelucrării`. În actele vechi
    titlul poate lipsi (26030: `Articolul 1. Scopul legii`, `Articolul 14.`).
  - Exponenții sunt `<sup>1</sup>` (de ex. `art. 74<sup>1</sup>`) și se redau ca `74^1`.
- `showdetails/<id inexistent>` → redirect la `/index.php`, 200, pagina principală.
  Detectare: redirect / lipsa `#contentdoc`.
- **Limba se setează în sesiune** prin `getResults?doc_id=<id>&lang=ru`; apoi
  `showdetails/<id>` întoarce textul rusesc (155899: 539 KB, `Статья` ×90, `Articolul` ×0).
  `showdetails/<id>?lang=ru` singur e ignorat. O sesiune nouă are implicit `ro`.
  Fixture: `showdetails_155899_ru.html`. Fișa are aceleași 10 rânduri, în aceeași
  ordine, cu etichete rusești (`Карточка документа`, `ЗП160 от 30.07.26 ...`).
  Articolele încep cu `Статья N.`.
- Articole cu exponent (Codul contravențional, 157379, 2,4 MB): 255 de antete de
  forma `Articolul 16<sup>1</sup>.` + `&nbsp;Răspunderea contravențională`.
  Textul `^1` nu apare literal; se obține din `<sup>`.

## 4. Listele (JSON, `Content-Type: text/html`)

**Necesită sesiune**: fără cookie, `/<name>/getlist` răspunde cu 404 nginx (548 B).
După orice cerere anterioară în același client (de ex. `GET /`) răspunde 200.
Verificat de pe conexiunea utilizatorului, după testele de integrare. Clientul face
întâi `GET /`, apoi `getlist`.

Format `{"results": [{"id": "...", "name_ro": "...", ...}]}`:

| Endpoint | Elemente | Exemplu |
|---|---|---|
| `/emitent/getlist` | 227 | `{"id":"334032","name_ro":"ACADEMIA DE ȘTIINȚE","name_ru":"...","parent_id":"0","sort_order":"99"}` |
| `/tip/getlist` | 110 | `{"id":"39349","name_ro":"CONVENŢIE"}`. Există nume duplicate: HOTĂRÂRE 39352/348121, DECIZIE 39373/328655/348119, REGULAMENT 39353/333046 |
| `/document_status/getlist` | 5 | 0 Toate, 1 Nu a avut modificari, 2 A fost modificat, 3 Modifica/abroaga, 4 Abrogat |
| `/search_type/getlist` | 2 | 1 titlu, 2 text |
| `/publication_status/getlist` | 9 | 0 TOATE, 36149 MONITORUL OFICIAL, ... (JS trimite `name_ro`, nu `id`) |

## 5. PDF

`/cautare/downloadpdf/<id>` (text, 269 KB) și `/cautare/downloadpdf_act/<id>`
(fișa, 37 KB): 200 `application/pdf`, `Content-Disposition: attachment`. Fișierul are
46 de octeți de gunoi înainte de `%PDF`. Serverul MCP întoarce doar URL-ul.

## 6. Observații din parsare

- Codurile din rezultate pot conține litere chirilice identice vizual cu cele latine
  (Codul contravențional: `CС218/2008`, cu `С` chirilic). Se întorc nemodificate.
- Antetele lungi de articol sunt rupte pe două linii prin `<br>` (de ex.
  `Articolul 16^1. Răspunderea contravențională` / `a proprietarului vehiculului`).
- Data din rezultatele căutării e data adoptării (LP195/2024 → 25-07-2024), deși antetul
  coloanei spune „Data publicarii”.
- `/cautare/getResults?doc_id=155899` are versiuni pe ani (2026 → 155899, 2024 → 144681).
  Serverul folosește doc_id-ul primit, fără să urmărească versiunile.

## 7. Runda 4 (`probe4_report.txt`): versiuni, găsirea după cod, hotărâri

- **Versiuni.** Fiecare `showdetails/<id>` conține `<ul class="list-years">` cu toate versiunile
  actului (`<li class="active" id="year2026">` + `showDetails(null, '<doc_id>')`). Fiecare versiune
  are doc_id propriu și conține lista completă, cu `active` pe ea însăși.
  - LP195/2024: 2026 → 155899, 2024 → 144681. Versiunea 2024 nu are modificări în fișă
    și nici linia `MODIFICAT`.
  - Codul contravențional: 21 de versiuni, inclusiv 2027, 2028 și 2030 (modificări care intră
    în vigoare mai târziu). Căutarea întoarce versiunea 2026 (157379).
  - O versiune veche a unui act abrogat (26028, 2007) are tot data abrogării în fișă.
- **Găsirea după cod.** `nr_doc` + `datepicker1`, fără tip, întoarce exact actul:
  LP160 din 30.07.26 → 155902; LP255 din 29.10.26 → 157364; LP133 din 08.07.11 → 148996;
  HG717 din 12.11.2025 → 151576. Doar `nr_doc=195`, fără tip și fără dată → 129 de rezultate
  (LP195/2026, HG195/2026, OSV195/2026...), deci e nevoie de prefix și an pentru a alege.
- **Linkuri în text.** Singurul link `doc_id=` din textul actului e în antetul roșu: cel mai
  recent act modificator (155899 → 155902; 157379 → 157364) sau actul care abrogă (26030 → 10607,
  „Abrogată prin LP133 ...”). Trimiterile din corpul textului nu au linkuri.
- **Hotărâri.** HG717/2025 (151576, 11 KB) nu are nici articole, nici puncte numerotate: un singur
  paragraf dispozitiv. Titlul din fișă e împărțit în mai multe `<strong>` separate de `<br>`.
- **Constituția** (tip 39367) → 5 rezultate; cea în vigoare e CRM1/1994 (145723).

## 8. Runda 5 (`probe5_report.txt`): hotărâri cu puncte

- Punctele hotărârii sunt „N.” (și „N^1.”); enumerările din interior sunt „N)”.
- După semnătură („PRIM-MINISTRU ...”, „Nr. 697. Chişinău, ...”) urmează anexele: „Anexa nr. 1”,
  „Anexa nr. 2^1”... sau, la HG697/2014 (152473), „Aprobat / prin Hotărîrea ...” fără etichetă de anexă.
- Numerotarea punctelor reîncepe în fiecare anexă (în 154927: punctele 1–10 apar de mai multe ori).
- HG970/2018 (109151) are „Anexa nr. 7”, „Anexa nr. 8” înainte de semnătură: sunt texte citate
  (anexe noi introduse în alt act), nu anexe ale hotărârii. De aceea anexele se caută doar după semnătură.
