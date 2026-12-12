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


_SENTENCE_END = re.compile(r"(?<=[.!?।…])[\"')\]]*\s+|\n{2,}|\n(?=\s*[-•*\d])")


class SentenceSplitter:
    """Turns a stream of text pieces (the model typing its reply) into speakable sentences, so AURIX can start
    talking after the first sentence instead of after the whole answer. Code blocks are skipped; after
    `max_chars` of speech the rest is left for the console (`cut` becomes True)."""

    def __init__(self, max_chars: int = 700, min_chars: int = 12) -> None:
        self.buf = ""
        self.spoken = 0
        self.cut = False
        self.max_chars, self.min_chars = max_chars, min_chars

    def feed(self, piece: str) -> list[str]:
        self.buf += piece
        return self._take(final=False)

    def flush(self) -> list[str]:
        return self._take(final=True)

    def _take(self, final: bool) -> list[str]:
        out: list[str] = []
        while not self.cut:
            fence = self.buf.find("```")
            if fence != -1:
                close = self.buf.find("```", fence + 3)
                if close == -1 and not final:
                    head = self.buf[:fence]  # inside an unfinished code block: speak only what came before
                else:
                    self.buf = self.buf[:fence] + " " + (self.buf[close + 3 :] if close != -1 else "")
                    continue
            else:
                head = self.buf
            m = None
            for cand in _SENTENCE_END.finditer(head):
                if len(head[: cand.start()].strip()) >= self.min_chars:
                    m = cand
                    break
            if m is None:
                if final and self.buf.strip():
                    sentence, self.buf = self.buf, ""
                else:
                    break
            else:
                sentence, self.buf = self.buf[: m.end()], self.buf[m.end() :]
            text, _ = speakable(sentence, max_chars=10_000)
            if not text:
                continue
            if self.spoken + len(text) > self.max_chars and self.spoken:
                self.cut = True
                break
            self.spoken += len(text)
            out.append(text)
        return out
