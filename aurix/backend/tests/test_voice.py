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
from aurix.voice.wake import find_wake, is_interruption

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

    quick_text = ""

    def quick(self, audio, language) -> str:
        return self.quick_text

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
        pieces: list[str] = []
        r1 = c.portal.call(voice_turn, app, "Hoe laat is het nu ongeveer?", "nl", pieces.append)
        assert r1 == VoiceReply("Het is twaalf uur.", "nl")
        assert "".join(pieces) == "Het is twaalf uur." and len(pieces) == 2  # streamed to the listener
        assert provider.requests[-1].model == settings.model_fast  # spoken: the quick model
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

    # barge-in: AURIX speaks (its own voice reaches the microphone at half volume); someone says "AURIX, stop"
    from aurix.voice.wake import is_interruption

    reply = (
        "Morgen wordt het in Antwerpen zonnig met ongeveer achttien graden, en in de namiddag kan er een bui vallen."
    )
    echo = resample(*tts.synthesize(reply, "nl")) * 0.5
    owner = resample(*tts.synthesize("Aurix, stop!", "en"))
    window = echo[16000:48000].copy()
    window[4000 : 4000 + len(owner)] += owner[:28000]
    assert is_interruption(stt.quick(window, "nl"), reply)
    assert not any(
        is_interruption(stt.quick(echo[i : i + 32000], "nl"), reply) for i in range(0, len(echo) - 32000, 9600)
    )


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


@pytest.mark.parametrize(
    ("heard", "speaking", "stop"),
    [
        ("Aurix, stop.", "Het is twaalf uur en de zon schijnt.", True),
        ("het is twaalf uur en de", "Het is twaalf uur en de zon schijnt.", False),  # its own echo
        ("wacht even", "Het is twaalf uur.", True),
        ("druk op stop", "Druk op stop om de opname te beëindigen.", False),  # "stop" is in its own sentence
        ("ik ben aurix", "Ik ben AURIX, je assistent.", False),
        ("Aurix stop", "Ik ben AURIX, je assistent.", True),
        ("ਬੱਸ ਕਰੋ", "Het is twaalf uur.", True),
        ("de zon schijnt", "Het is twaalf uur en de zon schijnt.", False),
    ],
)
def test_interruption_words_and_echo(heard: str, speaking: str, stop: bool) -> None:
    assert is_interruption(heard, speaking) is stop


async def test_barge_in_stops_speech_and_listens_without_wake_word() -> None:
    import threading

    voice, stt, _ = _voice([("Aurix, vertel een lang verhaal", "nl"), ("nee, hoe laat is het", "nl")])
    stopped = threading.Event()
    played: list[int] = []

    def play(audio, rate) -> None:  # blocks like a speaker until stopped (or 5 s)
        played.append(rate)
        if len(played) == 1:  # the reply; the beep after it returns at once
            stopped.wait(5)

    commands: list[str] = []

    async def handle(text: str, lang: str) -> VoiceReply:
        commands.append(text)
        return VoiceReply("Er was eens een koning die heel lang regeerde.", "nl")

    lis = VoiceListener(voice, handle, play=play, stop_playback=stopped.set)
    task = asyncio.create_task(lis.process(np.zeros(1600, dtype=np.float32)))
    for _ in range(200):
        if lis.status.phase == "speaking":
            break
        await asyncio.sleep(0.01)
    # the microphone hears "AURIX, stop" over AURIX's own voice
    stt.quick_text = "Aurix, stop"
    await lis._barge_check(np.full(16000, 0.1, dtype=np.float32))
    await asyncio.wait_for(task, 2)
    assert lis.status.interruptions == 1 and lis.status.phase == "awake"
    stt.quick_text = ""
    stopped.clear()
    await lis.process(np.zeros(1600, dtype=np.float32))  # no wake word needed now
    assert commands == ["vertel een lang verhaal", "nee, hoe laat is het"]


async def test_barge_in_ignores_echo_and_silence() -> None:
    voice, stt, _ = _voice([])
    lis = VoiceListener(voice, lambda t, lang: None, play=lambda a, r: None)  # type: ignore[arg-type,return-value]
    lis.status.phase, lis._speaking_text = "speaking", "Het weer in Antwerpen is zonnig."
    stt.quick_text = "het weer in antwerpen is"
    await lis._barge_check(np.full(16000, 0.1, dtype=np.float32))
    stt.quick_text = "stop"
    await lis._barge_check(np.zeros(16000, dtype=np.float32))  # silence: not even transcribed
    assert lis.status.interruptions == 0
    assert lis.interrupt() and lis.status.interruptions == 1  # the console's Stop button


def test_voice_state_and_stop_api(settings: Settings, provider: ScriptedProvider) -> None:
    voice, _, _ = _voice([])
    with _client(settings, provider, voice) as c:
        r = c.get("/api/voice/state")
        assert r.status_code == 200 and r.json() == {"phase": "off", "level": 0.0, "listening": False}
        assert c.post("/api/voice/stop").json() == {"stopped": False}
        assert c.get("/api/voice/state", headers={"Authorization": "Bearer wrong"}).status_code == 401


def test_preferred_language_and_vocabulary() -> None:
    """A Dutch sentence starting with the English-sounding "AURIX" stays Dutch unless English is clearly more
    likely; the owner's own words are given to the recogniser."""
    from aurix.voice.stt import SpeechToText

    stt = SpeechToText.__new__(SpeechToText)
    stt.prefer = "nl"
    assert stt._choose({"nl": 0.35, "en": 0.6, "pa": 0.0}) == "nl"
    assert stt._choose({"nl": 0.1, "en": 0.85}) == "en"
    assert stt._choose({"nl": 0.05, "hi": 0.0, "pa": 0.9}) == "pa"

    class Model:
        kw: dict = {}

        def transcribe(self, audio, **kw):
            Model.kw = kw
            return [type("S", (), {"text": "AURIX, bel Jan Peeters"})()], None

    stt._m, stt.punjabi_model = Model(), ""
    stt.hotwords, stt.beam = "AURIX Jan Peeters", 1
    t = stt.transcribe(np.zeros(16000, np.float32), language="nl")
    assert t.text == "AURIX, bel Jan Peeters" and Model.kw["hotwords"] == "AURIX Jan Peeters"
    assert Model.kw["beam_size"] == 1


def test_language_detection_and_text_in_one_pass() -> None:
    """Without a known language, Whisper detects and transcribes in one call; only when AURIX's choice differs
    from Whisper's (Dutch sentence that sounded English) is the sentence decoded again, as Dutch."""
    from aurix.voice.stt import SpeechToText

    calls: list[str | None] = []

    class Model:
        def __init__(self, detected: str, probs: list[tuple[str, float]]) -> None:
            self.info = type(
                "I", (), {"language": detected, "language_probability": probs[0][1], "all_language_probs": probs}
            )()

        def transcribe(self, audio, language=None, **kw):
            calls.append(language)
            text = "AURIX, hoe laat is het" if language in (None, "nl") else "Aurix, how late is it"
            return iter([type("S", (), {"text": text})()]), self.info

    stt = SpeechToText.__new__(SpeechToText)
    stt.prefer, stt.punjabi_model, stt.hotwords, stt.beam = "nl", "", "AURIX", 1
    stt._m = Model("nl", [("nl", 0.8), ("en", 0.15)])
    t = stt.transcribe(np.zeros(16000, np.float32))
    assert (t.language, t.text, calls) == ("nl", "AURIX, hoe laat is het", [None])

    calls.clear()
    stt._m = Model("en", [("en", 0.55), ("nl", 0.4)])  # not twice as likely: stays Dutch, decoded again
    t = stt.transcribe(np.zeros(16000, np.float32))
    assert (t.language, calls) == ("nl", [None, "nl"])


def test_sentence_splitter_streams_speakable_sentences() -> None:
    from aurix.voice.tts import SentenceSplitter

    sp = SentenceSplitter(max_chars=120)
    out = []
    for piece in [
        "Het is ",
        "twaalf uur. Mor",
        "gen wordt het **zonnig**! Zie ",
        "[KMI](https://kmi.be) ",
        "```py\nx=1\n",
        "```\nKlaar",
    ]:
        out += sp.feed(piece)
    assert out == ["Het is twaalf uur.", "Morgen wordt het zonnig!"]
    out += sp.flush()
    assert out[-1] == "Zie KMI Klaar" and not sp.cut
    long = SentenceSplitter(max_chars=40)
    said = long.feed("Dit is de eerste zin van het antwoord. En dit is de tweede, veel langere zin. ")
    assert said == ["Dit is de eerste zin van het antwoord."] and long.cut
    assert SentenceSplitter().feed("Ja. Dat klopt helemaal, Chanpreet. ") == ["Ja. Dat klopt helemaal, Chanpreet."]


async def test_listener_speaks_while_the_reply_streams() -> None:
    """With stream_replies the first sentence is said before the turn has finished."""
    voice, _, tts = _voice([("AURIX, vertel iets", "nl")])
    finished = asyncio.Event()
    heard_before_end: list[int] = []
    played: list[int] = []

    async def handle(text: str, lang: str, say=None) -> VoiceReply:
        say("Eerste zin van het antwoord. ")
        await asyncio.sleep(0.05)
        heard_before_end.append(len(played))
        say("Tweede zin")
        finished.set()
        return VoiceReply("Eerste zin van het antwoord. Tweede zin", "nl", notice="approval")

    lis = VoiceListener(voice, handle, play=lambda a, r: played.append(r), stream_replies=True)
    reply = await lis.process(np.zeros(16000, np.float32))
    assert reply is not None and reply.spoken and finished.is_set()
    assert heard_before_end == [1]  # the first sentence was already played while the model was still writing
    spoken = [t for _, t in tts.spoken]
    assert spoken[:2] == ["Eerste zin van het antwoord.", "Tweede zin"]
    assert len(spoken) == 3  # then the approval notice, once; the text is not said a second time


def test_voice_tier_is_fast_unless_heavy(settings: Settings) -> None:
    from aurix.llm.router import voice_tier

    assert voice_tier("Hoe laat is het in Toronto?", settings) == "fast"
    assert voice_tier("Onderzoek en vergelijk de belasting op mijn beleggingen in België", settings) is None
    assert voice_tier("Hoe laat is het?", settings.model_copy(update={"voice_tier": "auto"})) is None


async def test_announce_reminder_aloud() -> None:
    voice, _, tts = _voice([])
    played: list[int] = []
    lis = VoiceListener(voice, lambda t, lang: None, play=lambda a, r: played.append(r))  # type: ignore[arg-type,return-value]
    assert await lis.announce("Herinnering: bel de garage", "nl")
    assert not await lis.announce("ਯਾਦ: ਫ਼ੋਨ", "pa")  # no Punjabi voice and no fallback: silent
    assert await lis.announce("ਯਾਦ: ਫ਼ੋਨ", "pa", "Je hebt een herinnering. Kijk in de console.")
    assert tts.spoken == [("nl", "Herinnering: bel de garage"), ("nl", "Je hebt een herinnering. Kijk in de console.")]
    assert len(played) == 2
    off = VoiceService("fake", {}, Path("."), enabled=False)
    assert not await VoiceListener(off, lambda t, lang: None).announce("x", "nl")  # type: ignore[arg-type,return-value]
