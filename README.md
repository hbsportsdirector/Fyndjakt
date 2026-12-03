# Fyndjakt 🔎

Letar varje morgon igenom **Auctionet** (500+ auktionshus, bl.a. Uppsala Auktionskammare och Stockholms Auktionsverk), **Bukowskis**, **Myrorna**, **Stockholms Stadsmission** och **Tradera** efter möbler, belysning, mattor, konst, glas och dekor.
Claude tittar på bilderna och betygsätter hur väl varje föremål passar din stil (0–10).
Alla bra fynd samlas på **din egen hemsida** som uppdateras varje morgon, och de bästa (7 eller mer)
skickas dessutom till Telegram med bild, pris, motivering och länk.

## Så fungerar det

1. GitHub Actions startar `main.py` kl. 05:17 varje dag (med en reservkörning 07:17 om GitHub är sen).
2. Alla sökningar i `config.yaml` körs mot Auctionet (och Tradera om du har nyckel).
3. Annonser du redan sett hoppas över (`data/sedda.db`).
4. Nya annonser grovfiltreras på pris och "uteslut-ord", sedan bedöms resten av Claude mot din stilprofil.
5. Hemsidan byggs om med alla aktuella fynd (utgångna auktioner försvinner automatiskt).
6. Nya bra träffar skickas till Telegram, bäst först.

## Kom igång (ca 15 minuter)

### 1. Telegram-bot (valfritt – hoppa över om hemsidan räcker)
1. Öppna Telegram, sök efter **@BotFather** och skriv `/newbot`. Följ instruktionerna.
2. Du får en **token**, t.ex. `123456:ABC-DEF…`. Spara den.
3. Skicka ett valfritt meddelande till din nya bot.
4. Öppna `https://api.telegram.org/bot<DIN_TOKEN>/getUpdates` i webbläsaren och leta upp `"chat":{"id": …}`. Det numret är ditt **chat-id**.

### 2. Claude API-nyckel
Skapa ett konto på [console.anthropic.com](https://console.anthropic.com), fyll på lite kredit och skapa en API-nyckel.

### 3. Tradera (valfritt men rekommenderat)
Registrera ett gratis utvecklarkonto på [api.tradera.com/register](https://api.tradera.com/register) och skapa en applikation. Du får ett **AppId** och en **AppKey**.
Utan nyckel körs bara Auctionet.

### 4. Lägg upp på GitHub
1. Skapa ett nytt repo på GitHub och ladda upp alla filer i den här mappen
   (dra och släpp går bra via "Add file → Upload files"; mappen `.github` måste med).
2. Gå till **Settings → Secrets and variables → Actions → New repository secret** och lägg till:

   | Namn | Värde |
   |---|---|
   | `ANTHROPIC_API_KEY` | din Claude-nyckel |
   | `TELEGRAM_BOT_TOKEN` | (valfritt) token från BotFather |
   | `TELEGRAM_CHAT_ID` | (valfritt) ditt chat-id |
   | `TRADERA_APP_ID` | (valfritt) |
   | `TRADERA_APP_KEY` | (valfritt) |

3. Slå på hemsidan: **Settings → Pages → Source: GitHub Actions**.
4. Gå till fliken **Actions**, välj **Fyndjakt** och tryck **Run workflow** för att testa direkt.
5. När körningen är klar finns sidan på `https://<ditt-användarnamn>.github.io/<repots-namn>/`.
   Lägg den gärna på hemskärmen i mobilen (Dela → Lägg till på hemskärmen).

**Publikt eller privat repo?** GitHub Pages från ett *privat* repo kräver GitHub Pro (ca 4 USD/mån).
Med ett *publikt* repo är det gratis. Dina nycklar ligger då fortfarande hemligt (Secrets syns aldrig),
men koden, `stil.md` och själva sidan går att se för den som har adressen. Sidan är markerad så att
sökmotorer inte listar den.

Första körningen hittar många annonser och bedömer max 150 åt gången – resten tas de närmaste dagarna.

## Prisjämförelse

För varje fynd på sidan söker appen fram jämförbara föremål som **sålts** på Auctionet de senaste fem åren
(Claude föreslår sökfrasen, t.ex. "Erik Höglund vas"). Kortet visar mittersta hälften av slutpriserna,
och en etikett när priset nu avviker tydligt (kräver minst 5 jämförbara försäljningar): **Fyndläge** (under halva
typpriset, för fasta priser och auktioner som slutar inom två dygn), **Lågt bud just nu** (auktioner med flera dagar kvar –
buden brukar stiga), **Under typiskt pris** eller **Över typiskt pris**.
Sortera på "Bäst pris mot liknande" för att se de största fynden först.

## Flipp-spåret – betyg på pris

Spår med `flipp: true` (i `config.yaml`, eller kolumnen `flipp` i `fyndjakt_profiler`) betygsätts inte på smak.
Claude identifierar bara föremålet (fabrik/formgivare/serie), ger sökfrasen för prisjämförelsen och varnar för
nyproduktion, kopior och skador. Koden räknar sedan på upplägget **köp var som helst, sälj via ett auktionshus på
Auctionet** (typiskt slutpris = median av klubbade priser på Auctionet, aktuellt pris = högsta budet, annars utropet):

- inköp = pris + köparprovision (Auctionet och Bukowskis 25 %) + frakt (Tradera 80 kr; Myrorna och Stadsmissionen hämtas)
- netto = typiskt slutpris − säljarprovision 20 % − 100 kr i avgifter per föremål
- `kvot = inköp / netto`: ≤ 0,35 → 10, ≤ 0,50 → 8, ≤ 0,70 → 6, annars 0
- vinst = netto − inköp; under 300 kr ger 0 (inte värt besväret)

Provisioner och avgifter är uppskattningar – de varierar mellan auktionshusen och ställs in överst i `flipp.py`.
Färre än 5 jämförelser ger 0. Nyproduktion/replika och föremål utanför keramik, glas och design får 0; kopia eller
skada drar av 3. Äktheten avgörs av Sonnet på upp till 3 bilder (stämplar, baksida, etiketter). Jämförelsen görs på
samma föremålstyp ("Picknick underlägg"), och små föremål jämförs aldrig mot karotter, kannor och serviser; finns
färre än 3 sålda av typen används en typlös jämförelse × 0,4 ("jämförelse utan typ").
Annonser med flera föremål ("Vaser, 2 st") värderas som styckpris × antal: Claude räknar föremålen, och sålda
partier i jämförelsen delas med sitt antal. Annonser med olika sorters föremål ("ljusstake och äggkoppar") är
blandade partier och får 0 – jämförelsen skulle bara gälla en del av dem.
Auktioner med mer än två dygn kvar betygsätts inte förrän de är inom två dygn (ett bud på 1 kr säger inget om slutpriset).
Köp max = högsta pris där inköpet är högst halva nettot och vinsten minst 300 kr – föremål som klubbas för
under ca 500 kr lönar sig aldrig.
Kortet visar utrop/bud, typiskt slutpris, vinst, köp max och Claudes identifiering, sorterat på kvot. Fynd med 10 skickas
som egen Telegram-notis. Bud som stiger räknas om varje natt. Koden finns i `flipp.py`.

## Min smak – appen lär sig

Logga in på sidan med din e-post (en inloggningslänk skickas, inget lösenord). Då får varje kort tre knappar:
**👍 Gillar**, **👎 Inte min stil** och **🛒 Köpt**. Ogillade och köpta fynd döljs direkt.
Under **Min smak** kan du **fota ett föremål** – Claude känner igen det – och säga att du gillar sånt, redan har det
eller inte vill ha det. Du kan också skriva med egna ord, och ta bort allt med ett klick.

Varje morgon läser den dagliga körningen in dina reaktioner och anteckningar: Claude får dem som exempel vid
bedömningen, köpta saker räknas som "har redan", och sökfraser från saker du gillar läggs till bland sökningarna.

Tekniskt: reaktionerna ligger i Supabase (tabellerna `fyndjakt_*` i projektet WORK) och är låsta per användare.
Fotoigenkänningen är Supabase-funktionen `fyndjakt-kann-igen` (källkod i `supabase/functions/`).

## Anpassa

Det finns två spår, med var sin flik på sidan: **The Reading Room** (profil i `stil.md`) och **Samlingen** (profil i `samlingsprofil.md`). Sökningar och filter per spår finns under `spar:` i `config.yaml`.

Din stil ligger i **`stil.md`**. Redigera den direkt i GitHub (pennikonen) eller ladda upp en ny version med samma namn – nästa körning använder den.

Resten styrs från `config.yaml`:

- **tillagg** – korta extra instruktioner till AI:n, t.ex. vad du letar efter just nu.
- **min_betyg** – gräns för Telegram-notiser (och standardfiltret på sidan).
- **sajt_min_betyg** – lägsta betyg som alls visas på hemsidan (standard 6).
- **max_pris** – högsta pris i kronor.
- **sokningar** – lägg till eller ta bort sökord under respektive kategori.
- **uteslut_ord** – ord som sorterar bort annonser direkt.
- **uteslut_undantag** – per spår: gemensamma uteslutna ord som just det spåret ändå släpper igenom (t.ex. `ikea` för spåret Rumsavdelare).
- **modell** – byt till `claude-sonnet-5-5` för skarpare (men dyrare) omdömen.

Ändra tid i `.github/workflows/fyndjakt.yml` (raden `cron`, tiden är i UTC).

## Kostnad

Auctionet, Tradera, Telegram, GitHub Actions och GitHub Pages (publikt repo) är gratis för det här.
Claude-bedömningen kostar några öre per annons med Haiku. De första dagarna blir det mest,
sedan kommer bara nya annonser. Räkna grovt med några tior i månaden; `max_bedomningar_per_korning` sätter taket.

## Sajter som inte ingår

- **Blocket och Facebook Marketplace** förbjuder automatisk skrapning.
- **Sellpy** blockerar sin sökning för robotar.
- **Lauritz** finns sedan konkursen 2023 bara i dansk version.
- **Erikshjälpen och Röda Korset** säljer via Tradera och kommer med när Tradera-nyckeln är inlagd.
Använd deras egna sparade sökningar med notiser – gärna med samma sökord som i `config.yaml`.

## Testa lokalt

```bash
pip install -r requirements.txt pytest
python -m pytest tests          # offline-tester
python main.py --torr           # hämtar riktiga annonser, utan AI och notiser
python main.py                  # full körning; fynddata hamnar i site/data/fynd.json
cd site && python -m http.server 8000   # öppna http://localhost:8000 – sajten läser Supabase direkt efter inloggning
```

## Sajten – Samlingen & loppisen

`site/` är en egen statisk app (vanilla JS + Supabase JS, ingen byggkedja) som publiceras via GitHub Pages:
`index.html`, `app.js` (inloggning, meny, bilder via signerade adresser), `stil.css`, `logik.js` (prisstege,
kanaler, köptak, "slutar snart" – testas med node i `tests/test_logik.py`) och en fil per del:

- **Fynd** (`fynd.js`) – Fyndjakts nattliga fynd: "slutar snart" överst, röd banner på hela sajten när något
  med betyg ≥ 8 eller kvot ≤ 0,5 slutar inom 6 h, Gilla/Ogilla, **Äkta?** (Claude granskar annonsens bilder) och
  **Köpte den** (ny rad i samlingen, låda *Till salu*, annonsens bilder kopieras till bucketen).
- **Samling** (`samling.js`) – lådorna Egen · Pappas · Oklart · Till salu · Sålt, rutnät, detaljpanel med alla
  fält, bildgalleri (kamera/galleri → bucket `samling/<user_id>/<id>/<n>.jpg`, max 1600 px), prishistorik,
  sälj-fält med prisstegen från Säljplanen, Markera som såld, CSV.
- **Butik** (`butik.js`, startflik på mobil) – fota föremålet och stämpeln, skriv priset → KÖP / KÖP INTE /
  FOTA STÄMPELN FÖRST. Köptak = typiskt slutpris × 0,33 (flipp) eller × 0,6 när föremålet passar smaken i
  Inställningar. Netto per kanal, "har jag redan?" mot samlingen, Lägg i samlingen.
- **Prisguide, Stämplar, Kalkyl, Säljplan** (`prisguide.js`, data i `site/data/*.json`) – från gamla Loppiskollen.
- **Inställningar** (`installningar.js`) – smak och kanal (`samling_installningar`), Fyndjakt-bevakningar, Min smak,
  notiser och inbjudningar.

Edge-funktionen `fyndjakt-kann-igen` har fått typerna `butik` (strukturerad bedömning med marknadsvärde, säkerhet
och nyproduktion), `akta`, `kopiera_bilder` och `importera_bilder` (engångsimport, `tools/importera_samlingsbilder.py`).
Nattkörningen läser samlingen som "har redan" via `samling_har_redan_export` (undantag per spår i
`har_redan_undantag`), så Fyndjakt slutar tipsa om det du redan äger.
