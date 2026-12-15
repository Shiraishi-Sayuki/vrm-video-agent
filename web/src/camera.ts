// Camera: framing presets, dolly/orbit/pan/tilt moves, rule-of-thirds look-at.
import * as THREE from 'three';
import type { CameraPlan, Vec3 } from './types.js';
import { smoothstep } from './types.js';

export class ShotCamera {
  private cam: THREE.PerspectiveCamera;
  constructor(aspect: number, fov: number) {
    this.cam = new THREE.PerspectiveCamera(fov, aspect, 0.05, 200);
  }
  get object(): THREE.PerspectiveCamera { return this.cam; }

  /** Place + orient for local shot time t (seconds) and shot duration. */
  update(plan: CameraPlan, t: number, duration: number, focus: THREE.Vector3 | null): void {
    const u = duration > 0 ? smoothstep(t / duration) : 0;
    const from = plan.from_pos ?? [0, 1.5, 4];
    const to = plan.to_pos ?? from;
    let pos: THREE.Vector3;
    if (plan.move === 'orbit') {
      const a0 = Math.atan2(from[0]! - 0, from[2]! - 0);
      const a1 = a0 + (plan.orbit_deg * Math.PI) / 180;
      const r0 = Math.hypot(from[0]!, from[2]!);
      const r1 = Math.hypot(to[0]!, to[2]!);
      const a = a0 + (a1 - a0) * u;
      const r = r0 + (r1 - r0) * u;
      const h = from[1]! + (to[1]! - from[1]!) * u;
      pos = new THREE.Vector3(Math.sin(a) * r, h, Math.cos(a) * r);
    } else if (plan.move === 'pan') {
      pos = new THREE.Vector3(from[0]! + (to[0]! - from[0]!) * u, from[1]!, from[2]!);
    } else if (plan.move === 'tilt') {
      pos = new THREE.Vector3(from[0]!, from[1]! + (to[1]! - from[1]!) * u, from[2]!);
    } else {
      pos = new THREE.Vector3(
        from[0]! + (to[0]! - from[0]!) * u,
        from[1]! + (to[1]! - from[1]!) * u,
        from[2]! + (to[2]! - from[2]!) * u);
    }
    this.cam.position.copy(pos);

    // look-at: explicit target, else focus subject, else straight ahead;
    // rule of thirds: offset target slightly up-frame
    const target = plan.look_at
      ? new THREE.Vector3(plan.look_at[0], plan.look_at[1], plan.look_at[2])
      : focus ?? new THREE.Vector3(0, 1.4, 0);
    if (plan.move === 'orbit' || plan.move === 'dolly_in' || plan.move === 'dolly_out') {
      target.y += 0.08;
    }
    this.cam.lookAt(target);
    if (plan.fov != null && Math.abs(this.cam.fov - plan.fov) > 1e-3) {
      this.cam.fov = plan.fov;
      this.cam.updateProjectionMatrix();
    }
  }
}

export function headPosition(root: THREE.Object3D | null, fallback: Vec3): THREE.Vector3 {
  if (!root) return new THREE.Vector3(fallback[0], fallback[1], fallback[2]);
  const head = findByNameIncludes(root, 'head');
  if (head) {
    const v = new THREE.Vector3();
    head.getWorldPosition(v);
    return v;
  }
  return new THREE.Vector3(fallback[0], fallback[1], fallback[2]);
}

function findByNameIncludes(root: THREE.Object3D, needle: string): THREE.Object3D | null {
  let found: THREE.Object3D | null = null;
  root.traverse((o) => {
    if (found) return;
    if ((o as THREE.Bone).isBone && o.name.toLowerCase().includes(needle)) found = o;
  });
  return found;
}
