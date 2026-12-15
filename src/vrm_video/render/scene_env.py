"""Scene environment: per-shot scene graph defaults shared by bridge/review.

Keeps shot environment resolution in one place: HDRI or synthetic sky, ground,
props, fog, exposure, rim light. The Node renderer consumes the same fields
from plan.json; this module is the Python-side authority for defaults and for
QA checks on scene configuration.
"""
from __future__ import annotations

from pathlib import Path

from ..schema import SceneSpec, ShotPlan

_TIME_OF_DAY = {
    "dawn":    {"sun_elev_deg": 8.0,  "sun_color": "#ffb27a", "ambient": "#7f8fb3", "intensity": 1.5},
    "day":     {"sun_elev_deg": 55.0, "sun_color": "#fff4e0", "ambient": "#bfd4ff", "intensity": 2.6},
    "evening": {"sun_elev_deg": 18.0, "sun_color": "#ff9d5c", "ambient": "#5c6b9e", "intensity": 1.8},
    "night":   {"sun_elev_deg": -6.0, "sun_color": "#9db4ff", "ambient": "#26304d", "intensity": 0.7},
}


def sun_params(tod: str) -> dict:
    return dict(_TIME_OF_DAY.get(tod, _TIME_OF_DAY["evening"]))


def shot_environment(shot: ShotPlan, scene: SceneSpec, root: Path) -> dict:
    """Resolve the environment for one shot (renderer-independent defaults)."""
    return {
        "environment": shot.environment,
        "hdri": shot.hdri,
        "ground": shot.ground.model_dump(),
        "props": [p.model_dump() for p in shot.props],
        "atmosphere": shot.atmosphere.model_dump(),
        "sun": sun_params(shot.atmosphere.time_of_day),
    }


def validate_scene(scene: SceneSpec, root: Path) -> list[str]:
    """Problems that block or degrade rendering (used by doctor + review)."""
    problems: list[str] = []
    if scene.environment == "custom" and not scene.hdri:
        problems.append("environment 'custom' without scene.hdri: falls back to synthetic sky")
    if scene.hdri:
        p = Path(scene.hdri)
        if not p.is_absolute():
            p = root / p
        if not p.exists():
            problems.append(f"hdri missing: {p}")
    for i, prop in enumerate(scene.props):
        p = Path(prop.asset)
        if not p.is_absolute():
            p = root / p
        if not p.exists():
            problems.append(f"prop {i} missing: {p}")
    return problems
