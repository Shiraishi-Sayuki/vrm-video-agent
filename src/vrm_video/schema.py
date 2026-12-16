"""Pydantic models for screenplay input and derived plan.

`Screenplay` validates examples/screenplay.yaml; `ShotPlan` is the contract
passed to the Node renderer (web/src/main.ts) and consumed by review.
"""
from __future__ import annotations

import math
import re
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

Vec3 = tuple[float, float, float]

EnvironmentKind = Literal["studio", "outdoor", "abstract", "custom"]
ShotKind = Literal[
    "wide", "medium", "close_up", "extreme_close_up", "over_shoulder", "two_shot"
]
CameraMove = Literal["static", "dolly_in", "dolly_out", "orbit", "pan", "tilt"]
TransitionKind = Literal["cut", "crossfade"]
GestureName = Literal[
    "wave", "point", "nod", "shake_head", "shrug", "think", "clap", "open_palms",
    "fist_emphasis", "self_refer", "bow", "arms_crossed", "idle",
]
EmotionName = Literal[
    "neutral", "happy", "sad", "angry", "surprised", "relaxed", "thoughtful",
]
TimeOfDay = Literal["dawn", "day", "evening", "night"]
SfxName = Literal[
    "footsteps", "whoosh", "click", "chime", "thud", "riser", "birdsong", "wind"
]


def _parse_vec3(v: Any) -> Vec3:
    if isinstance(v, (list, tuple)):
        if len(v) != 3:
            raise ValueError("expected [x, y, z]")
        return (float(v[0]), float(v[1]), float(v[2]))
    if isinstance(v, str):
        parts = [p for p in re.split(r"[, ]+", v.strip()) if p]
        if len(parts) != 3:
            raise ValueError(f"expected 3 components, got {parts!r}")
        return tuple(float(p) for p in parts)  # type: ignore[return-value]
    raise ValueError("expected [x, y, z] or 'x y z'")


class TTSSettings(BaseModel):
    model_config = ConfigDict(extra="forbid")

    chain: list[str] = Field(default_factory=lambda: ["piper", "edge_tts", "elevenlabs"])
    default_voice: str = "en_US-amy-medium"
    out_lufs: float = -16.0
    rate: float = Field(default=1.0, ge=0.5, le=2.0)
    cache_dir: str = ".cache/tts"
    elevenlabs_api_key_env: str = "ELEVENLABS_API_KEY"
    elevenlabs_model: str = "eleven_multilingual_v2"
    edge_voice: str = "en-US-AriaNeural"
    azure_key_env: str = "AZURE_SPEECH_KEY"
    azure_region_env: str = "AZURE_SPEECH_REGION"
    openai_key_env: str = "OPENAI_API_KEY"
    openai_voice: str = "alloy"
    openai_model: str = "gpt-4o-mini-tts"


class RenderSettings(BaseModel):
    model_config = ConfigDict(extra="forbid")

    engine: Literal["playwright-chromium"] = "playwright-chromium"
    headless: bool = True
    gpu: Literal["auto", "force", "off"] = "auto"
    samples: int = Field(default=1, ge=1, le=16)
    timeout_s: float = Field(default=600.0, ge=10.0)


class EditSettings(BaseModel):
    model_config = ConfigDict(extra="forbid")

    transition: TransitionKind = "cut"
    transition_duration: float = Field(default=0.4, gt=0.0, lt=3.0)
    loudness_normalize: bool = True
    caption_mode: Literal["off", "burned"] = "off"
    export_webm: bool = False
    title: str | None = None
    title_duration: float = 2.5


class ReviewSettings(BaseModel):
    model_config = ConfigDict(extra="forbid")

    auto_fix: bool = True
    max_loops: int = Field(default=2, ge=0, le=5)


class ProjectSettings(BaseModel):
    model_config = ConfigDict(extra="forbid")

    title: str = "Demo"
    resolution: tuple[int, int] = (1920, 1080)
    fps: int = Field(default=30, ge=1, le=120)
    seed: int = 42
    tts: TTSSettings = Field(default_factory=TTSSettings)
    render: RenderSettings = Field(default_factory=RenderSettings)
    edit: EditSettings = Field(default_factory=EditSettings)
    review: ReviewSettings = Field(default_factory=ReviewSettings)

    @field_validator("resolution", mode="before")
    @classmethod
    def _res(cls, v: Any) -> tuple[int, int]:
        if isinstance(v, str):
            parts = [p for p in re.split(r"[, x]+", v.strip()) if p]
            v = [int(p) for p in parts]
        if isinstance(v, (list, tuple)) and len(v) == 2:
            return (int(v[0]), int(v[1]))
        raise ValueError("resolution must be [w, h]")

    @field_validator("resolution")
    @classmethod
    def _res_even(cls, v: tuple[int, int]) -> tuple[int, int]:
        if v[0] % 2 or v[1] % 2:
            raise ValueError("resolution must be even (encoder alignment)")
        return v


class CharacterSpec(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str = Field(min_length=1)
    vrm: str
    voice: str | None = None
    default_emotion: EmotionName = "neutral"
    height_m: float = 1.6
    scale: float = Field(default=1.0, gt=0.0)
    look_at: str | None = None  # 'camera' | character id | null


class GroundSpec(BaseModel):
    model_config = ConfigDict(extra="forbid")

    size: float = 24.0
    color: str = "#3a3a44"


class AtmosphereSpec(BaseModel):
    model_config = ConfigDict(extra="forbid")

    fog: float = Field(default=0.02, ge=0.0, le=1.0)
    exposure: float = Field(default=1.0, gt=0.0, le=4.0)
    time_of_day: TimeOfDay = "evening"
    bloom: float = Field(default=0.35, ge=0.0, le=2.0)
    vignette: float = Field(default=0.3, ge=0.0, le=1.0)
    grain: float = Field(default=0.05, ge=0.0, le=0.5)
    dof: bool = False
    rim_light: bool = True


class PropSpec(BaseModel):
    model_config = ConfigDict(extra="forbid")

    asset: str
    position: Vec3 = (0.0, 0.0, 0.0)
    rotation_y_deg: float = 0.0
    scale: Vec3 = (1.0, 1.0, 1.0)

    @field_validator("position", "scale", mode="before")
    @classmethod
    def _v(cls, v: Any) -> Vec3:
        return _parse_vec3(v)


class SceneSpec(BaseModel):
    model_config = ConfigDict(extra="forbid")

    environment: EnvironmentKind = "studio"
    hdri: str | None = None
    props: list[PropSpec] = Field(default_factory=list)
    ground: GroundSpec = Field(default_factory=GroundSpec)
    atmosphere: AtmosphereSpec = Field(default_factory=AtmosphereSpec)
    music: str | None = None  # audio file, looped and ducked under dialogue


def _norm_text(s: str) -> str:
    return re.sub(r"\s+", " ", s).strip()


class Beat(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str = Field(min_length=1)
    shot: ShotKind = "medium"
    camera: dict[str, Any] = Field(default_factory=dict)
    character: str | None = None
    action: str | None = None
    target: Vec3 | None = None

    @field_validator("target", mode="before")
    @classmethod
    def _t(cls, v: Any) -> Vec3 | None:
        return None if v is None else _parse_vec3(v)

    emotion: EmotionName | None = None
    gesture: GestureName | None = None
    line: str | None = None
    sfx: list[SfxName] = Field(default_factory=list)
    duration: float | str = "auto"

    @field_validator("line")
    @classmethod
    def _line(cls, v: str | None) -> str | None:
        return None if v is None else _norm_text(v)

    @field_validator("camera", mode="before")
    @classmethod
    def _cam(cls, v: Any) -> dict[str, Any]:
        if v is None:
            return {}
        if not isinstance(v, dict):
            raise ValueError("camera must be a mapping")
        out = dict(v)
        for key in ("from", "to"):
            if key in out and out[key] is not None:
                out[key] = _parse_vec3(out[key])
        return out

    @field_validator("duration")
    @classmethod
    def _dur(cls, v: float | str) -> float | str:
        if isinstance(v, str):
            if v != "auto":
                try:
                    return float(v)
                except ValueError as e:
                    raise ValueError('duration must be a number or "auto"') from e
        else:
            v = float(v)
            if not (0.2 <= v <= 60.0):
                raise ValueError("duration must be within [0.2, 60] seconds")
        return v


class Screenplay(BaseModel):
    model_config = ConfigDict(extra="forbid")

    project: ProjectSettings = Field(default_factory=ProjectSettings)
    characters: list[CharacterSpec] = Field(default_factory=list)
    scene: SceneSpec = Field(default_factory=SceneSpec)
    beats: list[Beat] = Field(default_factory=list)

    @model_validator(mode="after")
    def _validate(self) -> "Screenplay":
        if not self.beats:
            raise ValueError("screenplay needs at least one beat")
        ids = [b.id for b in self.beats]
        if len(ids) != len(set(ids)):
            dupes = sorted({i for i in ids if ids.count(i) > 1})
            raise ValueError(f"duplicate beat ids: {dupes}")
        char_ids = {c.id for c in self.characters}
        for b in self.beats:
            if b.character and b.character not in char_ids:
                raise ValueError(
                    f"beat {b.id}: unknown character {b.character!r} "
                    f"(defined: {sorted(char_ids)})"
                )
        return self


# ---------------------------------------------------------------- plan models


class WordTiming(BaseModel):
    word: str
    start: float
    end: float
    viseme: str | None = None


class GestureClip(BaseModel):
    """A gesture overlay instance resolved to absolute shot time."""

    name: GestureName
    start: float
    end: float
    hand: Literal["right", "left", "both"] = "right"


class CharacterTrack(BaseModel):
    character_id: str
    path: list[Vec3] = Field(default_factory=list)  # locomotion waypoints
    # Where the character stands when it does not walk. Without this the
    # renderer would place it at the world origin while the camera frames the
    # beat target, leaving the subject off-screen or too far away.
    position: Vec3 | None = None
    emotions: list[tuple[float, float, EmotionName]] = Field(default_factory=list)
    gestures: list[GestureClip] = Field(default_factory=list)
    line: str | None = None
    audio: dict[str, Any] | None = None
    words: list[WordTiming] = Field(default_factory=list)
    blink_seed: int = 0
    vrm: str | None = None
    look_at: str | None = None


class CameraPlan(BaseModel):
    preset: ShotKind
    move: CameraMove = "static"
    from_pos: Vec3 | None = None
    to_pos: Vec3 | None = None
    look_at: Vec3 | None = None
    orbit_deg: float = 30.0
    fov: float | None = None


class SfxClip(BaseModel):
    name: SfxName
    start: float
    end: float
    gain_db: float = 0.0


class ShotPlan(BaseModel):
    """Fully derived, self-contained unit handed to the renderer."""

    id: str
    index: int
    beat_id: str
    start: float              # absolute timeline seconds
    duration: float
    transition_in: TransitionKind = "cut"
    transition_duration: float = 0.4
    camera: CameraPlan
    environment: EnvironmentKind
    hdri: str | None = None
    props: list[PropSpec] = Field(default_factory=list)
    ground: GroundSpec = Field(default_factory=GroundSpec)
    atmosphere: AtmosphereSpec = Field(default_factory=AtmosphereSpec)
    tracks: list[CharacterTrack] = Field(default_factory=list)
    sfx: list[SfxClip] = Field(default_factory=list)
    title: str | None = None
    caption: str | None = None
    seed: int = 0

    @property
    def end(self) -> float:
        return self.start + self.duration


class PlanMeta(BaseModel):
    """Timeline-level data the renderer/editor needs besides shots."""

    project: ProjectSettings
    scene: SceneSpec
    music: str | None = None
    captions: list[dict[str, Any]] = Field(default_factory=list)
    total_duration: float = 0.0
    created_by: str = "vrm-video/planner"


class Plan(BaseModel):
    meta: PlanMeta
    shots: list[ShotPlan]
    assets: dict[str, str] = Field(default_factory=dict)  # vrm/path -> abs path


class QAFinding(BaseModel):
    code: str
    severity: Literal["error", "warning", "info"]
    message: str
    shot_id: str | None = None
    fixable: bool = True


class QAReport(BaseModel):
    findings: list[QAFinding] = Field(default_factory=list)
    checks_run: list[str] = Field(default_factory=list)
    loops: int = 0

    @property
    def errors(self) -> list[QAFinding]:
        return [f for f in self.findings if f.severity == "error"]

    @property
    def warnings(self) -> list[QAFinding]:
        return [f for f in self.findings if f.severity == "warning"]

    @property
    def ok(self) -> bool:
        return not self.errors


def clamp(v: float, lo: float, hi: float) -> float:
    return max(lo, min(hi, v))


def dist(a: Vec3, b: Vec3) -> float:
    return math.dist(a, b)
