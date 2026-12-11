"""Lightweight language identification for Dutch (nl), English (en) and Punjabi (pa).

Deliberately dependency-free and deterministic so it runs on every message at no cost:

* Gurmukhi script (U+0A00-U+0A7F) is unambiguous Punjabi.
* Shahmukhi (Arabic-script Punjabi) is detected by script but reported with lower confidence,
  because Urdu uses the same script.
* Latin text is scored with weighted marker words for each language. Romanized Punjabi is
  recognised from common function words and greetings ("tusi", "kiddan", "mainu", "sat sri akal").

When the score is too weak (short or mixed messages) the caller's previous language is kept. This
is a heuristic; speech input will additionally carry Whisper's language guess (milestone M3).
"""

from __future__ import annotations

import re
from dataclasses import dataclass

LANGS = ("nl", "en", "pa")

_WORD = re.compile(r"[a-zA-ZÀ-ɏ']+")

_MARKERS: dict[str, dict[str, float]] = {
    "nl": {
        w: 1.0
        for w in (
            "de het een en ik je jij u niet wat van dat zijn voor met maar hoe waar wanneer waarom kan "
            "kun wil graag bedankt dank alsjeblieft alstublieft goedemorgen goedemiddag goedenavond hallo "
            "mijn jouw onze ook nog al wel geen deze die dit naar bij uit over moet moeten heb hebben "
            "kunnen zou zal welke wie er hier daar vandaag morgen gisteren factuur btw belasting rekening "
            "zoek maak maken bereken stuur toon geef helpen help me mij hoeveel twee drie vier vijf zes zeven "
            "acht negen tien dan als om te nu omdat welk wordt worden heeft hebt ben bent mag gaat gaan doen "
            "onderzoek artikel bronnen samenvatting"
        ).split()
    },
    "en": {
        w: 1.0
        for w in (
            "the and you your what how why when where which who this that these those with for from "
            "please thanks thank hello hi good morning evening can could would should will my our "
            "it's i'm don't isn't are was were have has had do does did not of to into about "
            "find make calculate send show give research write build tell me today tomorrow yesterday "
            "many much two three four five six seven eight nine ten than then because sources summary"
        ).split()
    },
    "pa": {
        w: 1.5
        for w in (
            "tusi tussi tusin tuhanu tuhada tuhadi tera teri mainu menu mera meri sanu sada sadi "
            "kiddan kidda kive kiven kithe kidhar kaun kehra kehri kyon kyun ki haal changa changi "
            "theek thik haan nahi nai hega hegi sat sri akal shukriya meharbani veer paaji bhaji ji "
            "karo kardo dasso dass daso chahida chahidi howega hoyega ohna ehna kuch bahut bohot "
            "jaldi hun hunn gall gal kar raha rahi rahe"
        ).split()
    },
}
# Single letters and words shared across languages carry no signal.
for _w in ("ik", "is", "me", "a", "i", "in", "op", "hi"):
    for _lang in LANGS:
        _MARKERS[_lang].pop(_w, None)


@dataclass(frozen=True)
class Detection:
    language: str  # nl | en | pa
    confidence: float  # 0..1
    script: str  # latin | gurmukhi | shahmukhi | unknown


def _script_counts(text: str) -> tuple[int, int, int]:
    gurmukhi = sum(1 for c in text if "਀" <= c <= "੿")
    arabic = sum(1 for c in text if "؀" <= c <= "ۿ")
    latin = sum(1 for c in text if c.isascii() and c.isalpha())
    return gurmukhi, arabic, latin


def detect_language(text: str, previous: str | None = None) -> Detection:
    fallback = previous if previous in LANGS else "en"
    gurmukhi, arabic, latin = _script_counts(text)
    letters = gurmukhi + arabic + latin
    if letters == 0:
        return Detection(fallback, 0.0, "unknown")
    if gurmukhi / letters > 0.3:
        return Detection("pa", 0.99, "gurmukhi")
    if arabic / letters > 0.3:
        return Detection("pa", 0.6, "shahmukhi")

    words = [w.lower() for w in _WORD.findall(text)]
    scores = {lang: sum(_MARKERS[lang].get(w, 0.0) for w in words) for lang in LANGS}
    # Two-word Punjabi phrases are strong evidence.
    lowered = " ".join(words)
    for phrase in ("sat sri akal", "ki haal", "kiddan ho", "ki gal", "ki gall"):
        if phrase in lowered:
            scores["pa"] += 3.0

    best = max(scores, key=lambda k: scores[k])
    total = sum(scores.values())
    if scores[best] < 1.0 or total == 0:
        return Detection(fallback, 0.2, "latin")
    confidence = scores[best] / total
    if confidence < 0.5 and previous in LANGS:
        return Detection(previous, confidence, "latin")
    return Detection(best, round(min(confidence, 0.95), 2), "latin")


LANGUAGE_NAMES = {"nl": "Dutch", "en": "English", "pa": "Punjabi"}


def reply_instruction(det: Detection) -> str:
    if det.language == "pa":
        script = (
            "Gurmukhi script"
            if det.script == "gurmukhi"
            else (
                "Shahmukhi script"
                if det.script == "shahmukhi"
                else "Romanized Punjabi (Latin letters), as the owner wrote"
            )
        )
        return f"Reply in Punjabi, using {script}."
    return f"Reply in {LANGUAGE_NAMES[det.language]}."
