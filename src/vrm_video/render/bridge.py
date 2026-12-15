"""Spawn the Node renderer (Playwright + three.js) with a shot plan.

Protocol: write plan.json, run `node web/dist/driver.bundle.mjs --plan
plan.json --out frames/sXXX`, read per-shot frame counts from
render_summary.json, enforce a timeout.
"""
from __future__ import annotations

import json
import os
import subprocess
from pathlib import Path

from ..schema import Plan


class RenderBridgeError(Exception):
    pass


class RenderBridge:
    def __init__(self, root: Path, settings) -> None:
        root = Path(root)
        # root = screenplay dir; repo root is its parent when web/ lives there
        if not (root / "web" / "dist").exists() and (root.parent / "web" / "dist").exists():
            root = root.parent
        self.root = root
        self.settings = settings

    def check(self) -> list[str]:
        """Return list of problems (empty = ready)."""
        problems: list[str] = []
        driver = self.root / "web" / "dist" / "driver.bundle.mjs"
        bundle = self.root / "web" / "dist" / "bundle.js"
        if not driver.exists() or not bundle.exists():
            problems.append("web/dist/{driver.bundle.mjs,bundle.js} missing - run `npm --prefix web run build`")
        try:
            r = subprocess.run(["node", "--version"], capture_output=True, text=True, timeout=10)
            if r.returncode != 0:
                problems.append("node not runnable")
        except FileNotFoundError:
            problems.append("node not found in PATH")
        try:
            import playwright  # noqa: F401
        except ImportError:
            problems.append("python playwright not installed - pip install playwright && playwright install chromium")
        return problems

    def render_shots(self, plan: Plan, out_dir: Path, shots: list | None = None,
                     fps: int | None = None, on_progress=None) -> list[dict]:
        """Render each shot to JPEG frames. Returns per-shot frame info."""
        shots = shots if shots is not None else plan.shots
        fps = fps or plan.meta.project.fps
        out_dir = Path(out_dir)
        out_dir.mkdir(parents=True, exist_ok=True)
        return self._render(plan, shots, out_dir, fps, on_progress)

    def _render(self, plan: Plan, shots: list, out_dir: Path, fps: int,
                on_progress) -> list[dict]:
        root = self.root
        plan_payload = {
            "meta": json.loads(plan.meta.model_dump_json()),
            "shots": [json.loads(s.model_dump_json()) for s in shots],
            "assets": plan.assets,
        }
        plan_file = out_dir / "plan.json"
        plan_file.write_text(json.dumps(plan_payload, indent=1))
        env = dict(os.environ)
        gpu = self.settings.gpu if self.settings else "auto"
        if gpu == "off":
            env["VRM_VIDEO_DISABLE_GPU"] = "1"
        cmd = ["node", str(root / "web" / "dist" / "driver.bundle.mjs"),
               "--plan", str(plan_file), "--out", str(out_dir),
               "--fps", str(fps)]
        if self.settings and not getattr(self.settings, "headless", True):
            cmd += ["--headed"]
        proc = subprocess.Popen(
            cmd, cwd=str(root), env=env,
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
        assert proc.stdout is not None
        tail: list[str] = []
        for line in proc.stdout:
            line = line.rstrip()
            tail.append(line)
            if len(tail) > 30:
                tail.pop(0)
            if on_progress:
                on_progress(line)
        try:
            proc.wait(timeout=self.settings.timeout_s if self.settings else 600)
        except subprocess.TimeoutExpired as e:
            proc.kill()
            raise RenderBridgeError(f"renderer timeout after {e.timeout}s") from e
        if proc.returncode != 0:
            raise RenderBridgeError(
                "renderer failed (exit %d):\n%s" % (proc.returncode, "\n".join(tail[-25:])))
        info: dict[str, dict] = {}
        summary = out_dir / "render_summary.json"
        if summary.exists():
            info = json.loads(summary.read_text())
        results = []
        for shot in shots:
            fi = info.get(shot.id, {})
            frames = sorted((out_dir / shot.id).glob("f_*.jpg"))
            results.append({
                "shot_id": shot.id, "frames": len(frames),
                "expected": max(1, round(shot.duration * fps)),
                "duration": shot.duration,
                "reported_frames": fi.get("frames"),
                "seed": shot.seed,
            })
        return results

    def render_shot(self, plan: Plan, shot_id: str, out_dir: Path,
                    on_progress=None) -> dict:
        shot = next(s for s in plan.shots if s.id == shot_id)
        res = self.render_shots(plan, Path(out_dir), [shot], on_progress=on_progress)
        return res[0]
