"""Cloud TTS adapters: ElevenLabs (primary), Azure (opt-in), OpenAI (opt-in).

All return WAV mono 24k on disk. API keys read from env named in config
(see schema.TTSSettings + .env.example). Providers without configured keys
report unavailable() -> the router skips them.
"""
from __future__ import annotations

import os
import re
import subprocess
from pathlib import Path

import httpx

from .base import TTSEngine, TTSError, SynthesisResult, tokenize


def proportional_words(text: str, dur: float) -> list[dict]:
    words = [w for w in tokenize(text) if not re.fullmatch(r"[.,!?;:]", w)]
    if not words:
        return []
    weights = [max(1, len(w)) for w in words]
    total = sum(weights) + 0.35 * max(0, len(words) - 1)
    t, out = 0.0, []
    for w, wt in zip(words, weights):
        d = dur * (wt / total)
        out.append({"word": w, "start": t, "end": t + d})
        t += d + dur * (0.35 / total)
    return out


class _CloudEngine(TTSEngine):
    """Shared plumbing: httpx POST mp3 -> ffmpeg -> wav mono 24k."""

    name = "cloud"
    timeout = 60.0

    def _mp3_to_wav(self, mp3: Path) -> Path:
        wav = mp3.with_suffix(".wav")
        r = subprocess.run(
            ["ffmpeg", "-y", "-loglevel", "error", "-i", str(mp3), "-ar", "24000", "-ac", "1", str(wav)],
            capture_output=True)
        if r.returncode != 0 or not wav.exists():
            raise TTSError(f"{self.name}: ffmpeg decode failed: {r.stderr[-200:]!r}")
        return wav

    def _finish(self, mp3: Path, text: str, voice: str) -> SynthesisResult:
        wav = self._mp3_to_wav(mp3)
        mp3.unlink(missing_ok=True)
        from .base import wav_duration

        dur, sr = wav_duration(wav)
        return SynthesisResult(wav=wav, duration=dur, words=proportional_words(text, dur),
                               sample_rate=sr, engine=self.name, voice=voice)


class ElevenLabsEngine(_CloudEngine):
    name = "elevenlabs"

    def __init__(self, workdir: Path, api_key_env: str = "ELEVENLABS_API_KEY",
                 model: str = "eleven_multilingual_v2") -> None:
        super().__init__(workdir)
        self.api_key_env = api_key_env
        self.model = model

    def available(self) -> bool:
        return bool(os.environ.get(self.api_key_env))

    def synthesize(self, text: str, voice: str, emotion: str = "neutral",
                   rate: float = 1.0) -> SynthesisResult:
        key = os.environ.get(self.api_key_env)
        if not key:
            raise TTSError("ELEVENLABS_API_KEY not set")
        if not text.strip():
            raise TTSError("empty text")
        vsi: dict[str, float] = {"stability": 0.45, "similarity_boost": 0.8}
        if emotion in ("happy", "surprised"):
            vsi["style"] = 0.55
        elif emotion in ("sad", "thoughtful"):
            vsi["style"] = 0.3
        url = f"https://api.elevenlabs.io/v1/text-to-speech/{voice}"
        mp3 = self.workdir / f"el_{abs(hash((text, voice, rate, emotion))) % (2**40):x}.mp3"
        with httpx.Client(timeout=self.timeout) as client:
            try:
                r = client.post(url, params={"output_format": "mp3_44100_128"},
                                headers={"xi-api-key": key},
                                json={"text": text, "model_id": self.model,
                                      "voice_settings": vsi})
            except httpx.HTTPError as e:
                raise TTSError(f"elevenlabs network error: {e}") from e
        if r.status_code == 401:
            raise TTSError("elevenlabs: 401 invalid API key")
        if r.status_code == 429:
            raise TTSError("elevenlabs: 429 quota exceeded")
        if r.status_code >= 400:
            raise TTSError(f"elevenlabs: HTTP {r.status_code}: {r.text[:200]}")
        mp3.write_bytes(r.content)
        return self._finish(mp3, text, voice)


class AzureSpeechEngine(_CloudEngine):
    name = "azure"

    def __init__(self, workdir: Path, key_env: str = "AZURE_SPEECH_KEY",
                 region_env: str = "AZURE_SPEECH_REGION") -> None:
        super().__init__(workdir)
        self.key_env, self.region_env = key_env, region_env

    def available(self) -> bool:
        return bool(os.environ.get(self.key_env) and os.environ.get(self.region_env))

    def synthesize(self, text: str, voice: str, emotion: str = "neutral",
                   rate: float = 1.0) -> SynthesisResult:
        key = os.environ.get(self.key_env)
        region = os.environ.get(self.region_env)
        if not key or not region:
            raise TTSError("azure: AZURE_SPEECH_KEY/REGION not set")
        pct = int(round((rate - 1.0) * 100))
        styles = {"happy": "cheerful", "sad": "sad", "angry": "angry",
                  "surprised": "excited", "thoughtful": "gentle", "relaxed": "gentle"}
        style = styles.get(emotion)
        safe = text.replace("&", "&amp;").replace("<", "&lt;")
        ssml = (
            '<speak version="1.0" xml:lang="en-US"><voice name="'
            + (voice or "en-US-AriaNeural") + '">'
            + (f'<mstts:express-as style="{style}">' if style else "")
            + f'<prosody rate="{pct:+d}%">'
            + safe
            + "</prosody>"
            + ("</mstts:express-as>" if style else "")
            + "</voice></speak>"
        )
        url = f"https://{region}.tts.speech.microsoft.com/cognitiveservices/v1"
        mp3 = self.workdir / f"az_{abs(hash((text, voice, rate, emotion))) % (2**40):x}.mp3"
        with httpx.Client(timeout=self.timeout) as client:
            try:
                r = client.post(url, headers={
                    "Ocp-Apim-Subscription-Key": key,
                    "Content-Type": "application/ssml+xml",
                    "X-Microsoft-OutputFormat": "audio-24khz-48kbitrate-mono-mp3",
                    "User-Agent": "vrm-video-agent",
                }, content=ssml.encode())
            except httpx.HTTPError as e:
                raise TTSError(f"azure network error: {e}") from e
        if r.status_code >= 400:
            raise TTSError(f"azure: HTTP {r.status_code}: {r.text[:200]}")
        mp3.write_bytes(r.content)
        return self._finish(mp3, text, voice)


class OpenAIEngine(_CloudEngine):
    name = "openai"

    def __init__(self, workdir: Path, key_env: str = "OPENAI_API_KEY",
                 model: str = "gpt-4o-mini-tts", voice: str = "alloy") -> None:
        super().__init__(workdir)
        self.key_env, self.model, self.voice = key_env, model, voice

    def available(self) -> bool:
        return bool(os.environ.get(self.key_env))

    def synthesize(self, text: str, voice: str, emotion: str = "neutral",
                   rate: float = 1.0) -> SynthesisResult:
        key = os.environ.get(self.key_env)
        if not key:
            raise TTSError("openai: OPENAI_API_KEY not set")
        style = {
            "happy": "cheerful, upbeat", "sad": "soft, melancholic",
            "angry": "intense", "surprised": "excited, quick",
            "thoughtful": "calm, pondering", "relaxed": "relaxed",
        }.get(emotion, "neutral narrator")
        mp3 = self.workdir / f"oa_{abs(hash((text, voice, rate, emotion))) % (2**40):x}.mp3"
        with httpx.Client(timeout=90.0) as client:
            try:
                r = client.post(
                    "https://api.openai.com/v1/audio/speech",
                    headers={"Authorization": f"Bearer {key}"},
                    json={"model": self.model, "voice": voice or self.voice,
                          "input": text, "instructions": f"Speak in a {style} tone.",
                          "response_format": "mp3"},
                )
            except httpx.HTTPError as e:
                raise TTSError(f"openai network error: {e}") from e
        if r.status_code == 401:
            raise TTSError("openai: 401 invalid key")
        if r.status_code >= 400:
            raise TTSError(f"openai: HTTP {r.status_code}: {r.text[:200]}")
        mp3.write_bytes(r.content)
        return self._finish(mp3, text, voice)
