// Environment instantiation: generated scene graphs plus legacy HDRI/prop plans.
import * as THREE from 'three';
import { RGBELoader } from 'three/examples/jsm/loaders/RGBELoader.js';
import { GLTFLoader } from 'three/examples/jsm/loaders/GLTFLoader.js';
import { instantiateSceneNode } from './environmentBuilder.js';
import type { GroundSpec, SceneGraph, ShotPlan, SkySpec, Vec3 } from './types.js';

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

function addSky(scene: THREE.Scene, sky: SkySpec, groundSize: number): void {
  const radius = Math.max(60, Math.min(400, groundSize * 1.5));
  const geometry = new THREE.SphereGeometry(radius, 32, 20);
  const material = new THREE.ShaderMaterial({
    side: THREE.BackSide,
    depthWrite: false,
    uniforms: {
      top: { value: new THREE.Color(sky.top_color) },
      horizon: { value: new THREE.Color(sky.horizon_color) },
      bottom: { value: new THREE.Color(sky.bottom_color) },
    },
    vertexShader: `varying vec3 vP; void main(){ vP = position; gl_Position = projectionMatrix * modelViewMatrix * vec4(position,1.0); }`,
    fragmentShader: `uniform vec3 top; uniform vec3 horizon; uniform vec3 bottom; varying vec3 vP;
      void main(){
        float h = normalize(vP).y;
        vec3 low = mix(bottom, horizon, smoothstep(-0.55, 0.02, h));
        vec3 color = mix(low, top, smoothstep(0.0, 0.82, h));
        gl_FragColor = vec4(color, 1.0);
      }`,
  });
  scene.add(new THREE.Mesh(geometry, material));
}

function addGround(scene: THREE.Scene, groundSpec: GroundSpec): void {
  const material = new THREE.MeshStandardMaterial({
    color: new THREE.Color(groundSpec.color),
    roughness: groundSpec.roughness ?? 0.92,
    metalness: groundSpec.metalness ?? 0.02,
  });
  const ground = new THREE.Mesh(new THREE.CircleGeometry(groundSpec.size, 64), material);
  ground.rotation.x = -Math.PI / 2;
  ground.receiveShadow = true;
  ground.name = 'ground';
  scene.add(ground);
}

function configureShadow(sun: THREE.DirectionalLight, graph?: SceneGraph): void {
  let radius = 6;
  if (graph) {
    for (const node of graph.nodes) {
      radius = Math.max(
        radius,
        Math.abs(node.position[0]) + Math.abs(node.scale[0]),
        Math.abs(node.position[2]) + Math.abs(node.scale[2]),
      );
    }
    radius = Math.min(40, radius);
  }
  sun.castShadow = true;
  sun.shadow.mapSize.set(1024, 1024);
  sun.shadow.camera.left = -radius;
  sun.shadow.camera.right = radius;
  sun.shadow.camera.top = radius;
  sun.shadow.camera.bottom = -radius;
  sun.shadow.camera.near = 0.1;
  sun.shadow.camera.far = 200;
  sun.shadow.camera.updateProjectionMatrix();
  sun.shadow.bias = -0.0003;
}

function handles(
  scene: THREE.Scene,
  envTexture: THREE.Texture | null,
  sun: THREE.DirectionalLight,
  rim: THREE.DirectionalLight | null,
  hemi: THREE.HemisphereLight,
): SceneHandles {
  return {
    scene, envTexture, sun, rim, hemi,
    dispose() {
      scene.traverse((object) => {
        const mesh = object as THREE.Mesh;
        if (mesh.geometry) mesh.geometry.dispose();
        const material = mesh.material as THREE.Material | THREE.Material[] | undefined;
        if (Array.isArray(material)) material.forEach((item) => item.dispose());
        else material?.dispose();
      });
      envTexture?.dispose();
    },
  };
}

async function loadGenerated(
  graph: SceneGraph,
  fileURL: (path: string) => string,
): Promise<SceneHandles> {
  const scene = new THREE.Scene();
  addSky(scene, graph.sky, graph.ground.size);
  addGround(scene, graph.ground);
  if (graph.atmosphere.fog > 0.001) {
    scene.fog = new THREE.FogExp2(new THREE.Color(graph.sky.horizon_color), graph.atmosphere.fog);
  }

  const light = graph.lighting;
  const sun = new THREE.DirectionalLight(new THREE.Color(light.key_color), light.key_intensity);
  sun.position.set(light.key_position[0], light.key_position[1], light.key_position[2]);
  configureShadow(sun, graph);
  scene.add(sun);

  const hemi = new THREE.HemisphereLight(
    new THREE.Color(light.fill_color), new THREE.Color(graph.ground.color), light.fill_intensity,
  );
  scene.add(hemi);

  let rim: THREE.DirectionalLight | null = null;
  if (light.rim_intensity > 0) {
    rim = new THREE.DirectionalLight(new THREE.Color(light.rim_color), light.rim_intensity);
    rim.position.set(light.rim_position[0], light.rim_position[1], light.rim_position[2]);
    scene.add(rim);
  }

  const loader = new GLTFLoader();
  for (const node of graph.nodes) {
    try {
      scene.add(await instantiateSceneNode(node, fileURL, loader));
    } catch (error) {
      console.warn(`scene node failed (${node.id}): ${error}`);
    }
  }
  return handles(scene, null, sun, rim, hemi);
}

async function loadLegacy(shot: ShotPlan, fileURL: (path: string) => string): Promise<SceneHandles> {
  const scene = new THREE.Scene();
  const tod = TIME_OF_DAY[shot.atmosphere.time_of_day] ?? TIME_OF_DAY.evening;

  let envTexture: THREE.Texture | null = null;
  if (shot.hdri) {
    try {
      envTexture = await new RGBELoader().loadAsync(fileURL(shot.hdri));
      envTexture.mapping = THREE.EquirectangularReflectionMapping;
      scene.environment = envTexture;
      scene.background = envTexture;
      scene.backgroundIntensity = 0.55;
    } catch (error) {
      console.warn(`hdri failed (${shot.hdri}): ${error}; using synthetic sky`);
    }
  }
  if (!envTexture) {
    addSky(scene, {
      top_color: `#${tod.sky.toString(16).padStart(6, '0')}`,
      horizon_color: `#${tod.sky.toString(16).padStart(6, '0')}`,
      bottom_color: `#${tod.ground.toString(16).padStart(6, '0')}`,
    }, shot.ground.size);
  }
  addGround(scene, shot.ground);
  if (shot.atmosphere.fog > 0.001) {
    scene.fog = new THREE.FogExp2(new THREE.Color(tod.sky).multiplyScalar(0.8), shot.atmosphere.fog);
  }

  const sun = new THREE.DirectionalLight(tod.color, tod.intensity);
  const elevRad = (tod.elev * Math.PI) / 180;
  sun.position.set(Math.cos(elevRad) * 6, Math.max(0.4, Math.sin(elevRad) * 8), 4.0);
  configureShadow(sun);
  scene.add(sun);
  const hemi = new THREE.HemisphereLight(tod.ambient, tod.ground, 0.85);
  scene.add(hemi);

  let rim: THREE.DirectionalLight | null = null;
  if (shot.atmosphere.rim_light) {
    rim = new THREE.DirectionalLight(0xdfe8ff, 1.1);
    rim.position.set(-2.5, 2.4, -3.2);
    scene.add(rim);
  }

  const loader = new GLTFLoader();
  for (const prop of shot.props) {
    try {
      const gltf = await loader.loadAsync(fileURL(prop.asset));
      const root = gltf.scene;
      root.position.set(prop.position[0], prop.position[1], prop.position[2]);
      root.rotation.y = (prop.rotation_y_deg * Math.PI) / 180;
      root.scale.set(prop.scale[0], prop.scale[1], prop.scale[2]);
      root.traverse((object) => {
        const mesh = object as THREE.Mesh;
        if (mesh.isMesh) { mesh.castShadow = true; mesh.receiveShadow = true; }
      });
      scene.add(root);
    } catch (error) {
      console.warn(`prop failed (${prop.asset}): ${error}`);
    }
  }
  return handles(scene, envTexture, sun, rim, hemi);
}

export async function loadEnvironment(shot: ShotPlan, fileURL: (path: string) => string): Promise<SceneHandles> {
  // A generated graph is a complete environment, not an overlay on the legacy
  // scene. This branch prevents duplicate ground/lights/props and z-fighting.
  return shot.scene_graph ? loadGenerated(shot.scene_graph, fileURL) : loadLegacy(shot, fileURL);
}

export function exposureFor(shot: ShotPlan): number {
  return shot.atmosphere.exposure;
}

export function sunDirection(tod: string): Vec3 {
  const value = TIME_OF_DAY[tod as keyof typeof TIME_OF_DAY] ?? TIME_OF_DAY.evening;
  const elevRad = (value.elev * Math.PI) / 180;
  return [Math.cos(elevRad), Math.max(0.1, Math.sin(elevRad)), 0.5];
}
