# ADR 0010 – Faster voice: large-v3-turbo in one pass, streamed speech, fast tier

Status: accepted (2026-12-12, AURIX 0.13.0)

## Context
The owner: "die verstaat ons niet zo goed en geeft echt late antwoorden". Causes found in 0.12:
1. `small` Whisper made many mistakes on Dutch/Flemish.
2. Every utterance was encoded twice (language detection, then transcription).
3. AURIX waited for the complete answer before synthesising any speech.
4. Spoken questions used the standard tier (medium effort), like long typed work.

The owner chose local recognition with a large model (free, audio stays on the laptop) over a paid cloud API.

## Decision
* `stt_model = large-v3-turbo` (int8, ~1.6 GB, downloaded on first start); `small` stays available.
* One pass: `transcribe(language=None)` detects the language on the encoder output it decodes from. A second
  decode happens only when AURIX's choice (preferred language wins unless another is 2× as likely) differs from
  Whisper's. Greedy decoding (`stt_beam=1`). Threads = physical cores (4–8) instead of the library's 4.
* Replies stream: the orchestrator's text events go to a `SentenceSplitter` (code blocks skipped, 700-char cap
  with the "rest in the console" notice); each sentence is synthesised while the previous one plays. Same in the
  browser console (🔊). Barge-in works as before; the turn finishes and is saved even when interrupted.
* Spoken turns use `voice_tier = fast` unless the normal router would pick `deep` (research, analysis, long).
* End-of-speech silence 700 → 600 ms (`voice_silence_ms`).
* The System page shows how long the last sentence took to recognise, so the owner can judge the model.

## What was measured (this container: 4 shared vCPUs, Xeon 2.3 GHz; 60 Piper-generated Dutch commands,
3 voices, clean + noise)
| model | word errors | per sentence |
|---|---|---|
| small, beam 5 (0.12 setting) | 39.9% | 3.2 s |
| large-v3-turbo, beam 1, one pass | 33.7% | 9.2 s |

Generated speech flatters neither model (Piper voices, short sentences); published results on real Dutch speech
show a much larger gap between small and large-v3 models. On this slow CPU the large model is ~3× slower; a recent
8-core laptop should be several times faster than this container, but this was not measured on the owner's laptop.
The real-model test (Piper → VAD → Whisper → wake word, Dutch and English, and "AURIX, stop" over AURIX's own voice)
passes with large-v3-turbo.

## Consequences
* Time to first spoken word ≈ recognition + time to the first sentence of the fast model + one Piper sentence,
  instead of recognition × 2 + whole answer on the standard model + whole answer in Piper.
* If recognition is too slow on the owner's laptop, `AURIX_STT_MODEL=small` (or `medium`) is one line in `.env`.
