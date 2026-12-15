"""Gesture library: beat-driven upper-body pose overlays with timing curves.

Each gesture = list of keyframed joints (yaw/pitch arm angles + hand open
amount) normalized 0..1 in local space. The web renderer (animation.ts)
applies these as additive overlays on top of the locomotion/idle base pose,
weighted by an ease-in-out envelope so gestures never pop.
"""
from __future__ import annotations

from ..schema import GestureName

# normalized keyframe: (t 0..1, right_arm_yaw, right_arm_pitch, r_hand_open,
#                        left_arm_yaw, left_arm_pitch, l_hand_open, lean)
# arm yaw: 0 = down, 1 = horizontal raise; pitch: 0 = down, 1 = forward
_GESTURES: dict[str, list[tuple]] = {
    "wave": [
        (0.0, 0.05, 0.05, 0.2, 0.0, 0.0, 0.2, 0.0),
        (0.18, 0.85, 0.9, 1.0, 0.0, 0.0, 0.2, 0.02),
        (0.35, 0.95, 1.0, 1.0, 0.0, 0.0, 0.2, 0.0),
        (0.55, 0.7, 0.85, 1.0, 0.0, 0.0, 0.2, 0.02),
        (0.75, 0.95, 1.0, 1.0, 0.0, 0.0, 0.2, 0.0),
        (1.0, 0.05, 0.05, 0.2, 0.0, 0.0, 0.2, 0.0),
    ],
    "point": [
        (0.0, 0.1, 0.1, 0.1, 0.0, 0.0, 0.1, 0.0),
        (0.2, 0.75, 0.8, 0.0, 0.0, 0.0, 0.1, 0.05),
        (0.6, 0.8, 0.85, 0.0, 0.0, 0.0, 0.1, 0.05),
        (1.0, 0.1, 0.1, 0.1, 0.0, 0.0, 0.1, 0.0),
    ],
    "nod": [
        (0.0, 0.0, 0.0, 0.2, 0.0, 0.0, 0.2, 0.0),
        (0.3, 0.0, 0.0, 0.2, 0.0, 0.0, 0.2, 0.06),
        (0.6, 0.0, 0.0, 0.2, 0.0, 0.0, 0.2, -0.02),
        (1.0, 0.0, 0.0, 0.2, 0.0, 0.0, 0.2, 0.0),
    ],
    "shake_head": [
        (0.0, 0.0, 0.0, 0.2, 0.0, 0.0, 0.2, 0.0),
        (0.25, 0.0, 0.0, 0.2, 0.0, 0.0, 0.2, 0.08),
        (0.5, 0.0, 0.0, 0.2, 0.0, 0.0, 0.2, -0.08),
        (0.75, 0.0, 0.0, 0.2, 0.0, 0.0, 0.2, 0.05),
        (1.0, 0.0, 0.0, 0.2, 0.0, 0.0, 0.2, 0.0),
    ],
    "shrug": [
        (0.0, 0.08, 0.08, 0.3, 0.08, 0.08, 0.3, 0.0),
        (0.25, 0.45, 0.55, 0.8, 0.45, 0.55, 0.8, 0.05),
        (0.7, 0.5, 0.6, 0.8, 0.5, 0.6, 0.8, 0.05),
        (1.0, 0.08, 0.08, 0.3, 0.08, 0.08, 0.3, 0.0),
    ],
    "think": [
        (0.0, 0.05, 0.05, 0.2, 0.05, 0.05, 0.2, 0.0),
        (0.3, 0.35, 0.75, 0.5, 0.1, 0.1, 0.2, -0.04),
        (0.8, 0.4, 0.85, 0.5, 0.1, 0.1, 0.2, -0.04),
        (1.0, 0.05, 0.05, 0.2, 0.05, 0.05, 0.2, 0.0),
    ],
    "clap": [
        (0.0, 0.3, 0.4, 0.3, 0.3, 0.4, 0.3, 0.0),
        (0.2, 0.55, 0.6, 0.6, 0.55, 0.6, 0.6, 0.0),
        (0.35, 0.35, 0.45, 0.3, 0.35, 0.45, 0.3, 0.0),
        (0.5, 0.55, 0.6, 0.6, 0.55, 0.6, 0.6, 0.0),
        (0.7, 0.35, 0.45, 0.3, 0.35, 0.45, 0.3, 0.0),
        (1.0, 0.1, 0.1, 0.2, 0.1, 0.1, 0.2, 0.0),
    ],
    "open_palms": [
        (0.0, 0.08, 0.08, 0.2, 0.08, 0.08, 0.2, 0.0),
        (0.25, 0.4, 0.5, 1.0, 0.4, 0.5, 1.0, 0.03),
        (0.8, 0.45, 0.55, 1.0, 0.45, 0.55, 1.0, 0.03),
        (1.0, 0.08, 0.08, 0.2, 0.08, 0.08, 0.2, 0.0),
    ],
    "fist_emphasis": [
        (0.0, 0.1, 0.1, 0.2, 0.1, 0.1, 0.2, 0.0),
        (0.2, 0.5, 0.55, 0.0, 0.1, 0.1, 0.2, 0.06),
        (0.4, 0.35, 0.4, 0.0, 0.1, 0.1, 0.2, 0.0),
        (0.6, 0.55, 0.6, 0.0, 0.1, 0.1, 0.2, 0.06),
        (1.0, 0.1, 0.1, 0.2, 0.1, 0.1, 0.2, 0.0),
    ],
    "self_refer": [
        (0.0, 0.1, 0.1, 0.2, 0.1, 0.1, 0.2, 0.0),
        (0.25, 0.3, 0.7, 0.7, 0.1, 0.1, 0.2, -0.03),
        (0.75, 0.3, 0.75, 0.7, 0.1, 0.1, 0.2, -0.03),
        (1.0, 0.1, 0.1, 0.2, 0.1, 0.1, 0.2, 0.0),
    ],
    "bow": [
        (0.0, 0.05, 0.05, 0.2, 0.05, 0.05, 0.2, 0.0),
        (0.4, 0.1, 0.1, 0.3, 0.1, 0.1, 0.3, 0.35),
        (0.6, 0.1, 0.1, 0.3, 0.1, 0.1, 0.3, 0.35),
        (1.0, 0.05, 0.05, 0.2, 0.05, 0.05, 0.2, 0.0),
    ],
    "arms_crossed": [
        (0.0, 0.15, 0.3, 0.3, 0.15, 0.3, 0.3, 0.0),
        (0.35, 0.3, 0.55, 0.4, 0.3, 0.55, 0.4, -0.02),
        (0.85, 0.3, 0.55, 0.4, 0.3, 0.55, 0.4, -0.02),
        (1.0, 0.15, 0.3, 0.3, 0.15, 0.3, 0.3, 0.0),
    ],
    "idle": [(0.0, 0.0, 0.0, 0.2, 0.0, 0.0, 0.2, 0.0),
             (1.0, 0.0, 0.0, 0.2, 0.0, 0.0, 0.2, 0.0)],
}

DEFAULT_GESTURE_DURATION = 1.8  # seconds when beat timing is unknown


def clip(name: GestureName | str) -> list[tuple]:
    key = str(name).lower().strip()
    if key not in _GESTURES:
        raise KeyError(f"unknown gesture {name!r} (known: {sorted(_GESTURES)})")
    return _GESTURES[key]


def has(name: str) -> bool:
    return str(name).lower().strip() in _GESTURES


def names() -> list[str]:
    return sorted(_GESTURES)


def sample(name: GestureName | str, u: float) -> dict[str, float]:
    """Sample a gesture at phase u in [0,1] -> dict of normalized channels."""
    keys = clip(name)
    if len(keys) == 1:
        keys = [keys[0], keys[0]]
    u = max(0.0, min(1.0, u))
    for (t0, *v0), (t1, *v1) in zip(keys, keys[1:]):
        if t0 <= u <= t1:
            span = max(1e-6, t1 - t0)
            w = (u - t0) / span
            w = w * w * (3 - 2 * w)  # smoothstep
            labels = ["r_arm_yaw", "r_arm_pitch", "r_hand", "l_arm_yaw", "l_arm_pitch", "l_hand", "lean"]
            return {lab: a + (b - a) * w for lab, a, b in zip(labels, v0, v1)}
    labels = ["r_arm_yaw", "r_arm_pitch", "r_hand", "l_arm_yaw", "l_arm_pitch", "l_hand", "lean"]
    return dict(zip(labels, keys[-1][1:]))


def envelope(local_t: float, duration: float, attack: float = 0.18, release: float = 0.25) -> float:
    """0..1 weight for a gesture clip: ease in/out at edges (never pops)."""
    if duration <= 0:
        return 0.0
    a = min(attack, duration * 0.35)
    r = min(release, duration * 0.35)
    if local_t < a:
        return smooth(local_t / max(a, 1e-6))
    if local_t > duration - r:
        return smooth(max(0.0, (duration - local_t) / max(r, 1e-6)))
    return 1.0


def smooth(x: float) -> float:
    x = max(0.0, min(1.0, x))
    return x * x * (3 - 2 * x)


def resolve_clip_times(gesture: str | None, accents: list[float],
                       shot_duration: float | None = None) -> tuple[float, float] | None:
    """Gesture clip covers [first accent - pre, last accent + post], clamped.

    With no accents (or no known shot duration) the clip is a fixed-length
    window near the start of the line; callers pass a real duration only when
    they want the clamp against the end of the shot.
    """
    if not gesture:
        return None
    if accents:
        start = max(0.0, accents[0] - 0.35)
        end = accents[-1] + 1.0
        if shot_duration is not None:
            end = min(end, shot_duration)
    else:
        mid = 0.9 if shot_duration is None else min(0.9, shot_duration * 0.35)
        start = max(0.0, mid - DEFAULT_GESTURE_DURATION * 0.5)
        end = mid + DEFAULT_GESTURE_DURATION * 0.5
        if shot_duration is not None:
            end = min(end, shot_duration)
    if end - start < 0.4:
        end = start + 0.4
        if shot_duration is not None:
            end = min(end, shot_duration)
    return (start, end)
