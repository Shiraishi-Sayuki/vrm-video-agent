"""Piper TTS (offline). Preferred engine: no network, deterministic, fast.

Model resolution order:
  1. PIPER_VOICE env / voice name that is already an existing path
  2. ~/.cache/vrm-video/piper/<voice>.onnx (+ .onnx.json)
  3. auto-download from HuggingFace rhasspy/piper-voices (deterministic URL)
"""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import urllib.request
from pathlib import Path

from .base import TTSEngine, TTSError, SynthesisResult, tokenize, wav_duration

HF_BASE = "https://huggingface.co/rhasspy/piper-voices/resolve/v1.0.0/{lang}/{lang_part}/{speaker}/{quality}/{name}.onnx"


class PiperEngine(TTSEngine):
    name = "piper"

    def __init__(self, workdir: Path, cache_root: Path | None = None) -> None:
        super().__init__(workdir)
        self.cache_root = Path(cache_root or Path.home() / ".cache" / "vrm-video" / "piper")
        self.cache_root.mkdir(parents=True, exist_ok=True)

    # ------------------------------------------------------------- availability
    def available(self) -> bool:
        if shutil.which("piper"):
            return True
        try:
            import piper  # noqa: F401  (python wheel w/ CLI)
            return True
        except Exception:
            return False

    # ------------------------------------------------------------------ voices
    def _voice_path(self, voice: str) -> Path:
        v = Path(os.environ.get("PIPER_VOICE", voice))
        if v.suffix == ".onnx" and v.exists():
            return v
        cand = self.cache_root / f"{voice}.onnx"
        if cand.exists():
            return cand
        self._download_voice(voice, cand)
        return cand

    def _download_voice(self, voice: str, dest: Path) -> None:
        # en_US-amy-medium -> en/en_US/amy/medium/en_US-amy-medium.onnx
        m = voice.rsplit("-", 2)
        if len(m) != 3:
            raise TTSError(f"cannot infer piper voice coords from {voice!r} "
                           "(expected lang_locale-speaker-quality)")
        lang_loc, speaker, quality = m
        lang = lang_loc.split("_")[0]
        url = HF_BASE.format(lang=lang, lang_part=lang_loc, speaker=speaker,
                             quality=quality, name=lang_loc + "-" + speaker + "-" + quality)
        dest.parent.mkdir(parents=True, exist_ok=True)
        for suffix in ("", ".json"):
            u = url + suffix
            d = Path(str(dest) + suffix + ".part")
            try:
                req = urllib.request.Request(u, headers={"User-Agent": "vrm-video-agent/0.1"})
                with urllib.request.urlopen(req, timeout=120) as r, open(d, "wb") as f:
                    while True:
                        b = r.read(1 << 18)
                        if not b:
                            break
                        f.write(b)
                d.replace(Path(str(dest) + suffix))
            except Exception as e:
                raise TTSError(f"piper voice download failed ({u}): {e}") from e

    # -------------------------------------------------------------- synthesis
    def synthesize(self, text: str, voice: str, emotion: str = "neutral",
                   rate: float = 1.0) -> SynthesisResult:
        if not text.strip():
            raise TTSError("empty text")
        model = self._voice_path(voice)
        # voice saved as <name>.onnx + <name>.onnx.json (HF layout)
        cfg = Path(str(model) + ".json")
        if not cfg.exists():
            cfg = Path(str(model)[:-5] + ".json")
        if not cfg.exists():
            raise TTSError(f"piper voice config missing: {cfg}.json")
        out = self.workdir / f"piper_{abs(hash((text, voice, rate, emotion))) % (2**40):x}.wav"
        length_scale = max(0.05, 1.0 / max(0.05, rate))
        exe = shutil.which("piper")
        try:
            if exe:
                cmd = [exe, "-m", str(model), "-c", str(cfg), "-f", str(out),
                       "--length-scale", f"{length_scale:.3f}", "--sentence-silence", "0.28"]
                if emotion and emotion not in ("neutral",):
                    cmd += ["--noise-scale", "0.55"]
                p = subprocess.run(cmd, input=text.encode(), capture_output=True, timeout=120)
                if p.returncode != 0 or not out.exists():
                    raise TTSError(f"piper failed: {p.stderr.decode()[:300]}")
            else:
                import wave as _wave  # noqa: F401
                from piper import PiperVoice  # type: ignore

                pv = PiperVoice.load(str(model), config_path=str(cfg))
                with _wave.open(str(out), "wb") as w:
                    pv.synthesize(text, w, length_scale=length_scale)
        except TTSError:
            raise
        except Exception as e:
            raise TTSError(f"piper failed: {e}") from e
        dur, sr = wav_duration(out)
        return SynthesisResult(wav=out, duration=dur, words=self._timings(text, dur),
                               sample_rate=sr, engine=self.name, voice=voice)

    @staticmethod
    def _timings(text: str, dur: float) -> list[dict]:
        """Character-proportional word timings (piper has no timestamps).

        Forced alignment (audio/align.py) refines these against the actual
        audio energy envelope when available.
        """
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
