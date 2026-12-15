"""Emotion -> expression weights, posture bias, timing curves.

Maps an emotion name onto:
- VRM 1.0 standard expression weights (happy, angry, sad, surprised, relaxed)
- additive posture bias (lean, head tilt, shoulder drop) applied by the renderer
- a time curve: emotion onset is eased over `attack` seconds so cuts don't pop
- a per-emotion gesture bias (used when a beat names no explicit gesture)
"""
from __future__ import annotations

from ..schema import EmotionName

# expression weights per emotion (VRM blendshape names)
EXPRESSIONS: dict[EmotionName, dict[str, float]] = {
    "neutral": {},
    "happy": {"happy": 0.85, "relaxed": 0.15},
    "sad": {"sad": 0.9},
    "angry": {"angry": 0.85},
    "surprised": {"surprised": 0.9, "happy": 0.1},
    "relaxed": {"relaxed": 0.8, "happy": 0.1},
    "thoughtful": {"sad": 0.25, "relaxed": 0.3},
}

# additive posture bias: lean (fwd/back), sway, head_tilt (rad), shoulder_drop
POSTURE: dict[EmotionName, dict[str, float]] = {
    "neutral": {"lean": 0.0, "sway": 0.0, "head_tilt": 0.0, "shoulder_drop": 0.0},
    "happy": {"lean": 0.02, "sway": 0.01, "head_tilt": 0.04, "shoulder_drop": 0.0},
    "sad": {"lean": 0.08, "sway": 0.0, "head_tilt": -0.10, "shoulder_drop": 0.05},
    "angry": {"lean": -0.04, "sway": 0.0, "head_tilt": 0.0, "shoulder_drop": -0.03},
    "surprised": {"lean": -0.06, "sway": 0.0, "head_tilt": 0.0, "shoulder_drop": -0.04},
    "relaxed": {"lean": 0.03, "sway": 0.01, "head_tilt": 0.06, "shoulder_drop": 0.02},
    "thoughtful": {"lean": 0.05, "sway": 0.0, "head_tilt": -0.08, "shoulder_drop": 0.02},
}

GESTURE_BIAS: dict[EmotionName, str | None] = {
    "neutral": None, "happy": "open_palms", "sad": None, "angry": "fist_emphasis",
    "surprised": None, "relaxed": None, "thoughtful": "think",
}

# seconds to ease expression in/out (curves)
ATTACK = 0.35
RELEASE = 0.5


def expressions(emotion: EmotionName | str) -> dict[str, float]:
    key = str(emotion)
    return dict(EXPRESSIONS.get(key, EXPRESSIONS["neutral"]))  # type: ignore[arg-type]


def posture(emotion: EmotionName | str) -> dict[str, float]:
    key = str(emotion)
    return dict(POSTURE.get(key, POSTURE["neutral"]))  # type: ignore[arg-type]


def weight_curve(local_t: float, duration: float, attack: float = ATTACK,
                 release: float = RELEASE) -> float:
    """0..1 envelope for emotion intensity with eased in/out."""
    if duration <= 0:
        return 0.0
    a = min(attack, duration * 0.4)
    r = min(release, duration * 0.4)
    if local_t < a:
        return smooth(local_t / max(a, 1e-6))
    if local_t > duration - r:
        return smooth(max(0.0, (duration - local_t) / max(r, 1e-6)))
    return 1.0


def smooth(x: float) -> float:
    x = max(0.0, min(1.0, x))
    return x * x * (3 - 2 * x)


def suggest_gesture(emotion: EmotionName | str) -> str | None:
    return GESTURE_BIAS.get(str(emotion))  # type: ignore[arg-type]
