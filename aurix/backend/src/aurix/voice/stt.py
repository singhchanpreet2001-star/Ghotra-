"""Speech to text with faster-whisper, running locally on the CPU."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import numpy as np

from aurix.voice.audio import SAMPLE_RATE, decode

LANGS = ("nl", "en", "pa")
# Punjabi speech is often detected as Hindi or Urdu by Whisper; AURIX only expects nl/en/pa.
_NEAR_PUNJABI = {"hi", "ur"}


def cpu_threads() -> int:
    """Threads for recognition: the physical cores (about half the logical ones), at least 4, at most 8. The
    library's default is 4, which leaves most of a modern laptop idle while the owner waits."""
    import os

    return max(4, min(8, (os.cpu_count() or 8) // 2))


def _join(segments) -> str:
    return " ".join(s.text.strip() for s in segments).strip()


@dataclass
class Transcript:
    text: str
    language: str
    probability: float
    seconds: float


class SpeechToText:
    def __init__(
        self,
        model_size: str,
        cache_dir: Path,
        compute_type: str = "int8",
        punjabi_model: str = "",
        prefer: str = "nl",
        vocabulary: str = "",
        beam: int = 1,
    ) -> None:
        from faster_whisper import WhisperModel

        self.beam = max(1, beam)
        self.prefer = prefer if prefer in LANGS else "nl"
        # "AURIX" plus the owner's own names and words, spelled the way they should come out
        words = [w.strip() for w in vocabulary.split(",") if w.strip()]
        self.hotwords = " ".join(["AURIX", *words])
        cache_dir.mkdir(parents=True, exist_ok=True)
        self.model_size = model_size
        self.cache_dir, self.compute_type = cache_dir, compute_type
        self.punjabi_model = punjabi_model
        self.threads = cpu_threads()
        self._m = WhisperModel(
            model_size,
            device="cpu",
            compute_type=compute_type,
            download_root=str(cache_dir),
            cpu_threads=self.threads,
        )
        self._pa: object | None = None

    def _punjabi(self):
        if self._pa is None:
            from faster_whisper import WhisperModel

            self._pa = WhisperModel(
                self.punjabi_model,
                device="cpu",
                compute_type=self.compute_type,
                download_root=str(self.cache_dir),
                cpu_threads=self.threads,
            )
        return self._pa

    def transcribe(self, audio: np.ndarray | bytes, language: str | None = None) -> Transcript:
        if isinstance(audio, bytes):
            audio = decode(audio)
        seconds = len(audio) / SAMPLE_RATE
        prob = 1.0
        text: str | None = None
        if language is None:
            # One pass: Whisper detects the language on the encoder output it then decodes from. Only when our
            # choice differs from Whisper's (a Dutch sentence it thought was English) is the sentence decoded again.
            segments, info = self._m.transcribe(audio, language=None, **self._options(self.hotwords))
            scores = dict(info.all_language_probs or [(info.language, info.language_probability)])
            scores["pa"] = max(scores.get("pa", 0.0), *(scores.get(x, 0.0) for x in _NEAR_PUNJABI))
            language = self._choose(scores)
            prob = scores.get(language, 0.0)
            if language == info.language and language != "pa":
                text = _join(segments)
        if language == "pa" and self.punjabi_model:
            # The general model is poor at Punjabi (and slow on it: repeated fallbacks). Use it only for the wake
            # word at the start, an English-sounding name, then let the Punjabi model do the sentence.
            head = self._text(self._m, audio[: int(2.5 * SAMPLE_RATE)], "en", hotwords="AURIX", fallback=False, beam=1)
            text = self._punjabi_text(audio, head)
        else:
            if text is None:
                # "AURIX" as a hotword makes the recogniser spell the wake word consistently.
                text = self._text(self._m, audio, language, hotwords=self.hotwords, beam=self.beam)
            text = self._recover_wake(audio, text)
        return Transcript(text=text, language=language, probability=round(prob, 3), seconds=round(seconds, 2))

    def _options(self, hotwords: str | None) -> dict:
        return {
            "beam_size": self.beam,
            "hotwords": hotwords,
            "condition_on_previous_text": False,
            "temperature": (0.0, 0.4),
        }

    def quick(self, audio: np.ndarray, language: str) -> str:
        """Fast check of a short window (barge-in while AURIX speaks): general model, no fallbacks, no
        language detection, no Punjabi model."""
        lang = language if language in ("nl", "en") else "en"
        return self._text(self._m, audio, lang, hotwords="AURIX stop", fallback=False, beam=1)

    def _choose(self, scores: dict[str, float]) -> str:
        """Most likely of nl/en/pa, but the owner's usual language wins unless another is at least twice as
        likely: a Dutch sentence that starts with the English-sounding "AURIX" must not become English."""
        best = max(LANGS, key=lambda lang: scores.get(lang, 0.0))
        if best != self.prefer and scores.get(best, 0.0) < 2 * scores.get(self.prefer, 0.0):
            return self.prefer
        return best

    @staticmethod
    def _text(
        model,
        audio: np.ndarray,
        language: str,
        hotwords: str | None = None,
        fallback: bool = True,
        beam: int = 5,
    ) -> str:
        # beam 5 helped the small model (34% instead of 41% word errors on Dutch, ADR 0006); the large model is
        # run greedy by default (stt_beam=1, ADR 0010)
        segments, _ = model.transcribe(
            audio,
            language=language,
            beam_size=beam,
            hotwords=hotwords,
            condition_on_previous_text=False,
            temperature=(0.0, 0.4) if fallback else 0.0,
        )
        return _join(segments)

    def _recover_wake(self, audio: np.ndarray, text: str) -> str:
        """Whisper often drops a name at the very start of a sentence ("AURIX, wat staat er…" becomes "Wat staat
        er…"). If the wake word is missing, listen to the first 1.5 s once more, as English with the hotword; if
        that hears "AURIX", put it back in front. Measured on generated speech: wake word found 32/32 instead of
        25/32, no false wakes in 32 sentences without it (see ADR 0006)."""
        from aurix.voice.wake import find_wake

        if not text or find_wake(text)[0]:
            return text
        head = self._text(self._m, audio[: int(1.5 * SAMPLE_RATE)], "en", hotwords="AURIX", fallback=False, beam=1)
        woke, _ = find_wake(head)
        return f"AURIX, {text}" if woke else text

    def _punjabi_text(self, audio: np.ndarray, general: str) -> str:
        """Re-transcribe Punjabi with the Punjabi model. The general model is better at the wake word (an English
        name), the Punjabi model at everything else: keep "AURIX" from the first if it heard it."""
        from aurix.voice.wake import find_wake

        text = self._text(self._punjabi(), audio, "pa", beam=1)  # keeps Punjabi at ~8 s per sentence
        woke_general, _ = find_wake(general)
        woke_pa, rest = find_wake(text)
        if woke_pa:
            return f"AURIX, {rest}".strip(", ")
        if woke_general and text:
            # the Punjabi model writes the name as some Gurmukhi word: replace that first word
            return "AURIX, " + text.split(maxsplit=1)[-1] if " " in text else "AURIX"
        return text
