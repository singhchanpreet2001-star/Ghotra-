"""Hands-free listening on the machine's microphone: wake word "AURIX", then the command, then a spoken reply.

    microphone -> VAD (Silero) -> utterance -> Whisper (local) -> starts with "AURIX"? -> command -> AURIX Core
              -> reply -> Piper (local) -> speaker

After a reply AURIX keeps listening for `follow_up_seconds` without the wake word, so a follow-up question needs
no "AURIX". While AURIX speaks it keeps listening for "AURIX" or "stop" (barge-in): short windows of the
microphone are transcribed, and a word that is also in AURIX's own sentence is treated as its echo. On an
interruption the speech stops at once and AURIX waits for the question without the wake word.
Voice never approves actions: Level-2/3 actions still wait for the owner in the console.
"""

from __future__ import annotations

import asyncio
import logging
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from typing import Any

import numpy as np

from aurix.voice.audio import FRAME, SAMPLE_RATE, Segmenter, tone
from aurix.voice.service import NOTICES, VoiceService
from aurix.voice.wake import find_wake, is_interruption

log = logging.getLogger("aurix.voice")


@dataclass
class VoiceReply:
    text: str
    language: str
    notice: str | None = None  # key into NOTICES, spoken after/instead of the text
    spoken: bool = False  # the text was already said sentence by sentence while it streamed in


# handle(command, language) or, with stream_replies, handle(command, language, say) where `say(piece)` receives
# the reply text as the model writes it
Handler = Callable[..., Awaitable[VoiceReply]]


@dataclass
class ListenerStatus:
    listening: bool = False
    phase: str = "off"  # off | listening | awake | thinking | speaking
    last_heard: str | None = None
    last_command: str | None = None
    error: str | None = None
    interruptions: int = 0
    history: list[dict[str, Any]] = field(default_factory=list)


class VoiceListener:
    def __init__(
        self,
        voice: VoiceService,
        handle: Handler,
        follow_up_seconds: float = 8.0,
        awake_seconds: float = 6.0,
        play: Callable[[np.ndarray, int], None] | None = None,
        input_device: str | int | None = None,
        on_event: Callable[[str, dict[str, Any]], Awaitable[None]] | None = None,
        stop_playback: Callable[[], None] | None = None,
        barge_in: bool = True,
        volume: float = 1.0,
        stream_replies: bool = False,
        silence_ms: int = 700,
    ) -> None:
        self.stream_replies = stream_replies
        self.silence_ms = silence_ms
        self.volume = min(1.0, max(0.1, volume))
        self.voice = voice
        self.handle = handle
        self.follow_up_seconds = follow_up_seconds
        self.awake_seconds = awake_seconds
        if play is None:
            player = _SoundDevicePlayer()
            play, stop_playback = player.play, player.stop
        self._play = play
        self._stop_playback = stop_playback or (lambda: None)
        self.barge_in = barge_in
        self._speaking_text = ""
        self._speaking_lang = "nl"
        self._interrupted = False
        self._ring: list[np.ndarray] = []
        self._since_check = 0
        self._check: asyncio.Task[None] | None = None
        self.level = 0.0  # loudness of the last microphone frame (0..1), for the console's animation
        self._playing: tuple[np.ndarray, int, float] | None = None  # audio, rate, start time
        self.input_device = input_device
        self.on_event = on_event
        self.status = ListenerStatus()
        self._open_until = 0.0  # wake word not needed before this time
        self._task: asyncio.Task[None] | None = None
        self._stream: Any = None
        self._queue: asyncio.Queue[np.ndarray] | None = None

    # ------------------------------------------------------------ control

    async def start(self) -> None:
        if self.status.listening:
            return
        if not self.voice.ready:
            raise RuntimeError(f"voice is {self.voice.state}: {self.voice.detail or 'models still loading'}")
        try:
            import sounddevice as sd  # noqa: F401 - fail early with a clear error if missing
        except (ImportError, OSError) as e:
            raise RuntimeError(f"no microphone access from AURIX ({e}); push-to-talk in the console still works") from e

        from aurix.voice.audio import StreamingVad

        loop = asyncio.get_running_loop()
        self._queue = asyncio.Queue(maxsize=400)
        segmenter = Segmenter(StreamingVad(), silence_ms=self.silence_ms)

        def callback(indata, frames, _time, _status) -> None:  # audio thread
            frame = indata[:, 0].copy()
            loop.call_soon_threadsafe(self._offer, frame)

        self._stream = sd.InputStream(
            samplerate=SAMPLE_RATE,
            channels=1,
            dtype="float32",
            blocksize=FRAME,
            callback=callback,
            device=self.input_device,
        )
        self._stream.start()
        self.status.listening, self.status.phase, self.status.error = True, "listening", None
        self._task = asyncio.create_task(self._run(segmenter))
        log.info("voice: listening for 'AURIX'")

    def _offer(self, frame: np.ndarray) -> None:
        if self._queue is not None and not self._queue.full():
            self._queue.put_nowait(frame)

    async def stop(self) -> None:
        if self._stream is not None:
            self._stream.stop()
            self._stream.close()
            self._stream = None
        if self._task:
            self._task.cancel()
            try:
                await self._task
            except asyncio.CancelledError:
                pass
            self._task = None
        self.status.listening, self.status.phase = False, "off"

    async def _run(self, segmenter: Segmenter) -> None:
        assert self._queue is not None
        while True:
            frame = await self._queue.get()
            self.level = min(1.0, float(np.sqrt(np.mean(frame**2))) * 8)
            if self.status.phase == "speaking":
                self._barge_feed(frame)
                continue
            if self.status.phase == "thinking":
                continue  # ignore the microphone while working
            segment = segmenter.feed(frame)
            if segment is not None:
                try:
                    await self.process(segment)
                except Exception as e:
                    log.exception("voice: processing failed")
                    self.status.error = f"{type(e).__name__}: {e}"
                finally:
                    self.status.phase = "awake" if time.monotonic() < self._open_until else "listening"
                    # drop what the microphone picked up while AURIX was busy or speaking
                    while not self._queue.empty():
                        self._queue.get_nowait()

    async def announce(self, text: str, language: str, fallback: str | None = None) -> bool:
        """Say something unprompted (a reminder). Waits up to a minute if AURIX is busy. Without a voice for the
        language, `fallback` (Dutch) is said instead, if given. False if nothing could be said."""
        lang = language
        if not self.voice.can_speak(language):
            if not fallback or not self.voice.can_speak("nl"):
                return False
            text, lang = fallback, "nl"
        for _ in range(120):
            if self.status.phase not in ("thinking", "speaking"):
                break
            await asyncio.sleep(0.5)
        out = await self.voice.synthesize(text, lang)
        if not out:
            return False
        self._speaking_text, self._speaking_lang = text, lang
        try:
            await self._speak_audio(*out)
        except Exception as e:
            log.warning("voice: could not speak announcement: %s", e)
            return False
        finally:
            self._speaking_text = ""
        if self.status.listening:
            self._open_until = time.monotonic() + self.follow_up_seconds  # "AURIX, snooze …" needs no wake word
        return True

    def output_level(self) -> float:
        """Loudness (0..1) of what AURIX is saying right now, for the console's animation."""
        if self._playing is None:
            return 0.0
        audio, rate, start = self._playing
        i = int((time.monotonic() - start) * rate)
        chunk = audio[max(0, i - rate // 40) : i + rate // 40]
        return min(1.0, float(np.sqrt(np.mean(chunk**2))) * 5) if len(chunk) else 0.0

    # ------------------------------------------------------------ barge-in

    _WINDOW = int(2.0 * SAMPLE_RATE / FRAME)  # frames kept: the last 2 s
    _EVERY = int(0.6 * SAMPLE_RATE / FRAME)  # check about every 0.6 s

    def _barge_feed(self, frame: np.ndarray) -> None:
        if not self.barge_in:
            return
        self._ring = [*self._ring[-(self._WINDOW - 1) :], frame]
        self._since_check += 1
        busy = self._check is not None and not self._check.done()
        if self._since_check >= self._EVERY and len(self._ring) >= self._EVERY and not busy:
            self._since_check = 0
            self._check = asyncio.create_task(self._barge_check(np.concatenate(self._ring)))

    async def _barge_check(self, audio: np.ndarray) -> None:
        if float(np.sqrt(np.mean(audio**2))) < 0.005:
            return  # silence
        try:
            heard = await self.voice.quick(audio, self._speaking_lang)
        except Exception:
            log.exception("voice: barge-in check failed")
            return
        if heard and is_interruption(heard, self._speaking_text):
            self.status.last_heard = heard
            self.interrupt()

    def interrupt(self) -> bool:
        """Stop speaking now (barge-in, or the Stop button in the console). True if AURIX was speaking."""
        if self.status.phase != "speaking":
            return False
        self._interrupted = True
        self.status.interruptions += 1
        self._stop_playback()
        return True

    # ------------------------------------------------------------ one utterance

    async def process(self, segment: np.ndarray) -> VoiceReply | None:
        transcript = await self.voice.transcribe(segment)
        text = transcript.text.strip()
        self.status.last_heard = text
        if not text:
            return None
        woke, command = find_wake(text)
        if not woke:
            if time.monotonic() >= self._open_until:
                return None  # not for AURIX
            command = text
        if not command:  # just "AURIX": beep and listen for the command
            await self._speak_audio(tone(), 22050)
            self._open_until = time.monotonic() + self.awake_seconds
            self.status.phase = "awake"
            return None

        self.status.phase, self.status.last_command = "thinking", command
        if self.on_event:
            await self.on_event("voice.command", {"language": transcript.language, "chars": len(command)})
        if self.stream_replies and self.voice.can_speak(transcript.language):
            reply, interrupted = await self._streamed(command, transcript.language)
        else:
            reply = await self.handle(command, transcript.language)
            interrupted = False
        self._remember(command, reply)
        if not interrupted:
            interrupted = await self._speak_reply(reply)
        if interrupted:
            # stopped mid-sentence: listen for the new question straight away, no wake word needed
            await self._speak_audio(tone(), 22050)
            self._open_until = time.monotonic() + self.awake_seconds
            self.status.phase = "awake"
        else:
            self._open_until = time.monotonic() + self.follow_up_seconds
        return reply

    def _remember(self, command: str, reply: VoiceReply) -> None:
        self.status.history = [*self.status.history[-9:], {"heard": command, "reply": reply.text[:300]}]

    async def _streamed(self, command: str, language: str) -> tuple[VoiceReply, bool]:
        """Run the turn while speaking each sentence as soon as it is written: synthesis of the next sentence
        overlaps with playback of the current one. Returns the reply and whether the owner interrupted."""
        from aurix.voice.tts import SentenceSplitter

        splitter = SentenceSplitter()
        sentences: asyncio.Queue[str | None] = asyncio.Queue()
        audio: asyncio.Queue[tuple[np.ndarray, int] | None] = asyncio.Queue(maxsize=2)
        said: list[str] = []
        self._interrupted = False
        self._speaking_lang = language

        def say(piece: str) -> None:
            for sentence in splitter.feed(piece):
                sentences.put_nowait(sentence)

        async def synth() -> None:
            while (sentence := await sentences.get()) is not None:
                if self._interrupted:
                    continue
                out = await self.voice.synthesize(sentence, language)
                if out:
                    said.append(sentence)
                    await audio.put(out)
            await audio.put(None)

        async def play() -> None:
            while (out := await audio.get()) is not None:
                if self._interrupted:
                    continue
                self._speaking_text = " ".join(said)
                await self._speak_audio(*out)

        workers = [asyncio.create_task(synth()), asyncio.create_task(play())]
        try:
            reply = await self.handle(command, language, say)
        finally:
            for sentence in splitter.flush():
                sentences.put_nowait(sentence)
            if splitter.cut:
                sentences.put_nowait(NOTICES["more"].get(language, NOTICES["more"]["en"]))
            sentences.put_nowait(None)
            await asyncio.gather(*workers, return_exceptions=True)
        interrupted, self._interrupted = self._interrupted, False
        self._speaking_text = ""
        if said:
            reply.spoken = True
        return reply, interrupted

    async def _speak_reply(self, reply: VoiceReply) -> bool:
        """Speak the reply (and notice); True if it was interrupted."""
        lang = reply.language if self.voice.can_speak(reply.language) else None
        parts: list[tuple[np.ndarray, int]] = []
        notice_text = ""
        if lang and reply.text and not reply.spoken:
            out = await self.voice.speech_for_reply(reply.text, lang)
            if out:
                parts.append(out)
        if reply.notice:
            notice_lang = lang or next((x for x in ("nl", "en") if self.voice.can_speak(x)), None)
            if notice_lang:
                notice_text = NOTICES[reply.notice][notice_lang]
                out = await self.voice.synthesize(notice_text, notice_lang)
                if out:
                    parts.append(out)
        if not parts and reply.text and not reply.spoken:
            # No voice for this language (e.g. Punjabi): say so in Dutch/English instead of staying silent.
            fallback = next((x for x in ("nl", "en") if self.voice.can_speak(x)), None)
            if fallback:
                out = await self.voice.synthesize(NOTICES["more"][fallback], fallback)
                if out:
                    parts.append(out)
        self._speaking_text = f"{reply.text} {notice_text}"
        self._speaking_lang = lang or "nl"
        self._interrupted = False
        for audio, rate in parts:
            await self._speak_audio(audio, rate)
            if self._interrupted:
                break
        interrupted, self._interrupted = self._interrupted, False
        self._speaking_text = ""
        return interrupted

    async def _speak_audio(self, audio: np.ndarray, rate: int) -> None:
        previous, self.status.phase = self.status.phase, "speaking"
        self._ring, self._since_check = [], 0
        self._playing = (audio, rate, time.monotonic())
        try:
            await asyncio.to_thread(self._play, (audio * self.volume).astype(np.float32), rate)
        finally:
            self._playing = None
            self.status.phase = previous if previous != "speaking" else "listening"


class _SoundDevicePlayer:
    """Plays on the default output device; `stop()` from another thread ends playback at once."""

    def __init__(self) -> None:
        import threading

        self._stop = threading.Event()

    def play(self, audio: np.ndarray, rate: int) -> None:
        import sounddevice as sd

        self._stop.clear()
        sd.play(audio, rate)
        end = time.monotonic() + len(audio) / rate + 0.5
        while time.monotonic() < end and not self._stop.is_set():
            stream = sd.get_stream()
            if stream is None or not stream.active:
                break
            time.sleep(0.02)
        if self._stop.is_set():
            sd.stop()

    def stop(self) -> None:
        self._stop.set()
