"""Deterministic QA over the plan + rendered artifacts.

Checks (all cheap, no GPU):
- coverage: every rendered shot has >=90% of expected frames
- audio: each spoken shot has a dialogue WAV with speech energy; line fits
  inside the shot; no clipping
- motion: gestures fit inside the shot; no overlapping gesture clips
- camera: from/to present for moves that need them; look_at not below ground
- loudness: final mix within +-3 LU of target
- scene: hdri/props referenced by shots exist
Findings carry `fixable` + enough context for review/correct.py to patch.
"""
from __future__ import annotations

from pathlib import Path

import numpy as np

from ..audio.mix import has_speech
from ..schema import Plan, QAFinding, QAReport


def check_frames(plan: Plan, frames_dir: Path) -> list[QAFinding]:
    out: list[QAFinding] = []
    fps = plan.meta.project.fps
    for shot in plan.shots:
        expected = max(1, round(shot.duration * fps))
        d = frames_dir / shot.id
        n = len(sorted(d.glob("f_*.jpg")))
        if n == 0:
            out.append(QAFinding(code="missing_frames", severity="error",
                                 message=f"shot {shot.id}: no frames rendered",
                                 shot_id=shot.id))
        elif n < expected * 0.9:
            out.append(QAFinding(code="partial_frames", severity="error",
                                 message=f"shot {shot.id}: {n}/{expected} frames "
                                         f"({n / expected:.0%})",
                                 shot_id=shot.id))
    return out


def check_audio(plan: Plan, audio_dir: Path) -> list[QAFinding]:
    out: list[QAFinding] = []
    for shot in plan.shots:
        for track in shot.tracks:
            if not track.audio:
                continue
            wav = Path(track.audio["wav"])
            if not wav.exists():
                out.append(QAFinding(code="missing_audio", severity="error",
                                     message=f"shot {shot.id}: dialogue wav missing ({wav})",
                                     shot_id=shot.id))
                continue
            try:
                from ..tts.base import read_wav

                samples, sr = read_wav(wav)
            except Exception as e:
                out.append(QAFinding(code="audio_decode", severity="error",
                                     message=f"shot {shot.id}: cannot decode {wav}: {e}",
                                     shot_id=shot.id))
                continue
            end = track.audio["offset"] + track.audio["duration"]
            if end > shot.duration + 0.05:
                out.append(QAFinding(code="audio_overrun", severity="error",
                                     message=f"shot {shot.id}: line ends {end:.2f}s but shot "
                                             f"is {shot.duration:.2f}s",
                                     shot_id=shot.id,
                                     fixable=True))
            if not has_speech(samples, sr):
                out.append(QAFinding(code="silent_audio", severity="error",
                                     message=f"shot {shot.id}: no speech energy in {wav.name}",
                                     shot_id=shot.id))
            peak = float(np.max(np.abs(samples))) if len(samples) else 0.0
            if peak > 0.995:
                out.append(QAFinding(code="clipping", severity="warning",
                                     message=f"shot {shot.id}: dialogue clips (peak {peak:.3f})",
                                     shot_id=shot.id))
    return out


def check_motion(plan: Plan) -> list[QAFinding]:
    out: list[QAFinding] = []
    for shot in plan.shots:
        for track in shot.tracks:
            for g in track.gestures:
                if g.end > shot.duration + 0.05:
                    out.append(QAFinding(code="gesture_overrun", severity="warning",
                                         message=f"shot {shot.id}: gesture {g.name} ends "
                                                 f"{g.end:.2f}s > shot {shot.duration:.2f}s",
                                         shot_id=shot.id))
                if g.end - g.start < 0.4:
                    out.append(QAFinding(code="gesture_too_short", severity="warning",
                                         message=f"shot {shot.id}: gesture {g.name} only "
                                                 f"{g.end - g.start:.2f}s",
                                         shot_id=shot.id))
            overl = sorted(track.gestures, key=lambda g: g.start)
            for a, b in zip(overl, overl[1:]):
                if b.start < a.end - 1e-3:
                    out.append(QAFinding(code="gesture_overlap", severity="error",
                                         message=f"shot {shot.id}: gestures {a.name}/{b.name} "
                                                 f"overlap on {track.character_id}",
                                         shot_id=shot.id))
            if shot.duration <= 0:
                out.append(QAFinding(code="bad_duration", severity="error",
                                     message=f"shot {shot.id}: zero duration",
                                     shot_id=shot.id))
    return out


def check_camera(plan: Plan) -> list[QAFinding]:
    out: list[QAFinding] = []
    for shot in plan.shots:
        cam = shot.camera
        if cam.move in ("dolly_in", "dolly_out", "orbit", "pan", "tilt"):
            if cam.from_pos is None or cam.to_pos is None:
                out.append(QAFinding(code="camera_incomplete", severity="error",
                                     message=f"shot {shot.id}: {cam.move} needs from/to",
                                     shot_id=shot.id))
        for label, p in (("from", cam.from_pos), ("to", cam.to_pos),
                         ("look_at", cam.look_at)):
            if p and p[1] < 0.05:
                out.append(QAFinding(code="camera_below_ground", severity="error",
                                     message=f"shot {shot.id}: camera {label} y={p[1]:.2f} "
                                             f"below ground",
                                     shot_id=shot.id))
    return out


def check_scene(plan: Plan) -> list[QAFinding]:
    out: list[QAFinding] = []
    for shot in plan.shots:
        if shot.scene_graph:
            for node in shot.scene_graph.nodes:
                if node.kind == "asset" and node.asset and not Path(node.asset).is_file():
                    out.append(QAFinding(
                        code="missing_scene_asset", severity="error",
                        message=f"shot {shot.id}: scene node {node.id!r} asset missing "
                                f"{node.asset}",
                        shot_id=shot.id, fixable=False,
                    ))
            # A generated graph replaces, rather than supplements, legacy
            # ground/HDRI/props; do not validate irrelevant fallback fields.
            continue
        if shot.hdri:
            p = Path(shot.hdri)
            if not p.exists():
                out.append(QAFinding(code="missing_hdri", severity="error",
                                     message=f"shot {shot.id}: hdri missing {p}",
                                     shot_id=shot.id))
        for prop in shot.props:
            p = Path(prop.asset)
            if not p.exists():
                out.append(QAFinding(code="missing_prop", severity="error",
                                     message=f"shot {shot.id}: prop missing {p}",
                                     shot_id=shot.id))
    return out


def check_mix(final_audio: Path | None, target: float = -16.0) -> list[QAFinding]:
    if final_audio is None or not Path(final_audio).exists():
        return []
    from ..audio.mix import measure_lufs

    lufs = measure_lufs(Path(final_audio))
    if lufs is None:
        return [QAFinding(code="loudness_unknown", severity="info",
                          message="could not measure final loudness", fixable=False)]
    if abs(lufs - target) > 3.0:
        return [QAFinding(code="loudness_off", severity="warning",
                          message=f"final mix {lufs:.1f} LUFS (target {target:.0f})",
                          fixable=False)]
    return [QAFinding(code="loudness_ok", severity="info",
                      message=f"final mix {lufs:.1f} LUFS", fixable=False)]


def run_all(plan: Plan, frames_dir: Path | None, audio_dir: Path | None,
            final_audio: Path | None = None) -> QAReport:
    checks: list[str] = []
    findings: list[QAFinding] = []
    if frames_dir is not None:
        checks.append("frames")
        findings += check_frames(plan, Path(frames_dir))
    if audio_dir is not None:
        checks.append("audio")
        findings += check_audio(plan, Path(audio_dir))
    checks += ["motion", "camera", "scene"]
    findings += check_motion(plan)
    findings += check_camera(plan)
    findings += check_scene(plan)
    if final_audio is not None:
        checks.append("loudness")
        findings += check_mix(Path(final_audio), plan.meta.project.tts.out_lufs)
    return QAReport(findings=findings, checks_run=checks)
