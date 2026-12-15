"""Microsoft Edge TTS (free, network, no key). Fallback when Piper unavailable."""
from __future__ import annotations

import asyncio
import re
from pathlib import Path

from .base import TTSEngine, TTSError, SynthesisResult, tokenize


class EdgeTTSEngine(TTSEngine):
    name = "edge_tts"

    def available(self) -> bool:
        try:
            import edge_tts  # noqa: F401
            return True
        except Exception:
            return False

    def synthesize(self, text: str, voice: str, emotion: str = "neutral",
                   rate: float = 1.0) -> SynthesisResult:
        try:
            import edge_tts  # type: ignore
        except Exception as e:  # pragma: no cover
            raise TTSError(f"edge-tts not importable: {e}") from e
        out = self.workdir / f"edge_{abs(hash((text, voice, rate, emotion))) % (2**40):x}.mp3"
        pct = int(round((rate - 1.0) * 100))
        rate_s = f"{pct:+d}%"
        volume = "-0%"
        if emotion in ("happy", "surprised"):
            rate_s = f"{pct + 4:+d}%"
            volume = "+4%"
        elif emotion in ("sad", "thoughtful"):
            rate_s = f"{max(-50, pct - 6):+d}%"
            volume = "-6%"

        async def _run() -> None:
            await edge_tts.Communicate(text, voice, rate=rate_s, volume=volume).save(str(out))

        try:
            asyncio.run(_run())
        except Exception as e:
            raise TTSError(f"edge_tts failed: {e}") from e
        if not out.exists() or out.stat().st_size < 200:
            raise TTSError("edge_tts produced no/short audio")
        wav = out.with_suffix(".wav")
        import subprocess

        r = subprocess.run(
            ["ffmpeg", "-y", "-loglevel", "error", "-i", str(out), "-ar", "24000", "-ac", "1", str(wav)],
            capture_output=True)
        if r.returncode != 0:
            raise TTSError(f"mp3->wav failed: {r.stderr[-200:]!r}")
        out.unlink(missing_ok=True)
        dur, sr = wav_duration(wav)
        return SynthesisResult(wav=wav, duration=dur, words=self._timings(text, dur),
                               sample_rate=sr, engine=self.name, voice=voice)

    @staticmethod
    def _timings(text: str, dur: float) -> list[dict]:
        words = [w for w in tokenize(text) if not re.fullmatch(r"[.,!?;:]", w)]
        if not words:
            return []
        weights = [max(1, len(w)) for w in words]
        total = sum(weights) + 0.35 * max(0, len(words) - 1)
        t, outl = 0.0, []
        for w, wt in zip(words, weights):
            d = dur * (wt / total)
            outl.append({"word": w, "start": t, "end": t + d})
            t += d + dur * (0.35 / total)
        return outl
