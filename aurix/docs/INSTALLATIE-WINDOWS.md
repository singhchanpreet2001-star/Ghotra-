# AURIX installeren op Windows – stap voor stap

Je typt alle opdrachten in **PowerShell**. Openen: klik op Start, typ `PowerShell` en klik op **Windows PowerShell**.
Een opdracht uitvoeren: kopieer de regel, plak hem in PowerShell (rechtermuisklik) en druk op **Enter**.

---

## Stap 1 – Drie programma's installeren (eenmalig)

| Programma | Downloaden | Let op tijdens de installatie |
|---|---|---|
| **Python 3.13** | https://www.python.org/downloads/ | Vink onderaan **"Add python.exe to PATH"** aan |
| **Node.js 22 LTS** | https://nodejs.org | Alle standaardkeuzes zijn goed |
| **Git** | https://git-scm.com/download/win | Alle standaardkeuzes zijn goed |

Sluit daarna PowerShell en open het opnieuw. Controleer de installatie:

```powershell
python --version
node --version
git --version
```

Je ziet drie versienummers. Krijg je bij `python` de Microsoft Store te zien, installeer Python dan opnieuw en vink het PATH-vakje aan.

## Stap 2 – AURIX downloaden

```powershell
cd $HOME\Documents
git clone https://github.com/singhchanpreet2001-star/Ghotra-.git
cd Ghotra-
git checkout claude/aurix-architecture-plan-beewfb
```

AURIX staat nu in **Documenten\Ghotra-\aurix**.

## Stap 3 – Python-onderdelen installeren

```powershell
cd $HOME\Documents\Ghotra-\aurix\backend
python -m venv .venv
Set-ExecutionPolicy -Scope CurrentUser RemoteSigned
.\.venv\Scripts\Activate.ps1
pip install -e ".[semantic,voice]"
```

- Bij `Set-ExecutionPolicy` vraagt Windows misschien om bevestiging: typ `J` (of `Y`) en druk op Enter.
- Na `Activate.ps1` staat **(.venv)** vooraan de regel. Zo hoort het.
- `pip install` duurt een paar minuten.

## Stap 4 – Je persoonlijke toegangscode maken

```powershell
python -m aurix.security.auth new-token
```

Je krijgt twee regels te zien:

```
Owner token (give to your client; shown once): AbC123...xyz
Put this in .env:  AURIX_OWNER_TOKEN_SHA256=9f86d0...
```

- **Owner token** (`AbC123...xyz`): dit is je wachtwoord voor AURIX. Bewaar het in je wachtwoordmanager.
- **AURIX_OWNER_TOKEN_SHA256=...**: deze hele regel kopieer je in stap 6.

## Stap 5 – Anthropic API-sleutel aanmaken

1. Ga naar https://console.anthropic.com en maak een account aan.
2. Ga naar **Settings → Billing** en zet tegoed op je account (bijvoorbeeld $20).
3. Ga naar **Settings → Limits** en stel een maandlimiet in (bijvoorbeeld $70).
4. Ga naar **API Keys**, klik op **Create Key** en geef hem de naam `aurix`.
5. Kopieer de sleutel (begint met `sk-ant-`). Je ziet hem maar één keer.

Plak de sleutel **nergens anders** dan in stap 6. Niet in een chat, niet in een e-mail.

## Stap 6 – Het bestand `.env` maken

Je bent nog steeds in de map `aurix\backend`. Typ:

```powershell
notepad .env
```

Kladblok vraagt of je een nieuw bestand wilt maken: klik op **Ja**. Plak dit erin:

```env
AURIX_OWNER_TOKEN_SHA256=PLAK-HIER-DE-HASH-UIT-STAP-4
ANTHROPIC_API_KEY=PLAK-HIER-JE-SLEUTEL-UIT-STAP-5

AURIX_MONTHLY_BUDGET_EUR=60
AURIX_TIMEZONE=Europe/Brussels
AURIX_STATIC_DIR=../frontend/dist
```

Vervang de twee hoofdletterteksten door je eigen waarden. Achter het `=` komen geen spaties en geen aanhalingstekens. Bijvoorbeeld:

```env
AURIX_OWNER_TOKEN_SHA256=9f86d081884c7d659a2feaa0c55ad015a3bf4f1b2b0b822cd15d6c15b0f00a08
ANTHROPIC_API_KEY=sk-ant-api03-xxxxxxxxxxxxxxxx
```

Klik op **Bestand → Opslaan** en sluit Kladblok. Controleer de bestandsnaam:

```powershell
dir .env*
```

Je moet precies **`.env`** zien. Staat er `.env.txt`, hernoem het bestand dan:

```powershell
Rename-Item .env.txt .env
```

## Stap 7 – De console (het scherm) bouwen (eenmalig)

```powershell
cd ..\frontend
npm ci
npm run build
cd ..\backend
```

## Stap 8 – AURIX starten

```powershell
aurix-server
```

Je ziet `Uvicorn running on http://127.0.0.1:8400`. **Laat dit venster open**: als je het sluit, stopt AURIX.

Open je browser en ga naar **http://127.0.0.1:8400**. Vul je **owner token** uit stap 4 in en klik op **Unlock**.

Test het: typ *"Hoeveel is 18 ritten van 1450 euro inclusief 21% btw?"*.

---

## Elke volgende keer starten

```powershell
cd $HOME\Documents\Ghotra-\aurix\backend
.\.venv\Scripts\Activate.ps1
aurix-server
```

Open daarna http://127.0.0.1:8400. Stoppen doe je met **Ctrl + C** in het PowerShell-venster.

## Bijwerken naar een nieuwe versie

```powershell
cd $HOME\Documents\Ghotra-
git pull
cd aurix\backend
.\.venv\Scripts\Activate.ps1
pip install -e ".[semantic,voice]"
cd ..\frontend
npm ci
npm run build
```

Start daarna AURIX opnieuw (`cd ..\backend` en `aurix-server`). Je gesprekken en geheugen blijven bewaard: bij het starten voegt AURIX zelf nieuwe kolommen toe aan de database als een nieuwe versie die nodig heeft.

## Spraak ("AURIX, …")

De eerste keer dat AURIX start met spraak, downloadt het de spraakmodellen (ongeveer 1,7 GB; vanaf versie 0.13 is het herkenningsmodel groter, zodat AURIX Nederlands en Vlaams veel beter verstaat). Op de pagina **System** staat bij **Voice** dan "loading"; daarna "Ready". De eerste keer dat je Punjabi spreekt komt er nog ongeveer 1,5 GB bij (het Punjabi-model); dat eerste antwoord duurt dus lang.

- **🎤 (naast het tekstvak):** klik, praat, klik nog eens. Je browser vraagt de eerste keer om de microfoon: kies **Toestaan**.
- **🔊:** AURIX leest zijn antwoorden voor (Nederlands en Engels; Punjabi verschijnt als tekst).
- **Handsfree:** pagina **System** → **Listen for "AURIX"**. Zeg dan bijvoorbeeld: "AURIX, wat staat er vandaag op de planning?". Je hoort een piepje als je alleen "AURIX" zegt; stel dan je vraag. Na een antwoord kun je 8 seconden lang een vervolgvraag stellen zonder "AURIX".
- Wil je dat AURIX altijd meteen luistert bij het starten: zet `AURIX_VOICE_LISTEN=true` in `.env`.
- Goedkeuren gaat nooit met je stem: AURIX zegt dan dat er een goedkeuring in de console wacht.
- Opnames worden niet bewaard; alles gebeurt op je laptop.

**Onderbreken:** zeg "stop" of "AURIX" terwijl AURIX praat (ook "wacht" of "stil"), of klik op **■ Stop** in de console. Hij zwijgt meteen, piept, en luistert naar je nieuwe vraag zonder dat je "AURIX" hoeft te zeggen. Spreek wat luider dan de luidsprekers; lukt het slecht, zet dan in `.env` `AURIX_VOICE_VOLUME=0.6` (zachter) of gebruik een koptelefoon.

**De levende kern:** het bolletje in de console laat zien wat AURIX doet: rustig ademend (klaar), blauw golvend (luistert), goud (hoorde "AURIX"), paars met vonkjes (denkt na), meebewegend met zijn stem (spreekt).

**Sneller antwoorden:** AURIX begint te praten zodra de eerste zin van zijn antwoord klaar is, en gebruikt voor gesproken vragen het snelle model (grote opdrachten zoals onderzoek krijgen nog altijd het grote model). Is je laptop te traag voor het grote herkenningsmodel (meer dan ±5 seconden voor je zin op het scherm staat), zet dan in `.env` `AURIX_STT_MODEL=small`: sneller, maar het verstaat je minder goed. Knipt AURIX je af als je even nadenkt midden in een zin, zet dan `AURIX_VOICE_SILENCE_MS=900`.

**Beter verstaan:** zet in `.env` de namen en woorden die je vaak zegt, met komma's ertussen, bijvoorbeeld `AURIX_STT_VOCABULARY=Antwerpen, vrachtwagen, Peeters`. `AURIX_VOICE_LANGUAGE=nl` zorgt dat AURIX bij twijfel Nederlands kiest (en dus ook in het Nederlands antwoordt). Herstart daarna `aurix-server`.

Hoort AURIX je niet? Kijk in Windows bij **Instellingen → Systeem → Geluid** welke microfoon de standaard is, en of **Privacy en beveiliging → Microfoon** toegang voor apps aan staat.

## Planning: herinneringen en taken

- **Herinnering:** zeg of typ bijvoorbeeld "AURIX, herinner me morgen om 9 uur aan de factuur" of "elke maandag om 8 uur aan de vergadering". Op dat moment zegt AURIX het hardop en zie je een melding.
- **AI-taak:** bijvoorbeeld "Geef me elke werkdag om 7 uur een briefing met het weer in Antwerpen". Dit vraagt één keer je goedkeuring, omdat AURIX dan zelfstandig werkt en het geld kost. Het resultaat komt als melding; klik **Open gesprek** om alles te zien.
- Pagina **Planning**: je meldingen (🔔 teller in het menu), alles wat gepland is (▶ nu uitvoeren, ⏸ pauzeren, 🗑 verwijderen) en een formulier om zelf iets te plannen.
- Klik op **Bureaubladmeldingen aanzetten** en kies **Toestaan**: dan zie je herinneringen ook als de browser op de achtergrond staat.
- Let op: AURIX kan je alleen herinneren als `aurix-server` draait. Stond je laptop uit, dan komt een herinnering tot 6 uur later nog door; daarna zie je "Gemist".

## Mijn bedrijf: AURIX als je rechterhand

1. Klik bovenaan op **Mijn bedrijf** → tab **Profiel**. Vul in wat je wil: wat je bedrijf doet, regio, klanten, vrachtwagens en chauffeurs, doelen, wat niet goed loopt, en vooral **Kansen die ik zoek** en **Niet interessant**. Klik **Bewaren**. Zet hier geen wachtwoorden of rekeningnummers.
2. Vanaf nu gebruikt AURIX dit in elk gesprek. Verandert er iets, zeg het gewoon ("AURIX, we hebben er 2 vrachtwagens bij"): hij past het profiel zelf aan.
3. **Kansen zoeken:** klik **Nu zoeken** (±€0,80) of **Elke week automatisch** (maandag 8 uur). Je krijgt een melding als hij klaar is. Bij elke kans staat de bron, waarom ze bij jou past en de volgende stap. Klik **Ik ga ermee aan de slag** (dan komt ze in je opvolglijst) of **Niet interessant**. Controleer bedragen en deadlines altijd via **Bron ↗** voor je iets indient.
4. **Opvolging:** alles wat nog moet gebeuren, met datum. AURIX zet er zelf dingen op als je iets beslist ("ok, ik bel hem maandag") en herinnert je eraan als het te laat is. Klik ✓ als iets klaar is.
5. **Briefing:** **Nu maken**, of **Elke werkdag automatisch** (7u30): wat vandaag op je wacht, nieuwe kansen, de week, het weer.
6. Het getal naast **Mijn bedrijf** = nieuwe kansen + opvolgpunten voor vandaag of te laat.

AURIX bereidt voor en stelt voor; jij beslist. Hij mailt, belt of koopt niets zonder jouw goedkeuring.

## Mail koppelen (Gmail / Google Workspace)

AURIX leest je mail en zet antwoorden klaar als **concept** in je Gmail. Hij kan zelf **niets verzenden**: jij opent het concept in Gmail, leest het na en klikt op Verzenden. Een concept maken vraagt eerst jouw goedkeuring in AURIX.

1. Ga op je laptop naar **myaccount.google.com** en log in met je bedrijfsmail.
2. **Beveiliging** → zet **Verificatie in 2 stappen** aan (als dat nog niet zo is).
3. Zoek bovenaan naar **App-wachtwoorden**. Naam: `AURIX` → **Maken**. Je krijgt een code van 16 letters. Laat dat venster open. (Zie je "App-wachtwoorden" niet bij een Google Workspace-account, dan heeft de beheerder het uitgezet: zet het aan in admin.google.com → Beveiliging, of vraag het mij.)
4. Open `aurix\backend\.env` in Kladblok en zet onderaan:
   ```
   AURIX_MAIL_USER=jouw@bedrijfsmail.be
   AURIX_MAIL_PASSWORD=de16letterszonderspaties
   ```
   Bewaar. Plak dat wachtwoord nooit in een chat.
5. Test in PowerShell (in `aurix\backend`):
   ```
   .\.venv\Scripts\python.exe -m aurix.integrations.mail test
   ```
   Je ziet "Gelukt: AURIX kan je mailbox lezen (… ongelezen)".
6. Herstart `aurix-server`. In **Mijn bedrijf** staat nu **📬 Mail doornemen**: **Nu doornemen** of **Elke werkdag automatisch** (8 uur). Je kan ook gewoon vragen: "AURIX, heb ik vandaag belangrijke mails?" of "Schrijf een antwoord aan Jan over de prijsvraag".

**Tweede Gmail-adres:** maak ook daar een app-wachtwoord (stap 1-3, ingelogd met dat adres) en zet in `.env`:
```
AURIX_MAIL_USER_2=tweede@adres.be
AURIX_MAIL_PASSWORD_2=de16letters
```
AURIX leest dan beide inboxen samen en zet een antwoord altijd in de mailbox waar de mail binnenkwam.

Wil je AURIX later loskoppelen: verwijder het app-wachtwoord op myaccount.google.com. Dan kan hij meteen niet meer in je mailbox.

## Outlook koppelen

Microsoft laat geen app-wachtwoorden meer toe voor Outlook. Je maakt daarom één keer een "app-registratie" (gratis) en logt dan in met een code. AURIX vraagt alleen **mail lezen en concepten schrijven**, nooit verzenden.

1. Ga naar **portal.azure.com** en log in met je Outlook-adres (bij een gewoon outlook.com/hotmail-adres maak je zo gratis een Azure-account aan; je hoeft niets te betalen).
2. Zoek **App-registraties** → **Nieuwe registratie**.
   - Naam: `AURIX`
   - Ondersteunde accounttypen: **Accounts in elke organisatiemap en persoonlijke Microsoft-accounts**
   - Klik **Registreren**.
3. Kopieer **Toepassings-id (client)** (een lange code met streepjes; dat is geen geheim).
4. Links **Verificatie** → onderaan **Openbare clientstromen toestaan** op **Ja** → **Opslaan**.
5. Links **API-machtigingen** → **Een machtiging toevoegen** → **Microsoft Graph** → **Gedelegeerde machtigingen** → vink **Mail.ReadWrite**, **User.Read** en **offline_access** aan → **Toevoegen**. (Voeg **niet** Mail.Send toe.)
   - Heb je MailWacht al aan Outlook gekoppeld, dan heb je al zo'n registratie; je mag die gebruiken als je stap 4 en 5 daar ook doet.
6. Zet in `.env`: `AURIX_OUTLOOK_CLIENT_ID=de-code-uit-stap-3`
7. In PowerShell (in `aurix\backend`):
   ```
   .\.venv\Scripts\python.exe -m aurix.integrations.outlook login
   ```
   Je krijgt een adres en een code. Open het adres, typ de code, log in met je Outlook-adres, klik **Accepteren**. In PowerShell verschijnt "Gelukt".
8. Herstart `aurix-server`. Loskoppelen: `...outlook logout`.

## TMS koppelen (alleen cijfers)

AURIX krijgt uit je TMS alleen **totalen**: aantal ritten en hun waarde (vandaag, deze week, deze maand, vorige maand, dit jaar), omzet, open en te late facturen, aantal klanten, chauffeurs en voertuigen, en hoeveel vragen Atlas open heeft. **Geen** namen, adressen, chauffeursgegevens of documenten.

1. **De TMS-update online zetten.** De nieuwe code staat op GitHub (branch `claude/aurix-architecture-plan-beewfb`). Je TMS staat op Vercel (bij je andere account) en wordt gebouwd van GitHub, normaal de branch `main`. Controleer dat in Vercel: je TMS-project → **Settings** → **Git**. De update moet naar die branch: ik zet een pull request klaar, jij klikt op GitHub op **Merge**, en Vercel zet de nieuwe versie zelf online.
2. **Een sleutel maken** (PowerShell, in `aurix\backend`):
   ```
   .\.venv\Scripts\python.exe -m aurix.integrations.tms new-key --save
   ```
   De sleutel staat nu in `.env` als `AURIX_TMS_KEY` en wordt ook getoond.
3. **Dezelfde sleutel in Vercel zetten:** vercel.com (log in met het account van je TMS) → je TMS-project → **Settings** → **Environment Variables** → Key `AURIX_READ_KEY`, Value = de sleutel uit stap 2, omgeving **Production** → **Save**. Daarna **Deployments** → bij de bovenste **⋯** → **Redeploy**, zodat de sleutel actief wordt.
4. **Het adres van je TMS in `.env` zetten:** het adres waarmee je het TMS opent, bijvoorbeeld:
   ```
   AURIX_TMS_URL=https://jouw-tms.vercel.app
   ```
5. Test:
   ```
   .\.venv\Scripts\python.exe -m aurix.integrations.tms test
   ```
   Je ziet "Gelukt. Ritten deze maand: …". Herstart `aurix-server`.
6. Vraag bijvoorbeeld: "AURIX, hoe gaat het deze maand met de zaak?" De briefing en de Kansenzoeker gebruiken de cijfers ook.

Na 10 foute sleutels blokkeert het TMS 15 minuten. Om AURIX los te koppelen: verwijder `AURIX_READ_KEY` in Vercel en redeploy.

## Agents en bewaakte pagina's

- Klik bovenaan op **Agents**. Kies een agent:
  - 🔎 **Onderzoeker**: zoekt iets grondig uit op het web en in wetenschappelijke bronnen en maakt een rapport met bronnen.
  - 🗂 **Persoonlijke assistent**: plant herinneringen, zoekt iets op in je geheugen, het weer, maakt een overzicht.
  - ✅ **Controleur**: controleert een tekst, rapport of bewering (wat klopt, wat niet).
- Typ de opdracht, kijk naar het **max. budget** (bv. €0,60) en klik **Start**. De agent werkt zelfstandig; je ziet live welke stappen hij zet. Als hij iets wil doen dat goedkeuring vraagt, wacht hij op jou (knop **Goedkeuringen**). **■ Stop** stopt hem; **Open gesprek** toont alles. Als hij klaar is krijg je een melding.
- Je kan het ook gewoon vragen: "AURIX, laat de Onderzoeker uitzoeken welke subsidies er zijn voor elektrische bestelwagens". Dan keur je het één keer goed.
- In **Planning** kan je bij een AI-taak kiezen **Uitgevoerd door**: bv. elke maandag de Onderzoeker.
- **Bewaakte pagina's** (onderaan het Agents-venster): plak een webadres, geef een naam, en eventueel een woord (bv. "op voorraad"). AURIX kijkt elke paar uur en meldt het als de pagina verandert of het woord verschijnt. Dit kost geen AI-budget. ↻ = nu controleren, ⏸ = pauzeren, 🗑 = verwijderen.

## Koppelingen: webhooks en MCP-servers

**Webhooks** laten een ander programma AURIX iets laten weten (bv. Home Assistant als de deurbel gaat, of een script als er een nieuwe order is).

1. Klik bovenaan op **Koppelingen**.
2. Geef een naam en kies wat er moet gebeuren: **alleen melden** (gratis), **AURIX handelt het af** (typ dan wat AURIX moet doen) of **een agent handelt het af**.
3. Klik **Webhook maken**. Je ziet één keer het adres en het **geheim**. Bewaar het geheim in het andere programma of je wachtwoordbeheerder, en plak het nergens in een chat.
4. Testen in PowerShell (vervang `<geheim>` en het adres door wat AURIX toont):

   ```powershell
   Invoke-RestMethod -Method Post -Uri "http://127.0.0.1:8400/api/hooks/..." -Headers @{ "X-AURIX-Secret" = "<geheim>" } -ContentType "application/json" -Body '{"bericht":"test"}'
   ```

   Je krijgt `notified` of `accepted` terug en ziet een melding in AURIX.

Let op: AURIX luistert alleen op je eigen laptop. Een webhook werkt dus vanaf programma's op dezelfde laptop; vanaf je gsm of een server pas na de stap "altijd aan & op afstand" (M5).

**MCP-servers** geven AURIX extra tools van andere programma's. Voorbeeld: AURIX laten lezen in één map met documenten.

1. Maak de map, bv. `Documenten\AURIX-gedeeld`.
2. Kopieer in `aurix\backend` het bestand `mcp_servers.example.json` naar `mcp_servers.json`:

   ```powershell
   cd $HOME\Documents\Ghotra-\aurix\backend
   Copy-Item mcp_servers.example.json mcp_servers.json
   notepad mcp_servers.json
   ```

3. Vervang `JOUWNAAM` door je Windows-gebruikersnaam (gebruik `/` in het pad), sla op.
4. Start `aurix-server` opnieuw. De eerste keer downloadt `npx` de server (Node heb je al). In **Koppelingen** zie je "verbonden" en de tools met hun niveau: N1 = AURIX mag dit zelf, N2 = eerst jouw goedkeuring.
5. Vraag bv.: "AURIX, welke bestanden staan er in mijn gedeelde map?"

Voeg alleen servers toe die je vertrouwt: een MCP-server is een programma dat op je laptop draait.

**Gesprekken onthouden:** als een gesprek 30 minuten stil is, zet AURIX er een korte samenvatting van in het **Geheugen** (beslissingen, wat je vertelde, open punten). Zo weet AURIX het later nog. Dat kost minder dan een cent per gesprek. Je ziet en verwijdert ze in **Geheugen**.

## Het startscherm

- **AURIX staat in het midden**, met onderaan een kleine chatbalk. Typ daar je vraag en druk op Enter. AURIX schuift dan omhoog en het gesprek verschijnt eronder. Met **▾ Inklappen** (of een klik op AURIX) verdwijnt het gesprek weer. **☰ Gesprekken** toont je vorige gesprekken; **＋ Nieuw** begint een nieuw gesprek.
- **Rond AURIX** staan panelen: tijd, weer, systeem, planning, agents & taken en updates. Klik op een paneel om het te openen.
- **Bovenaan** staan de knoppen Planning, Agents, Koppelingen, Goedkeuringen, Geheugen, Audit en Systeem. Die openen als pop-up; sluiten met **Esc** of **✕**.
- **Weerkaart:** het weerpaneel toont meteen een kaartje van België. Klik erop voor de grote kaart. Met de knop **Europa** zoom je uit naar heel Europa; klik op Brussel of België om terug in te zoomen. Klik op een stad (bv. Gent) om in te zoomen op de gemeenten rond die stad (Zelzate, Eeklo, Lokeren...). Klik op een gemeente voor de details. **← België** of **Esc** gaat terug.
- Het weer op het startscherm staat standaard op **Gent**. Een andere plaats? Zet in `aurix\backend\.env` (vervang door jouw plaats; de getallen vind je door in Google Maps met de rechtermuisknop op je woonplaats te klikken):

  ```
  AURIX_WEATHER_PLACE=Zelzate
  AURIX_WEATHER_LATITUDE=51.20
  AURIX_WEATHER_LONGITUDE=3.81
  ```

  Daarna `aurix-server` opnieuw starten.

## Back-ups

AURIX maakt elke 24 uur zelf een back-up van al je gegevens (gesprekken, geheugen, documenten, rapporten) in `aurix\backend\data\backups`. De 7 nieuwste blijven bewaard. Op de pagina **System** zie je ze, en met **Back up now** maak je er meteen een.

Een back-up terugzetten:

1. Stop AURIX met **Ctrl + C**.
2. In de map `aurix\backend` (met `.venv` actief):
   ```powershell
   python -m aurix.backup list
   python -m aurix.backup restore aurix-backup-JJJJMMDD-UUMMSS.zip --yes
   ```
   (vervang de naam door een naam uit de lijst). AURIX bewaart eerst de huidige toestand als extra back-up.
3. Start AURIX opnieuw met `aurix-server`.

### Back-ups buitenshuis (versleuteld, in OneDrive of Google Drive)

Zo overleven je gegevens ook een kapotte of gestolen laptop. AURIX zet dan elke dag een **versleutelde** kopie in je OneDrive- of Google Drive-map. Microsoft of Google kunnen die niet lezen.

1. Maak in je OneDrive-map een map `AURIX-backups` (in Verkenner: OneDrive → rechtermuisknop → Nieuw → Map).
2. Stop AURIX (**Ctrl + C**) en maak de sleutel (in `aurix\backend`, met `.venv` actief):
   ```powershell
   python -m aurix.security.vault new-key --save
   ```
   De sleutel staat nu in `.env` en wordt één keer getoond.
3. **Bewaar de sleutel ook in je wachtwoordbeheerder** (of op papier op een veilige plek). Zonder sleutel kan niemand de back-ups openen, ook jij niet. Plak hem nooit in een chat of screenshot.
4. Open `.env` (`notepad .env`) en voeg toe (vervang JOUWNAAM; kijk in Verkenner hoe je OneDrive-map precies heet, bv. `OneDrive - Persoonlijk`; gebruik `/`):
   ```
   AURIX_OFFSITE_DIR=C:/Users/JOUWNAAM/OneDrive/AURIX-backups
   ```
5. Test het meteen:
   ```powershell
   python -m aurix.backup offsite
   ```
   Je ziet "Versleutelde kopie gemaakt en gecontroleerd (proefherstel geslaagd)". In de OneDrive-map staat nu een bestand dat eindigt op `.aurix`.
6. Start AURIX (`aurix-server`). In **Systeem → Gezondheid** staat "Buitenshuis" nu op groen.

Terugzetten op een nieuwe laptop: installeer AURIX, zet dezelfde `AURIX_BACKUP_KEY` in `.env`, en voer uit:
```powershell
python -m aurix.backup restore C:/Users/JOUWNAAM/OneDrive/AURIX-backups/aurix-backup-JJJJMMDD-UUMMSS.zip.aurix --yes
```

## AURIX op je gsm (Tailscale)

Met Tailscale open je AURIX veilig op je gsm, ook onderweg, zonder iets op je router open te zetten. Alleen jouw eigen toestellen kunnen erbij. Gratis voor persoonlijk gebruik.

1. **Laptop:** ga naar tailscale.com/download, installeer Tailscale voor Windows en log in (bv. met je Google- of Microsoft-account). Tailscale komt rechtsonder bij de klok.
2. **Gsm:** installeer de app **Tailscale** (App Store / Play Store) en log in met **hetzelfde account**. Zet de schakelaar aan.
3. **Laptop:** open in de Tailscale-beheerpagina (login.tailscale.com) → **DNS** en zet **MagicDNS** en **HTTPS Certificates** aan (eenmalig).
4. Start AURIX zoals altijd (`aurix-server`). Open een **tweede** PowerShell-venster en typ:
   ```powershell
   tailscale serve --bg 8400
   ```
   Tailscale toont een adres zoals `https://laptop-naam.tail1234.ts.net`. Dit hoef je maar één keer te doen; het blijft staan.
5. **Gsm:** open dat adres in Safari of Chrome en log in met je owner token. Tip: "Zet op beginscherm" voor een snelkoppeling.

### De AURIX-app op je gsm, met meldingen en passkey

Als je AURIX via het Tailscale-adres op je gsm open hebt:

1. **App op je beginscherm:**
   - iPhone (Safari): tik op het deel-icoon (vierkant met pijl) → **Zet op beginscherm** → **Voeg toe**.
   - Android (Chrome): menu ⋮ → **App installeren** (of **Toevoegen aan startscherm**).
   Open AURIX voortaan via het icoon op je beginscherm.
2. **Inloggen met een koppelcode** (makkelijker dan het lange token):
   - Op de **laptop**: **Systeem → Toestellen & meldingen → 📱 Gsm koppelen**. Je ziet een code van 6 cijfers (5 minuten geldig, werkt één keer).
   - Op de **gsm**: typ die code in en tik **Koppelen**.
   Je gsm krijgt een eigen sessie; het eigenaarstoken komt niet op de gsm. (Liever het token? Tik op "Inloggen met het eigenaarstoken".)
3. **Passkey:** ga naar **Systeem → Toestellen & meldingen → ＋ Passkey toevoegen op dit toestel** en bevestig met Face ID, vingerafdruk of pincode. Daarna ontgrendel je met **◉ Ontgrendelen met passkey**. Doe dit op elk adres dat je gebruikt (ook op de laptop, `localhost`). Met een passkey vragen niveau-3-acties hem ook als extra bevestiging.
4. **Meldingen:** tik op **🔔 Meldingen aanzetten** en kies **Sta toe**. Tik op **Testmelding**: binnen enkele seconden verschijnt er een melding. Op iPhone werkt dit alleen vanuit de app op het beginscherm (iOS 16.4 of nieuwer).
5. **Gsm kwijt?** Open AURIX op de laptop → **Systeem → Toestellen** → **Afmelden** bij die gsm.

Belangrijk:
- Gebruik **nooit** `tailscale funnel`: dat zet AURIX op het open internet.
- Werkt alleen als je laptop aan staat en niet slaapt. Daarvoor is later het "altijd aan"-toestel.
- Stoppen met delen: `tailscale serve --https=443 off`.

## Problemen

| Melding | Oplossing |
|---|---|
| `python` is not recognized | Python opnieuw installeren met "Add python.exe to PATH" aangevinkt, PowerShell herstarten |
| `running scripts is disabled` | `Set-ExecutionPolicy -Scope CurrentUser RemoteSigned` opnieuw uitvoeren |
| `aurix-server` is not recognized | Eerst `.\.venv\Scripts\Activate.ps1` uitvoeren |
| Console zegt "Owner token not configured" | `.env` staat niet in `aurix\backend` of heet `.env.txt` (zie stap 6) |
| Je weet niet meer welk token het is | `python -m aurix.security.auth new-token --save` in `aurix\backend`: maakt een nieuw token en zet de hash zelf in `.env`. Controleren kan met `python -m aurix.security.auth check` |
| "That token was not accepted" | Je hebt de hash ingevuld in plaats van het token, of andersom. Bij het inloggen hoort het **token**, in `.env` de **hash** |
| "No Anthropic credentials are configured" | `ANTHROPIC_API_KEY` ontbreekt of staat verkeerd in `.env`; daarna AURIX herstarten |
| "The Anthropic API key was rejected" | Sleutel verkeerd gekopieerd, of geen tegoed op je Anthropic-account |
| Browser toont "Not Found" op 127.0.0.1:8400 | Stap 7 niet gedaan, of `AURIX_STATIC_DIR` ontbreekt in `.env` |

Plak bij een probleem de foutmelding in de chat, **zonder** je sleutel of token.
