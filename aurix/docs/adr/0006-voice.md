# ADR 0006 – Voice: local Whisper + Piper, wake word by transcription, inside Core

Status: accepted (2026-12-12, AURIX 0.4.0)

## Context
The owner wants to say "AURIX …" and get a spoken answer, in Dutch, English and Punjabi, within a budget that
leaves no room for paid speech APIs. The planned design (ARCHITECTURE, M0) was a separate voice-node process with
a custom-trained openWakeWord model.

## What was measured (this environment, CPU only; speech generated with Piper and Meta MMS)
* faster-whisper `small` (int8) with "AURIX" as hotword: Dutch and English commands transcribed correctly and the
  wake word spelled "AURIX"/"ORIX"; ~2 s per utterance here. `base` dropped the wake word in English.
* Punjabi with general Whisper (`small`, `large-v3-turbo`): unusable (Latin junk, or Devanagari) and slow.
  `aipanjab/faster-whisper-medium-pa` (Whisper medium fine-tuned on Punjabi, MIT): correct Gurmukhi
  ("ਮੇਰੀ ਮਾਤਾ ਜੀ ਦਾ ਜਨਮ ਦਿਨ ਕਦੋਂ ਹੈ?"), ~5 s per utterance here. `cutvideogaps/indicwhisper-punjabi-ct2`: similar
  text but trailing hallucinations.
* Piper `nl_BE-nathalie-medium` and `en_GB-alba-medium` produce speech that Whisper transcribes back correctly.
* No Piper voice exists for Punjabi. Meta's MMS Punjabi voice works but needs PyTorch (~1 GB) and is licensed
  CC-BY-NC 4.0.

## Decision
* **Speech recognition:** faster-whisper `small` locally; when the language is Punjabi (or Hindi/Urdu, which
  Whisper often reports for Punjabi), the utterance is re-transcribed with the Punjabi model, downloaded on first
  Punjabi use. The general model then only reads the first 2.5 s for the wake word.
* **Wake word:** Silero VAD (bundled with faster-whisper) cuts the microphone stream into utterances; each is
  transcribed and acts only if it starts with a fuzzy match of "AURIX" (Aurics, Oryx, ORIX, ਔਰਿਕਸ …), optionally
  after "hey/ok". "AURIX" alone gives a beep and a 6-second window for the question; after a reply there is an
  8-second follow-up window without the wake word. Training a custom openWakeWord model was set aside: it needs a
  large synthetic-data pipeline and GPU time, and transcription-based detection works in all three languages today.
  Whisper often drops a name at the start of a sentence; when the transcript has no wake word, the first 1.5 s
  are transcribed once more as English with "AURIX" as hotword and the wake word is restored if heard there.
  Measured on 8 generated variants each of 4 nl/en commands and 4 sentences without the wake word ("Erik, kom je
  eten?", "Are you there?" …): wake word found 25/32 → 32/32, false wakes 0/32 both ways (beam size 5: 28/32;
  "AURIX" as initial prompt: 8/32).
  Cost: Whisper runs on every utterance heard (CPU), not only after the wake word, plus the 1.5 s re-check on
  utterances without it (~1 s here).
* **Speech synthesis:** Piper (GPL-3.0, fine for private use) with Belgian Dutch and British English voices.
  Punjabi replies are shown as text and AURIX says (in Dutch/English) that the answer is in the console, until the
  owner chooses a Punjabi voice (OPEN_QUESTIONS #4).
* **Placement:** the listener runs inside Core (`aurix-server`), switched on from the console or with
  `AURIX_VOICE_LISTEN=true`. One process to start; no token handling for a separate node. The console also has
  push-to-talk (browser microphone → `/api/voice/transcribe`) and "read replies aloud" (`/api/voice/speak`).
* **Safety:** voice never approves Level-2/3 actions; AURIX says the approval is waiting in the console. Audio is
  processed in memory and never written to disk; only transcripts enter the conversation.

## Consequences
* Extra install: `pip install -e ".[voice]"`; downloads ~0.6 GB (Whisper small + two voices), plus ~1.5 GB the
  first time Punjabi is spoken.
* Not done yet: a measured false-wake rate over a day of background audio, and a Punjabi voice.

## Update 0.5.0 (after the first live test)
* **Recognition:** compared on 60 generated Dutch commands (3 Piper voices, clean and with noise at 15 dB SNR) on
  this environment's 4-core CPU: `small` greedy 41% word errors at 2.4 s per command, `small` beam 5 34% at 2.7 s,
  `large-v3-turbo` 30% at 11.8 s. Beam 5 is the default; turbo stays an option (`AURIX_STT_MODEL`) for a fast PC.
  The error rates are pessimistic: numbers written as digits count as errors and one test voice (nl_NL mls) was
  hard to understand even alone. Punjabi stays at beam 1 to keep it near 8 s.
* **Language:** Whisper sometimes labels a Dutch sentence starting with "AURIX" as English, and the reply then came
  in English. The owner's language (`AURIX_VOICE_LANGUAGE`, default nl) now wins unless another language is at
  least twice as likely, and a voice turn passes the recogniser's language to the orchestrator (instead of a
  text guess on a flawed transcript) with an instruction: one language only, never repeat or translate, short,
  no lists or links.
* **Barge-in:** while AURIX speaks, the last 2 s of microphone audio are transcribed every 0.6 s (general model,
  beam 1) and checked for "AURIX" or a stop word that is not in AURIX's own sentence (its echo). Measured on a
  simulated laptop (AURIX's voice through a room with 45 ms delay and reverberation at 0.3-0.6 of full scale,
  owner's voice on top): with an intelligible voice "AURIX, stop" / "Stop" / "Wacht even" / "AURIX" were caught
  8/8; AURIX's own voice alone triggered 0 of 39 windows. Reference-based echo suppression was tried and dropped:
  it caught no more and caused 4/39 false stops. A "AURIX, stop" initial prompt was also dropped (8/36 false).
  Speaking louder than the laptop's speakers, a softer `AURIX_VOICE_VOLUME` or a headset make it more reliable; the
  ■ Stop button always works. A separate always-on voice node remains possible for M5.
