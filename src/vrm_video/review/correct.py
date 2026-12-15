"""Findings -> targeted fixes -> re-render only affected shots. Max 2 loops.

Fixes (deterministic, minimal):
- audio_overrun        -> extend shot duration to fit line + tail
- gesture_overrun      -> clamp gesture clip end into shot
- gesture_overlap      -> drop the later overlapping clip
- camera_incomplete    -> replace dolly/orbit with static framing
- camera_below_ground  -> lift camera y to 0.4
- missing_frames/partial_frames -> re-render listed shots only (driver handles)
Non-fixable findings (loudness, silent audio) are reported, not patched.
"""
from __future__ import annotations

from dataclasses import dataclass, field

from ..schema import Plan, QAFinding, QAReport, ShotPlan


@dataclass
class FixResult:
    changed_shots: set[str] = field(default_factory=set)
    applied: list[str] = field(default_factory=list)
    skipped: list[str] = field(default_factory=list)


def _fix_shot(shot: ShotPlan, finding: QAFinding) -> bool:
    code = finding.code
    changed = False
    if code == "audio_overrun":
        for t in shot.tracks:
            if t.audio:
                need = t.audio["offset"] + t.audio["duration"] + 0.55
                if need > shot.duration:
                    shot.duration = round(need, 3)
                    changed = True
    elif code == "gesture_overrun":
        for t in shot.tracks:
            for g in t.gestures:
                if g.end > shot.duration:
                    g.end = round(max(g.start + 0.4, shot.duration), 3)
                    changed = True
    elif code == "gesture_overlap":
        for t in shot.tracks:
            gs = sorted(t.gestures, key=lambda g: g.start)
            keep: list = []
            for g in gs:
                if keep and g.start < keep[-1].end:
                    continue
                keep.append(g)
            if len(keep) != len(t.gestures):
                t.gestures = keep
                changed = True
    elif code == "camera_incomplete":
        if shot.camera.from_pos is None:
            shot.camera.from_pos = shot.camera.to_pos or (0.0, 1.5, 4.0)
        if shot.camera.to_pos is None:
            shot.camera.to_pos = shot.camera.from_pos
        shot.camera.move = "static"
        changed = True
    elif code == "camera_below_ground":
        def lift(p):
            if p and p[1] < 0.05:
                return (p[0], 0.4, p[2])
            return p
        shot.camera.from_pos = lift(shot.camera.from_pos)
        shot.camera.to_pos = lift(shot.camera.to_pos)
        shot.camera.look_at = lift(shot.camera.look_at)
        changed = True
    elif code == "bad_duration":
        if shot.duration <= 0:
            shot.duration = 2.0
            changed = True
    return changed


def apply_fixes(plan: Plan, report: QAReport) -> FixResult:
    res = FixResult()
    for f in report.findings:
        if not f.fixable or f.shot_id is None:
            if not f.fixable:
                res.skipped.append(f"{f.code}: {f.message}")
            continue
        shot = next((s for s in plan.shots if s.id == f.shot_id), None)
        if shot is None:
            continue
        if _fix_shot(shot, f):
            res.changed_shots.add(shot.id)
            res.applied.append(f"{f.code} -> fixed on {shot.id}")
    # recompute timeline if durations changed
    if res.changed_shots:
        _relayout(plan)
    return res


def _relayout(plan: Plan) -> None:
    """Recompute shot starts after duration changes (keeps order + overlap)."""
    cursor = 0.0
    td = plan.shots[0].transition_duration if plan.shots else 0.4
    for s in plan.shots:
        overlap = td if s.transition_in == "crossfade" and s.index > 0 else 0.0
        s.start = round(max(0.0, cursor - overlap), 3)
        cursor = s.start + s.duration
    plan.meta.total_duration = round(cursor, 3)
    for c in plan.meta.captions:
        shot = next((s for s in plan.shots if s.id == c["shot_id"]), None)
        if shot:
            for t in shot.tracks:
                if t.audio and t.line == c["text"]:
                    c["start"] = round(shot.start + t.audio["offset"], 3)
                    c["end"] = round(shot.start + t.audio["offset"] + t.audio["duration"], 3)
