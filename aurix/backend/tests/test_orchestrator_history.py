from aurix.core.orchestrator import api_messages


def t(text):
    return [{"type": "text", "text": text}]


def test_orphaned_turn_context_is_dropped():
    rows = [
        {"role": "user", "content": t("hoi")},
        {"role": "system", "content": t("ctx 1")},  # this turn failed: no assistant reply
        {"role": "user", "content": t("nog eens")},
        {"role": "system", "content": t("ctx 2")},
    ]
    out = api_messages(rows)
    assert [m["role"] for m in out] == ["user", "system"]
    assert out[0]["content"] == t("hoi") + t("nog eens")
    assert out[1]["content"] == t("ctx 2")


def test_valid_transcript_is_unchanged():
    rows = [
        {"role": "user", "content": t("a")},
        {"role": "system", "content": t("ctx")},
        {"role": "assistant", "content": t("b")},
        {"role": "user", "content": t("c")},
        {"role": "system", "content": t("ctx")},
    ]
    assert api_messages(rows) == rows
