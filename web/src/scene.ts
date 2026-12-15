// 3D space: ground, props (GLB), HDRI/synthetic sky, fog. Deterministic.
import * as THREE from 'three';
import { RGBELoader } from 'three/examples/jsm/loaders/RGBELoader.js';
import { GLTFLoader } from 'three/examples/jsm/loaders/GLTFLoader.js';
import type { ShotPlan, Vec3 } from './types.js';

export interface SceneHandles {
  scene: THREE.Scene;
  envTexture: THREE.Texture | null;
  sun: THREE.DirectionalLight;
  rim: THREE.DirectionalLight | null;
  hemi: THREE.HemisphereLight;
  dispose(): void;
}

const TIME_OF_DAY = {
  dawn: { elev: 8, color: 0xffb27a, ambient: 0x7f8fb3, intensity: 1.5, sky: 0x9fb0d8, ground: 0x5a5548 },
  day: { elev: 55, color: 0xfff4e0, ambient: 0xbfd4ff, intensity: 2.6, sky: 0x87a8e0, ground: 0x6a6a60 },
  evening: { elev: 18, color: 0xff9d5c, ambient: 0x5c6b9e, intensity: 1.8, sky: 0x40507e, ground: 0x3a3630 },
  night: { elev: -6, color: 0x9db4ff, ambient: 0x26304d, intensity: 0.7, sky: 0x0c1226, ground: 0x15161c },
} as const;

export async function loadEnvironment(shot: ShotPlan, fileURL: (p: string) => string): Promise<SceneHandles> {
  const scene = new THREE.Scene();
  const tod = TIME_OF_DAY[shot.atmosphere.time_of_day] ?? TIME_OF_DAY.evening;

  // environment: HDRI when available, else procedural sky gradient
  let envTexture: THREE.Texture | null = null;
  if (shot.hdri) {
    try {
      envTexture = await new RGBELoader().loadAsync(fileURL(shot.hdri));
      envTexture.mapping = THREE.EquirectangularReflectionMapping;
      scene.environment = envTexture;
      scene.background = envTexture;
      scene.backgroundIntensity = 0.55;
    } catch (e) {
      console.warn(`hdri failed (${shot.hdri}): ${e}; using synthetic sky`);
    }
  }
  if (!envTexture) {
    const geo = new THREE.SphereGeometry(60, 24, 16);
    const mat = new THREE.ShaderMaterial({
      side: THREE.BackSide, depthWrite: false,
      uniforms: {
        top: { value: new THREE.Color(tod.sky) },
        bottom: { value: new THREE.Color(tod.sky).lerp(new THREE.Color(tod.ground), 0.55) },
      },
      vertexShader: `varying vec3 vP; void main(){ vP = position; gl_Position = projectionMatrix * modelViewMatrix * vec4(position,1.0); }`,
      fragmentShader: `uniform vec3 top; uniform vec3 bottom; varying vec3 vP;
        void main(){ float h = clamp(vP.y / 60.0 * 0.5 + 0.5, 0.0, 1.0); gl_FragColor = vec4(mix(bottom, top, smoothstep(0.35, 0.75, h)), 1.0); }`,
    });
    scene.add(new THREE.Mesh(geo, mat));
  }

  // ground
  const groundMat = new THREE.MeshStandardMaterial({
    color: new THREE.Color(shot.ground.color), roughness: 0.92, metalness: 0.02,
  });
  const ground = new THREE.Mesh(new THREE.CircleGeometry(shot.ground.size, 48), groundMat);
  ground.rotation.x = -Math.PI / 2;
  ground.receiveShadow = true;
  scene.add(ground);

  // fog
  if (shot.atmosphere.fog > 0.001) {
    scene.fog = new THREE.FogExp2(new THREE.Color(tod.sky).multiplyScalar(0.8), shot.atmosphere.fog);
  }

  // lights: key sun + ambient hemi + optional rim
  const sun = new THREE.DirectionalLight(tod.color, tod.intensity);
  const elevRad = (tod.elev * Math.PI) / 180;
  sun.position.set(Math.cos(elevRad) * 6, Math.max(0.4, Math.sin(elevRad) * 8), 4.0);
  sun.castShadow = true;
  sun.shadow.mapSize.set(1024, 1024);
  sun.shadow.camera.left = -6; sun.shadow.camera.right = 6;
  sun.shadow.camera.top = 6; sun.shadow.camera.bottom = -6;
  scene.add(sun);

  const hemi = new THREE.HemisphereLight(tod.ambient, tod.ground, 0.85);
  scene.add(hemi);

  let rim: THREE.DirectionalLight | null = null;
  if (shot.atmosphere.rim_light) {
    rim = new THREE.DirectionalLight(0xdfe8ff, 1.1);
    rim.position.set(-2.5, 2.4, -3.2);
    scene.add(rim);
  }

  // props
  const loader = new GLTFLoader();
  for (const prop of shot.props) {
    try {
      const gltf = await loader.loadAsync(fileURL(prop.asset));
      const root = gltf.scene;
      root.position.set(prop.position[0], prop.position[1], prop.position[2]);
      root.rotation.y = (prop.rotation_y_deg * Math.PI) / 180;
      root.scale.set(prop.scale[0], prop.scale[1], prop.scale[2]);
      root.traverse((o) => {
        const m = o as THREE.Mesh;
        if (m.isMesh) { m.castShadow = true; m.receiveShadow = true; }
      });
      scene.add(root);
    } catch (e) {
      console.warn(`prop failed (${prop.asset}): ${e}`);
    }
  }

  return {
    scene, envTexture, sun, rim, hemi,
    dispose() {
      scene.traverse((o) => {
        const m = o as THREE.Mesh;
        if (m.geometry) m.geometry.dispose();
        const mat = m.material as THREE.Material | THREE.Material[] | undefined;
        if (Array.isArray(mat)) mat.forEach((x) => x.dispose());
        else mat?.dispose();
      });
      envTexture?.dispose();
    },
  };
}

export function exposureFor(shot: ShotPlan): number {
  return shot.atmosphere.exposure;
}

export function sunDirection(tod: string): Vec3 {
  const t = TIME_OF_DAY[tod as keyof typeof TIME_OF_DAY] ?? TIME_OF_DAY.evening;
  const elevRad = (t.elev * Math.PI) / 180;
  return [Math.cos(elevRad), Math.max(0.1, Math.sin(elevRad)), 0.5];
}
