"""TTSEngine interface + shared data types."""
from __future__ import annotations

import abc
import re
import wave
from dataclasses import dataclass, field
from pathlib import Path

_TOKEN_RE = re.compile(r"[A-Za-z0-9']+|[.,!?;:]")


@dataclass
class SynthesisResult:
    wav: Path
    duration: float
    words: list[dict] = field(default_factory=list)  # {word,start,end}
    sample_rate: int = 22050
    engine: str = "?"
    voice: str = "?"


class TTSError(Exception):
    """Raised when an engine cannot synthesize (router tries next engine)."""


class TTSEngine(abc.ABC):
    name: str = "base"

    def __init__(self, workdir: Path) -> None:
        self.workdir = Path(workdir)
        self.workdir.mkdir(parents=True, exist_ok=True)

    @abc.abstractmethod
    def available(self) -> bool:
        """Cheap check: binaries/env/API reachable. Must not raise."""

    @abc.abstractmethod
    def synthesize(self, text: str, voice: str, emotion: str = "neutral",
                   rate: float = 1.0) -> SynthesisResult:
        """text -> wav on disk. Raise TTSError on failure."""


def tokenize(text: str) -> list[str]:
    return _TOKEN_RE.findall(text)


def wav_duration(path: Path) -> tuple[float, int]:
    """(seconds, sample_rate) from a RIFF/WAVE header (no deps)."""
    with open(path, "rb") as f:
        riff = f.read(12)
        if riff[:4] != b"RIFF" or riff[8:12] != b"WAVE":
            raise TTSError(f"not a RIFF/WAVE file: {path}")
        channels = sr = bits = None
        data_size: int | None = None
        while True:
            hdr = f.read(8)
            if len(hdr) < 8:
                break
            cid = hdr[:4]
            size = int.from_bytes(hdr[4:8], "little")
            if cid == b"fmt ":
                fmt = f.read(size)
                channels = int.from_bytes(fmt[2:4], "little")
                sr = int.from_bytes(fmt[4:8], "little")
                bits = int.from_bytes(fmt[14:16], "little")
                if bits not in (8, 16, 24, 32):
                    raise TTSError(f"unsupported sample width {bits}")
            elif cid == b"data":
                data_size = size
                break
            else:
                f.seek(size, 1)
                continue
        if data_size is None or not (channels and sr and bits):
            raise TTSError(f"incomplete wav header: {path}")
        frames = data_size // max(1, channels * (bits // 8))
        return frames / sr, sr


def read_wav(path: Path) -> tuple["object", int]:
    """Return (np.ndarray float32 [-1,1], sample_rate)."""
    import numpy as np

    with wave.open(str(path), "rb") as w:
        sr = w.getframerate()
        n = w.getnframes()
        raw = w.readframes(n)
        ch = w.getnchannels()
        sw = w.getsampwidth()
    if sw == 1:
        a = np.frombuffer(raw, dtype=np.uint8).astype(np.float32)
        a = (a - 128.0) / 128.0
    elif sw == 2:
        a = np.frombuffer(raw, dtype=np.int16).astype(np.float32)
        a /= 32768.0
    elif sw == 3:
        b = np.frombuffer(raw, dtype=np.uint8).reshape(-1, 3)
        a = ((b[:, 0].astype(np.int32)) | (b[:, 1].astype(np.int32) << 8)
             | (b[:, 2].astype(np.int32) << 16))
        a = np.where(a >= 1 << 23, a - (1 << 24), a).astype(np.float32) / float(1 << 23)
    else:
        a = np.frombuffer(raw, dtype=np.int32).astype(np.float32)
        a /= float(1 << 31)
    if ch > 1:
        a = a.reshape(-1, ch).mean(axis=1)
    return a, sr


def write_wav(path: Path, samples: "object", sr: int) -> Path:
    import numpy as np

    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    a = np.asarray(samples, dtype=np.float32)
    a = np.clip(a, -1.0, 1.0)
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(sr)
        w.writeframes((a * 32767).astype("<i2").tobytes())
    return path
