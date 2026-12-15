"""Mixing: EBU R128 loudness normalization, dialogue/music/SFX bus mixing,
side-chain ducking, per-shot audio stitching, ffmpeg muxing.

All DSP in numpy on int16 PCM loaded via tts.base.read_wav (mono float).
"""
from __future__ import annotations

import subprocess
from pathlib import Path

from ..tts.base import read_wav, write_wav


def ffmpeg(args: list[str], *, timeout: float = 900.0) -> None:
    cmd = ["ffmpeg", "-y", "-hide_banner", "-loglevel", "error", *args]
    r = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
    if r.returncode != 0:
        raise RuntimeError(f"ffmpeg failed: {' '.join(cmd[:8])}...: {r.stderr.strip()[:500]}")


def probe_duration(path: Path) -> float:
    r = subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries", "format=duration",
         "-of", "default=noprint_wrappers=1:nokey=1", str(path)],
        capture_output=True, text=True)
    try:
        return float(r.stdout.strip())
    except ValueError:
        return 0.0


def measure_lufs(path: Path) -> float | None:
    r = subprocess.run(
        ["ffmpeg", "-hide_banner", "-nostats", "-i", str(path),
         "-af", "loudnorm=print_format=json", "-f", "null", "-"],
        capture_output=True, text=True)
    try:
        import json as _json

        js = _json.loads(r.stderr[r.stderr.rindex("{"): r.rindex("}") + 1])
        return float(js["input_i"])
    except Exception:
        return None


def normalize_lufs(samples: "object", sr: int, target: float = -16.0) -> "object":
    """Pure-numpy loudness match to target LUFS (integrated).

    Uses the same RMS-based proxy as review (gate + energy), applied as a
    single gain; adequate for short dialogue lines, exact for stationary audio.
    """
    import numpy as np

    x = np.asarray(samples, dtype=np.float32)
    if x.size == 0:
        return x
    # integrated loudness proxy: 400 ms blocks, absolute-gated at -70 LUFS
    block = int(0.4 * sr)
    nblk = len(x) // block
    if nblk == 0:
        return x
    blocks = x[: nblk * block].reshape(nblk, block)
    mean_sq = (blocks.astype(np.float64) ** 2).mean(axis=1)
    loud = -0.691 + 10.0 * np.log10(np.maximum(mean_sq, 1e-12))
    mask = loud > -70.0
    if not mask.any():
        return x
    integrated = -0.691 + 10.0 * np.log10(mean_sq[mask].mean())
    gain_db = target - integrated
    return x * (10.0 ** (gain_db / 20.0))


def duck(under: "object", over: "object", sr: int, *,
         floor_db: float = -14.0, attack: float = 0.05, release: float = 0.35) -> "object":
    """Side-chain duck `under` by envelope of `over` (numpy, block-wise)."""
    import numpy as np

    n = max(len(under), len(over))
    if len(under) < n:
        under = np.pad(under, (0, n - len(under)))
    if len(over) < n:
        over = np.pad(over, (0, n - len(over)))
    a = int(sr * attack)
    r = int(sr * release)
    win = max(1, sr // 50)  # 20 ms envelope blocks
    m = len(over) // win
    env = np.zeros(m)
    if m:
        blocks = over[: m * win].reshape(m, win)
        env = np.sqrt((blocks.astype(np.float64) ** 2).mean(axis=1))
    gate = (env > 0.02).astype(np.float64)  # speech present
    # smooth: attack/release exponential
    sm = np.zeros_like(gate)
    cur = 0.0
    for i, g in enumerate(gate):
        coef = 1.0 - np.exp(-1.0 / (a if g > cur else r))
        cur += coef * (g - cur)
        sm[i] = cur
    # gain: 1 -> floor
    floor = 10.0 ** (floor_db / 20.0)
    gain = (1.0 - sm) * 1.0 + sm * floor
    gain = np.repeat(gain, win)[: len(under)]
    if len(gain) < len(under):
        gain = np.pad(gain, (0, len(under) - len(gain)),
                      constant_values=gain[-1] if len(gain) else 1.0)
    return under * gain


def resample_linear(samples: "object", sr_from: int, sr_to: int) -> "object":
    """Naive linear resample (dialogue, small ratios). TTS output is already
    normalized to 48k mono by the router, so this is a fallback path."""
    import numpy as np

    s = np.asarray(samples, dtype=np.float32)
    if sr_from == sr_to or len(s) == 0:
        return s
    t = np.arange(0, len(s), sr_from / sr_to)
    return np.interp(t, np.arange(len(s)), s).astype(np.float32)


def has_speech(samples: "object", sr: int, thr_db: float = -45.0) -> bool:
    """True when any 20 ms frame exceeds threshold RMS (used by review)."""
    import numpy as np

    x = np.asarray(samples, dtype=np.float32)
    if x.size == 0:
        return False
    win = max(1, sr // 50)
    m = len(x) // win
    if m == 0:
        return False
    rms = np.sqrt((x[: m * win].reshape(m, win).astype(np.float64) ** 2).mean(axis=1))
    return bool((20 * np.log10(np.maximum(rms, 1e-9)) > thr_db).any())


def concat_shot_audio(paths: list[Path], out: Path, sr: int, offsets: list[float],
                      total: float) -> Path:
    """Stitch per-shot dialogue WAVs into one timeline track."""
    import numpy as np

    n = int(sr * total) + sr // 4
    outn = np.zeros(n, dtype=np.float32)
    for p, off in zip(paths, offsets):
        if p is None or not Path(p).exists():
            continue
        s, r = read_wav(Path(p))
        if r != sr:
            s = resample_linear(s, r, sr)
        i0 = int(off * sr)
        i1 = min(n, i0 + len(s))
        if i1 > i0:
            outn[i0:i1] += s[: i1 - i0]
    return write_wav(out, outn, sr)
