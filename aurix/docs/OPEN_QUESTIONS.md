# Open questions for the owner

Decisions that need personal information, credentials, money or an architectural preference. Everything else is decided in the ADRs.

## Needed to finish M1
1. **Anthropic API key.** Create one in the Anthropic Console, set a monthly spend limit there, put it in `aurix/.env`. AURIX never needs it pasted into chat.
2. **Laptop details** (see ENVIRONMENT_ASSESSMENT.md): CPU, RAM, GPU, free disk, Windows version, whether WSL2/Docker Desktop are installed, microphone/headset model.

## Needed before M3 (voice)
3. **Where will AURIX listen?** Laptop only, or also a dedicated room device (e.g. a small always-on box with a conference microphone)?
4. **Punjabi voice output** (still open after M3 part 1: Punjabi speech is *understood*, replies are shown as text). Measured options: (a) Meta MMS Punjabi voice, local and free, robotic, needs PyTorch (~1 GB), licence CC-BY-NC 4.0 (non-commercial); (b) Azure Neural TTS (pa-IN voices), natural, free tier 0.5 M characters/month, needs an Azure account and key, reply text leaves the house. Preference between (a) a local open voice (free, lower quality; some models have non-commercial licences), (b) a cloud voice with a natural Punjabi voice (small monthly cost, text leaves the house), or (c) Punjabi text replies with Dutch/English speech. Gurmukhi or Romanized for on-screen Punjabi by default?
5. **Voice personality:** voice gender/tone, formality (je/u in Dutch), name pronunciation.

## Needed before M5 (always-on & mobile)
6. **Always-on host:** deferred by the owner (2026-12-12: "later beslissen"). Decided: remote access via Tailscale; off-site backups encrypted in a OneDrive/Google Drive folder.
7. **Phone:** iPhone or Android? (Affects push notifications for the PWA.)

## Needed before M6 (finance, business, home)
8. **Banks and accounting software** used (personal and for the transport company); whether CODA/CSV export is available.
9. **Ghotra TMS integration:** may AURIX read TMS data (orders, invoices, drivers)? It holds customer and driver personal data, so this also has GDPR implications for the company.
10. **Home Assistant:** already running? Which devices (lights, climate, energy meter, solar, EV charger, locks, cameras)?
11. **Accountant:** AURIX will label tax interpretations for verification; who verifies them?

## Preferences (defaults chosen, change any time)
12. Default reply style: concise. Default model tier: standard (Sonnet 5.5), deep tier (Opus 5.5) for analysis.
13. Budget cap: €60/month of model spend.
