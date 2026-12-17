// Shared plan types (mirror of src/vrm_video/schema.py, JSON form).
export interface Vec3 { 0: number; 1: number; 2: number }

export interface CameraPlan {
  preset: string;
  move: 'static' | 'dolly_in' | 'dolly_out' | 'orbit' | 'pan' | 'tilt';
  from_pos: Vec3 | null;
  to_pos: Vec3 | null;
  look_at: Vec3 | null;
  orbit_deg: number;
  fov: number | null;
}

export interface WordTiming { word: string; start: number; end: number; viseme?: string | null }

export interface GestureClip {
  name: string;
  start: number;
  end: number;
  hand: 'right' | 'left' | 'both';
}

export interface CharacterTrack {
  character_id: string;
  path: Vec3[];
  /** Standing position when the character does not walk. */
  position: Vec3 | null;
  emotions: [number, number, string][];
  gestures: GestureClip[];
  line: string | null;
  audio: { wav: string; duration: number; offset: number; engine: string; voice: string; sample_rate: number } | null;
  words: WordTiming[];
  blink_seed: number;
  vrm: string | null;
  look_at: string | null;
}

export interface SfxClip { name: string; start: number; end: number; gain_db: number }

export interface PropSpec {
  asset: string;
  position: Vec3;
  rotation_y_deg: number;
  scale: Vec3;
}

export interface AtmosphereSpec {
  fog: number; exposure: number; time_of_day: 'dawn' | 'day' | 'evening' | 'night';
  bloom: number; vignette: number; grain: number; dof: boolean; rim_light: boolean;
}

export interface SceneContextSpec {
  description: string; location: string; mood: string; style: string;
}

export interface SkySpec { top_color: string; horizon_color: string; bottom_color: string }

export interface GroundSpec {
  size: number; color: string; roughness: number; metalness: number;
}

export interface LightingSpec {
  key_color: string; key_intensity: number; key_position: Vec3;
  fill_color: string; fill_intensity: number;
  rim_color: string; rim_intensity: number; rim_position: Vec3;
}

export interface SceneNode {
  id: string;
  kind: 'box' | 'cylinder' | 'sphere' | 'torus' | 'asset';
  role: string;
  asset: string | null;
  position: Vec3;
  rotation: Vec3;
  scale: Vec3;
  color: string;
  roughness: number;
  metalness: number;
  emissive: string | null;
  emissive_intensity: number;
  opacity: number;
  cast_shadow: boolean;
  receive_shadow: boolean;
  tags: string[];
}

export interface SceneGraph {
  sky: SkySpec;
  ground: GroundSpec;
  lighting: LightingSpec;
  atmosphere: AtmosphereSpec;
  nodes: SceneNode[];
}

export interface ShotPlan {
  id: string;
  index: number;
  beat_id: string;
  start: number;
  duration: number;
  transition_in: 'cut' | 'crossfade';
  transition_duration: number;
  camera: CameraPlan;
  scene_context?: SceneContextSpec;
  scene_graph?: SceneGraph | null;
  visual_intent?: string | null;
  environment: 'studio' | 'outdoor' | 'abstract' | 'custom';
  hdri: string | null;
  props: PropSpec[];
  ground: GroundSpec;
  atmosphere: AtmosphereSpec;
  tracks: CharacterTrack[];
  sfx: SfxClip[];
  title: string | null;
  caption: string | null;
  seed: number;
}

export interface PlanPayload {
  meta: {
    project: {
      title: string; resolution: [number, number]; fps: number; seed: number;
      tts: Record<string, unknown>; render: Record<string, unknown>;
    };
    scene: Record<string, unknown>;
    music: string | null;
    captions: { shot_id: string; start: number; end: number; text: string }[];
    total_duration: number;
  };
  shots: ShotPlan[];
  assets: Record<string, string>;
}

export interface RenderSummary {
  [shotId: string]: { frames: number; duration: number; ms: number };
}

export const clamp01 = (x: number): number => (x < 0 ? 0 : x > 1 ? 1 : x);
export const smoothstep = (x: number): number => { const t = clamp01(x); return t * t * (3 - 2 * t); };
export const lerp = (a: number, b: number, t: number): number => a + (b - a) * t;
export function mulberry32(seed: number): () => number {
  let a = seed >>> 0;
  return function () {
    a |= 0; a = (a + 0x6d2b79f5) | 0;
    let t = Math.imul(a ^ (a >>> 15), 1 | a);
    t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t;
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
  };
}
