// Frame-accurate offline renderer: reads plan JSON, renders every shot frame
// deterministically (fixed timestep per frame index, seeded randomness).
import * as THREE from 'three';
import type { PlanPayload, RenderSummary, ShotPlan } from './types.js';
import { loadEnvironment, type SceneHandles } from './scene.js';
import { loadVRM, Blinker, type VRMHandle } from './vrm.js';
import { CharacterAnimator, applyPose } from './animation.js';
import { LipSync } from './lipSync.js';
import { ShotCamera, headPosition } from './camera.js';
import { applyRig } from './atmosphere.js';
import { makePostPlane } from './postfx.js';

export interface RenderTarget {
  renderer: THREE.WebGLRenderer;
  canvas: HTMLCanvasElement;
}

export interface RenderHooks {
  onShotStart?: (shot: ShotPlan, total: number) => void;
  onFrame?: (shot: ShotPlan, frameIndex: number, total: number) => void;
  onShotEnd?: (shot: ShotPlan, frames: number, ms: number) => void;
}

export async function createRenderer(canvas: HTMLCanvasElement, width: number, height: number): Promise<RenderTarget> {
  const renderer = new THREE.WebGLRenderer({
    canvas, antialias: true, preserveDrawingBuffer: true, alpha: false,
    powerPreference: 'high-performance',
  });
  renderer.setSize(width, height, false);
  renderer.setPixelRatio(1);
  renderer.shadowMap.enabled = true;
  renderer.shadowMap.type = THREE.PCFSoftShadowMap;
  renderer.toneMapping = THREE.ACESFilmicToneMapping;
  renderer.toneMappingExposure = 1.0;
  renderer.outputColorSpace = THREE.SRGBColorSpace;
  return { renderer, canvas };
}

export async function renderPlan(
  rt: RenderTarget,
  plan: PlanPayload,
  hooks: RenderHooks,
): Promise<RenderSummary> {
  const summary: RenderSummary = {};
  const [w, h] = plan.meta.project.resolution;
  const fps = plan.meta.project.fps;

  // cache VRM handles across shots (same character, same file)
  const vrmCache = new Map<string, VRMHandle>();
  const fileURL = (p: string): string => {
    if (/^https?:/.test(p)) return p;
    return new URL(p.replace(/^\//, ''), window.location.href).toString();
  };

  for (const shot of plan.shots) {
    const t0 = performance.now();
    hooks.onShotStart?.(shot, plan.shots.length);
    const env: SceneHandles = await loadEnvironment(shot, fileURL);
    const post = makePostPlane(rt.renderer, shot);

    // load characters
    type Entry = {
      handle: VRMHandle; animator: CharacterAnimator; blink: Blinker; lips: LipSync | null;
    };
    const entries: Entry[] = [];
    for (const track of shot.tracks) {
      if (!track.vrm) continue;
      let handle = vrmCache.get(track.vrm);
      if (!handle) {
        handle = await loadVRM(fileURL(track.vrm));
        vrmCache.set(track.vrm, handle);
      }
      env.scene.add(handle.vrm.scene);
      const animator = new CharacterAnimator(track, handle.vrm.scene, 1.6);
      entries.push({
        handle, animator,
        blink: new Blinker(track.blink_seed),
        lips: track.words.length ? new LipSync(track.words) : null,
      });
    }

    const shotCam = new ShotCamera(w / h, shot.camera.fov ?? 45);
    const la = shot.camera.look_at ?? [0, 1.4, 0];
    const focus = entries.length
      ? headPosition(entries[0]!.handle.vrm.scene, la)
      : new THREE.Vector3(la[0]!, la[1]!, la[2]!);

    const totalFrames = Math.max(1, Math.round(shot.duration * fps));
    const dt = 1 / fps;
    const seedState = shot.seed >>> 0;

    // Seed the initial pose, then re-seat the spring bones. Spring bones
    // integrate in world space, so tails left over from a previous shot (the
    // character may teleport between shots) would fling hair and cloth.
    for (const e of entries) {
      applyPose(e.handle.vrm.scene, e.animator.evaluate(shot, 0), 1.6);
      e.handle.resetDynamics();
    }

    for (let f = 0; f < totalFrames; f++) {
      const t = f * dt;
      // evaluate characters
      let firstPose = null;
      for (const e of entries) {
        const pose = e.animator.evaluate(shot, t);
        if (!firstPose) firstPose = pose;
        applyPose(e.handle.vrm.scene, pose, 1.6);
        const blinkW = e.blink.weight(t);
        const exprs = e.animator.expressions(t, blinkW);
        e.handle.clearExpressions();
        for (const [name, wgt] of Object.entries(exprs)) e.handle.setExpression(name, wgt);
        if (e.lips) {
          const vw = e.lips.weights(t);
          for (const [name, wgt] of Object.entries(vw)) e.handle.setExpression(name, wgt);
        }
        // Required every frame: uploads MToon material uniforms, applies
        // spring bones and commits the expression/pose state to the rig.
        e.handle.update(dt);
      }
      // camera
      const focusNow = entries.length
        ? headPosition(entries[0]!.handle.vrm.scene, shot.camera.look_at ?? [0, 1.4, 0])
        : focus;
      shotCam.update(shot.camera, t, shot.duration, focusNow);
      // Only legacy scenes use the time-of-day follow rig. Generated graph
      // lights are explicit world-space data and must not be overwritten.
      if (entries.length && !shot.scene_graph) {
        applyRig(shot, { key: env.sun, fill: env.hemi, rim: env.rim },
                 firstPose ? firstPose.pos : focusNow);
      }
      rt.renderer.toneMappingExposure = shot.atmosphere.exposure;
      post.tick((seedState + f) * 0.001);
      post.render(env.scene, shotCam.object);
      hooks.onFrame?.(shot, f, totalFrames);
    }

    summary[shot.id] = { frames: totalFrames, duration: shot.duration, ms: Math.round(performance.now() - t0) };
    hooks.onShotEnd?.(shot, totalFrames, summary[shot.id]!.ms);
    for (const e of entries) env.scene.remove(e.handle.vrm.scene);
    post.dispose();
    env.dispose();
  }

  for (const h of vrmCache.values()) h.dispose();
  return summary;
}
