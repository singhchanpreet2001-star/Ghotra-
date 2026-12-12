"""Wake word detection on a transcript.

AURIX listens only while someone speaks (voice activity detection), transcribes the utterance locally, and acts
only if it starts with the wake word. Speech recognition spells the made-up name in many ways ("Aurics", "Oryx",
"Oorix", "ORIX", or in Gurmukhi), so matching is deliberately fuzzy, but only at the start of the utterance.
"""

from __future__ import annotations

import re
import unicodedata

# Latin spellings: (h)au/o/oo/ou/aw + r(r) + i/y/e/ee + x/ks/cs/kz/ckx...
_LATIN = re.compile(r"^(?:h?(?:au|aw|ou|oo|o|a))rr?(?:i|y|e|ee|ie)(?:x|ks|kz|cs|cks|ckx|ques|k|c)$")
# Gurmukhi / Devanagari / Shahmukhi renderings that recognisers produce for "aurix"
_OTHER = re.compile(r"^(?:ਔ|ਓ|ਆ|ਅ)ਰ[ਿੀ]?(?:ਕਸ|ਕ੍ਸ|ਕ|ਸ)|^(?:औ|ओ|ऑ|आ)र[िी]?(?:क्स|कस|क)|^(?:او|آو|ا)ر[یي]?کس")
_FILLERS = {"hey", "hi", "hallo", "hoi", "oké", "oke", "ok", "okay", "ਹੇ", "ਓਏ"}


def _fold(word: str) -> str:
    word = unicodedata.normalize("NFKD", word)
    return "".join(c for c in word if not unicodedata.combining(c) or "਀" <= c <= "੿" or "ऀ" <= c <= "ॿ").lower()


def _words(text: str) -> list[str]:
    return [w for w in re.split(r"[\s,.!?;:¡¿\"'()\-–—]+", text.strip()) if w]


def is_wake_word(word: str) -> bool:
    w = _fold(word)
    latin = re.sub(r"[^a-z]", "", w)
    if latin and len(latin) == len(re.sub(r"[^\w]", "", w)):
        return bool(_LATIN.match(latin)) and 3 <= len(latin) <= 8
    return bool(_OTHER.match(w))


def find_wake(text: str) -> tuple[bool, str]:
    """(found, rest): rest is the command after the wake word, without leading punctuation."""
    words = _words(text)
    for i, w in enumerate(words[:3]):
        if is_wake_word(w):
            # rebuild the remainder from the original text after this occurrence
            idx = 0
            for _ in range(i + 1):
                m = re.search(re.escape(words[_]), text[idx:])
                idx += m.end() if m else 0
            return True, text[idx:].lstrip(" ,.!?;:-–—").strip()
        if _fold(w) not in _FILLERS:
            return False, text.strip()
    return False, text.strip()
