"""Planner: screenplay -> TTS -> timed shot plan.

Order matters: durations depend on synthesized audio, so the planner runs the
TTS router first for every spoken beat, refines word timings against the audio
energy envelope, then lays out the timeline (walk time, gesture windows,
transitions) and emits a fully self-contained `Plan` (JSON-serializable).
"""
from __future__ import annotations

import math
from pathlib import Path

import yaml

from .assets import resolve_all
from .audio import align as align_mod
from .motion import emotion as emotion_mod
from .motion import gestures as gestures_mod
from .motion import locomotion as loco_mod
from .render import scene_env
from .schema import (
    Beat, CameraPlan, CharacterTrack, GestureClip, Plan, PlanMeta, SfxClip,
    Screenplay, ShotPlan, Vec3, WordTiming, clamp,
)

SFX_GAIN_DB = {
    "footsteps": -9.0, "whoosh": -8.0, "click": -10.0, "chime": -12.0,
    "thud": -8.0, "riser": -14.0, "birdsong": -14.0, "wind": -18.0,
}
SFX_LEAD = {  # seconds before the beat's action/line the cue starts
    "footsteps": 0.0, "whoosh": 0.15, "click": 0.0, "chime": 0.1,
    "thud": 0.0, "riser": 0.5, "birdsong": 0.0, "wind": 0.0,
}
LINE_LEAD_NO_ACTION = 0.15   # silence before first word inside a static shot
LINE_LEAD_ACTION = 0.35      # line starts after walk begins
TAIL = 0.55                  # audio tail padding (gesture settle, breath)
MIN_SHOT = {"wide": 2.0, "medium": 1.8, "close_up": 1.6,
            "extreme_close_up": 1.2, "over_shoulder": 1.8, "two_shot": 2.2}

CAMERA_PRESETS: dict[str, dict] = {
    # distance to subject head, height, lateral offset, fov
    "wide":             {"dist": 4.2, "height": 1.75, "lateral": 0.0, "fov": 55},
    "medium":           {"dist": 2.0, "height": 1.45, "lateral": 0.30, "fov": 45},
    "close_up":         {"dist": 1.4, "height": 1.42, "lateral": 0.22, "fov": 38},
    "extreme_close_up": {"dist": 0.95, "height": 1.45, "lateral": 0.10, "fov": 32},
    "over_shoulder":    {"dist": 1.6, "height": 1.5, "lateral": 0.75, "fov": 42},
    "two_shot":         {"dist": 3.4, "height": 1.6, "lateral": 0.0, "fov": 50},
}


def load_screenplay(path: Path) -> Screenplay:
    data = yaml.safe_load(Path(path).read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise ValueError(f"{path}: expected a YAML mapping at top level")
    return Screenplay.model_validate(data)


def _camera_plan(beat: Beat, subject: Vec3, char_scale: float) -> CameraPlan:
    cam = dict(beat.camera or {})
    preset = CAMERA_PRESETS[beat.shot]
    head: Vec3 = (subject[0], subject[1] + 1.45 * char_scale, subject[2])
    if "from" in cam or "to" in cam or "look_at" in cam:
        return CameraPlan(
            preset=beat.shot,
            move=cam.get("move", "static"),
            from_pos=cam.get("from"),
            to_pos=cam.get("to"),
            look_at=cam.get("look_at", head),
            orbit_deg=float(cam.get("orbit_deg", 30.0)),
            fov=float(cam["fov"]) if cam.get("fov") is not None else preset["fov"],
        )
    # derive a framing from the preset around the subject, camera in front (+Z)
    lat, d, h = preset["lateral"], preset["dist"], preset["height"]
    base: Vec3 = (subject[0] + lat, h, subject[2] + d)
    move = cam.get("move", "static")
    if move == "dolly_in":
        to: Vec3 = (subject[0] + lat * 0.5, h - 0.1, subject[2] + d * 0.6)
    elif move == "dolly_out":
        to = (subject[0] + lat * 1.4, h + 0.15, subject[2] + d * 1.4)
    elif move == "pan":
        to = (subject[0] + lat + 1.0, h, subject[2] + d)
    elif move == "tilt":
        to = (subject[0] + lat, h + 0.6, subject[2] + d)
    elif move == "orbit":
        # The renderer orbits around the subject at a constant radius, so the
        # end point must sit on that circle; derive it from the arc angle.
        deg = float(cam.get("orbit_deg", 30.0))
        rad = math.radians(deg)
        r = math.hypot(base[0] - subject[0], base[2] - subject[2])
        a0 = math.atan2(base[0] - subject[0], base[2] - subject[2])
        a1 = a0 + rad
        to = (subject[0] + math.sin(a1) * r, h, subject[2] + math.cos(a1) * r)
    else:
        to = base
    return CameraPlan(preset=beat.shot, move=move, from_pos=base, to_pos=to,
                      look_at=head, orbit_deg=float(cam.get("orbit_deg", 30.0)),
                      fov=preset["fov"])


def _shot_target(sp: Screenplay, beat: Beat, prev_pos: dict[str, Vec3]) -> Vec3:
    """Where the character ends the beat: explicit target, else previous
    position, else a default slot."""
    if beat.target is not None:
        return beat.target
    if beat.character and beat.character in prev_pos:
        return prev_pos[beat.character]
    if beat.character:
        return loco_mod.default_character_position(sp, 0)
    return (0.0, 0.0, 0.0)


def plan_screenplay(sp: Screenplay, root: Path, workdir: Path,
                    progress=None) -> Plan:
    """Build the full plan. `progress(callable(label))` optional."""
    root = Path(root)
    workdir = Path(workdir)
    (workdir / "audio").mkdir(parents=True, exist_ok=True)
    # Scene generation is already expressed as data by the agent. Compile and
    # validate every per-beat edit before doing expensive/network TTS work.
    compiled_scenes = [
        scene_env.compile_scene(sp.scene, beat.scene, root) for beat in sp.beats
    ]
    assets = resolve_all(sp, root)

    from .tts.router import TTSRouter

    router = TTSRouter(sp.project.tts, workdir / "tts",
                       cache_dir=root / sp.project.tts.cache_dir)
    chars = {c.id: c for c in sp.characters}
    log = progress or (lambda label: None)

    # pass 1: voice every spoken beat
    voice: dict[str, dict] = {}
    for beat in sp.beats:
        if not beat.line or not beat.character:
            continue
        ch = chars.get(beat.character)
        if ch is None:
            raise ValueError(f"beat {beat.id}: unknown character {beat.character}")
        voice_id = ch.voice or sp.project.tts.default_voice
        emotion = beat.emotion or ch.default_emotion
        log(f"tts {beat.id} ({voice_id}, {emotion})")
        res = router.synthesize(beat.line, voice_id, emotion, sp.project.tts.rate)
        # refine word timings against real audio energy
        try:
            samples, sr = align_mod.load_audio(res.wav)
            words = align_mod.refine_words(samples, sr, res.words)
        except Exception:
            words = res.words
        voice[beat.id] = {
            "wav": str(res.wav), "duration": res.duration, "words": words,
            "engine": res.engine, "voice": voice_id, "emotion": emotion,
            "sample_rate": res.sample_rate,
        }

    # pass 2: lay out shots on the timeline
    shots: list[ShotPlan] = []
    prev_pos: dict[str, Vec3] = {}
    cursor = 0.0
    edit = sp.project.edit
    for i, beat in enumerate(sp.beats):
        log(f"plan shot {beat.id}")
        compiled_scene = compiled_scenes[i]
        char = chars.get(beat.character) if beat.character else None
        scale = char.scale if char else 1.0
        start_pos = prev_pos.get(beat.character, (0.0, 0.0, 0.0)) if char else (0.0, 0.0, 0.0)
        tgt = _shot_target(sp, beat, prev_pos)
        emotion = beat.emotion or (char.default_emotion if char else "neutral")
        gesture = beat.gesture or (emotion_mod.suggest_gesture(emotion) if beat.line else None)

        # ---- duration assembly
        parts: list[str] = []
        dur_line = 0.0
        audio_offset = 0.0
        v = voice.get(beat.id)
        if v:
            audio_offset = LINE_LEAD_ACTION if beat.action else LINE_LEAD_NO_ACTION
            dur_line = audio_offset + v["duration"] + TAIL
            parts.append(f"line {v['duration']:.2f}s")
        path: list[Vec3] = []
        if beat.action in ("walk_to", "walk", "move_to") and beat.character:
            path = loco_mod.build_path(start_pos, tgt)
            wd = loco_mod.walk_duration(path)
            walk_end = wd + 0.25
            dur_walk = walk_end + (TAIL * 0.5)
            if dur_walk > (dur_line or 0):
                parts.append(f"walk {wd:.2f}s")
            dur_line = max(dur_line, dur_walk)
        dur_gesture = 0.0
        if gesture:
            accents: list[float] = []
            if v:
                accents = [t + audio_offset for t in align_mod.gesture_beats(
                    v["words"], beat.line or "", gesture)]
            clip_win = gestures_mod.resolve_clip_times(gesture, accents)
            if clip_win:
                dur_gesture = clip_win[1] - clip_win[0]
                dur_line = max(dur_line, clip_win[1] + 0.15)
        duration = 0.0
        if not isinstance(beat.duration, str):
            duration = float(beat.duration)
        if duration <= 0:
            duration = max(dur_line, MIN_SHOT[beat.shot], dur_gesture + 0.4)
        else:
            # never truncate an audio line with an explicit short duration
            duration = max(duration, dur_line)
        duration = round(clamp(duration, 0.2, 60.0), 3)

        # ---- tracks
        tracks: list[CharacterTrack] = []
        if char:
            track = CharacterTrack(character_id=char.id, vrm=assets.get(f"vrm:{char.id}"),
                                    look_at=char.look_at,
                                    blink_seed=abs(hash(char.id)) % 100000)
            if path:
                track.path = path
            else:
                # Static shots: the character stands at the beat target.
                track.position = tuple(tgt)
            track.emotions = [(0.0, duration, emotion)]
            track.line = beat.line
            if v:
                track.audio = {
                    "wav": v["wav"], "duration": v["duration"],
                    "offset": round(audio_offset, 3), "engine": v["engine"],
                    "voice": v["voice"], "sample_rate": v["sample_rate"],
                }
                track.words = [
                    WordTiming(word=w["word"],
                               start=round(float(w["start"]) + audio_offset, 3),
                               end=round(float(w["end"]) + audio_offset, 3))
                    for w in v["words"]
                ]
            if gesture:
                if not accents and v:
                    accents = [t + audio_offset for t in align_mod.gesture_beats(
                        v["words"], beat.line or "", gesture)]
                win = gestures_mod.resolve_clip_times(gesture, accents, duration)
                if win:
                    track.gestures.append(GestureClip(
                        name=gesture, start=round(win[0], 3), end=round(win[1], 3),
                        hand="both" if gesture in ("clap", "open_palms", "shrug") else "right"))
            tracks.append(track)

        # ---- sfx
        sfx: list[SfxClip] = []
        for name in beat.sfx:
            start = SFX_LEAD.get(name, 0.0)
            if name == "footsteps" and path:
                pass  # begins with the walk
            elif name == "footsteps":
                start = audio_offset
            elif v and name not in ("wind", "birdsong"):
                start = audio_offset + 0.05
            sfx.append(SfxClip(name=name, start=round(start, 3),
                               end=round(min(duration, start + 1.6), 3),
                               gain_db=SFX_GAIN_DB.get(name, -10.0)))

        # ---- transitions
        transition_in = "cut"
        if i > 0 and edit.transition == "crossfade":
            transition_in = "crossfade"
        overlap = edit.transition_duration if transition_in == "crossfade" else 0.0
        start = max(0.0, cursor - overlap)

        shots.append(ShotPlan(
            id=f"s{i + 1:03d}_{beat.id}", index=i, beat_id=beat.id,
            start=round(start, 3), duration=duration,
            transition_in=transition_in,  # type: ignore[arg-type]
            transition_duration=edit.transition_duration,
            camera=_camera_plan(beat, tgt, scale),
            scene_context=compiled_scene.context,
            scene_graph=compiled_scene.graph,
            visual_intent=beat.visual_intent,
            environment=sp.scene.environment, hdri=assets.get("hdri") or sp.scene.hdri,
            props=[p.model_copy(deep=True) for p in sp.scene.props],
            ground=compiled_scene.ground,
            atmosphere=compiled_scene.atmosphere, tracks=tracks, sfx=sfx,
            title=edit.title if i == 0 and edit.title else None,
            caption=(beat.line if edit.caption_mode == "burned" and beat.line else None),
            seed=sp.project.seed + i,
        ))
        if beat.character:
            prev_pos[beat.character] = tgt
        cursor = start + duration

    total = shots[-1].end if shots else 0.0
    captions = []
    for s in shots:
        for t in s.tracks:
            if t.line and t.audio:
                a = t.audio["offset"]
                captions.append({"shot_id": s.id, "start": round(s.start + a, 3),
                                 "end": round(s.start + a + t.audio["duration"], 3),
                                 "text": t.line})
    meta = PlanMeta(project=sp.project, scene=sp.scene, music=assets.get("music"),
                    captions=captions, total_duration=round(total, 3))
    return Plan(meta=meta, shots=shots, assets=assets)


def plan_to_dicts(plan: Plan) -> dict:
    """JSON-safe structure for the Node renderer (tuples -> lists)."""
    return plan.model_dump(mode="json")
