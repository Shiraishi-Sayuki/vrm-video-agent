"""Microsoft Edge TTS (free, network, no key). Fallback when Piper unavailable."""
from __future__ import annotations

import asyncio
import re
from pathlib import Path

from .base import TTSEngine, TTSError, SynthesisResult, tokenize, wav_duration

# Voice ids are provider-specific: a screenplay usually names a Piper voice
# ("en_US-amy-medium"), which Edge rejects. Map known Piper speaker names onto
# Edge neural voices; unknown names fall back to a stable per-locale default.
_PIPER_SPEAKER_TO_EDGE = {
    "amy": "en-US-AriaNeural", "lessac": "en-US-JennyNeural",
    "kathleen": "en-US-AvaNeural", "libritts": "en-US-AriaNeural",
    "ljspeech": "en-US-JennyNeural", "hfc_female": "en-US-AriaNeural",
    "bea": "en-US-EmmaNeural", "mls": "en-US-AriaNeural",
    "ryan": "en-US-GuyNeural", "hfc_male": "en-US-GuyNeural",
    "alan": "en-US-AndrewNeural", "joe": "en-US-BrianNeural",
    "john": "en-US-AndrewNeural", "norman": "en-US-ChristopherNeural",
    "danny": "en-US-BrianNeural", "bryce": "en-US-BrianNeural",
    "reza": "en-US-BrianNeural", "cmu_us_bdl_arctic": "en-US-GuyNeural",
    "cmu_us_slt_arctic": "en-US-JennyNeural",
}
_LOCALE_TO_EDGE = {
    "en-us": "en-US-AriaNeural", "en-gb": "en-GB-SoniaNeural",
    "en-au": "en-AU-NatashaNeural", "en-ca": "en-CA-ClaraNeural",
    "en-in": "en-IN-NeerjaNeural", "en-ie": "en-IE-EmilyNeural",
}
_EDGE_ID_RE = re.compile(r"^[a-z]{2,3}(-[A-Z]{2})?-[A-Za-z]+Neural$")


def map_voice(voice: str) -> str:
    """Map a provider-specific voice id onto a valid Edge neural voice."""
    v = (voice or "").strip()
    if _EDGE_ID_RE.match(v):
        return v
    parts = v.split("-")
    # Piper style: en_US-amy-medium -> (en_US, amy)
    if len(parts) >= 2:
        locale = parts[0].replace("_", "-")
        speaker = parts[1].lower()
        if speaker in _PIPER_SPEAKER_TO_EDGE:
            return _PIPER_SPEAKER_TO_EDGE[speaker]
        return _LOCALE_TO_EDGE.get(locale.lower(), _LOCALE_TO_EDGE["en-us"])
    return _LOCALE_TO_EDGE["en-us"]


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
        edge_voice = map_voice(voice)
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
            await edge_tts.Communicate(text, edge_voice, rate=rate_s, volume=volume).save(str(out))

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
