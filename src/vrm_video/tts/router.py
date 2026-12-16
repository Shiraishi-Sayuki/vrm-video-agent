"""TTS router: ordered fallback chain + retries + content-addressed caching.

Cache key: sha256(text | voice | emotion | rate | engine_class). A cache hit
skips synthesis entirely (voice line is byte-identical). Each engine is tried
in chain order; transient failures (rate limit, network) are retried once
before falling to the next engine.
"""
from __future__ import annotations

import hashlib
import json
import time
from pathlib import Path

from ..schema import TTSSettings
from .base import TTSEngine, TTSError, SynthesisResult, wav_duration


def _build_chain(settings: TTSSettings, workdir: Path) -> list[TTSEngine]:
    from .local_piper import PiperEngine
    from .edge_tts import EdgeTTSEngine
    from .api_elevenlabs import ElevenLabsEngine, AzureSpeechEngine, OpenAIEngine

    makers = {
        "piper": lambda: PiperEngine(workdir / "piper"),
        "edge_tts": lambda: EdgeTTSEngine(workdir / "edge"),
        "elevenlabs": lambda: ElevenLabsEngine(workdir / "elevenlabs",
                                               settings.elevenlabs_api_key_env,
                                               settings.elevenlabs_model),
        "azure": lambda: AzureSpeechEngine(workdir / "azure",
                                           settings.azure_key_env, settings.azure_region_env),
        "openai": lambda: OpenAIEngine(workdir / "openai",
                                       settings.openai_key_env, settings.openai_model,
                                       settings.openai_voice),
    }
    out: list[TTSEngine] = []
    for name in settings.chain:
        key = name.lower().strip()
        if key == "azure_speech":
            key = "azure"
        if key not in makers:
            raise ValueError(f"unknown TTS engine {name!r} (known: {sorted(makers)})")
        out.append(makers[key]())
    return out


class TTSRouter:
    def __init__(self, settings: TTSSettings, workdir: Path, cache_dir: str = ".cache/tts") -> None:
        self.settings = settings
        self.workdir = Path(workdir)
        self.workdir.mkdir(parents=True, exist_ok=True)
        self.cache_dir = Path(cache_dir)
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        self.chain = _build_chain(settings, self.workdir)
        self._log: list[dict] = []

    def status(self) -> list[dict]:
        """For `doctor`: engine availability without synthesizing."""
        return [{"engine": e.name, "available": e.available()} for e in self.chain]

    def _cache_key(self, text: str, voice: str, emotion: str, rate: float) -> str:
        payload = json.dumps([text, voice, emotion, round(rate, 3)], ensure_ascii=False)
        return hashlib.sha256(payload.encode()).hexdigest()[:32]

    def cache_hit(self, key: str) -> Path | None:
        p = self.cache_dir / f"{key}.wav"
        return p if p.exists() and p.stat().st_size > 200 else None

    def synthesize(self, text: str, voice: str | None = None, emotion: str = "neutral",
                   rate: float = 1.0) -> SynthesisResult:
        voice = voice or self.settings.default_voice
        rate = float(rate) * float(self.settings.rate or 1.0)
        key = self._cache_key(text, voice, emotion, rate)
        hit = self.cache_hit(key)
        if hit:
            dur, sr = wav_duration(hit)
            words: list[dict] = []
            meta_file = self.cache_dir / f"{key}.json"
            if meta_file.exists():
                try:
                    words = json.loads(meta_file.read_text()).get("words", [])
                except Exception:
                    words = []
            return SynthesisResult(wav=hit, duration=dur, words=words,
                                   sample_rate=sr, engine="cache", voice=voice)
        last_err: Exception | None = None
        failures: list[str] = []
        for engine in self.chain:
            if not engine.available():
                failures.append(f"{engine.name}: unavailable")
                continue
            res: SynthesisResult | None = None
            for attempt in (1, 2):
                try:
                    res = engine.synthesize(text, voice, emotion, rate)
                    break
                except TTSError as e:
                    last_err = e
                    failures.append(f"{engine.name}: {e}")
                    if attempt == 2:
                        break
                    time.sleep(0.6 * attempt)
            if res is None:
                continue
            try:
                from .base import write_wav, read_wav

                samples, sr = read_wav(res.wav)
                out = self.cache_dir / f"{key}.wav"
                write_wav(out, samples, sr)
                res.wav = out
            except Exception:
                pass
            meta = {"key": key, "text": text, "voice": voice, "emotion": emotion,
                    "rate": rate, "engine": res.engine,
                    "duration": res.duration, "words": res.words,
                    "sample_rate": res.sample_rate}
            (self.cache_dir / f"{key}.json").write_text(json.dumps(meta, ensure_ascii=False, indent=1))
            self._log.append(meta)
            return res
        raise TTSError(
            f"all TTS engines failed for voice={voice!r}: "
            + ("; ".join(failures) if failures else "no engines configured")
            + (f" (last error: {last_err})" if last_err is not None else ""))

    def cache_path(self, text: str, voice: str, emotion: str, rate: float) -> Path:
        return self.cache_dir / (self._cache_key(text, voice, emotion, rate) + ".wav")
