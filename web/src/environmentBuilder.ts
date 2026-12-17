// Instantiate agent-authored scene nodes. No prose interpretation or code execution.
import * as THREE from 'three';
import { GLTFLoader } from 'three/examples/jsm/loaders/GLTFLoader.js';
import type { SceneNode } from './types.js';

function primitiveGeometry(node: SceneNode): THREE.BufferGeometry {
  switch (node.kind) {
    case 'box': return new THREE.BoxGeometry(1, 1, 1);
    case 'cylinder': return new THREE.CylinderGeometry(0.5, 0.5, 1, 32);
    case 'sphere': return new THREE.SphereGeometry(0.5, 32, 20);
    case 'torus': return new THREE.TorusGeometry(0.5, 0.12, 12, 48);
    default: throw new Error(`${node.kind} is not primitive geometry`);
  }
}

function applyTransform(root: THREE.Object3D, node: SceneNode): void {
  root.name = node.id;
  root.position.set(node.position[0], node.position[1], node.position[2]);
  root.rotation.set(
    THREE.MathUtils.degToRad(node.rotation[0]),
    THREE.MathUtils.degToRad(node.rotation[1]),
    THREE.MathUtils.degToRad(node.rotation[2]),
    'XYZ',
  );
  root.scale.set(node.scale[0], node.scale[1], node.scale[2]);
  root.userData.sceneNode = { id: node.id, role: node.role, tags: node.tags };
}

export async function instantiateSceneNode(
  node: SceneNode,
  fileURL: (path: string) => string,
  loader: GLTFLoader,
): Promise<THREE.Object3D> {
  if (node.kind === 'asset') {
    if (!node.asset) throw new Error(`asset node ${node.id} has no asset path`);
    const gltf = await loader.loadAsync(fileURL(node.asset));
    const root = gltf.scene;
    applyTransform(root, node);
    root.traverse((object) => {
      const mesh = object as THREE.Mesh;
      if (mesh.isMesh) {
        mesh.castShadow = node.cast_shadow;
        mesh.receiveShadow = node.receive_shadow;
      }
    });
    return root;
  }

  const material = new THREE.MeshStandardMaterial({
    color: new THREE.Color(node.color),
    roughness: node.roughness,
    metalness: node.metalness,
    emissive: new THREE.Color(node.emissive ?? '#000000'),
    emissiveIntensity: node.emissive_intensity,
    transparent: node.opacity < 1,
    opacity: node.opacity,
    depthWrite: node.opacity >= 1,
  });
  const mesh = new THREE.Mesh(primitiveGeometry(node), material);
  mesh.castShadow = node.cast_shadow;
  mesh.receiveShadow = node.receive_shadow;
  applyTransform(mesh, node);
  return mesh;
}
