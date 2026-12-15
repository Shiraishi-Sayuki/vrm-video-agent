// Post FX: vignette + film grain + gentle lift, one fullscreen pass.
// Deterministic: grain time is quantized per frame by the caller.
import * as THREE from 'three';
import type { ShotPlan } from './types.js';

export interface PostFX {
  tick(time: number): void;
  render(scene: THREE.Scene, cam: THREE.Camera): void;
  dispose(): void;
}

export function makePostPlane(renderer: THREE.WebGLRenderer, shot: ShotPlan): PostFX {
  const rtScene = new THREE.Scene();
  const rtCam = new THREE.OrthographicCamera(-1, 1, 1, -1, 0, 1);
  // size to the drawing buffer; three.js clamps to the actual canvas size
  const size = renderer.getDrawingBufferSize(new THREE.Vector2());
  const target = new THREE.WebGLRenderTarget(Math.max(1, size.x), Math.max(1, size.y), {
    minFilter: THREE.LinearFilter, magFilter: THREE.LinearFilter,
  });
  const mat = new THREE.ShaderMaterial({
    uniforms: {
      tDiffuse: { value: target.texture },
      uVignette: { value: shot.atmosphere.vignette },
      uGrain: { value: shot.atmosphere.grain },
      uTime: { value: 0 },
      uExposure: { value: shot.atmosphere.exposure },
      uLift: { value: new THREE.Vector3(0.0, 0.0, 0.01) },
    },
    vertexShader: `varying vec2 vUv; void main(){ vUv = uv; gl_Position = vec4(position.xy, 0.0, 1.0); }`,
    fragmentShader: `
      uniform sampler2D tDiffuse; uniform float uVignette; uniform float uGrain;
      uniform float uTime; uniform float uExposure; uniform vec3 uLift;
      varying vec2 vUv;
      float hash(vec2 p){ return fract(sin(dot(p, vec2(127.1, 311.7))) * 43758.5453); }
      void main(){
        vec2 uv = vUv;
        vec3 c = texture2D(tDiffuse, uv).rgb * uExposure;
        vec2 d = uv - 0.5;
        float vig = 1.0 - uVignette * dot(d, d) * 1.6;
        c *= clamp(vig, 0.0, 1.0);
        float g = (hash(uv * vec2(1920.0, 1080.0) + uTime) - 0.5) * uGrain;
        c += g;
        c = max(c + uLift, 0.0);
        gl_FragColor = vec4(c, 1.0);
      }`,
  });
  const quad = new THREE.Mesh(new THREE.PlaneGeometry(2, 2), mat);
  rtScene.add(quad);
  const uTime = mat.uniforms.uTime!;
  return {
    tick(time) { uTime.value = time; },
    render(scene, cam) {
      renderer.setRenderTarget(target);
      renderer.render(scene, cam);
      renderer.setRenderTarget(null);
      renderer.render(rtScene, rtCam);
    },
    dispose() { target.dispose(); mat.dispose(); quad.geometry.dispose(); },
  };
}
