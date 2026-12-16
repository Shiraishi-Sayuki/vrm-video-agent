// VRM load + spring bones + look-at + blinking.
import * as THREE from 'three';
import { GLTFLoader } from 'three/examples/jsm/loaders/GLTFLoader.js';
import { VRMLoaderPlugin, VRMUtils, type VRM } from '@pixiv/three-vrm';

export interface VRMHandle {
  vrm: VRM;
  update(delta: number): void;
  /** Re-seat spring-bone state to the current pose (call on shot changes). */
  resetDynamics(): void;
  lookAt(target: THREE.Object3D | null): void;
  setExpression(name: string, weight: number): void;
  clearExpressions(): void;
  dispose(): void;
}

export async function loadVRM(url: string): Promise<VRMHandle> {
  const loader = new GLTFLoader();
  loader.register((parser) => new VRMLoaderPlugin(parser));
  const gltf = await loader.loadAsync(url);
  const vrm = gltf.userData.vrm as VRM | undefined;
  if (!vrm) throw new Error(`no VRM in ${url} (missing VRMLoaderPlugin?)`);
  VRMUtils.removeUnnecessaryVertices(gltf.scene);
  VRMUtils.combineSkeletons(gltf.scene);
  // expose the humanoid rig on the scene root so pose code can address bones
  // by their VRM-standard names instead of guessing raw skeleton names.
  vrm.scene.userData.vrmHumanoid = vrm.humanoid;
  vrm.scene.traverse((o: THREE.Object3D) => {
    o.castShadow = true;
    const mesh = o as THREE.Mesh;
    if (mesh.isMesh) {
      mesh.frustumCulled = false;
      const mat = mesh.material as THREE.Material | THREE.Material[];
      // MToon outline materials are inverted hulls: they must keep BackSide.
      // Forcing FrontSide makes the outline shell cover the character in black.
      const setSide = (m: THREE.Material) => {
        const mtoon = m as THREE.Material & { isOutline?: boolean };
        if (mtoon.isOutline) return;
        m.side = THREE.FrontSide;
      };
      if (Array.isArray(mat)) mat.forEach(setSide); else if (mat) setSide(mat);
    }
  });
  const handle: VRMHandle = {
    vrm,
    update(delta) {
      vrm.update(delta);
    },
    resetDynamics() {
      // Spring bones integrate in world space. When the character moves
      // between shots (or the model is reused), the stored tail positions no
      // longer match the bones, which flings hair/skirt away from the body.
      // Re-seating the state at the current pose prevents that.
      vrm.scene.updateMatrixWorld(true);
      vrm.springBoneManager?.reset();
    },
    lookAt(target) {
      if (vrm.lookAt) vrm.lookAt.target = target;
    },
    setExpression(name, weight) {
      const m = vrm.expressionManager;
      if (!m) return;
      if (m.getExpression(name)) m.setValue(name, weight);
    },
    clearExpressions() {
      const m = vrm.expressionManager;
      if (!m) return;
      for (const e of m.expressions) m.setValue(e.expressionName, 0);
    },
    dispose() {
      VRMUtils.deepDispose(vrm.scene);
    },
  };
  return handle;
}

// ---- procedural idle motion (spring-bone flavor: breathing + sway) ---------
export interface IdleState { t: number; seed: number }

export function idleOffset(state: IdleState, delta: number): { breath: number; sway: number; headBob: number } {
  state.t += delta;
  const w = Math.sin(state.t * 1.9 + state.seed * 0.13);
  const w2 = Math.sin(state.t * 0.7 + state.seed * 0.71);
  return {
    breath: 0.5 + 0.5 * Math.sin(state.t * 1.9),
    sway: 0.02 * w2,
    headBob: 0.008 * w,
  };
}

// ---- blinking --------------------------------------------------------------
export class Blinker {
  private nextBlink: number;
  private blinkT = -1;
  private readonly rand: () => number;
  constructor(seed: number) {
    this.rand = mulberry32Local(seed);
    this.nextBlink = 1.0 + this.rand() * 3.0;
  }
  /** weight 0..1 for both-eye blink at time t (seconds, per-shot local time) */
  weight(t: number): number {
    if (this.blinkT < 0 && t >= this.nextBlink) {
      this.blinkT = t;
      this.nextBlink = t + 1.5 + this.rand() * 3.5;
    }
    if (this.blinkT < 0) return 0;
    const dt = t - this.blinkT;
    const D = 0.16;
    if (dt > D) { this.blinkT = -1; return 0; }
    const u = dt / D;
    return Math.sin(u * Math.PI);
  }
}

function mulberry32Local(seed: number): () => number {
  let a = seed >>> 0;
  return function () {
    a |= 0; a = (a + 0x6d2b79f5) | 0;
    let t = Math.imul(a ^ (a >>> 15), 1 | a);
    t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t;
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
  };
}
