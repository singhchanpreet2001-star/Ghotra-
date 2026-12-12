"""Hands-free listening on the machine's microphone: wake word "AURIX", then the command, then a spoken reply.

    microphone -> VAD (Silero) -> utterance -> Whisper (local) -> starts with "AURIX"? -> command -> AURIX Core
              -> reply -> Piper (local) -> speaker

After a reply AURIX keeps listening for `follow_up_seconds` without the wake word, so a follow-up question needs
no "AURIX". While AURIX itself speaks, the microphone is ignored so it does not hear itself.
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
from aurix.voice.wake import find_wake

log = logging.getLogger("aurix.voice")


@dataclass
class VoiceReply:
    text: str
    language: str
    notice: str | None = None  # key into NOTICES, spoken after/instead of the text


Handler = Callable[[str, str], Awaitable[VoiceReply]]


@dataclass
class ListenerStatus:
    listening: bool = False
    phase: str = "off"  # off | listening | awake | thinking | speaking
    last_heard: str | None = None
    last_command: str | None = None
    error: str | None = None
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
    ) -> None:
        self.voice = voice
        self.handle = handle
        self.follow_up_seconds = follow_up_seconds
        self.awake_seconds = awake_seconds
        self._play = play or _play_sounddevice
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
        segmenter = Segmenter(StreamingVad())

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
            if self.status.phase in ("thinking", "speaking"):
                continue  # ignore the microphone while working or talking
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
        reply = await self.handle(command, transcript.language)
        self._remember(command, reply)
        await self._speak_reply(reply)
        self._open_until = time.monotonic() + self.follow_up_seconds
        return reply

    def _remember(self, command: str, reply: VoiceReply) -> None:
        self.status.history = [*self.status.history[-9:], {"heard": command, "reply": reply.text[:300]}]

    async def _speak_reply(self, reply: VoiceReply) -> None:
        lang = reply.language if self.voice.can_speak(reply.language) else None
        parts: list[tuple[np.ndarray, int]] = []
        if lang and reply.text:
            out = await self.voice.speech_for_reply(reply.text, lang)
            if out:
                parts.append(out)
        if reply.notice:
            notice_lang = lang or next((x for x in ("nl", "en") if self.voice.can_speak(x)), None)
            if notice_lang:
                out = await self.voice.synthesize(NOTICES[reply.notice][notice_lang], notice_lang)
                if out:
                    parts.append(out)
        if not parts and reply.text:
            # No voice for this language (e.g. Punjabi): say so in Dutch/English instead of staying silent.
            fallback = next((x for x in ("nl", "en") if self.voice.can_speak(x)), None)
            if fallback:
                out = await self.voice.synthesize(NOTICES["more"][fallback], fallback)
                if out:
                    parts.append(out)
        for audio, rate in parts:
            await self._speak_audio(audio, rate)

    async def _speak_audio(self, audio: np.ndarray, rate: int) -> None:
        previous, self.status.phase = self.status.phase, "speaking"
        try:
            await asyncio.to_thread(self._play, audio, rate)
        finally:
            self.status.phase = previous if previous != "speaking" else "listening"


def _play_sounddevice(audio: np.ndarray, rate: int) -> None:
    import sounddevice as sd

    sd.play(audio, rate)
    sd.wait()
