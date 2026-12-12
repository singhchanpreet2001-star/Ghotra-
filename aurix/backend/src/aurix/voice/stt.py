"""Speech to text with faster-whisper, running locally on the CPU."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import numpy as np

from aurix.voice.audio import SAMPLE_RATE, decode

LANGS = ("nl", "en", "pa")
# Punjabi speech is often detected as Hindi or Urdu by Whisper; AURIX only expects nl/en/pa.
_NEAR_PUNJABI = {"hi", "ur"}


@dataclass
class Transcript:
    text: str
    language: str
    probability: float
    seconds: float


class SpeechToText:
    def __init__(self, model_size: str, cache_dir: Path, compute_type: str = "int8", punjabi_model: str = "") -> None:
        from faster_whisper import WhisperModel

        cache_dir.mkdir(parents=True, exist_ok=True)
        self.model_size = model_size
        self.cache_dir, self.compute_type = cache_dir, compute_type
        self.punjabi_model = punjabi_model
        self._m = WhisperModel(model_size, device="cpu", compute_type=compute_type, download_root=str(cache_dir))
        self._pa: object | None = None

    def _punjabi(self):
        if self._pa is None:
            from faster_whisper import WhisperModel

            self._pa = WhisperModel(
                self.punjabi_model, device="cpu", compute_type=self.compute_type, download_root=str(self.cache_dir)
            )
        return self._pa

    def transcribe(self, audio: np.ndarray | bytes, language: str | None = None) -> Transcript:
        if isinstance(audio, bytes):
            audio = decode(audio)
        seconds = len(audio) / SAMPLE_RATE
        prob = 1.0
        if language is None:
            _, _, all_probs = self._m.detect_language(audio)
            scores = dict(all_probs)
            scores["pa"] = max(scores.get("pa", 0.0), *(scores.get(x, 0.0) for x in _NEAR_PUNJABI))
            language = max(LANGS, key=lambda lang: scores.get(lang, 0.0))
            prob = scores.get(language, 0.0)
        if language == "pa" and self.punjabi_model:
            # The general model is poor at Punjabi (and slow on it: repeated fallbacks). Use it only for the wake
            # word at the start, an English-sounding name, then let the Punjabi model do the sentence.
            head = self._text(self._m, audio[: int(2.5 * SAMPLE_RATE)], "en", hotwords="AURIX", fallback=False)
            text = self._punjabi_text(audio, head)
        else:
            # "AURIX" as a hotword makes the recogniser spell the wake word consistently.
            text = self._text(self._m, audio, language, hotwords="AURIX")
            text = self._recover_wake(audio, text)
        return Transcript(text=text, language=language, probability=round(prob, 3), seconds=round(seconds, 2))

    @staticmethod
    def _text(model, audio: np.ndarray, language: str, hotwords: str | None = None, fallback: bool = True) -> str:
        segments, _ = model.transcribe(
            audio,
            language=language,
            beam_size=1,
            hotwords=hotwords,
            condition_on_previous_text=False,
            temperature=(0.0, 0.4) if fallback else 0.0,
        )
        return " ".join(s.text.strip() for s in segments).strip()

    def _recover_wake(self, audio: np.ndarray, text: str) -> str:
        """Whisper often drops a name at the very start of a sentence ("AURIX, wat staat er…" becomes "Wat staat
        er…"). If the wake word is missing, listen to the first 1.5 s once more, as English with the hotword; if
        that hears "AURIX", put it back in front. Measured on generated speech: wake word found 32/32 instead of
        25/32, no false wakes in 32 sentences without it (see ADR 0006)."""
        from aurix.voice.wake import find_wake

        if not text or find_wake(text)[0]:
            return text
        head = self._text(self._m, audio[: int(1.5 * SAMPLE_RATE)], "en", hotwords="AURIX", fallback=False)
        woke, _ = find_wake(head)
        return f"AURIX, {text}" if woke else text

    def _punjabi_text(self, audio: np.ndarray, general: str) -> str:
        """Re-transcribe Punjabi with the Punjabi model. The general model is better at the wake word (an English
        name), the Punjabi model at everything else: keep "AURIX" from the first if it heard it."""
        from aurix.voice.wake import find_wake

        text = self._text(self._punjabi(), audio, "pa")
        woke_general, _ = find_wake(general)
        woke_pa, rest = find_wake(text)
        if woke_pa:
            return f"AURIX, {rest}".strip(", ")
        if woke_general and text:
            # the Punjabi model writes the name as some Gurmukhi word: replace that first word
            return "AURIX, " + text.split(maxsplit=1)[-1] if " " in text else "AURIX"
        return text
