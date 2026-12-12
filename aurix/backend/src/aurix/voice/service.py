"""Voice service: local speech recognition and speech synthesis, loaded in the background.

Install with `pip install -e ".[voice]"`. Models download once on first use (Whisper and Piper voices from
Hugging Face). Audio is processed in memory and never stored; only the transcript enters the conversation.
"""

from __future__ import annotations

import asyncio
import logging
import time
from pathlib import Path
from typing import Any

import numpy as np

from aurix.voice.audio import to_wav
from aurix.voice.tts import speakable

log = logging.getLogger("aurix.voice")

# Spoken notices in each language (only spoken where a voice exists for that language).
NOTICES: dict[str, dict[str, str]] = {
    "approval": {
        "nl": "Dit vraagt je goedkeuring. Kijk in de console.",
        "en": "This needs your approval. Please check the console.",
        "pa": "ਇਸ ਲਈ ਤੁਹਾਡੀ ਮਨਜ਼ੂਰੀ ਚਾਹੀਦੀ ਹੈ। ਕਿਰਪਾ ਕਰਕੇ ਕੰਸੋਲ ਵੇਖੋ।",
    },
    "more": {
        "nl": "De rest staat in de console.",
        "en": "The rest is in the console.",
        "pa": "ਬਾਕੀ ਕੰਸੋਲ ਵਿੱਚ ਹੈ।",
    },
    "busy": {
        "nl": "Er wacht nog een goedkeuring in de console.",
        "en": "An approval is still waiting in the console.",
        "pa": "ਕੰਸੋਲ ਵਿੱਚ ਇੱਕ ਮਨਜ਼ੂਰੀ ਅਜੇ ਬਾਕੀ ਹੈ।",
    },
    "error": {
        "nl": "Dat lukte niet. De details staan in de console.",
        "en": "That did not work. The details are in the console.",
        "pa": "ਇਹ ਨਹੀਂ ਹੋ ਸਕਿਆ। ਵੇਰਵੇ ਕੰਸੋਲ ਵਿੱਚ ਹਨ।",
    },
}


class VoiceService:
    """state: off | loading | ready | unavailable (detail says why)."""

    def __init__(
        self,
        stt_model: str,
        voices: dict[str, str],
        cache_dir: Path,
        enabled: bool = True,
        stt: Any = None,
        tts: Any = None,
        stt_model_pa: str = "",
        prefer: str = "nl",
        vocabulary: str = "",
        beam: int = 1,
    ) -> None:
        self.prefer, self.vocabulary, self.beam = prefer, vocabulary, beam
        self.stt_model = stt_model
        self.stt_model_pa = stt_model_pa
        self.voices = {k: v for k, v in voices.items() if v}
        self.cache_dir = cache_dir
        self.stt, self.tts = stt, tts
        self.state = "ready" if (stt and tts) else ("loading" if enabled else "off")
        self.detail = ""
        self._task: asyncio.Task[None] | None = None
        self._lock = asyncio.Lock()  # one recognition at a time: CPU-bound
        self.last_recognition_seconds: float | None = None  # shown on the System page: is the model too slow?

    def start(self) -> None:
        if self.state == "loading" and self._task is None:
            self._task = asyncio.create_task(self._load())

    async def wait_ready(self) -> None:
        if self._task:
            await self._task

    async def _load(self) -> None:
        try:
            from aurix.voice.stt import SpeechToText
            from aurix.voice.tts import TextToSpeech

            self.tts = TextToSpeech(self.voices, self.cache_dir)
            await asyncio.to_thread(self.tts.preload)
            self.stt = await asyncio.to_thread(
                SpeechToText,
                self.stt_model,
                self.cache_dir,
                "int8",
                self.stt_model_pa,
                self.prefer,
                self.vocabulary,
                self.beam,
            )
            self.state, self.detail = "ready", ""
            log.info("voice ready (speech recognition %s, voices %s)", self.stt_model, self.voices)
        except ImportError:
            self.state, self.detail = "unavailable", 'the voice extra is not installed (pip install -e ".[voice]")'
            log.info("voice unavailable: %s", self.detail)
        except Exception as e:
            self.state = "unavailable"
            self.detail = f"voice models could not be loaded: {type(e).__name__}: {str(e)[:200]}"
            log.warning("voice unavailable: %s", self.detail)

    @property
    def ready(self) -> bool:
        return self.state == "ready"

    def can_speak(self, language: str) -> bool:
        return self.ready and bool(self.tts) and self.tts.has_voice(language)

    async def transcribe(self, audio: np.ndarray | bytes, language: str | None = None):
        if not self.ready:
            raise RuntimeError(f"voice is {self.state}" + (f": {self.detail}" if self.detail else ""))
        async with self._lock:
            start = time.monotonic()
            result = await asyncio.to_thread(self.stt.transcribe, audio, language)
            self.last_recognition_seconds = round(time.monotonic() - start, 2)
            return result

    async def quick(self, audio: np.ndarray, language: str) -> str:
        """Short-window check used for barge-in; skipped (empty) if a full recognition is running."""
        if not self.ready or self._lock.locked():
            return ""
        async with self._lock:
            return await asyncio.to_thread(self.stt.quick, audio, language)

    async def synthesize(self, text: str, language: str) -> tuple[np.ndarray, int] | None:
        if not self.can_speak(language):
            return None
        return await asyncio.to_thread(self.tts.synthesize, text, language)

    async def speech_for_reply(self, reply: str, language: str) -> tuple[np.ndarray, int] | None:
        """Speakable version of a reply (links/markdown removed, long answers cut with a pointer to the console)."""
        text, cut = speakable(reply)
        if cut:
            text += " " + NOTICES["more"].get(language, NOTICES["more"]["en"])
        return await self.synthesize(text, language)

    async def wav_for(self, text: str, language: str) -> bytes | None:
        out = await self.speech_for_reply(text, language)
        return to_wav(*out) if out else None

    def status(self) -> dict[str, Any]:
        return {
            "state": self.state,
            "detail": self.detail,
            "speech_recognition": self.stt_model,
            "speech_recognition_punjabi": self.stt_model_pa or self.stt_model,
            "last_recognition_seconds": self.last_recognition_seconds,
            "voices": self.voices,
        }
