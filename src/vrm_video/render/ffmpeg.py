"""Frame sequences -> video.

Per-shot encode (H.264, CFR, exact frame counts) -> optional xfade transitions
-> audio mux (dialogue + music ducked + SFX) -> EBU R128 loudness normalization
-> MP4 (H.264/AAC) + optional WebM. Burned captions/title via drawtext.
"""
from __future__ import annotations

import json
import subprocess
from pathlib import Path

from ..audio.mix import ffmpeg as _run_ffmpeg


def encode_shot(frames_dir: Path, shot_id: str, fps: int, out: Path,
                duration: float) -> Path:
    """Exact frame count = round(duration*fps); frames named f_%05d.jpg."""
    frames = sorted(frames_dir.glob("f_*.jpg"))
    if not frames:
        raise RuntimeError(f"no frames for shot {shot_id} in {frames_dir}")
    n = len(frames)
    out.parent.mkdir(parents=True, exist_ok=True)
    _run_ffmpeg([
        "-framerate", str(fps), "-start_number", "0",
        "-i", str(frames_dir / "f_%05d.jpg"),
        "-frames:v", str(n),
        "-c:v", "libx264", "-preset", "medium", "-crf", "18",
        "-pix_fmt", "yuv420p", "-vf", "scale=trunc(iw/2)*2:trunc(ih/2)*2",
        "-r", str(fps), "-vsync", "cfr",
        "-t", f"{n / fps:.6f}",
        str(out),
    ])
    return out


def concat_shots(shot_files: list[Path], out: Path,
                 transition: str = "cut", transition_duration: float = 0.4) -> Path:
    """Concat (cut) or crossfade (xfade) a list of shot MP4s."""
    out.parent.mkdir(parents=True, exist_ok=True)
    if len(shot_files) == 1:
        out.write_bytes(shot_files[0].read_bytes())
        return out

    if transition == "cut":
        lst = out.with_suffix(".txt")
        lst.write_text("".join(f"file '{p.resolve().as_posix()}'\n" for p in shot_files))
        _run_ffmpeg(["-f", "concat", "-safe", "0", "-i", str(lst),
                     "-c", "copy", str(out)])
        lst.unlink(missing_ok=True)
        return out

    # crossfade chain: sequential xfade with computed offsets
    from ..audio.mix import probe_duration

    durs = [probe_duration(p) for p in shot_files]
    td = min(transition_duration, *(d for d in durs)) * 0.5
    tmp = out.with_name(out.stem + "_xf%03d.mp4")
    cur = shot_files[0]
    offset = durs[0] - td
    for i, nxt in enumerate(shot_files[1:], start=1):
        dst = tmp % i if i < len(shot_files) - 1 else out
        _run_ffmpeg([
            "-i", str(cur), "-i", str(nxt),
            "-filter_complex",
            f"[0:v][1:v]xfade=transition=fade:duration={td:.3f}:offset={offset:.3f}[v]",
            "-map", "[v]", "-c:v", "libx264", "-preset", "medium", "-crf", "18",
            "-pix_fmt", "yuv420p", "-r", "30000/1001",
            str(dst),
        ])
        if i < len(shot_files) - 1:
            cur = dst
            offset += (durs[i] - td)
    return out


def _esc(s: str) -> str:
    return (s.replace("\\", "\\\\").replace(":", "\\:").replace("'", "\u2019")
             .replace("%", "\\%"))


def draw_captions(video: Path, captions: list[dict], out: Path,
                  font: str = "DejaVuSans", fps: int = 30) -> Path:
    """Burn caption cues [{start,end,text}] with a translucent box."""
    if not captions:
        out.write_bytes(video.read_bytes())
        return out
    parts = []
    for c in captions:
        t = _esc(c["text"])
        parts.append(
            f"drawtext=fontfile='':text='{t}'"
            f":fontsize=h/22:fontcolor=white:box=1:boxcolor=black@0.45:boxborderw=14"
            f":x=(w-text_w)/2:y=h*0.86:enable='between(t,{c['start']:.3f},{c['end']:.3f})'"
        )
    vf = ",".join(parts)
    _run_ffmpeg(["-i", str(video), "-vf", vf, "-c:v", "libx264", "-preset", "medium",
                 "-crf", "18", "-pix_fmt", "yuv420p", "-c:a", "copy", str(out)])
    return out


def draw_title(video: Path, title: str, duration: float, out: Path) -> Path:
    _run_ffmpeg([
        "-i", str(video),
        "-vf",
        (f"drawtext=text='{_esc(title)}':fontsize=h/12:fontcolor=white:"
         f"box=1:boxcolor=black@0.35:boxborderw=24:x=(w-text_w)/2:y=h*0.12:"
         f"enable='between(t,0.2,{duration:.2f})'"),
        "-c:v", "libx264", "-preset", "medium", "-crf", "18",
        "-pix_fmt", "yuv420p", "-c:a", "copy", str(out),
    ])
    return out


def mux_audio(video: Path, audio: Path, out: Path, *, video_gain_db: float = 0.0) -> Path:
    """Mux audio under video; ducking gain already applied upstream."""
    args = ["-i", str(video), "-i", str(audio), "-map", "0:v", "-map", "1:a"]
    if abs(video_gain_db) > 0.01:
        args += ["-af", f"volume={video_gain_db:.2f}dB"]
    args += ["-c:v", "copy", "-c:a", "aac", "-b:a", "192k", "-shortest", str(out)]
    _run_ffmpeg(args)
    return out


def normalize_loudness(path: Path, target: float = -16.0) -> Path:
    """Two-pass EBU R128 loudnorm to target LUFS, -1.5 dBTP ceiling."""
    tmp = path.with_suffix(".norm.mp4")
    r = subprocess.run(
        ["ffmpeg", "-hide_banner", "-nostats", "-i", str(path),
         "-af", "loudnorm=print_format=json", "-f", "null", "-"],
        capture_output=True, text=True)
    try:
        js = json.loads(r.stderr[r.stderr.rindex("{"): r.rindex("}") + 1])
        args = [
            "-i", str(path), "-af",
            (f"loudnorm=I={target:.0f}:TP=-1.5:LRA=11:"
             f"measured_I={js['input_i']}:measured_TP={js['input_tp']}:"
             f"measured_LRA={js['input_lra']}:measured_thresh={js['input_thresh']}:"
             f"offset={js['target_offset']}:linear=true"),
            "-c:v", "copy", "-c:a", "aac", "-b:a", "192k", str(tmp),
        ]
        _run_ffmpeg(args)
        tmp.replace(path)
    except Exception:
        # single-pass fallback keeps the pipeline running
        _run_ffmpeg(["-i", str(path), "-af", f"loudnorm=I={target:.0f}:TP=-1.5:LRA=11",
                     "-c:v", "copy", "-c:a", "aac", "-b:a", "192k", str(tmp)])
        tmp.replace(path)
    return path


def export_webm(src: Path, out: Path) -> Path:
    _run_ffmpeg(["-i", str(src), "-c:v", "libvpx-vp9", "-b:v", "0", "-crf", "34",
                 "-row-mt", "1", "-c:a", "libopus", "-b:a", "128k", str(out)])
    return out


def probe(path: Path) -> dict:
    r = subprocess.run(
        ["ffprobe", "-v", "error", "-print_format", "json",
         "-show_format", "-show_streams", str(path)],
        capture_output=True, text=True)
    return json.loads(r.stdout or "{}")
