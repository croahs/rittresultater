# Publisering på Cloudflare Pages

Dashbordet er en statisk side (Vite, React og TypeScript) i mappen `web/`. Den leser JSON-filer som ligger i repoet. Unntakene er lagrede watt fra andre ryttere og køen for «Hent alle mine ritt», som ligger i en liten database (steg 5 og 6). Siden virker også uten den. Det trengs ingen API-nøkler ved bygging.

## Slik henger det sammen

- `python3 rivals.py` skriver `data/riders/` (søkeindeks og alle ryttere, i 64 filer) og `data/races.json`.
- `python3 export_web.py` skriver `data/site/` (din egen profil med watt og poengritt, sesongklipp og `site.json`).
- `pnpm build` i `web/` kopierer det siden trenger fra `data/` inn i siden (`web/scripts/copy-data.mjs`: `site/`, `riders/`, `races.json`, `summary.json`, `videos.json`, `land/`, og `ids.json` laget fra `aliases.json`) og bygger til `web/dist/`.
- Byggingen på Cloudflare kjører bare det siste steget. Den gjør ingen nettverkskall mot Turritt eller intervals.icu, og ingenting fra `.env` eller `INTERVALS_API_KEY` havner i siden.
- `web/public/_headers` følger med i bygget. Den setter sikkerhetshoder og caching. Siden er offentlig og kan indekseres av søkemotorer.
- Node-versjonen er låst med `web/.nvmrc` (22), og pnpm-versjonen med `packageManager` i `web/package.json`.

Innhold i `web/public/_headers`:

```
/*
  X-Content-Type-Options: nosniff
  Referrer-Policy: strict-origin-when-cross-origin
  Permissions-Policy: geolocation=(), camera=(), microphone=()
  Content-Security-Policy: default-src 'self'; script-src 'self' https://challenges.cloudflare.com; style-src 'self' 'unsafe-inline' https://fonts.googleapis.com; font-src https://fonts.gstatic.com; img-src 'self' data:; connect-src 'self' https://intervals.icu; frame-src https://www.youtube-nocookie.com https://challenges.cloudflare.com; frame-ancestors 'none'; base-uri 'self'; form-action 'self'
/data/*
  Cache-Control: public, max-age=300
/assets/*
  Cache-Control: public, max-age=31536000, immutable
```

`Content-Security-Policy` sørger for at siden bare kan kjøre egne skript (og Turnstile-robotsjekken), bare bygge inn YouTube-videoer (`youtube-nocookie.com`) og bare snakke med intervals.icu. Det beskytter API-nøkkelen som en rytter limer inn. Legger du til en ny tjeneste, må den også legges inn her.

## Bygg og test lokalt

```
cd web
pnpm install
pnpm dev        # utviklingsserver på http://localhost:5173
pnpm build      # det samme som Cloudflare kjører, resultat i web/dist
pnpm preview    # server web/dist på http://localhost:4173
```

Etter nye ritt: kjør `python3 build.py …`, `python3 rivals.py` og `python3 export_web.py` i roten, og commit `data/`.

## 1. Opprett Pages-prosjektet (cirka 5 minutter)

1. Lag en gratis konto på https://dash.cloudflare.com/sign-up, eller logg inn.
2. Gå til **Workers & Pages → Create → Pages → Connect to Git**.
3. Koble til GitHub og gi Cloudflare tilgang til bare `croahs/rittresultater`.
4. Fyll inn innstillingene for byggingen:
   - **Project name:** `rittresultater` (gir adressen `rittresultater.pages.dev`)
   - **Production branch:** `main`
   - **Framework preset:** None (eller Vite)
   - **Root directory (advanced):** `web`
   - **Build command:** `pnpm install --frozen-lockfile && pnpm build`
   - **Build output directory:** `dist`
   - Hvis bygget klager på Node-versjonen: legg inn miljøvariabelen `NODE_VERSION` = `22`.
5. Trykk **Save and Deploy**.

Fra nå av publiseres hver push til `main` automatisk. Andre grener får hver sin forhåndsvisning på `<gren>.rittresultater.pages.dev`.

**Viktig:** Gjør steg 2 før du deler adressen med noen. Adressen er åpen fra første bygg.

## 2. Hold siden privat til du er klar (Cloudflare Access)

Innstillingen «Enable access policy» på selve Pages-prosjektet beskytter bare forhåndsvisningene, ikke hovedadressen. Hovedadressen må derfor beskyttes med en egen Access-applikasjon:

1. Gå til **Zero Trust** i Cloudflare-dashbordet og velg Free-planen (gratis opptil 50 brukere). Cloudflare kan be om et betalingskort selv på gratisplanen.
2. Gå til **Access → Applications → Add an application → Self-hosted**.
   - **Application name:** Rittresultater
   - **Domain:** `rittresultater.pages.dev`. Legg også til `*.rittresultater.pages.dev`, som dekker forhåndsvisningene.
3. Legg til en policy:
   - **Action:** Allow
   - **Include → Emails:** e-postadressen din, og eventuelt andre som skal få se siden før lansering.
4. Innloggingsmetode: «One-time PIN» er skrudd på som standard, og da får du en kode på e-post.
5. Lagre, og åpne `https://rittresultater.pages.dev` i et privat nettleservindu. Du skal få Cloudflares innloggingsside, ikke dashbordet.

### Reserveløsning uten Zero Trust

Hvis Zero Trust-registreringen er et hinder, kan en liten Pages Function i `functions/_middleware.js` kreve et passord (Basic auth) før siden vises. Passordet legges da inn som en miljøvariabel i Pages-prosjektet. Det er enklere å sette opp, men svakere enn Access.

## 3. Lansering (når du er fornøyd)

1. Slett Access-applikasjonen, eller endre policyen til **Everyone**.
2. Valgfritt: legg til eget domene under **Custom domains** i Pages-prosjektet.
3. Lenker til dine egne økter i intervals.icu er skjult som standard. Vil du vise dem, sett `"activity_links": True` i `site.json`-linja i `export_web.py`.

Watt for andre ryttere: på Utvikling kan en rytter lime inn sin egen API-nøkkel fra intervals.icu. Nettleseren henter da watt for rittene direkte fra intervals.icu og regner ut NP for selve rittet. Nøkkelen sendes bare til intervals.icu, lagres ikke, og tallene forsvinner når siden lukkes. Ingenting av dette går via Cloudflare, med mindre rytteren velger å lagre (steg 5): da sender siden nøkkelen til `/api/power`, som sjekker den hos intervals.icu uten å lagre den.

Før lansering bør du vite dette:
- Siden viser andre rytteres navn og innbyrdes oppgjør. Resultatene er offentlige hos Turritt, men sammenstillingen er ny. Kontaktadressen står i `"contact"` i `site.json`-linja i `export_web.py` og vises nederst på siden, slik at folk kan be om retting eller fjerning.
- Kartbakgrunnen i sesongklippet er forenklede landpolygoner fra OpenStreetMap (ODbL) lagret som egne statiske JSON-celler i `data/land/` (`tools/land_cells.py`), uten eksterne kartfliser. Kildehenvisningen «© OpenStreetMap» vises nederst i kartet. Kartet dekker Norge; ritt i utlandet får tom bakgrunn.

## 4. Nye ritt

Når nye data committes til `main`, bygger Cloudflare siden på nytt av seg selv.

Jobben `.github/workflows/update-data.yml` kjører hver mandag klokka 05:00 UTC. Den henter nye plasseringer, oppdaterer rivaler og sidedata, committer og pusher til `main`.

- **Watt:** legg inn API-nøkkelen din som repo-secret. Gå til **Settings → Secrets and variables → Actions → New repository secret**, med navn `INTERVALS_API_KEY`. Uten nøkkelen oppdateres plasseringene likevel, og watt blir stående som før.
- **Kjør nå:** under **Actions → Update race data → Run workflow** kan du starte jobben med en gang.
- **Beskyttet `main`:** jobben pusher rett til `main`. Slår du på branch protection som krever PR, stopper den. Da må jobben lage en PR i stedet.

## 5. Lagre andres watt, fart og GPS-spor (valgfritt, cirka 3 minutter)

Uten dette steget kan andre ryttere hente wattene sine i nettleseren, men tallene forsvinner når de lukker siden. Med steget får de et avkrysningsfelt, «Lagre … på siden», som er av som standard. Krysser de av, blir watt, fart og GPS-spor per ritt liggende, og de får sitt eget sesongklipp. Wattene vises bare for andre hvis rytteren også krysser av for «Vis wattene for alle».

1. I Cloudflare-dashbordet: **Storage & Databases → D1 SQL Database → Create**. Kall den `rittresultater`.
2. Kjør database-migreringene (`web/migrations/`) mot databasen fra `web/`:
   ```
   pnpm dlx wrangler d1 migrations apply rittresultater --remote
   ```
   (Tabellene opprettes også automatisk som reserveløsning første gang per Worker-instans dersom migreringen ikke er kjørt.)
3. Gå til Pages-prosjektet og velg **Settings → Bindings → Add → D1 database**. Sett **Variable name** til `DB`, og velg databasen `rittresultater`. Gjør det for både Production og Preview.
4. Valgfritt (anbefalt): under **Settings → Variables and Secrets**, legg inn `TOKEN_SECRET` som en **Secret** (f.eks. utdata fra `openssl rand -hex 32`) til signering av korte opplastingstillatelser for GPS-spor. Uten `TOKEN_SECRET` faller serveren tilbake på en tilfeldig nøkkel lagret i D1-tabellen `meta`.
5. Trykk **Deployments → Retry deployment** på det siste bygget, eller push en endring.

Hvordan det virker (`web/functions/api/`, `web/server/lib.ts`, `web/src/saved.ts`):

- **Utregning:** Nettleseren henter turene fra rytterens intervals.icu-konto og regner ut snittwatt, NP, fart og GPS-sporet (hvert 5. sekund fra start til mål). Det er den samme koden som før. Cloudflare sin gratisplan gir en funksjon for lite CPU-tid til å lese mange ridefiler selv.
- **Hvem som kan lagre:** Serveren sjekker nøkkelen hos intervals.icu og lagrer bare når navnet på kontoen stemmer med rytterens navn i resultatlistene. Den første kontoen som lagrer for en rytter, eier rytteren. Navnet på en intervals.icu-konto kan hvem som helst endre, så navnesjekken alene stopper ikke noen som vil utgi seg for en annen.
- **Godkjenning:** Derfor vises ingenting en ny eier lagrer (watt, fart eller sesongklipp) for andre før du har godkjent eieren. Rytteren kan lagre på nytt og slette i mellomtiden, og siden sier at tallene venter på godkjenning (vis og skjul kommer når tallene vises). Eiere som fantes da godkjenningen kom, er godkjent fra før. Kjør fra `web/`:
  ```
  # ventende eiere
  pnpm dlx wrangler d1 execute rittresultater --remote --command "SELECT rider_id, athlete_id, saved_at FROM owner WHERE approved = 0 ORDER BY saved_at"
  # godkjenn én (rytterens id står i adressen, #/r/<id>)
  pnpm dlx wrangler d1 execute rittresultater --remote --command "UPDATE owner SET approved = 1 WHERE rider_id = 'r123'"
  # nullstill en feil eier og alt den har lagret
  pnpm dlx wrangler d1 execute rittresultater --remote --command "DELETE FROM power WHERE rider_id = 'r123'; DELETE FROM ride WHERE rider_id = 'r123'; DELETE FROM owner WHERE rider_id = 'r123'"
  ```
  Har siden lagt til kolonnen selv før migrering 0002 ble kjørt, feiler migreringen med «duplicate column name: approved». Arbeidet er da gjort; se kommentaren øverst i `web/migrations/0002_owner_approved.sql` for hvordan du merker den som kjørt.
- **Kontroll av tallene:** Tallene regnes ut i nettleseren, så serveren sammenligner dem med sammendraget intervals.icu har for den samme turen (hele filen). Det krever én ekstra forespørsel. Watt og fart må ligge innenfor et rimelig spenn rundt tallene for hele filen, ellers blir de ikke lagret. Det finnes også bare spor for ritt der kontoen har en tur samme dag. En rytter kan likevel justere sine egne tall litt innenfor spennet, men bare på sin egen side.
- **Beskyttelse mot roboter:** Bare lagring, vis/skjul og sletting sjekker nøkkelen mot intervals.icu. Det er begrenset til 10 ganger per time per besøkende og 200 per time totalt. GPS-sporene sendes etterpå med en signert tillatelse som varer i 30 minutter, uten nøkkel og uten nye kall til intervals.icu. Siden henter aldri noe fra Turritt, EQ Timing eller andre resultatsider når noen ber om det. Slik henting skjer bare i de planlagte jobbene i GitHub Actions, sakte og med cache. Sesongklipp fra lagrede spor (`/api/clip`) er begrenset til 60 per time per besøkende.
- **Hva som lagres:** `power` (snittwatt og NP per ritt), `ride` (fart, GPS-distanse og spor per ritt) og `owner` (hvilken intervals.icu-konto som har lagret for rytteren). API-nøkler og hele ridefiler lagres aldri. Rytterne limer inn nøkkelen hver gang de vil synce.
- **Sesongklipp:** `/api/clip?rider=…&year=…` lager klippet fra de lagrede sporene, i samme format som de faste klippfilene.
- **Vise eller skjule watt:** Hver rytter velger selv. Wattene lagres skjult med mindre rytteren krysser av for «Vis wattene for alle». Under grafen kan rytteren vise eller skjule dem senere med samme nøkkel. Skjulte watt blir liggende lagret, men siden sender dem ikke til andre. Fart og sesongklipp vises uansett.
- **Sletting:** Under grafen står «Slett lagrede watt og spor». Den krever den samme nøkkelen, og sletter alt den intervals.icu-kontoen har lagret for rytteren.
- **Robotsjekk på forespørsler:** «Hent alle mine ritt» og «Fant du deg ikke?» legger en rad i køen. Med Turnstile satt opp (under) må nettleseren først bestå Cloudflares robotsjekk. Uten Turnstile gjelder bare grensene: 3 per time per besøkende og 30 nye per dag.
- **Tilgang:** Siden er offentlig, så `/api/*` er åpent for alle. Det er derfor nøkkelsjekken, grensene over og den signerte tillatelsen for spor finnes.
- **Uten databasen:** Svarer API-et at lagring er av, og siden oppfører seg som før.
- **Senere:** Når rytterne får egne brukerkontoer, kan kontoen erstatte nøkkelsjekken. Tabellene kan stå som de er.

### Robotsjekk (Turnstile, valgfritt, cirka 2 minutter)

1. I Cloudflare-dashbordet: **Turnstile → Add widget**. Legg til domenet siden ligger på, og velg **Managed**.
2. Gå til Pages-prosjektet og velg **Settings → Variables and Secrets**. Legg inn `TURNSTILE_SITEKEY` (Site Key, som tekst) og `TURNSTILE_SECRET` (Secret Key, som Secret), for Production.
3. Trykk **Deployments → Retry deployment**.

Sjekken er av til begge er satt. Da svarer `POST /api/history` med 403 og site-nøkkelen til den som ikke har et godkjent token; siden kjører sjekken (`web/src/turnstile.ts`) og sender på nytt.

Lokalt kan det testes med `pnpm dlx wrangler pages dev` i `web/` etter `pnpm build`, med en `wrangler.toml` som peker `DB` til en lokal D1. Den fila skal ikke committes, for bindingen settes i dashbordet.

## 6. «Hent alle mine ritt» (valgfritt, cirka 5 minutter)

Knappen på siden legger bare en forespørsel i tabellen `fetch_requests` i D1. Siden henter aldri noe selv. Jobben `.github/workflows/fetch-queue.yml` kjører annenhver time. Den tar maks 3 forespørsler, legger rytteren inn i `riders.json`, henter historikken fra 2005 med de vanlige pausene og cachen, bygger rivaler og sidedata, og pusher til `main`.

«Fant du deg ikke?» bruker samme kø. Oppgir personen EQ Timing-profilen sin, henter jobben profilen i ett kall og leser de 30 nyeste sykkelrittene med resultater. Rittene legges i `data/registry.json`. Oppgir personen navn og ett ritt, slår jobben opp rittet i EQ-kalenderen på navn og år. Finner den ikke rittet, eller ikke navnet i listen, får forespørselen status `needs_source`, og rittet legges inn i registeret for hånd.

Kildene er tidtakerne selv: EQ Timing med kermesse (når nøyaktig én EQ-profil har navnet), SSK Cup, og rittene i `data/registry.json` på EQ Timing, raceresult og Ultimate (når navnet står i listene der). Turritt hentes ikke fra lenger (Pedår 29.09.2026: Turritt er en konkurrent, ikke en kilde); det som allerede ligger i cachen, brukes til vi har flyttet over. Uten intervals.icu-nøkkel får SSK Cup plassering og poeng, men ikke watt.

Jobben leser køen gjennom Cloudflare sitt D1-API, og trenger tre repo-secrets (**Settings → Secrets and variables → Actions → New repository secret**):

1. `CF_API_TOKEN`: I Cloudflare-dashbordet, gå til **My Profile → API Tokens → Create Token → Create Custom Token**. Gi den tilgangen **Account · D1 · Edit**, begrenset til din konto. Den trenger ikke noe annet.
2. `CF_ACCOUNT_ID`: Står i adressefeltet når du er inne i dashbordet (`dash.cloudflare.com/<account id>/…`), eller under **Account Home**.
3. `CF_D1_DATABASE_ID`: Under **Storage & Databases → D1 SQL Database → rittresultater**, feltet **Database ID**.

Uten disse gjør jobben ingenting. Du kan kjøre den med en gang under **Actions → Fetch requested riders → Run workflow**.
