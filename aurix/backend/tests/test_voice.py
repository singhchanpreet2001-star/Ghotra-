"""M3: voice. Fakes for the models in ordinary tests; one optional test runs the real local models end to end."""

from __future__ import annotations

import asyncio
import os
from pathlib import Path

import numpy as np
import pytest
from fastapi.testclient import TestClient

from aurix.config import Settings
from aurix.main import create_app
from aurix.voice.audio import FRAME, SAMPLE_RATE, Segmenter, from_wav, resample, to_wav
from aurix.voice.listener import VoiceListener, VoiceReply
from aurix.voice.service import VoiceService
from aurix.voice.stt import Transcript
from aurix.voice.tts import speakable, voice_path
from aurix.voice.wake import find_wake

from .conftest import TOKEN, ScriptedProvider


@pytest.mark.parametrize(
    ("heard", "command"),
    [
        ("Aurics, hoeveel vracht wagens hebben we?", "hoeveel vracht wagens hebben we?"),
        ("Oorix, wat staat er vandaag op de planning?", "wat staat er vandaag op de planning?"),
        ("AURIX What is the weather in Brussels today?", "What is the weather in Brussels today?"),
        ("Oryx, what time is it", "what time is it"),
        ("Hey Aurix, zet een herinnering", "zet een herinnering"),
        ("ਔਰਿਕਸ, ਅੱਜ ਕੀ ਤਰੀਕ ਹੈ?", "ਅੱਜ ਕੀ ਤਰੀਕ ਹੈ?"),
        ("Aurix.", ""),
    ],
)
def test_wake_word_variants(heard: str, command: str) -> None:
    assert find_wake(heard) == (True, command)


@pytest.mark.parametrize(
    "heard", ["Are you there?", "Aries is my sign", "Eric, come here", "Oranje boven", "Can you remind me?", ""]
)
def test_not_the_wake_word(heard: str) -> None:
    assert find_wake(heard)[0] is False


def test_speakable_text() -> None:
    text, cut = speakable("**Btw** is 21% ([bron](https://fin.be)). Zie https://x.be\n- punt een\n```code```")
    assert text == "Btw is 21% (bron). Zie punt een" and not cut
    long, cut = speakable("Eerste zin. " * 100, max_chars=100)
    assert cut and long.endswith(".") and len(long) <= 100
    assert voice_path("nl_BE-nathalie-medium") == "nl/nl_BE/nathalie/medium/nl_BE-nathalie-medium.onnx"


def test_wav_roundtrip_and_resample() -> None:
    a = np.sin(np.linspace(0, 100, 22050)).astype(np.float32) * 0.5
    back, rate = from_wav(to_wav(a, 22050))
    assert rate == 22050 and np.allclose(back, a, atol=1e-3)
    assert len(resample(a, 22050)) == 16000


def test_decode_browser_style_recording() -> None:
    """The console sends webm/opus (MediaRecorder). Encode one with PyAV and decode it back."""
    av = pytest.importorskip("av")
    import io

    from aurix.voice.audio import decode

    rate, seconds = 48000, 1.0
    t = np.arange(int(rate * seconds)) / rate
    pcm = (0.3 * np.sin(2 * np.pi * 440 * t) * 32767).astype(np.int16)
    buf = io.BytesIO()
    with av.open(buf, mode="w", format="webm") as out:
        stream = out.add_stream("libopus", rate=rate, layout="mono")
        frame = av.AudioFrame.from_ndarray(pcm.reshape(1, -1), format="s16", layout="mono")
        frame.sample_rate = rate
        for packet in stream.encode(frame):
            out.mux(packet)
        for packet in stream.encode(None):
            out.mux(packet)
    audio = decode(buf.getvalue())
    assert abs(len(audio) / SAMPLE_RATE - seconds) < 0.1 and 0.15 < float(np.abs(audio).max()) < 0.4
    wav = decode(to_wav(np.zeros(8000, np.float32), 8000))
    assert len(wav) == 16000


class FakeVad:
    def __init__(self, probs: list[float]) -> None:
        self.probs = iter(probs)

    def __call__(self, frame: np.ndarray) -> float:
        return next(self.probs, 0.0)

    def reset(self) -> None:
        pass


def test_segmenter_cuts_utterances() -> None:
    frame = np.zeros(FRAME, dtype=np.float32)
    # 5 quiet, 20 speech, 30 quiet (> 700 ms of silence ends it), then a 3-frame blip (too short)
    probs = [0.0] * 5 + [0.9] * 20 + [0.0] * 30 + [0.9] * 3 + [0.0] * 30
    seg = Segmenter(FakeVad(probs))
    out = [s for s in (seg.feed(frame) for _ in probs) if s is not None]
    assert len(out) == 1
    frames = len(out[0]) // FRAME
    assert 20 < frames < 20 + 9 + 23  # speech + pre-roll + trailing silence

    long = Segmenter(FakeVad([0.9] * 1000), max_seconds=1.0)
    out = [s for s in (long.feed(frame) for _ in range(100)) if s is not None]
    assert out and len(out[0]) <= int(1.0 * SAMPLE_RATE) + FRAME


class FakeSTT:
    model_size = "fake"

    def __init__(self, heard: list[tuple[str, str]]) -> None:
        self.heard = list(heard)
        self.calls = 0

    def transcribe(self, audio, language=None) -> Transcript:
        self.calls += 1
        text, lang = self.heard.pop(0)
        return Transcript(text, lang, 0.9, 1.0)


class FakeTTS:
    def __init__(self, langs=("nl", "en")) -> None:
        self.langs = langs
        self.spoken: list[tuple[str, str]] = []

    def has_voice(self, language: str) -> bool:
        return language in self.langs

    def synthesize(self, text: str, language: str):
        self.spoken.append((language, text))
        return np.zeros(2205, dtype=np.float32), 22050


def _voice(heard: list[tuple[str, str]], langs=("nl", "en")) -> tuple[VoiceService, FakeSTT, FakeTTS]:
    stt, tts = FakeSTT(heard), FakeTTS(langs)
    return VoiceService("fake", {"nl": "x", "en": "y"}, Path("."), stt=stt, tts=tts), stt, tts


async def test_listener_wake_command_reply_and_follow_up() -> None:
    voice, stt, tts = _voice(
        [
            ("Kun je de radio aanzetten?", "nl"),  # no wake word: ignored
            ("Aurix, hoeveel is twaalf keer drie?", "nl"),
            ("En gedeeld door vier?", "nl"),  # follow-up within the window: no wake word needed
        ]
    )
    played: list[int] = []
    commands: list[str] = []

    async def handle(text: str, lang: str) -> VoiceReply:
        commands.append(text)
        return VoiceReply(f"Antwoord op: {text}", "nl")

    seg = np.zeros(16000, dtype=np.float32)
    lis = VoiceListener(voice, handle, follow_up_seconds=30, play=lambda a, r: played.append(r))
    assert await lis.process(seg) is None and commands == []
    assert (await lis.process(seg)).text == "Antwoord op: hoeveel is twaalf keer drie?"
    await lis.process(seg)
    assert commands == ["hoeveel is twaalf keer drie?", "En gedeeld door vier?"]
    assert tts.spoken == [
        ("nl", "Antwoord op: hoeveel is twaalf keer drie?"),
        ("nl", "Antwoord op: En gedeeld door vier?"),
    ]
    assert played == [22050, 22050]
    assert [h["heard"] for h in lis.status.history] == commands


async def test_listener_wake_alone_then_command_and_window_expires() -> None:
    voice, _, tts = _voice([("AURIX", "en"), ("what time is it", "en"), ("random chatter", "en")])
    played: list[int] = []
    commands: list[str] = []

    async def handle(text: str, lang: str) -> VoiceReply:
        commands.append(text)
        return VoiceReply("It is noon.", "en")

    lis = VoiceListener(voice, handle, follow_up_seconds=0.01, awake_seconds=30, play=lambda a, r: played.append(r))
    seg = np.zeros(1600, dtype=np.float32)
    await lis.process(seg)  # beep, now awake
    assert played == [22050] and lis.status.phase == "awake"
    await lis.process(seg)
    assert commands == ["what time is it"]
    await asyncio.sleep(0.1)
    await lis.process(seg)  # window over: ignored
    assert commands == ["what time is it"]


async def test_listener_notices_and_missing_punjabi_voice() -> None:
    voice, _, tts = _voice([("Aurix, schrijf een bestand", "nl"), ("ਔਰਿਕਸ, ਅੱਜ ਕੀ ਤਰੀਕ ਹੈ?", "pa")])
    replies = iter([VoiceReply("Ik bewaar het.", "nl", notice="approval"), VoiceReply("ਅੱਜ 12 ਦਸੰਬਰ ਹੈ।", "pa")])

    async def handle(text: str, lang: str) -> VoiceReply:
        return next(replies)

    lis = VoiceListener(voice, handle, play=lambda a, r: None)
    seg = np.zeros(1600, dtype=np.float32)
    await lis.process(seg)
    assert tts.spoken == [("nl", "Ik bewaar het."), ("nl", "Dit vraagt je goedkeuring. Kijk in de console.")]
    tts.spoken.clear()
    await lis.process(seg)
    # no Punjabi voice: AURIX says (in Dutch) that the answer is in the console instead of staying silent
    assert tts.spoken == [("nl", "De rest staat in de console.")]


async def test_voice_service_reports_missing_extra(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    import builtins

    real = builtins.__import__

    def blocked(name: str, *a, **k):
        if name in ("faster_whisper", "piper_tts", "huggingface_hub"):
            raise ImportError(name)
        return real(name, *a, **k)

    monkeypatch.setattr(builtins, "__import__", blocked)
    vs = VoiceService("small", {"nl": "nl_BE-nathalie-medium"}, tmp_path)
    vs.start()
    await vs.wait_ready()
    assert vs.state == "unavailable" and ".[voice]" in vs.detail
    with pytest.raises(RuntimeError, match="unavailable"):
        await vs.transcribe(b"x")
    assert VoiceService("small", {}, tmp_path, enabled=False).state == "off"


def _client(settings: Settings, provider: ScriptedProvider, voice: VoiceService) -> TestClient:
    app = create_app(settings, provider=provider, voice=voice)
    c = TestClient(app)
    c.headers.update({"Authorization": f"Bearer {TOKEN}"})
    return c


def test_voice_api(settings: Settings, provider: ScriptedProvider) -> None:
    voice, stt, tts = _voice([("Hoeveel is twee plus twee?", "nl")])
    with _client(settings, provider, voice) as c:
        st = c.get("/api/status").json()
        assert st["subsystems"]["voice"] == "active (push-to-talk; hands-free off)"
        r = c.post("/api/voice/transcribe", files={"file": ("rec.webm", b"fake audio")}).json()
        assert r == {"text": "Hoeveel is twee plus twee?", "language": "nl", "probability": 0.9, "seconds": 1.0}
        wav = c.post("/api/voice/speak", json={"text": "Vier.", "language": "nl"})
        assert wav.status_code == 200 and wav.headers["content-type"] == "audio/wav" and wav.content[:4] == b"RIFF"
        assert c.post("/api/voice/speak", json={"text": "ਚਾਰ", "language": "pa"}).status_code == 409
        settings.max_audio_mb = 0
        assert c.post("/api/voice/transcribe", files={"file": ("a.webm", b"xx")}).status_code == 413


def test_voice_unavailable_api(client: TestClient) -> None:
    # the test settings fixture has the voice extra unavailable or loading; either way: clear 503
    r = client.post("/api/voice/transcribe", files={"file": ("rec.webm", b"x")})
    assert r.status_code == 503 and "Voice is" in r.json()["detail"]


def test_listen_toggle_reports_errors(settings: Settings, provider: ScriptedProvider, monkeypatch) -> None:
    voice, _, _ = _voice([])
    with _client(settings, provider, voice) as c:

        async def no_mic() -> None:
            raise RuntimeError("no microphone found")

        monkeypatch.setattr(c.app.state.listener, "start", no_mic)
        r = c.post("/api/voice/listen", json={"on": True})
        assert r.status_code == 409 and "no microphone found" in r.json()["detail"]
        assert c.post("/api/voice/listen", json={"on": False}).json()["listening"] is False


def test_voice_turn_uses_one_conversation(settings: Settings, provider: ScriptedProvider) -> None:
    from aurix.main import voice_turn

    voice, _, _ = _voice([])
    provider.reply("Het is twaalf uur.").tool_call("workspace_write", {"path": "a.md", "content": "x"}, text="Ok.")
    with _client(settings, provider, voice) as c:
        app = c.app
        r1 = c.portal.call(voice_turn, app, "Hoe laat is het nu ongeveer?", "nl")
        assert r1 == VoiceReply("Het is twaalf uur.", "nl")
        r2 = c.portal.call(voice_turn, app, "Bewaar dat in een bestand alsjeblieft", "nl")
        assert r2.notice == "approval"
        convs = c.get("/api/conversations").json()
        assert len(convs) == 1 and convs[0]["title"].startswith("🎙 ")
        r3 = c.portal.call(voice_turn, app, "En nog iets anders?", "nl")
        assert r3.notice == "busy"  # the approval must be handled in the console first


@pytest.mark.skipif(not os.environ.get("AURIX_TEST_VOICE_CACHE"), reason="set AURIX_TEST_VOICE_CACHE (model dir)")
async def test_real_voice_pipeline(tmp_path: Path) -> None:
    """Piper speaks a Dutch and an English command; the real VAD cuts it out of a stream with silence around it;
    Whisper transcribes it; the wake word and the command are found."""
    from aurix.voice.audio import StreamingVad
    from aurix.voice.stt import SpeechToText
    from aurix.voice.tts import TextToSpeech

    cache = Path(os.environ["AURIX_TEST_VOICE_CACHE"])
    s = Settings(_env_file=None)
    tts = TextToSpeech({"nl": s.tts_voice_nl, "en": s.tts_voice_en}, cache)
    stt = SpeechToText(s.stt_model, cache, punjabi_model=s.stt_model_pa)
    # Piper varies its speech slightly on every run, so each sentence is spoken three times; the wake word must
    # be found every time, the content word (a recognition check, not a wake check) at least twice.
    for lang, said, expect in [
        ("nl", "Aurix, wat staat er vandaag op de planning?", "planning"),
        ("en", "Aurix, what is the weather in Brussels today?", "brussels"),
    ]:
        content = 0
        for _ in range(3):
            audio, rate = tts.synthesize(said, lang)
            stream = np.concatenate([np.zeros(16000, np.float32), resample(audio, rate), np.zeros(24000, np.float32)])
            seg = Segmenter(StreamingVad())
            cut = [
                x for i in range(0, len(stream) - FRAME, FRAME) if (x := seg.feed(stream[i : i + FRAME])) is not None
            ]
            assert len(cut) == 1
            t = stt.transcribe(cut[0])
            woke, command = find_wake(t.text)
            assert t.language == lang and woke, t.text
            content += expect in command.lower()
        assert content >= 2, said


def test_wake_word_recovered_from_the_start() -> None:
    """When the full transcript lost "AURIX", a second look at the first 1.5 s puts it back; nothing is added
    when that look does not hear it either."""
    from aurix.voice.stt import SpeechToText

    class Model:
        def __init__(self, head: str) -> None:
            self.head, self.calls = head, []

        def transcribe(self, audio, **kw):
            self.calls.append((len(audio), kw["language"]))
            return [type("S", (), {"text": self.head})()], None

    stt = SpeechToText.__new__(SpeechToText)
    audio = np.zeros(5 * 16000, np.float32)
    stt._m = Model("Aurix, wat")
    assert stt._recover_wake(audio, "Wat staat er op de planning?") == "AURIX, Wat staat er op de planning?"
    assert stt._m.calls == [(24000, "en")]
    stt._m = Model("Erik, kom")
    assert stt._recover_wake(audio, "Erik, kom je eten?") == "Erik, kom je eten?"
    stt._m = Model("unused")
    assert stt._recover_wake(audio, "AURIX, hoe laat is het?") == "AURIX, hoe laat is het?"
    assert stt._m.calls == []
