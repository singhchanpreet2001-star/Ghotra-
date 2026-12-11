import pytest

from aurix.language.detect import detect_language, reply_instruction


@pytest.mark.parametrize(
    ("text", "lang", "script"),
    [
        ("Kun je mij helpen met de btw-aangifte van dit kwartaal?", "nl", "latin"),
        ("Wat is het weer vandaag in Antwerpen?", "nl", "latin"),
        ("Can you research the best heat pumps for my house?", "en", "latin"),
        ("What should I do about the invoice from yesterday?", "en", "latin"),
        ("ਸਤ ਸ੍ਰੀ ਅਕਾਲ, ਤੁਸੀਂ ਕਿਵੇਂ ਹੋ?", "pa", "gurmukhi"),
        ("Sat sri akal ji, ki haal hai?", "pa", "latin"),
        ("Tusi mainu dasso kal da plan ki hai", "pa", "latin"),
    ],
)
def test_detects_language(text: str, lang: str, script: str) -> None:
    d = detect_language(text)
    assert d.language == lang
    assert d.script == script


def test_short_ambiguous_text_keeps_previous_language() -> None:
    assert detect_language("OK", previous="pa").language == "pa"
    assert detect_language("👍", previous="nl").language == "nl"


def test_reply_instruction_respects_punjabi_script() -> None:
    assert "Gurmukhi" in reply_instruction(detect_language("ਤੁਹਾਡਾ ਧੰਨਵਾਦ"))
    assert "Romanized" in reply_instruction(detect_language("Tusi kiddan ho veer ji"))
    assert reply_instruction(detect_language("Wat is de planning voor morgen?")) == "Reply in Dutch."
