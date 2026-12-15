"""Forced alignment: word timings -> viseme timeline + gesture beat times.

Two stages:
1. If word timings are already good (TTS engines with timestamps), keep them.
2. Otherwise refine character-proportional estimates against the audio energy
   envelope (RMS, 10 ms hop): shift/scale the proportional grid so word onsets
   coincide with energy rises, and trim leading/trailing silence.

Visemes map to VRM 1.0 standard expressions (aa, ih, ou, ee, oh) via a
letter-cluster pronunciation model (English-centric; documented assumption).
"""
from __future__ import annotations

import re

from ..tts.base import read_wav

_VOWEL_MAP = {
    "aa": set("aáàâä"), "ih": set("iíìîïy"), "ou": set("uúùûü"),
    "ee": set("eéèêë"), "oh": set("oóòôö"),
}
_CONSONANT_CLOSURE = set("bmpm")
_SIBILANT = set("sfvxz")


def word_to_viseme(word: str) -> str:
    """English-centric letter-cluster -> VRM viseme preset name."""
    w = re.sub(r"[^a-z]", "", word.lower())
    if not w:
        return "aa"
    if w[0] in _CONSONANT_CLOSURE:
        return "ih"  # closed-ish; refined by the shaping pass in lipSync.ts
    if w[0] in _SIBILANT:
        return "ih"
    for ch in w:
        if ch in _VOWEL_MAP["aa"]:
            return "aa"
        if ch in _VOWEL_MAP["ih"]:
            return "ih"
        if ch in _VOWEL_MAP["ee"]:
            return "ee"
        if ch in _VOWEL_MAP["oh"]:
            return "oh"
        if ch in _VOWEL_MAP["ou"]:
            return "ou"
    return "aa"


def rms_envelope(samples: "object", sr: int, hop_ms: float = 10.0) -> "object":
    import numpy as np

    hop = max(1, int(sr * hop_ms / 1000))
    n = len(samples) // hop
    if n == 0:
        return np.zeros(0)
    frames = samples[: n * hop].reshape(n, hop)
    return np.sqrt((frames.astype(np.float32) ** 2).mean(axis=1))


def energy_onsets(env: "object", threshold_ratio: float = 0.22) -> list[int]:
    """Frame indices where energy rises sharply (speech onsets)."""
    if len(env) == 0:
        return []
    thr = env.max() * threshold_ratio
    onsets = []
    prev = 0.0
    for i, e in enumerate(env):
        if e > thr and prev <= thr:
            onsets.append(i)
        prev = e
    return onsets


def refine_words(samples: "object", sr: int, words: list[dict]) -> list[dict]:
    """Shift/scale proportional word grid to match audio energy onsets."""
    import numpy as np

    if not words or len(samples) < 100:
        return words
    env = rms_envelope(samples, sr)
    if len(env) == 0:
        return words
    onsets = energy_onsets(env)
    dur = len(samples) / sr
    out = [dict(w) for w in words]
    voiced_start = None
    thr = float(env.max()) * 0.06
    idx = np.where(env > thr)[0]
    if len(idx):
        voiced_start = idx[0] / len(env) * dur
    if voiced_start is None:
        return out
    if len(onsets) >= 2:
        # snap word starts to nearest onset within 120 ms
        onset_t = [o / len(env) * dur for o in onsets]
        for w in out:
            best = min(onset_t, key=lambda t: abs(t - w["start"]))
            if abs(best - w["start"]) <= 0.12:
                w["start"] = best
        # ensure monotonic
        for a, b in zip(out, out[1:]):
            if b["start"] < a["start"]:
                b["start"] = a["start"]
    # trim leading silence: shift everything so first word starts at voiced_start
    first = out[0]
    if first["start"] > voiced_start + 0.02:
        shift = min(0.25, first["start"] - voiced_start)
        for w in out:
            w["start"] = max(0.0, w["start"] - shift)
    # clamp ends inside audio
    for w in out:
        w["end"] = min(max(w["end"], w["start"] + 0.06), dur)
    for a, b in zip(out, out[1:]):
        b["start"] = max(b["start"], a["start"])
    return out


def words_to_viseme_track(words: list[dict]) -> list[dict]:
    """[{t, end, viseme, word}] with co-articulation: previous viseme clips at
    the next word's start."""
    track: list[dict] = []
    for w in words:
        v = word_to_viseme(w["word"])
        start, end = w["start"], max(w["end"], w["start"] + 0.06)
        if track and track[-1]["end"] > start:
            track[-1]["end"] = start  # clip previous
        track.append({"t": start, "end": end, "viseme": v, "word": w["word"]})
    return track


def gesture_beats(words: list[dict], text: str, gesture: str | None) -> list[float]:
    """Gesture accent times: stressed words (long / capitalized / after , or .)
    or, when no stress found, evenly spread accents. Empty when no gesture."""
    if not gesture:
        return []
    words_clean = [w["word"] for w in words]
    if not words_clean:
        return []
    accents: list[float] = []
    for i, w in enumerate(words_clean):
        if len(w) >= 7 or (w[:1].isupper() and i > 0):
            accents.append(words[i]["start"])
    if not accents and len(words_clean) >= 2:
        n = min(3, len(words_clean))
        accents = [words[i]["start"] for i in range(0, len(words_clean), len(words_clean) // n)][:n]
    if not accents:
        accents = [words[0]["start"]]
    return accents


def load_audio(path) -> tuple["object", int]:
    return read_wav(path)
