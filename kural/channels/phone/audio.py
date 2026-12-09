"""Call audio: G.711 μ-law at 8 kHz (what Twilio and Exotel media streams carry) ↔ 16-bit
PCM, 8 ↔ 16 kHz resampling, WAV wrapping for STT, and an energy-based voice activity
detector for end-of-utterance and barge-in.

Pure Python (``audioop`` is gone from Python 3.13). Frames are 20 ms: 160 bytes of μ-law.
"""

from __future__ import annotations

import io
import math
import wave
from array import array
from dataclasses import dataclass, field

RATE = 8000
FRAME_MS = 20
FRAME_BYTES = RATE * FRAME_MS // 1000  # 160 μ-law bytes per 20 ms frame
_BIAS = 0x84
_CLIP = 32635


def _ulaw_decode_byte(u: int) -> int:
    u = ~u & 0xFF
    sign, exponent, mantissa = u & 0x80, (u >> 4) & 0x07, u & 0x0F
    sample = (((mantissa << 3) + _BIAS) << exponent) - _BIAS
    return -sample if sign else sample


def _ulaw_encode_sample(s: int) -> int:
    sign = 0x80 if s < 0 else 0
    s = min(abs(s), _CLIP) + _BIAS
    exponent = 7
    for exp in range(7, -1, -1):
        if s & (0x4000 >> (7 - exp)):
            exponent = exp
            break
    mantissa = (s >> (exponent + 3)) & 0x0F
    return ~(sign | (exponent << 4) | mantissa) & 0xFF


_DECODE = [_ulaw_decode_byte(i) for i in range(256)]
# 14-bit index table: encoding is a lookup on the top bits of the sample.
_ENCODE = bytes(_ulaw_encode_sample((i << 2) - 32768) for i in range(16384))


def ulaw_to_pcm(data: bytes) -> array[int]:
    return array("h", (_DECODE[b] for b in data))


def pcm_to_ulaw(pcm: array[int]) -> bytes:
    return bytes(_ENCODE[(s + 32768) >> 2] for s in pcm)


def upsample_2x(pcm: array[int]) -> array[int]:
    """8 → 16 kHz by linear interpolation (enough for speech recognition)."""
    out = array("h")
    n = len(pcm)
    for i, s in enumerate(pcm):
        nxt = pcm[i + 1] if i + 1 < n else s
        out.append(s)
        out.append((s + nxt) // 2)
    return out


def downsample(pcm: array[int], src_rate: int, dst_rate: int = RATE) -> array[int]:
    """Any rate → ``dst_rate`` by averaging windows (a crude low-pass, then decimate)."""
    if src_rate == dst_rate:
        return array("h", pcm)
    step = src_rate / dst_rate
    out = array("h")
    pos = 0.0
    while int(pos + step) <= len(pcm):
        a, b = int(pos), max(int(pos + step), int(pos) + 1)
        window = pcm[a:b]
        out.append(int(sum(window) / len(window)))
        pos += step
    return out


def wav_bytes(pcm: array[int], rate: int) -> bytes:
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(pcm.tobytes())
    return buf.getvalue()


def read_wav(data: bytes) -> tuple[array[int], int]:
    """Mono 16-bit PCM and its rate from a WAV (TTS output). Stereo is mixed down."""
    with wave.open(io.BytesIO(data), "rb") as w:
        if w.getsampwidth() != 2:
            raise ValueError("16-bit WAV expected")
        rate, channels = w.getframerate(), w.getnchannels()
        raw = w.readframes(w.getnframes())
    pcm = array("h")
    pcm.frombytes(raw)
    if channels > 1:
        pcm = array(
            "h", (sum(pcm[i : i + channels]) // channels for i in range(0, len(pcm), channels))
        )
    return pcm, rate


def tts_to_frames(wav: bytes) -> list[bytes]:
    """Kural's TTS WAV → 20 ms μ-law frames for the call."""
    pcm, rate = read_wav(wav)
    ulaw = pcm_to_ulaw(downsample(pcm, rate, RATE))
    return [ulaw[i : i + FRAME_BYTES] for i in range(0, len(ulaw), FRAME_BYTES)]


def rms(pcm: array[int]) -> float:
    if not pcm:
        return 0.0
    return math.sqrt(sum(s * s for s in pcm) / len(pcm))


@dataclass
class Vad:
    """Energy VAD with an adaptive noise floor.

    Speech starts after ``start_ms`` of frames well above the noise floor and ends after
    ``end_ms`` below it. ``feed`` returns a finished utterance (8 kHz PCM) or None.

    Why the warm-up and the floor rules: line noise must never count as speech, because
    every utterance is an STT call (cost) and a stuck "speaking" state stops barge-in and
    silence handling. The first ``warmup_ms`` only measure the line (providers send
    frames from the moment the stream opens); a cut at ``max_ms`` means the "speech" was
    probably noise, so the floor is raised to it. Staying in speech needs less than
    starting it (``keep_ratio``), so the quiet ends of words don't split an utterance.
    """

    start_ms: int = 100
    end_ms: int = 800
    max_ms: int = 15000
    ratio: float = 3.0
    keep_ratio: float = 2.0
    min_level: float = 300.0
    floor: float = 100.0
    warmup_ms: int = 300
    speaking: bool = False
    _heard_ms: int = 0
    _above: int = 0
    _below: int = 0
    _buf: array[int] = field(default_factory=lambda: array("h"))
    _lead: list[array[int]] = field(default_factory=list)

    def is_voice(self, level: float) -> bool:
        ratio = self.keep_ratio if self.speaking else self.ratio
        return level > max(self.min_level, self.floor * ratio)

    def feed(self, frame: bytes) -> array[int] | None:
        pcm = ulaw_to_pcm(frame)
        level = rms(pcm)
        if self._heard_ms < self.warmup_ms:
            # Measure the line: the floor is the mean level of the first frames.
            n = self._heard_ms // FRAME_MS
            self.floor = level if n == 0 else (self.floor * n + level) / (n + 1)
            self._heard_ms += FRAME_MS
            return None
        voice = self.is_voice(level)
        if not self.speaking:
            if not voice:
                # Track background noise slowly, so a noisy line doesn't count as speech.
                self.floor = 0.95 * self.floor + 0.05 * level
                self._above = 0
                self._lead = self._lead[-(self.start_ms // FRAME_MS) :]
            else:
                self._above += FRAME_MS
            self._lead.append(pcm)
            if self._above >= self.start_ms:
                self.speaking, self._below = True, 0
                for p in self._lead:
                    self._buf.extend(p)
                self._lead = []
            return None
        self._buf.extend(pcm)
        self._below = 0 if voice else self._below + FRAME_MS
        too_long = len(self._buf) >= self.max_ms * RATE // 1000
        if self._below >= self.end_ms or too_long:
            out, self._buf = self._buf, array("h")
            if too_long:
                self.floor = max(self.floor, rms(out))
            self.speaking, self._above = False, 0
            return out
        return None


def tone(freq: float, ms: int, level: int = 8000, rate: int = RATE) -> array[int]:
    """A test/eval signal (sine)."""
    n = rate * ms // 1000
    return array("h", (int(level * math.sin(2 * math.pi * freq * i / rate)) for i in range(n)))


def frames_of(pcm: array[int]) -> list[bytes]:
    u = pcm_to_ulaw(pcm)
    return [u[i : i + FRAME_BYTES] for i in range(0, len(u), FRAME_BYTES)]
