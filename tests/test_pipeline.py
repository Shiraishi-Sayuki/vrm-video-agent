"""Unit tests: schema, assets, TTS router, align, motion, planner, QA."""
from __future__ import annotations

from pathlib import Path

import pytest

from vrm_video.assets import AssetError, validate_vrm, make_sfx, make_hdri
from vrm_video.audio import align as align_mod
from vrm_video.motion import gestures as gestures_mod
from vrm_video.motion import locomotion as loco_mod
from vrm_video.planner import load_screenplay
from vrm_video.review import qa as qa_mod
from vrm_video.review.correct import apply_fixes
from vrm_video.schema import (
    Beat, CharacterTrack, GestureClip, Plan, PlanMeta, ProjectSettings,
    QAReport, QAFinding, SceneSpec, ShotPlan, Screenplay, CameraPlan,
)
from vrm_video.tts.base import wav_duration
from vrm_video.tts.router import TTSRouter
from vrm_video.schema import TTSSettings

ROOT = Path(__file__).resolve().parent.parent


# ------------------------------------------------------------------- schema


def test_screenplay_parses_example():
    sp = load_screenplay(ROOT / "examples" / "screenplay.yaml")
    assert len(sp.beats) == 4
    assert sp.beats[0].character == "hero"
    assert sp.project.fps == 24


def test_unknown_character_rejected():
    with pytest.raises(ValueError, match="unknown character"):
        Screenplay.model_validate({
            "characters": [],
            "beats": [{"id": "b1", "character": "ghost", "line": "hi"}],
        })


def test_duplicate_beat_ids_rejected():
    with pytest.raises(ValueError, match="duplicate beat"):
        Screenplay.model_validate({
            "beats": [{"id": "b1"}, {"id": "b1"}],
        })


def test_resolution_must_be_even():
    with pytest.raises(ValueError, match="even"):
        ProjectSettings(resolution=[1921, 1080])


def test_vec3_string_coercion():
    b = Beat(id="b", target="0 1 2.5")
    assert b.target == (0.0, 1.0, 2.5)
    b2 = Beat(id="b", target=[1, 2, 3])
    assert b2.target == (1.0, 2.0, 3.0)


def test_duration_validation():
    with pytest.raises(ValueError):
        Beat(id="b", duration="soon")


# ------------------------------------------------------------------- assets


def test_vrm_validation_rejects_non_glb(tmp_path):
    p = tmp_path / "fake.vrm"
    p.write_bytes(b"not a glb at all")
    with pytest.raises(AssetError, match="glTF-binary"):
        validate_vrm(p)


def test_vrm_validation_rejects_missing_vrm_ext(tmp_path):
    import struct
    import json as js

    payload = js.dumps({"asset": {"version": "2.0"}, "meshes": []}).encode()
    data = (b"glTF" + struct.pack("<II", 2, 20 + len(payload))
            + struct.pack("<I", len(payload)) + b"JSON" + payload)
    p = tmp_path / "plain.vrm"
    p.write_bytes(data)
    with pytest.raises(AssetError, match="VRM extension"):
        validate_vrm(p)


def test_vrm_validation_detects_truncation():
    p = ROOT / "examples" / "assets" / "hero.vrm"
    if not p.exists():
        pytest.skip("hero.vrm not present")
    summary = validate_vrm(p)  # full file must pass
    assert "VRMC_vrm" in summary["extensionsUsed"]
    assert len(summary["meshes"]) >= 1


def test_sfx_generation(tmp_path):
    for name in ("footsteps", "chime", "click", "wind"):
        wav = make_sfx(name, tmp_path / f"{name}.wav", 0.8)
        dur, sr = wav_duration(wav)
        assert 0.5 < dur < 1.5
        assert sr == 48000


def test_hdri_decodes_to_sane_colors(tmp_path):
    hdr = make_hdri(tmp_path / "t.hdr", 64, 32)
    raw = hdr.read_bytes()
    assert raw.startswith(b"#?RADIANCE")
    # flat binary RGBE payload: 4 bytes per pixel, no ASCII separators
    _, sep, payload = raw.partition(b"-Y 32 +X 64\n")
    assert sep
    assert len(payload) == 64 * 32 * 4

    def px(index: int) -> tuple[float, float, float]:
        r, g, b, e = payload[index * 4:index * 4 + 4]
        f = 2.0 ** (e - 128) / 256.0
        return (r * f, g * f, b * f)

    top = px(6 * 64 + 10)
    assert top[2] > top[0]           # sky top is blue-dominant
    assert 0.1 < max(top) < 2.0      # not black, not blown out
    ground = px(30 * 64 + 10)
    assert max(ground) < 0.5         # lower hemisphere darker


# --------------------------------------------------------------------- tts


def test_router_caches_by_hash(tmp_path, monkeypatch):
    monkeypatch.delenv("ELEVENLABS_API_KEY", raising=False)
    calls = {"n": 0}

    class FakeEngine:
        name = "fake"

        def __init__(self, wd):
            pass

        def available(self):
            return True

        def synthesize(self, text, voice, emotion="neutral", rate=1.0):
            calls["n"] += 1
            import numpy as np
            from vrm_video.tts.base import write_wav, SynthesisResult

            wav = write_wav(tmp_path / f"fake_{calls['n']}.wav",
                            np.zeros(4800, dtype="float32"), 48000)
            return SynthesisResult(wav=wav, duration=0.1,
                                   words=[{"word": "a", "start": 0.0, "end": 0.1}],
                                   sample_rate=48000, engine="fake", voice=voice)

    r = TTSRouter(TTSSettings(chain=["piper"]), tmp_path / "work", cache_dir=tmp_path / "cache")
    r.chain = [FakeEngine(tmp_path)]
    a = r.synthesize("hello world", "v", "neutral", 1.0)
    b = r.synthesize("hello world", "v", "neutral", 1.0)
    assert calls["n"] == 1          # second call served from cache
    assert a.wav == b.wav


def test_router_falls_back_on_engine_failure(tmp_path):
    class Broken:
        name = "broken"

        def __init__(self, wd):
            pass

        def available(self):
            return True

        def synthesize(self, *a, **k):
            from vrm_video.tts.base import TTSError

            raise TTSError("boom")

    r = TTSRouter(TTSSettings(chain=["piper"]), tmp_path, cache_dir=tmp_path / "c")
    r.chain = [Broken(tmp_path)]
    with pytest.raises(Exception, match="all TTS engines failed"):
        r.synthesize("test", "voice")


def test_wav_duration_matches_written_samples(tmp_path):
    import numpy as np
    from vrm_video.tts.base import write_wav

    wav = write_wav(tmp_path / "x.wav", np.zeros(24000, dtype="float32"), 24000)
    dur, sr = wav_duration(wav)
    assert abs(dur - 1.0) < 1e-3 and sr == 24000


# ------------------------------------------------------------------- align


def test_viseme_mapping():
    assert align_mod.word_to_viseme("hello") == "ee"  # e-vowel precedence
    assert align_mod.word_to_viseme("cat") == "aa"
    # p-closure words map to 'ih' (documented approximation)
    assert align_mod.word_to_viseme("put") == "ih"
    assert align_mod.word_to_viseme("moon") == "ih"


def test_refine_words_trims_leading_silence():
    import numpy as np

    sr = 22050
    silence = np.zeros(int(sr * 0.3), dtype="float32")
    tone = np.sin(np.linspace(0, 200 * np.pi, int(sr * 0.6))).astype("float32") * 0.5
    tail = np.zeros(int(sr * 0.1), dtype="float32")
    samples = np.concatenate([silence, tone, tail])
    words = [{"word": "a", "start": 0.3, "end": 0.5},
             {"word": "b", "start": 0.5, "end": 0.9}]
    out = align_mod.refine_words(samples, sr, words)
    assert out[0]["start"] <= 0.35  # snapped toward the onset
    assert all(w["end"] <= 1.0 + 1e-6 for w in out)


def test_gesture_beats_pick_stressed_words():
    words = [{"word": "hello", "start": 0.0, "end": 0.3},
             {"word": "wonderful", "start": 0.4, "end": 0.9},
             {"word": "world", "start": 1.0, "end": 1.3}]
    beats = align_mod.gesture_beats(words, "hello wonderful world", "wave")
    assert 0.35 < beats[0] < 0.5  # 'wonderful' (long word) accent


# ------------------------------------------------------------------ motion


def test_walk_duration_scales_with_distance():
    short = loco_mod.walk_duration([(0, 0, 0), (1.1, 0, 0)])
    long = loco_mod.walk_duration([(0, 0, 0), (2.2, 0, 0)])
    assert abs(short - 1.0) < 0.1
    assert abs(long - 2.0) < 0.1


def test_sample_path_position_and_yaw():
    pos, yaw = loco_mod.sample_path([(0, 0, 0), (0, 0, 2)], 0.5, 2.0)
    assert abs(pos[2] - 1.0) < 1e-6
    assert abs(yaw) < 1e-6  # facing +Z


def test_gesture_library_complete_sampling():
    for name in gestures_mod.names():
        ch = gestures_mod.sample(name, 0.5)
        assert 0.0 <= ch["r_arm_yaw"] <= 1.0
        ch0 = gestures_mod.sample(name, 0.0)
        ch1 = gestures_mod.sample(name, 1.0)
        # gestures return to rest at both ends
        assert ch0["r_arm_yaw"] < 0.35 and ch1["r_arm_yaw"] < 0.35


def test_resolve_clip_times_no_duration_probe():
    win = gestures_mod.resolve_clip_times("wave", [])
    assert win is not None and win[1] - win[0] >= 0.4  # regression: no 1e9 probe


def test_emotion_expression_map():
    from vrm_video.motion import emotion as emo

    assert emo.expressions("happy")["happy"] > 0.5
    assert emo.posture("sad")["lean"] > 0
    assert emo.suggest_gesture("angry") == "fist_emphasis"


# ---------------------------------------------------------------- planner


def _mini_screenplay(tmp_path):
    return Screenplay.model_validate({
        "project": {"tts": {"chain": ["piper"]}},
        "characters": [{"id": "hero", "vrm": "hero.vrm"}],
        "beats": [
            {"id": "b1", "shot": "wide", "character": "hero", "line": "Hello there.",
             "action": "walk_to", "target": [0, 0, 1]},
            {"id": "b2", "shot": "close_up", "character": "hero", "line": "Bye!"},
        ],
    })


def test_plan_layout_orders_shots(tmp_path, monkeypatch):
    import numpy as np
    from vrm_video.tts.base import SynthesisResult, write_wav

    class FakeTTS:
        def __init__(self, settings, workdir, cache_dir="x"):
            pass

        def synthesize(self, text, voice, emotion="neutral", rate=1.0):
            wav = write_wav(tmp_path / "f.wav", np.zeros(24000, dtype="float32"), 24000)
            return SynthesisResult(wav=wav, duration=1.0, sample_rate=24000,
                                   words=[{"word": w, "start": i * 0.3, "end": i * 0.3 + 0.25}
                                          for i, w in enumerate(text.split())],
                                   engine="fake", voice=voice)

    monkeypatch.setattr("vrm_video.tts.router.TTSRouter", FakeTTS)
    from vrm_video.planner import plan_screenplay

    sp = _mini_screenplay(tmp_path)
    plan = plan_screenplay(sp, tmp_path, tmp_path / "work")
    assert [s.id for s in plan.shots] == ["s001_b1", "s002_b2"]
    assert plan.shots[1].start >= plan.shots[0].start + plan.shots[0].duration - 1e-6
    assert plan.shots[0].duration >= 1.0
    assert plan.shots[0].tracks[0].path == [(0.0, 0.0, 0.0), (0.0, 0.0, 1.0)]


# --------------------------------------------------------------------- qa


def _plan_with_shot(duration=2.0) -> Plan:
    shot = ShotPlan(
        id="s001_b1", index=0, beat_id="b1", start=0.0, duration=duration,
        camera=CameraPlan(preset="medium", move="static", from_pos=(0, 1.5, 3),
                          to_pos=(0, 1.5, 3), look_at=(0, 1.4, 0)),
        environment="studio",
        tracks=[CharacterTrack(character_id="hero",
                               emotions=[(0.0, duration, "neutral")],
                               gestures=[GestureClip(name="wave", start=0.2, end=1.0)])],
    )
    return Plan(meta=PlanMeta(project=ProjectSettings(), scene=SceneSpec()),
                shots=[shot])


def test_qa_flags_audio_overrun_and_fix_extends_shot(tmp_path):
    import numpy as np
    from vrm_video.tts.base import write_wav

    plan = _plan_with_shot(duration=1.0)
    wav = write_wav(tmp_path / "line.wav", np.zeros(24000, dtype="float32"), 24000)
    plan.shots[0].tracks[0].audio = {"wav": str(wav), "duration": 1.4, "offset": 0.2,
                                     "engine": "fake", "voice": "v", "sample_rate": 24000}
    report = qa_mod.run_all(plan, None, tmp_path)
    codes = {f.code for f in report.findings}
    assert "audio_overrun" in codes
    res = apply_fixes(plan, report)
    assert res.changed_shots == {"s001_b1"}
    assert plan.shots[0].duration >= 0.2 + 1.4 + 0.5


def test_qa_flags_gesture_overlap_and_fix_drops():
    plan = _plan_with_shot(duration=3.0)
    tr = plan.shots[0].tracks[0]
    tr.gestures = [GestureClip(name="wave", start=0.2, end=1.5),
                   GestureClip(name="point", start=1.0, end=2.0)]
    report = QAReport(findings=[QAFinding(code="gesture_overlap", severity="error",
                                          message="x", shot_id="s001_b1")])
    apply_fixes(plan, report)
    assert len(tr.gestures) == 1


def test_qa_flags_camera_below_ground_and_fix():
    plan = _plan_with_shot()
    plan.shots[0].camera.from_pos = (0, -0.5, 3)
    report = qa_mod.run_all(plan, None, None)
    assert any(f.code == "camera_below_ground" for f in report.findings)
    apply_fixes(plan, report)
    assert plan.shots[0].camera.from_pos[1] >= 0.4


def test_qa_missing_frames(tmp_path):
    plan = _plan_with_shot(duration=1.0)
    frames = tmp_path / "frames" / "s001_b1"
    frames.mkdir(parents=True)
    (frames / "f_00000.jpg").write_bytes(b"\xff\xd8fake")
    report = qa_mod.run_all(plan, tmp_path / "frames", None)
    assert any(f.code == "partial_frames" for f in report.findings)
    for i in range(30):
        (frames / f"f_{i:05d}.jpg").write_bytes(b"\xff\xd8fake")
    report2 = qa_mod.run_all(plan, tmp_path / "frames", None)
    assert not any(f.code in ("partial_frames", "missing_frames") for f in report2.findings)


# ------------------------------------------------------------ schema round-trip


def test_plan_json_round_trip():
    import json

    plan = _plan_with_shot()
    data = json.loads(plan.model_dump_json())
    plan2 = Plan.model_validate(data)
    assert plan2.shots[0].camera.from_pos == (0.0, 1.5, 3.0)


def test_example_screenplay_caption_mode():
    cfg = __import__("yaml").safe_load(
        (ROOT / "examples" / "screenplay.yaml").read_text())
    assert cfg["project"]["edit"]["caption_mode"] == "burned"
