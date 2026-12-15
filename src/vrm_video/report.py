"""Artifacts: manifest.json + review.json written next to the render output."""
from __future__ import annotations

import datetime as _dt
import hashlib
import json
import platform
from pathlib import Path

from .schema import Plan, QAReport


def sha256_file(p: Path) -> str:
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def write_manifest(out_dir: Path, plan: Plan, video: Path | None,
                   frames_dir: Path | None, extra: dict | None = None) -> Path:
    manifest = {
        "tool": "vrm-video-agent",
        "version": "0.1.0",
        "created": _dt.datetime.now(_dt.timezone.utc).isoformat(timespec="seconds"),
        "python": platform.python_version(),
        "project": plan.meta.project.model_dump(mode="json"),
        "timeline": {
            "shots": len(plan.shots),
            "total_duration": plan.meta.total_duration,
            "fps": plan.meta.project.fps,
            "resolution": plan.meta.project.resolution,
        },
        "shots": [
            {
                "id": s.id, "beat": s.beat_id, "start": s.start,
                "duration": s.duration, "seed": s.seed,
                "camera": s.camera.model_dump(mode="json"),
                "characters": [t.character_id for t in s.tracks],
                "lines": [t.line for t in s.tracks if t.line],
            }
            for s in plan.shots
        ],
        "assets": plan.assets,
        "captions": plan.meta.captions,
    }
    if video is not None and Path(video).exists():
        manifest["video"] = {
            "path": str(video), "bytes": Path(video).stat().st_size,
            "sha256": sha256_file(Path(video)),
        }
    if frames_dir is not None:
        n = sum(1 for _ in Path(frames_dir).rglob("f_*.jpg"))
        manifest["frames"] = {"dir": str(frames_dir), "count": n}
    if extra:
        manifest.update(extra)
    out = Path(out_dir) / "manifest.json"
    out.write_text(json.dumps(manifest, indent=1, ensure_ascii=False))
    return out


def write_review(out_dir: Path, report: QAReport, fixes: list[str] | None = None) -> Path:
    doc = {
        "ok": report.ok,
        "loops": report.loops,
        "checks_run": report.checks_run,
        "summary": {
            "errors": len(report.errors),
            "warnings": len(report.warnings),
            "info": len(report.findings) - len(report.errors) - len(report.warnings),
        },
        "findings": [f.model_dump() for f in report.findings],
        "fixes_applied": fixes or [],
    }
    out = Path(out_dir) / "review.json"
    out.write_text(json.dumps(doc, indent=1, ensure_ascii=False))
    return out
