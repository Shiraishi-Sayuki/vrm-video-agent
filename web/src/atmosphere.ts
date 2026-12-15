// Atmosphere: lighting rig per time of day; grading tweaks are applied in
// postfx. Deterministic, no textures needed.
import * as THREE from 'three';
import type { ShotPlan } from './types.js';

export interface Rig {
  key: THREE.DirectionalLight;
  fill: THREE.HemisphereLight;
  rim: THREE.DirectionalLight | null;
}

export function applyRig(shot: ShotPlan, rig: Rig, rootPos: THREE.Vector3): void {
  const tod = shot.atmosphere.time_of_day;
  const cfg = {
    dawn: { elev: 8, key: 0xffb27a, keyI: 1.5, fill: 0x7f8fb3, fillI: 0.8 },
    day: { elev: 55, key: 0xfff4e0, keyI: 2.6, fill: 0xbfd4ff, fillI: 0.9 },
    evening: { elev: 18, key: 0xff9d5c, keyI: 1.8, fill: 0x5c6b9e, fillI: 0.7 },
    night: { elev: -6, key: 0x9db4ff, keyI: 0.7, fill: 0x26304d, fillI: 0.5 },
  }[tod] ?? { elev: 18, key: 0xff9d5c, keyI: 1.8, fill: 0x5c6b9e, fillI: 0.7 };
  const elevRad = (cfg.elev * Math.PI) / 180;
  rig.key.color = new THREE.Color(cfg.key);
  rig.key.intensity = cfg.keyI;
  rig.key.position.set(
    rootPos.x + Math.cos(elevRad) * 5,
    Math.max(0.5, Math.sin(elevRad) * 7),
    rootPos.z + 3.5);
  rig.fill.color = new THREE.Color(cfg.fill);
  rig.fill.intensity = cfg.fillI;
  if (rig.rim) {
    rig.rim.position.set(rootPos.x - 2.5, 2.4, rootPos.z - 3.2);
    rig.rim.intensity = shot.atmosphere.rim_light ? 1.1 : 0;
  }
}
