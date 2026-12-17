import test from 'node:test';
import assert from 'node:assert/strict';
import { loadEnvironment } from '../dist/scene.js';

const node = (id, kind, extra = {}) => ({
  id, kind, role: id, asset: null, position: [1, 2, -3], rotation: [10, 20, 30],
  scale: [2, 3, 4], color: '#345678', roughness: 0.7, metalness: 0.1,
  emissive: null, emissive_intensity: 0, opacity: 1,
  cast_shadow: true, receive_shadow: true, tags: ['smoke'], ...extra,
});

const graph = () => ({
  sky: { top_color: '#101820', horizon_color: '#283848', bottom_color: '#080a10' },
  ground: { size: 18, color: '#182028', roughness: 0.8, metalness: 0.1 },
  lighting: {
    key_color: '#ffd2a1', key_intensity: 2.75, key_position: [3, 5, 4],
    fill_color: '#729bc8', fill_intensity: 0.65,
    rim_color: '#65e6c4', rim_intensity: 1.45, rim_position: [-3, 3, -2],
  },
  atmosphere: {
    fog: 0.01, exposure: 1.2, time_of_day: 'night', bloom: 0.2,
    vignette: 0.2, grain: 0, dof: false, rim_light: true,
  },
  nodes: [node('box', 'box'), node('cylinder', 'cylinder'), node('sphere', 'sphere'), node('torus', 'torus')],
});

test('generated graph instantiates all primitives, transforms, and explicit lights', async () => {
  const sceneGraph = graph();
  const env = await loadEnvironment({
    scene_graph: sceneGraph,
    atmosphere: sceneGraph.atmosphere,
    ground: { size: 99, color: '#ff0000' },
    hdri: '/definitely/not/used.hdr',
    props: [{ asset: '/definitely/not/used.glb', position: [0, 0, 0], rotation_y_deg: 0, scale: [1, 1, 1] }],
  }, (path) => path);
  try {
    for (const kind of ['box', 'cylinder', 'sphere', 'torus']) {
      const object = env.scene.getObjectByName(kind);
      assert(object, `${kind} missing`);
      assert.deepEqual(object.scale.toArray(), [2, 3, 4]);
      assert.deepEqual(object.position.toArray(), [1, 2, -3]);
      assert.equal(object.userData.sceneNode.id, kind);
    }
    assert.equal(env.sun.intensity, 2.75);
    assert.deepEqual(env.sun.position.toArray(), [3, 5, 4]);
    assert.equal(env.hemi.intensity, 0.65);
    assert.equal(env.rim.intensity, 1.45);
    assert.deepEqual(env.rim.position.toArray(), [-3, 3, -2]);
    assert.equal(env.envTexture, null);
    assert.equal(env.scene.getObjectByName('ground').geometry.parameters.radius, 18);
    assert(!env.scene.children.some((child) => child.name === '/definitely/not/used.glb'));
  } finally {
    env.dispose();
  }
});

test('legacy scenes still build when no generated graph is supplied', async () => {
  const atmosphere = {
    fog: 0, exposure: 1, time_of_day: 'day', bloom: 0,
    vignette: 0, grain: 0, dof: false, rim_light: false,
  };
  const env = await loadEnvironment({
    scene_graph: null,
    atmosphere,
    ground: { size: 12, color: '#303840', roughness: 0.9, metalness: 0 },
    hdri: null,
    props: [],
  }, (path) => path);
  try {
    assert.equal(env.scene.getObjectByName('ground').geometry.parameters.radius, 12);
    assert.equal(env.rim, null);
    assert.equal(env.envTexture, null);
    assert(env.scene.children.length >= 3); // sky, ground, sun, hemisphere
  } finally {
    env.dispose();
  }
});
