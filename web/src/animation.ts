// Animation: procedural idle + locomotion along a path + gesture overlays
// + emotion posture, all time-parameterized (no keyframe files needed).
import * as THREE from 'three';
import type { CharacterTrack, ShotPlan, Vec3 } from './types.js';
import { clamp01, smoothstep } from './types.js';

export interface PoseChannels {
  rArmYaw: number; rArmPitch: number; rHand: number;
  lArmYaw: number; lArmPitch: number; lHand: number;
  lean: number; sway: number; headTilt: number; shoulderDrop: number;
  hipY: number; yaw: number; pos: THREE.Vector3;
}

const GESTURE_CURVES: Record<string, number[][]> = {
  // [t, rYaw, rPitch, rHand, lYaw, lPitch, lHand, lean] - mirrors motion/gestures.py
  wave: [[0, .05, .05, .2, 0, 0, .2, 0], [.18, .85, .9, 1, 0, 0, .2, .02], [.35, .95, 1, 1, 0, 0, .2, 0], [.55, .7, .85, 1, 0, 0, .2, .02], [.75, .95, 1, 1, 0, 0, .2, 0], [1, .05, .05, .2, 0, 0, .2, 0]],
  point: [[0, .1, .1, .1, 0, 0, .1, 0], [.2, .75, .8, 0, 0, 0, .1, .05], [.6, .8, .85, 0, 0, 0, .1, .05], [1, .1, .1, .1, 0, 0, .1, 0]],
  nod: [[0, 0, 0, .2, 0, 0, .2, 0], [.3, 0, 0, .2, 0, 0, .2, .06], [.6, 0, 0, .2, 0, 0, .2, -.02], [1, 0, 0, .2, 0, 0, .2, 0]],
  shake_head: [[0, 0, 0, .2, 0, 0, .2, 0], [.25, 0, 0, .2, 0, 0, .2, .08], [.5, 0, 0, .2, 0, 0, .2, -.08], [.75, 0, 0, .2, 0, 0, .2, .05], [1, 0, 0, .2, 0, 0, .2, 0]],
  shrug: [[0, .08, .08, .3, .08, .08, .3, 0], [.25, .45, .55, .8, .45, .55, .8, .05], [.7, .5, .6, .8, .5, .6, .8, .05], [1, .08, .08, .3, .08, .08, .3, 0]],
  think: [[0, .05, .05, .2, .05, .05, .2, 0], [.3, .35, .75, .5, .1, .1, .2, -.04], [.8, .4, .85, .5, .1, .1, .2, -.04], [1, .05, .05, .2, .05, .05, .2, 0]],
  clap: [[0, .3, .4, .3, .3, .4, .3, 0], [.2, .55, .6, .6, .55, .6, .6, 0], [.35, .35, .45, .3, .35, .45, .3, 0], [.5, .55, .6, .6, .55, .6, .6, 0], [.7, .35, .45, .3, .35, .45, .3, 0], [1, .1, .1, .2, .1, .1, .2, 0]],
  open_palms: [[0, .08, .08, .2, .08, .08, .2, 0], [.25, .4, .5, 1, .4, .5, 1, .03], [.8, .45, .55, 1, .45, .55, 1, .03], [1, .08, .08, .2, .08, .08, .2, 0]],
  fist_emphasis: [[0, .1, .1, .2, .1, .1, .2, 0], [.2, .5, .55, 0, .1, .1, .2, .06], [.4, .35, .4, 0, .1, .1, .2, 0], [.6, .55, .6, 0, .1, .1, .2, .06], [1, .1, .1, .2, .1, .1, .2, 0]],
  self_refer: [[0, .1, .1, .2, .1, .1, .2, 0], [.25, .3, .7, .7, .1, .1, .2, -.03], [.75, .3, .75, .7, .1, .1, .2, -.03], [1, .1, .1, .2, .1, .1, .2, 0]],
  bow: [[0, .05, .05, .2, .05, .05, .2, 0], [.4, .1, .1, .3, .1, .1, .3, .35], [.6, .1, .1, .3, .1, .1, .3, .35], [1, .05, .05, .2, .05, .05, .2, 0]],
  arms_crossed: [[0, .15, .3, .3, .15, .3, .3, 0], [.35, .3, .55, .4, .3, .55, .4, -.02], [.85, .3, .55, .4, .3, .55, .4, -.02], [1, .15, .3, .3, .15, .3, .3, 0]],
  idle: [[0, 0, 0, .2, 0, 0, .2, 0], [1, 0, 0, .2, 0, 0, .2, 0]],
};

const EMOTION_POSTURE: Record<string, { lean: number; headTilt: number; shoulderDrop: number }> = {
  neutral: { lean: 0, headTilt: 0, shoulderDrop: 0 },
  happy: { lean: 0.02, headTilt: 0.04, shoulderDrop: 0 },
  sad: { lean: 0.08, headTilt: -0.1, shoulderDrop: 0.05 },
  angry: { lean: -0.04, headTilt: 0, shoulderDrop: -0.03 },
  surprised: { lean: -0.06, headTilt: 0, shoulderDrop: -0.04 },
  relaxed: { lean: 0.03, headTilt: 0.06, shoulderDrop: 0.02 },
  thoughtful: { lean: 0.05, headTilt: -0.08, shoulderDrop: 0.02 },
};

const EMOTION_EXPRESSION: Record<string, Record<string, number>> = {
  neutral: {}, happy: { happy: 0.85, relaxed: 0.15 }, sad: { sad: 0.9 },
  angry: { angry: 0.85 }, surprised: { surprised: 0.9, happy: 0.1 },
  relaxed: { relaxed: 0.8, happy: 0.1 }, thoughtful: { sad: 0.25, relaxed: 0.3 },
};

const WALK_SPEED = 1.1; // m/s (mirrors locomotion.py)

function sampleCurve(keys: number[][], u: number): number[] {
  if (keys.length === 0) return [0, 0, 0, 0, 0, 0, 0, 0];
  if (keys.length === 1) return keys[0]!.slice(1);
  const uu = clamp01(u);
  for (let i = 0; i < keys.length - 1; i++) {
    const a = keys[i]!, b = keys[i + 1]!;
    if (uu >= a[0]! && uu <= b[0]!) {
      const span = Math.max(1e-6, b[0]! - a[0]!);
      const w = smoothstep((uu - a[0]!) / span);
      const out: number[] = [];
      for (let j = 1; j < a.length; j++) out.push(a[j]! + (b[j]! - a[j]!) * w);
      return out;
    }
  }
  return keys[keys.length - 1]!.slice(1);
}

function gestureEnvelope(local: number, dur: number): number {
  if (dur <= 0) return 0;
  const a = Math.min(0.18, dur * 0.35), r = Math.min(0.25, dur * 0.35);
  if (local < a) return smoothstep(local / Math.max(a, 1e-6));
  if (local > dur - r) return smoothstep(Math.max(0, dur - local) / Math.max(r, 1e-6));
  return 1;
}

export function pathLength(path: Vec3[]): number {
  let n = 0;
  for (let i = 1; i < path.length; i++) {
    n += Math.hypot(path[i]![0]! - path[i - 1]![0]!, path[i]![2]! - path[i - 1]![2]!);
  }
  return n;
}

export function samplePath(path: Vec3[], t: number): { pos: THREE.Vector3; yaw: number; moving: boolean } {
  if (path.length === 0) return { pos: new THREE.Vector3(), yaw: 0, moving: false };
  if (path.length === 1 || t >= 1) {
    const last = path[path.length - 1]!;
    return { pos: new THREE.Vector3(last[0], last[1], last[2]), yaw: 0, moving: false };
  }
  const total = pathLength(path);
  const target = clamp01(t) * total;
  let acc = 0;
  for (let i = 1; i < path.length; i++) {
    const a = path[i - 1]!, b = path[i]!;
    const seg = Math.hypot(b[0]! - a[0]!, b[2]! - a[2]!);
    if (acc + seg >= target - 1e-9 && seg > 1e-9) {
      const u = (target - acc) / seg;
      const yaw = Math.atan2(b[0]! - a[0]!, b[2]! - a[2]!);
      return {
        pos: new THREE.Vector3(a[0]! + (b[0]! - a[0]!) * u, a[1]! + (b[1]! - a[1]!) * u, a[2]! + (b[2]! - a[2]!) * u),
        yaw, moving: true,
      };
    }
    acc += seg;
  }
  const last = path[path.length - 1]!;
  return { pos: new THREE.Vector3(last[0], last[1], last[2]), yaw: 0, moving: false };
}

export class CharacterAnimator {
  readonly track: CharacterTrack;
  constructor(track: CharacterTrack, root: THREE.Object3D, private readonly heightM: number) {
    this.track = track;
    root.userData.animator = this;
  }

  /** Evaluate pose channels at local shot time `t` (seconds). */
  evaluate(shot: ShotPlan, t: number): PoseChannels {
    const dur = shot.duration;
    const out: PoseChannels = {
      rArmYaw: 0, rArmPitch: 0, rHand: 0.2, lArmYaw: 0, lArmPitch: 0, lHand: 0.2,
      lean: 0, sway: 0, headTilt: 0, shoulderDrop: 0,
      hipY: 0, yaw: 0, pos: new THREE.Vector3(),
    };

    // locomotion: fraction of walk completed over the shot
    let walkFrac = -1;
    if (this.track.path.length > 1) {
      const total = pathLength(this.track.path);
      const walkDur = total / WALK_SPEED;
      const walkEnd = Math.min(dur, walkDur + 0.25);
      const tt = clamp01(t / Math.max(walkEnd, 0.1));
      const sp = samplePath(this.track.path, tt);
      out.pos.copy(sp.pos);
      out.yaw = sp.yaw;
      walkFrac = tt;
      if (sp.moving) {
        // leg swing driven by distance traveled
        const phase = (tt * total) / 0.75; // stride length 75 cm
        out.hipY = Math.abs(Math.sin(phase * Math.PI)) * 0.025;
        out.lArmPitch = Math.sin(phase * Math.PI * 2) * 0.18;
        out.rArmPitch = -Math.sin(phase * Math.PI * 2) * 0.18;
      }
    } else if (this.track.position) {
      // Static shot: stand on the beat target so the camera framing matches.
      const p = this.track.position;
      out.pos.set(p[0], p[1], p[2]);
    }

    // idle breathing/sway (suppressed while walking)
    const idleW = walkFrac >= 0 && walkFrac < 1 ? 0.25 : 1.0;
    const w = Math.sin(t * 1.9 + (this.track.blink_seed % 7) * 0.13);
    const w2 = Math.sin(t * 0.7 + (this.track.blink_seed % 11) * 0.71);
    out.sway += idleW * 0.02 * w2;
    out.hipY += idleW * 0.006 * w;

    // emotion posture (additive)
    for (const [s0, s1, emo] of this.track.emotions) {
      if (t < s0 || t > s1) continue;
      const span = Math.max(0.01, s1 - s0);
      const local = (t - s0) / span;
      const env = smoothstep(clamp01(local / 0.25)) * smoothstep(clamp01((1 - local) / 0.3));
      const p = EMOTION_POSTURE[emo] ?? EMOTION_POSTURE.neutral!;
      out.lean += p.lean * env;
      out.headTilt += p.headTilt * env;
      out.shoulderDrop += p.shoulderDrop * env;
    }

    // gesture overlays (additive, envelope-weighted)
    for (const g of this.track.gestures) {
      if (t < g.start || t > g.end) continue;
      const dur2 = g.end - g.start;
      const u = clamp01((t - g.start) / Math.max(dur2, 0.01));
      const keys = GESTURE_CURVES[g.name] ?? GESTURE_CURVES.idle!;
      const ch = sampleCurve(keys, u);
      const env = gestureEnvelope(t - g.start, dur2);
      const both = g.hand === 'both';
      out.rArmYaw += ch[0]! * env * (both ? 0.9 : 1);
      out.rArmPitch += ch[1]! * env;
      out.rHand = Math.max(out.rHand, ch[2]! * env);
      if (both) {
        out.lArmYaw += ch[3]! * env * 0.9;
        out.lArmPitch += ch[4]! * env;
        out.lHand = Math.max(out.lHand, ch[5]! * env);
      }
      out.lean += ch[6]! * env * 0.5;
    }

    return out;
  }

  /** VRM expression weights (emotion + blink) at local time t. */
  expressions(t: number, blinkW: number): Record<string, number> {
    const out: Record<string, number> = {};
    for (const [s0, s1, emo] of this.track.emotions) {
      if (t < s0 || t > s1) continue;
      const span = Math.max(0.01, s1 - s0);
      const local = (t - s0) / span;
      const env = smoothstep(clamp01(local / 0.25)) * smoothstep(clamp01((1 - local) / 0.3));
      const ex = EMOTION_EXPRESSION[emo] ?? {};
      for (const [k, v] of Object.entries(ex)) out[k] = Math.max(out[k] ?? 0, v * env);
    }
    if (blinkW > 0) {
      out.blink = Math.max(out.blink ?? 0, blinkW);
    }
    return out;
  }
}

/**
 * Bone access for VRM rigs.
 *
 * three-vrm exposes a model-independent "normalized humanoid" rig whose
 * rotations are relative to the model's rest pose. Driving that rig (instead
 * of guessing raw bone names like `J_Bip_R_UpperArm`) keeps every VRM
 * compatible: rest = T-pose regardless of the source skeleton.
 */
export interface HumanoidRig {
  /** normalized (rest-relative) bone node, or null when the model lacks it */
  bone(name: HumanBoneName): THREE.Object3D | null;
  /** true when the rig is usable (model has a humanoid) */
  readonly available: boolean;
}

export type HumanBoneName =
  | 'hips' | 'spine' | 'chest' | 'neck' | 'head'
  | 'leftShoulder' | 'leftUpperArm' | 'leftLowerArm' | 'leftHand'
  | 'rightShoulder' | 'rightUpperArm' | 'rightLowerArm' | 'rightHand'
  | 'leftUpperLeg' | 'leftLowerLeg' | 'leftFoot'
  | 'rightUpperLeg' | 'rightLowerLeg' | 'rightFoot';

interface VRMHumanoidLike {
  getNormalizedBoneNode?: (name: string) => THREE.Object3D | null;
  getRawBoneNode?: (name: string) => THREE.Object3D | null;
}

/** Build a rig accessor from a loaded VRM scene (root.userData.vrmHumanoid). */
export function humanoidRig(root: THREE.Object3D): HumanoidRig {
  const holder = root.userData as { vrmHumanoid?: VRMHumanoidLike };
  const humanoid = holder.vrmHumanoid;
  const get = humanoid?.getNormalizedBoneNode?.bind(humanoid)
    ?? humanoid?.getRawBoneNode?.bind(humanoid);
  return {
    available: typeof get === 'function',
    bone(name: HumanBoneName): THREE.Object3D | null {
      if (typeof get !== 'function') return null;
      return get(name);
    },
  };
}

export function applyPose(root: THREE.Object3D, pose: PoseChannels, heightM: number): void {
  // root is the VRM scene; VRM faces +Z after three-vrm normalization
  root.position.set(pose.pos.x, pose.pos.y + pose.hipY * heightM * 0.1, pose.pos.z);
  root.rotation.y = pose.yaw;
  root.rotation.x = 0;

  const rig = humanoidRig(root);
  // Torso flexion: measured on the normalized rig, a positive X rotation
  // bends the body forward (the head moves towards +Z).
  const hips = rig.bone('hips');
  if (hips) {
    hips.rotation.x = pose.lean * LEAN_HIPS;
    hips.rotation.z = pose.sway * 2;
  }
  const spine = rig.bone('spine');
  if (spine) {
    spine.rotation.x = pose.lean * LEAN_SPINE;
    spine.rotation.z = pose.sway * 1.5;
  }
  const chest = rig.bone('chest');
  if (chest) {
    chest.rotation.x = pose.lean * LEAN_CHEST;
    chest.rotation.z = pose.shoulderDrop * 0.6;
  }
  const neck = rig.bone('neck');
  if (neck) {
    neck.rotation.z = pose.headTilt;
    neck.rotation.x = pose.lean * LEAN_NECK;
  }
  const head = rig.bone('head');
  if (head) head.rotation.z = pose.headTilt * 0.5;

  // Arms hang at the sides in the VRM rest pose. `yaw` raises the arm away
  // from the torso (0 = down, 1 = horizontal), `pitch` swings it forward.
  // Measured on the normalized rig: Z raises/lowers the arm (right arm down
  // = +Z), Y swings it forward, X does not move the arm at all.
  const arm = (side: 'left' | 'right', yaw: number, pitch: number, drop: number) => {
    const upper = rig.bone(side === 'left' ? 'leftUpperArm' : 'rightUpperArm');
    if (!upper) return;
    // The right arm points along -X in the rest pose, the left along +X, so
    // mirrored rotations need opposite signs.
    const sign = side === 'left' ? -1 : 1;
    // rest-pose correction: rotate the arm down from the T-pose by ~70deg
    upper.rotation.z = sign * (REST_ARM_DOWN - yaw * REST_ARM_RAISE) + drop * 0.5;
    upper.rotation.y = sign * pitch * REST_ARM_FORWARD;
    upper.rotation.x = 0;
    const lower = rig.bone(side === 'left' ? 'leftLowerArm' : 'rightLowerArm');
    if (lower) {
      // Bend the elbow a little when the arm reaches forward, so pointing and
      // thinking gestures read as a bent arm rather than a stiff plank.
      lower.rotation.y = sign * Math.abs(pitch) * REST_ELBOW;
      lower.rotation.x = 0;
      lower.rotation.z = 0;
    }
  };
  arm('right', pose.rArmYaw, pose.rArmPitch, pose.shoulderDrop);
  arm('left', pose.lArmYaw, pose.lArmPitch, pose.shoulderDrop);

  const hand = (side: 'left' | 'right', open: number) => {
    const h2 = rig.bone(side === 'left' ? 'leftHand' : 'rightHand');
    if (h2) h2.rotation.x = -open * 0.25;
  };
  hand('right', pose.rHand);
  hand('left', pose.lHand);
}

// Arm angles on the normalized rig (radians). The VRM rest pose is a T-pose,
// so the arms must be rotated down towards the hips before gestures apply.
const REST_ARM_DOWN = 1.22;    // ~70deg: arms resting alongside the torso
const REST_ARM_RAISE = 1.05;  // rotation back towards horizontal at full yaw
const REST_ARM_FORWARD = 1.25; // forward swing at full pitch
const REST_ELBOW = 0.45;      // elbow bend at full forward pitch

// Torso flexion per unit of `lean` (radians). A lean of 1 bows the upper body
// forward by roughly 45 degrees in total.
const LEAN_HIPS = 0.55;
const LEAN_SPINE = 0.75;
const LEAN_CHEST = 0.55;
const LEAN_NECK = 0.30;
