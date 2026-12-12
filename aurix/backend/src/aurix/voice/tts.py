"""Text to speech with Piper voices, running locally. Voices are downloaded once from rhasspy/piper-voices."""

from __future__ import annotations

import re
from pathlib import Path

import numpy as np

VOICE_REPO = "rhasspy/piper-voices"


def voice_path(name: str) -> str:
    """'nl_BE-nathalie-medium' -> 'nl/nl_BE/nathalie/medium/nl_BE-nathalie-medium.onnx'"""
    locale, speaker, quality = name.split("-", 2)
    return f"{locale.split('_')[0]}/{locale}/{speaker}/{quality}/{name}.onnx"


def speakable(text: str, max_chars: int = 700) -> tuple[str, bool]:
    """Strip what should not be read aloud (links, markdown, code); cut at a sentence. Returns (text, truncated)."""
    t = re.sub(r"```.*?```", " ", text, flags=re.S)
    t = re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", t)
    t = re.sub(r"https?://\S+", "", t)
    t = re.sub(r"[*_#`>|]+", "", t)
    t = re.sub(r"^\s*[-•]\s+", "", t, flags=re.M)
    t = re.sub(r"\s+", " ", t).strip()
    if len(t) <= max_chars:
        return t, False
    cut = t[:max_chars]
    end = max(cut.rfind(". "), cut.rfind("? "), cut.rfind("! "), cut.rfind("। "))
    return (cut[: end + 1] if end > max_chars // 3 else cut).strip(), True


class TextToSpeech:
    def __init__(self, voices: dict[str, str], cache_dir: Path) -> None:
        self.voices = {lang: v for lang, v in voices.items() if v}
        self.cache_dir = cache_dir
        self._loaded: dict[str, object] = {}

    def has_voice(self, language: str) -> bool:
        return language in self.voices

    def _voice(self, language: str):
        if language not in self._loaded:
            from huggingface_hub import hf_hub_download
            from piper_tts import PiperVoice

            rel = voice_path(self.voices[language])
            model = hf_hub_download(VOICE_REPO, rel, cache_dir=str(self.cache_dir))
            hf_hub_download(VOICE_REPO, rel + ".json", cache_dir=str(self.cache_dir))
            self._loaded[language] = PiperVoice.load(model)
        return self._loaded[language]

    def preload(self) -> None:
        for lang in self.voices:
            self._voice(lang)

    def synthesize(self, text: str, language: str) -> tuple[np.ndarray, int] | None:
        if not self.has_voice(language) or not text.strip():
            return None
        chunks = list(self._voice(language).synthesize(text))  # type: ignore[attr-defined]
        if not chunks:
            return None
        return np.concatenate([c.audio_float_array for c in chunks]).astype(np.float32), chunks[0].sample_rate
