"""Small audio helpers: resampling, WAV encoding/decoding, voice activity detection on a live stream."""

from __future__ import annotations

import io
import wave
from collections import deque
from pathlib import Path

import numpy as np

SAMPLE_RATE = 16000
FRAME = 512  # 32 ms at 16 kHz, the Silero VAD frame size


def resample(audio: np.ndarray, rate: int, target: int = SAMPLE_RATE) -> np.ndarray:
    if rate == target or len(audio) == 0:
        return audio.astype(np.float32)
    n = int(round(len(audio) * target / rate))
    return np.interp(np.linspace(0, len(audio) - 1, n), np.arange(len(audio)), audio).astype(np.float32)


def to_wav(audio: np.ndarray, rate: int) -> bytes:
    pcm = (np.clip(audio, -1.0, 1.0) * 32767).astype("<i2")
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(pcm.tobytes())
    return buf.getvalue()


def from_wav(data: bytes) -> tuple[np.ndarray, int]:
    with wave.open(io.BytesIO(data)) as w:
        rate, ch, width = w.getframerate(), w.getnchannels(), w.getsampwidth()
        raw = w.readframes(w.getnframes())
    if width != 2:
        raise ValueError("only 16-bit WAV is supported")
    a = np.frombuffer(raw, "<i2").astype(np.float32) / 32768.0
    if ch > 1:
        a = a.reshape(-1, ch).mean(axis=1)
    return a, rate


def decode(data: bytes) -> np.ndarray:
    """Any recording (browser webm/opus, ogg, mp3, m4a, wav) -> 16 kHz mono float32.

    Uses PyAV directly: faster-whisper's own decoder breaks with newer PyAV releases.
    """
    if data[:4] == b"RIFF":
        try:
            audio, rate = from_wav(data)
            return resample(audio, rate)
        except (ValueError, EOFError):
            pass  # not 16-bit PCM: let PyAV handle it
    import av

    chunks: list[np.ndarray] = []
    with av.open(io.BytesIO(data), mode="r") as container:
        stream = next((s for s in container.streams if s.type == "audio"), None)
        if stream is None:
            raise ValueError("the recording has no audio")
        resampler = av.AudioResampler(format="s16", layout="mono", rate=SAMPLE_RATE)
        for frame in container.decode(stream):
            for out in resampler.resample(frame):
                chunks.append(out.to_ndarray().reshape(-1))
        for out in resampler.resample(None):
            chunks.append(out.to_ndarray().reshape(-1))
    if not chunks:
        raise ValueError("the recording is empty")
    return np.concatenate(chunks).astype(np.float32) / 32768.0


def tone(freq: float = 880.0, seconds: float = 0.12, rate: int = 22050, volume: float = 0.25) -> np.ndarray:
    """A short soft beep: the audible sign that AURIX heard its name."""
    t = np.arange(int(seconds * rate)) / rate
    fade = np.minimum(1.0, np.minimum(t, seconds - t) / 0.02)
    return (volume * np.sin(2 * np.pi * freq * t) * fade).astype(np.float32)


class StreamingVad:
    """Silero VAD (the model bundled with faster-whisper) applied frame by frame, keeping its state."""

    def __init__(self, model_path: Path | None = None) -> None:
        import onnxruntime
        from faster_whisper.vad import get_assets_path

        path = model_path or Path(get_assets_path()) / "silero_vad_v6.onnx"
        opts = onnxruntime.SessionOptions()
        opts.inter_op_num_threads = opts.intra_op_num_threads = 1
        opts.log_severity_level = 4
        self._s = onnxruntime.InferenceSession(str(path), providers=["CPUExecutionProvider"], sess_options=opts)
        self.reset()

    def reset(self) -> None:
        self._h = np.zeros((1, 1, 128), dtype=np.float32)
        self._c = np.zeros((1, 1, 128), dtype=np.float32)
        self._ctx = np.zeros(64, dtype=np.float32)

    def __call__(self, frame: np.ndarray) -> float:
        x = np.concatenate([self._ctx, frame.astype(np.float32)])[None, :]
        out, self._h, self._c = self._s.run(None, {"input": x, "h": self._h, "c": self._c})
        self._ctx = frame[-64:].astype(np.float32)
        return float(np.asarray(out).reshape(-1)[0])


class Segmenter:
    """Cuts a stream of 16 kHz frames into utterances: speech start, then end after `silence_ms` of quiet."""

    def __init__(
        self,
        vad,
        start_threshold: float = 0.5,
        end_threshold: float = 0.35,
        silence_ms: int = 700,
        preroll_ms: int = 300,
        min_speech_ms: int = 250,
        max_seconds: float = 20.0,
    ) -> None:
        self.vad = vad
        self.start_th, self.end_th = start_threshold, end_threshold
        ms = 1000 * FRAME / SAMPLE_RATE
        self.silence_frames = int(silence_ms / ms)
        self.min_frames = int(min_speech_ms / ms)
        self.max_frames = int(max_seconds * 1000 / ms)
        self._pre: deque[np.ndarray] = deque(maxlen=max(1, int(preroll_ms / ms)))
        self._buf: list[np.ndarray] = []
        self._speech = 0
        self._quiet = 0
        self._active = False

    def feed(self, frame: np.ndarray) -> np.ndarray | None:
        p = self.vad(frame)
        if not self._active:
            self._pre.append(frame)
            if p >= self.start_th:
                self._active, self._buf, self._speech, self._quiet = True, list(self._pre), 1, 0
            return None
        self._buf.append(frame)
        if p >= self.end_th:
            self._speech += 1
            self._quiet = 0
        else:
            self._quiet += 1
        if self._quiet >= self.silence_frames or len(self._buf) >= self.max_frames:
            seg, enough = np.concatenate(self._buf), self._speech >= self.min_frames
            self._active, self._buf = False, []
            self._pre.clear()
            self.vad.reset()
            return seg if enough else None
        return None
