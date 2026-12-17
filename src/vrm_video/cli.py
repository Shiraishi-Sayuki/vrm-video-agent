"""vrm-video CLI: context | build | render | edit | review | doctor.

Pipeline (build = all): ingest -> scene graph -> plan -> voice -> align ->
render -> edit -> review -> correct (max 2 loops). ``context`` compiles and
previews agent-authored environments without TTS or WebGL.
"""
from __future__ import annotations

import argparse
import json
import sys
import traceback
from pathlib import Path

from .assets import validate_vrm, vrm_summary, AssetError, generate_samples
from .schema import Screenplay, Plan, QAReport


def _fail(msg: str, code: int = 2) -> "None":
    print(f"error: {msg}", file=sys.stderr)
    raise SystemExit(code)


def _load(path: Path) -> Screenplay:
    from .planner import load_screenplay

    try:
        return load_screenplay(path)
    except Exception as e:
        _fail(f"screenplay {path}: {e}")


def _root_of(screenplay: Path) -> Path:
    return Path(screenplay).resolve().parent


def _build_plan(sp: Screenplay, root: Path, workdir: Path, log=print) -> Plan:
    from .planner import plan_screenplay

    return plan_screenplay(sp, root, workdir, progress=log)


# ------------------------------------------------------------------ commands


def cmd_build(args) -> int:
    screenplay = Path(args.screenplay)
    sp = _load(screenplay)
    root = _root_of(screenplay)
    out = Path(args.out or (root / "build"))
    out.mkdir(parents=True, exist_ok=True)
    log = (lambda m: None) if args.quiet else print

    from .planner import plan_to_dicts

    plan = _build_plan(sp, root, out, log=log)
    (out / "plan.json").write_text(json.dumps(plan_to_dicts(plan), indent=1))
    log(f"plan: {len(plan.shots)} shots, {plan.meta.total_duration:.2f}s -> {out / 'plan.json'}")

    if args.plan_only:
        return 0

    from .render.bridge import RenderBridge, RenderBridgeError
    from .review import qa as qa_mod
    from .review.correct import apply_fixes
    from . import report as report_mod
    from .render import ffmpeg as ff

    bridge = RenderBridge(root=root, settings=sp.project.render)
    problems = bridge.check()
    if problems:
        for p in problems:
            print(f"doctor: {p}", file=sys.stderr)
        if args.no_strict:
            log("continuing despite renderer problems (plan only)")
            return 0
        _fail("renderer not ready; run `vrm-video doctor`")

    frames_dir = out / "frames"
    audio_dir = out / "audio"
    audio_dir.mkdir(parents=True, exist_ok=True)
    review_report: QAReport
    fixes: list[str] = []
    loops = 0

    try:
        for loop in range(sp.project.review.max_loops + 1):
            log(f"render loop {loop}: {len(plan.shots)} shots")
            bridge.render_shots(plan, frames_dir,
                                on_progress=lambda m: log(f"  {m}") if not args.quiet else None)
            review_report = qa_mod.run_all(plan, frames_dir, audio_dir)
            review_report.loops = loop
            if review_report.ok or not sp.project.review.auto_fix or loop == sp.project.review.max_loops:
                break
            fix_res = apply_fixes(plan, review_report)
            if not fix_res.changed_shots:
                log("no auto-fixable findings; stopping")
                break
            fixes += fix_res.applied
            log(f"fixes: {', '.join(fix_res.applied)}")
            (out / "plan.json").write_text(json.dumps(plan_to_dicts(plan), indent=1))
            loops = loop + 1

        # ---- edit
        import numpy as np

        from .audio import mix as mix_mod
        from .tts.base import read_wav, write_wav

        sr = 48000
        total = plan.meta.total_duration + 0.5
        timeline = np.zeros(int(sr * total), dtype=np.float32)

        # dialogue at absolute offsets
        for shot in plan.shots:
            for t in shot.tracks:
                if not (t.audio and t.audio.get("wav")):
                    continue
                s, r = read_wav(Path(t.audio["wav"]))
                if r != sr:
                    s = mix_mod.resample_linear(s, r, sr)
                i0 = int((shot.start + t.audio["offset"]) * sr)
                i1 = min(len(timeline), i0 + len(s))
                if i1 > i0:
                    timeline[i0:i1] += s[: i1 - i0]

        # music: looped, ducked under dialogue
        if plan.meta.music and Path(plan.meta.music).exists():
            music, mr = read_wav(Path(plan.meta.music))
            if mr != sr:
                music = mix_mod.resample_linear(music, mr, sr)
            reps = int(len(timeline) / max(1, len(music))) + 1
            music = np.tile(music, reps)[: len(timeline)]
            ducked = mix_mod.duck(music.astype(np.float64), timeline.astype(np.float64), sr,
                                  floor_db=-13.0)
            timeline = timeline + ducked.astype(np.float32) * 0.7

        # sfx clips
        from .assets import make_sfx

        for shot in plan.shots:
            for clip in shot.sfx:
                sf = root / "examples" / "assets" / f"{clip.name}.wav"
                if not sf.exists():
                    try:
                        sf = make_sfx(clip.name, out / "audio" / f"{clip.name}.wav")
                    except Exception:
                        continue
                try:
                    s, r = read_wav(sf)
                except Exception:
                    continue
                if r != sr:
                    s = mix_mod.resample_linear(s, r, sr)
                gain = 10.0 ** (clip.gain_db / 20.0)
                i0 = int((shot.start + clip.start) * sr)
                i1 = min(len(timeline), i0 + len(s))
                if i1 > i0:
                    timeline[i0:i1] += (s[: i1 - i0] * gain).astype(np.float32)

        timeline = np.clip(timeline, -1.0, 1.0)
        if sp.project.edit.loudness_normalize:
            timeline = mix_mod.normalize_lufs(timeline, sr, sp.project.tts.out_lufs)
        mix_path = audio_dir / "mix.wav"
        write_wav(mix_path, timeline, sr)

        # ---- video assembly
        shot_files: list[Path] = []
        for shot in plan.shots:
            f = out / "video" / f"{shot.id}.mp4"
            log(f"encode {shot.id}")
            shot_files.append(ff.encode_shot(frames_dir / shot.id, shot.id,
                                             plan.meta.project.fps, f, shot.duration))
        cut = out / "video" / "_cut.mp4"
        ff.concat_shots(shot_files, cut, sp.project.edit.transition,
                        sp.project.edit.transition_duration)
        v = cut
        if sp.project.edit.title:
            v2 = out / "video" / "_title.mp4"
            ff.draw_title(v, sp.project.edit.title, sp.project.edit.title_duration, v2)
            v = v2
        if sp.project.edit.caption_mode == "burned" and plan.meta.captions:
            v2 = out / "video" / "_captions.mp4"
            ff.draw_captions(v, plan.meta.captions, v2, fps=plan.meta.project.fps)
            v = v2
        final = out / "video" / "final.mp4"
        ff.mux_audio(v, mix_path, final)
        if sp.project.edit.loudness_normalize:
            ff.normalize_loudness(final, sp.project.tts.out_lufs)
        if sp.project.edit.export_webm:
            ff.export_webm(final, out / "video" / "final.webm")

        # ---- final review incl. loudness
        review_report = qa_mod.run_all(plan, frames_dir, audio_dir, final)
        review_report.loops = loops
        report_mod.write_review(out, review_report, fixes=fixes)
        report_mod.write_manifest(out, plan, final, frames_dir,
                                  extra={"fixes": fixes, "mix": str(mix_path)})
        log(f"done: {final}")
        log(f"review: {len(review_report.errors)} errors, "
            f"{len(review_report.warnings)} warnings -> {out / 'review.json'}")
        return 0 if review_report.ok else 1
    except RenderBridgeError as e:
        _fail(str(e))
    except Exception as e:
        if args.debug:
            traceback.print_exc()
        _fail(str(e))


def cmd_render(args) -> int:
    screenplay = Path(args.screenplay)
    sp = _load(screenplay)
    root = _root_of(screenplay)
    out = Path(args.out or (root / "build"))
    out.mkdir(parents=True, exist_ok=True)
    plan_file = out / "plan.json"
    from .planner import plan_to_dicts
    from .render.bridge import RenderBridge

    if plan_file.exists() and not args.replan:
        plan = Plan.model_validate_json(plan_file.read_text())
    else:
        plan = _build_plan(sp, root, out, log=print)
        plan_file.write_text(json.dumps(plan_to_dicts(plan), indent=1))
    bridge = RenderBridge(root=root, settings=sp.project.render)
    problems = bridge.check()
    if problems:
        for p in problems:
            print(f"doctor: {p}", file=sys.stderr)
        return 2
    frames = out / "frames"
    res = bridge.render_shots(plan, frames,
                              on_progress=lambda m: print(f"  {m}"))
    print(f"rendered {len(res)} shots -> {frames}")
    return 0


def cmd_edit(args) -> int:
    screenplay = Path(args.screenplay)
    sp = _load(screenplay)
    root = _root_of(screenplay)
    out = Path(args.out or (root / "build"))
    plan_file = out / "plan.json"
    if not plan_file.exists():
        _fail(f"{plan_file} missing - run `vrm-video render` first")
    plan = Plan.model_validate_json(plan_file.read_text())
    from .render import ffmpeg as ff

    files = sorted((out / "video").glob("s0*.mp4"))
    files = [f for f in files if not f.name.startswith("_")]
    if not files:
        _fail("no encoded shots found (expected out/video/s0*.mp4)")
    cut = out / "video" / "_cut.mp4"
    ff.concat_shots(files, cut, sp.project.edit.transition, sp.project.edit.transition_duration)
    print(f"concatenated {len(files)} shots -> {cut}")
    return 0


def cmd_review(args) -> int:
    screenplay = Path(args.screenplay)
    sp = _load(screenplay)
    root = _root_of(screenplay)
    out = Path(args.out or (root / "build"))
    plan_file = out / "plan.json"
    if not plan_file.exists():
        _fail(f"{plan_file} missing - run `vrm-video build` first")
    plan = Plan.model_validate_json(plan_file.read_text())
    from .planner import plan_to_dicts
    from .review import qa as qa_mod
    from .review.correct import apply_fixes
    from . import report as report_mod

    frames_dir = out / "frames" if (out / "frames").exists() else None
    audio_dir = out / "audio" if (out / "audio").exists() else None
    final = out / "video" / "final.mp4"
    report = qa_mod.run_all(plan, frames_dir, audio_dir, final if final.exists() else None)
    fixes: list[str] = []
    if sp.project.review.auto_fix and not report.ok:
        res = apply_fixes(plan, report)
        fixes = res.applied
        if res.changed_shots:
            plan_file.write_text(json.dumps(plan_to_dicts(plan), indent=1))
            print("fixes applied (re-run render for changed shots):")
            for f in fixes:
                print(f"  - {f}")
    report_mod.write_review(out, report, fixes=fixes)
    print(f"review -> {out / 'review.json'}: "
          f"{len(report.errors)} errors, {len(report.warnings)} warnings")
    return 0 if report.ok else 1


def cmd_doctor(args) -> int:
    ok = True

    def row(label: str, good: bool, note: str = "", optional: bool = False) -> None:
        nonlocal ok
        # Optional components do not fail the check: the router simply skips
        # them and falls back to the next engine in the chain.
        if not optional:
            ok = ok and good
        tag = "ok" if good else ("skipped" if optional else "MISSING")
        print(f"[{tag}] {label}" + (f" - {note}" if note else ""))

    print("vrm-video doctor")
    import shutil

    row("ffmpeg", bool(shutil.which("ffmpeg")), "required for encode/mix")
    row("ffprobe", bool(shutil.which("ffprobe")))
    row("node", bool(shutil.which("node")), "required for the WebGL renderer")
    try:
        import playwright  # noqa: F401

        row("python-playwright", True)
    except ImportError:
        row("python-playwright", False, "pip install playwright && playwright install chromium")
    try:
        import yaml  # noqa: F401

        row("pyyaml", True)
    except ImportError:
        row("pyyaml", False, "pip install pyyaml")
    try:
        import pydantic  # noqa: F401

        row("pydantic", True)
    except ImportError:
        row("pydantic", False)

    from .tts.router import TTSRouter
    from .schema import TTSSettings

    router = TTSRouter(TTSSettings(), Path(".cache/_doctor"))
    for st in router.status():
        row(f"tts:{st['engine']}", st["available"],
            "" if st["available"] else "not installed; the router falls back", optional=True)

    sp_path = Path(args.screenplay) if args.screenplay else None
    if sp_path and sp_path.exists():
        for vrmp in sorted((sp_path.parent / "assets").glob("*.vrm")):
            try:
                summary = vrm_summary(vrmp)
                row(f"vrm {vrmp.name}", True,
                    f"v{summary['version']}, {summary['meshes']} meshes")
            except AssetError as e:
                row(f"vrm {vrmp.name}", False, str(e))
        from .render.scene_env import validate_screenplay_scenes

        sp = _load(sp_path)
        for problem in dict.fromkeys(validate_screenplay_scenes(sp, _root_of(sp_path))):
            row(f"scene: {problem}", False)
    print("OK" if ok else "PROBLEMS FOUND")
    return 0 if ok else 1


def cmd_context(args) -> int:
    """Compile agent-designed scenes and write voice-free preview artifacts."""
    screenplay = Path(args.screenplay)
    sp = _load(screenplay)
    root = _root_of(screenplay)
    if args.json:
        from .scene_context import build_scene_context

        print(json.dumps(build_scene_context(sp, root), indent=2))
        return 0
    out = Path(args.out or (root / "build"))
    from .scene_context import write_scene_context

    paths = write_scene_context(sp, root, out)
    print(f"scene context: {len(sp.beats)} beats; no TTS or WebGL used")
    for kind, path in paths.items():
        print(f"{kind}: {path}")
    if sp.scene.graph:
        print(f"generated graph: {len(sp.scene.graph.nodes)} base nodes")
    else:
        print("legacy scene: add scene.context + scene.graph for a generated environment")
    return 0


def cmd_sample_assets(args) -> int:
    root = Path(args.root or Path.cwd())
    made = generate_samples(root)
    for k, p in made.items():
        print(f"{k}: {p} ({p.stat().st_size} bytes)")
    return 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="vrm-video", description=__doc__)
    ap.add_argument("--version", action="version", version="vrm-video 0.1.0")
    sub = ap.add_subparsers(dest="cmd", required=True)

    p = sub.add_parser(
        "context", aliases=["scene-context"],
        help="compile generated scene graphs and preview context without TTS",
    )
    p.add_argument("screenplay")
    p.add_argument("-o", "--out", help="artifact dir (default <screenplay dir>/build)")
    p.add_argument("--json", action="store_true", help="print resolved context JSON to stdout")
    p.set_defaults(fn=cmd_context)

    p = sub.add_parser("build", help="full pipeline: plan -> render -> edit -> review")
    p.add_argument("screenplay")
    p.add_argument("-o", "--out", help="output dir (default <screenplay dir>/build)")
    p.add_argument("--plan-only", action="store_true", help="stop after plan.json")
    p.add_argument("--no-strict", action="store_true", help="don't fail if renderer is not ready")
    p.add_argument("--quiet", action="store_true")
    p.add_argument("--debug", action="store_true")
    p.set_defaults(fn=cmd_build)

    p = sub.add_parser("render", help="render frames for a screenplay")
    p.add_argument("screenplay")
    p.add_argument("-o", "--out")
    p.add_argument("--replan", action="store_true")
    p.set_defaults(fn=cmd_render)

    p = sub.add_parser("edit", help="concatenate encoded shots into a cut")
    p.add_argument("screenplay")
    p.add_argument("-o", "--out")
    p.set_defaults(fn=cmd_edit)

    p = sub.add_parser("review", help="run QA checks, write review.json, auto-fix plan")
    p.add_argument("screenplay")
    p.add_argument("-o", "--out")
    p.set_defaults(fn=cmd_review)

    p = sub.add_parser("doctor", help="check environment readiness")
    p.add_argument("screenplay", nargs="?", default="")
    p.set_defaults(fn=cmd_doctor)

    p = sub.add_parser("sample-assets", help="generate SFX/music/HDRI samples")
    p.add_argument("--root", default=".")
    p.set_defaults(fn=cmd_sample_assets)

    args = ap.parse_args(argv)
    return args.fn(args)


if __name__ == "__main__":
    raise SystemExit(main())
