# MailWacht online (Vercel): werkt op je gsm, overal

MailWacht leest je twee Gmail-adressen en ook de bijlagen (pdf's, foto's, Word, Excel). Het zet dringende zaken bovenaan, toont je deadlines en legt moeilijke mails in gewone taal uit. Je opent het als website op je gsm en kunt het als app-icoon op je beginscherm zetten.

- Het **leest alleen**. Het wist, verplaatst of verstuurt nooit iets. Antwoorden komen als *concept* in Gmail, die je zelf verstuurt.
- Elke ochtend om 7 uur controleert het automatisch. Het controleert ook telkens als je de app opent.
- Alles is afgeschermd met je eigen wachtwoord.

Je installeert het één keer. Reken op 20 à 30 minuten. **Stap 3 doe je het makkelijkst op een computer.** Al de rest kan ook op je gsm.

---

## Stap 1: Gmail app-wachtwoorden (voor ELK Gmail-adres)

Gmail laat apps niet binnen met je gewone wachtwoord. Je maakt daarom een apart app-wachtwoord.

1. Log in met het eerste Gmail-adres.
2. Zet tweestapsverificatie aan via https://myaccount.google.com/security als dat nog niet zo is.
3. Ga naar https://myaccount.google.com/apppasswords
4. Typ als naam `MailWacht` en tik **Maken**.
5. Noteer de 16 letters die je krijgt.
6. **Herhaal dit voor je tweede Gmail-adres.**

## Stap 2: Claude API-sleutel

1. Ga naar https://console.anthropic.com en maak een account.
2. Zet bij **Billing** wat tegoed, bijvoorbeeld €10.
3. Maak bij **API Keys** een sleutel aan via **Create Key**. Noteer die (begint met `sk-ant-`).

Dit is een apart betalend account, los van je Claude-abonnement. Je betaalt per mail, ruwweg een paar cent. Bekijk de eerste dagen je verbruik in de console.

## Stap 3: Code op GitHub zetten (op een computer)

1. Maak een gratis account op https://github.com
2. Klik rechtsboven op **+**, dan **New repository**. Naam: `mailwacht`. Kies **Private** en klik **Create repository**.
3. Klik op de link **uploading an existing file**.
4. Pak de zip uit. Open de map `mailwacht-web` en sleep **alles wat erin zit** naar de uploadpagina. Dat zijn de mappen `api`, `lib` en `public` plus de bestanden. Klik **Commit changes**.

Op de GitHub-pagina moet je nu direct `api`, `lib`, `public`, `package.json` en `vercel.json` zien, en niet één map `mailwacht-web`.

## Stap 4: Vercel

1. Ga naar https://vercel.com en kies **Sign up**, dan **Continue with GitHub**. Het gratis Hobby-plan volstaat.
2. Kies **Add New…**, dan **Project**. Kies je repo `mailwacht` en tik **Import**.
3. Open **Environment Variables** en voeg deze toe (naam links, waarde rechts):

| Naam | Waarde |
|---|---|
| `APP_WACHTWOORD` | een sterk wachtwoord om MailWacht te openen (zelf verzinnen) |
| `ANTHROPIC_API_KEY` | je sleutel uit stap 2 |
| `GMAIL_1_ADRES` | je eerste Gmail-adres |
| `GMAIL_1_WACHTWOORD` | het app-wachtwoord (16 letters) van adres 1 |
| `GMAIL_2_ADRES` | je tweede Gmail-adres |
| `GMAIL_2_WACHTWOORD` | het app-wachtwoord van adres 2 |
| `CRON_SECRET` | een willekeurige lange reeks letters en cijfers (voor de automatische controle om 7 uur) |

4. Tik **Deploy**.
5. Je hebt ook een database nodig. Open je project in Vercel en ga naar **Storage**, dan **Create Database** (of **Browse Marketplace**). Kies **Upstash for Redis** met het gratis plan en koppel die aan je project `mailwacht`.
6. Ga naar **Deployments**. Tik bij de bovenste op **⋯**, dan **Redeploy**. Zo pikt de app de database op.

## Stap 5: Op je gsm

1. Open het adres dat Vercel geeft, bijvoorbeeld `https://mailwacht-jouwnaam.vercel.app`.
2. Log in met je `APP_WACHTWOORD`.
3. Zet MailWacht op je beginscherm:
   - **iPhone:** Safari, dan de deelknop, dan **Zet op beginscherm**.
   - **Android:** Chrome, dan **⋮**, dan **Toevoegen aan startscherm**.

De eerste keer leest de app je mails van de laatste 14 dagen. Dat kan een paar minuten duren. Laat de app gewoon openstaan.

---

## Gebruik

- **Te doen** toont wat dringend (rood) of belangrijk (oranje) is, of waarvoor je iets moet doen.
- Tik een mail aan. Je ziet dan:
  - de uitleg in gewone taal
  - wat je moet doen
  - de deadline
  - belangrijke gegevens, zoals polisnummer en bedragen
  - uitleg bij de bijlagen
  - waar je moet op letten
- Je kunt er ook vragen over stellen, bijvoorbeeld *"Ben ik gedekt bij waterschade?"*
- Ben je klaar met een mail? Tik dan **✓ Afgehandeld**.

## Extra instellingen (optioneel, ook bij Environment Variables)

| Naam | Betekenis |
|---|---|
| `MODEL` | `claude-sonnet-5-5` (standaard), `claude-haiku-5-5` (goedkoper) of `claude-opus-5-5` (sterkst) |
| `DAGEN_TERUG` | hoeveel dagen terug kijken, standaard `14` |
| `PROMOTIES_TONEN` | zet op `ja` om ook de Gmail-tabbladen Reclame en Sociaal te lezen |
| `GMAIL_3_ADRES` / `GMAIL_3_WACHTWOORD` | een derde adres (dit gaat tot 5 adressen) |

Wijzig je iets? Doe dan altijd **Deployments**, dan **⋯**, dan **Redeploy**.

## Problemen

- **"Inloggen bij … mislukt":** gebruik het app-wachtwoord van 16 letters, niet je gewone wachtwoord.
- **"Geen database gekoppeld":** doe stap 4.5 en 4.6.
- **De deploy faalt met een melding over "maxDuration":** zet in `vercel.json` het getal `300` op `60`.
- **Een mail is niet goed uitgelegd:** open de mail en tik **Opnieuw analyseren**.

## Privacy

- Je wachtwoorden staan in je eigen Vercel-account.
- De uitleg over je mails staat in je eigen Upstash-database.
- De inhoud van je mails gaat naar Claude (Anthropic) om ze uit te leggen.
- Kies een sterk `APP_WACHTWOORD`, want de app staat online.
- Je kunt de toegang altijd intrekken via https://myaccount.google.com/apppasswords

MailWacht is een hulpmiddel. Twijfel je over een polis of contract? Kijk dan het origineel na of vraag het aan je verzekeraar.
