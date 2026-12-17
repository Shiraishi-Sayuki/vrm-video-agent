# vrm-video-agent

Turn a structured screenplay (YAML) into a rendered VRM character video
(MP4/WebM): an **agent-designed 3D environment**, character movement, gestures,
TTS voice lines, atmosphere, editing, and an automated review/correction loop.

The agent does not choose a stock studio/outdoor preset. It translates the
story's context into an original, typed scene graph (layout, primitive/asset
nodes, materials, sky, lighting, and atmosphere). Compilation and rendering are
deterministic; no LLM or screenplay-supplied code runs inside the renderer.

```
story context ─▶ agent-designed scene graph ─▶ context preview (no TTS)
                                                    │
screenplay.yaml ─▶ ingest ─▶ compile graph ─▶ plan ─▶ TTS ─▶ align
                                                    │
                                              render (Chromium+WebGL)
                                                    │
                              frames/ ─▶ edit (ffmpeg) ─▶ final.mp4
                                                    │
                              review.json ◀─ QA ── correct (max 2 loops)
```

## Quickstart

```bash
# 1. Python side
pip install -e ".[tts,dev]"          # + piper-tts for offline voice
python -m playwright install chromium
python -m playwright install-deps chromium   # linux system libs

# 2. Renderer side (three.js + Playwright driver)
npm --prefix web install
npm --prefix web run build            # tsc + esbuild -> web/dist/bundle.js

# 3. Samples (SFX/music plus a legacy HDRI; generated procedurally)
vrm-video sample-assets --root .

# 4. Inspect the example's original scene graph (no TTS/WebGL)
vrm-video context examples/screenplay.yaml -o build
# -> build/scene-context.{json,md,html}

# 5. Build the example video
vrm-video build examples/screenplay.yaml -o build
# -> build/plan.json, build/frames/, build/video/final.mp4, build/review.json
```

Lower-level commands:

```bash
vrm-video context examples/screenplay.yaml  # generated scene JSON/Markdown/HTML
vrm-video context examples/screenplay.yaml --json  # resolved graph to stdout
vrm-video doctor examples/screenplay.yaml   # environment readiness + graph checks
vrm-video render examples/screenplay.yaml   # frames only (reuses plan)
vrm-video edit examples/screenplay.yaml     # concat encoded shots
vrm-video review examples/screenplay.yaml   # QA + auto-fix plan
```

## Screenplay format

See `examples/screenplay.yaml` for a complete original environment. Shape:

```yaml
project:    # title, resolution, fps, seed, tts chain, render + edit + review opts
characters: # id, vrm path, voice, default_emotion
scene:
  context:  # the agent's creative brief, not a renderer-side text prompt
    location: "A tiny observatory library at night"
    description: "An intimate circular room with a luminous astronomical index."
    mood: "welcoming, curious"
    style: "stylized cinematic miniature"
  graph:    # the agent's concrete, original environment design
    sky: { top_color: "#08101f", horizon_color: "#243754", bottom_color: "#0b0d14" }
    ground: { size: 18, color: "#111923", roughness: 0.76, metalness: 0.12 }
    lighting:
      key_color: "#ffd2a1"
      key_intensity: 2.4
      key_position: [3.5, 5.5, 4.0]
      fill_color: "#729bc8"
      fill_intensity: 0.75
      rim_color: "#65e6c4"
      rim_intensity: 1.6
      rim_position: [-3.0, 3.0, -2.0]
    atmosphere: { fog: 0.012, exposure: 1.25, bloom: 0.28, vignette: 0.26, grain: 0.03 }
    nodes:
      - id: rear-wall               # stable ID used by per-beat edits
        kind: box                   # box | cylinder | sphere | torus | asset
        role: "observatory backdrop"
        position: [0, 1.5, -2.6]
        rotation: [0, 0, 0]         # XYZ Euler degrees
        scale: [6.4, 3.0, 0.16]     # unit primitive dimensions in metres
        color: "#172231"
        tags: [architecture, background]
      - id: index-ring
        kind: torus
        role: "luminous story anchor"
        position: [0, 1.65, -2.35]
        scale: [2.4, 2.4, 2.4]
        color: "#64d8cb"
        emissive: "#64d8cb"
        emissive_intensity: 1.8
        cast_shadow: false
beats:      # one beat = one shot
  - id: b1
    shot: wide                     # wide|medium|close_up|extreme_close_up|over_shoulder|two_shot
    visual_intent: "Reveal the ring, then bring attention to the arriving host."
    camera: { move: dolly_in }     # static|dolly_in|dolly_out|orbit|pan|tilt
    character: hero
    action: walk_to                # optional; target: [x,y,z]
    target: [0, 0, 0.6]
    emotion: happy                 # neutral|happy|sad|angry|surprised|relaxed|thoughtful
    gesture: wave                  # see motion/gestures.py for the library
    line: "Hello!"                 # TTS text; duration derives from audio
    sfx: [footsteps]               # procedural WAVs from examples/assets
    duration: auto                 # or seconds (never shorter than the line)
```

Durations marked `auto` are computed from the synthesized audio (line) plus
walk time and gesture windows, so the timeline is always in sync with speech.

## Context-driven environment builder

There are two distinct steps:

1. **Agent design:** interpret the user's story, location, mood, style, action,
   and camera intent; then write `scene.context`, `scene.graph`, and each
   beat's `visual_intent`. Do not merely name an existing environment.
2. **Deterministic execution:** `render/scene_env.py` compiles the graph and
   per-beat edits before TTS. The WebGL renderer instantiates exactly that
   concrete JSON. Prose is not reinterpreted during rendering and YAML cannot
   inject executable scene code.

### Nodes, scale, and layout

- `box`, `cylinder`, `sphere`, and `torus` are procedural unit geometry scaled
  in metres. A box scale of `[6, 3, .15]` is 6 m wide, 3 m high, and 15 cm deep.
- `asset` loads a local GLB/GLTF through `asset: path/to/object.glb`; its
  embedded materials are retained. Asset paths are resolved and checked before
  TTS, and recorded in the plan's asset inventory.
- `position`, `rotation`, `scale`, material, shadow, opacity, `role`, and `tags`
  are explicit data. Node IDs must be unique and use letters, digits, `_`, `.`,
  or `-`. Scale components must be positive.
- Ground is y=0 and +Y is up. Characters face +Z and the default camera sits on
  the +Z side. Put walls/backdrops behind the subject at negative Z, and preserve a
  clear walking/camera corridor around the performance target.
- Generated `lighting` is world-space and is not overwritten by the legacy
  time-of-day follow rig. `lighting.rim_intensity: 0` disables the rim.

### Per-beat environment edits

Every beat inherits a deep copy of the **base** graph; edits are not cumulative
from the previous beat. This keeps unchanged scenery stable. Use explicit
operations:

```yaml
beats:
  - id: discovery
    visual_intent: "The room becomes more reflective as the idea emerges."
    scene:
      context: { mood: "reflective and precise" }  # partial context update
      lighting: { key_intensity: 1.7 }            # other light fields inherit
      update:
        - id: index-ring
          color: "#b69df2"
          emissive: "#b69df2"
      add:
        - id: idea-light
          kind: sphere
          position: [-1.25, 1.8, -1.1]
          scale: [0.16, 0.16, 0.16]
          emissive: "#b69df2"
          emissive_intensity: 2.5
      remove: [old-prop-id]
  # For a completely different location, use scene.replace: {sky: ..., ground: ...,
  # lighting: ..., atmosphere: ..., nodes: [...]} instead of incremental edits.
```

Override order is `replace` → `remove` → `update` → `add`. Missing update/remove
IDs, duplicate additions, and ambiguous operations fail before voice synthesis.

### Inspect before speaking or rendering

```bash
vrm-video context examples/screenplay.yaml -o build
```

This runs no TTS and no WebGL. It writes:

- `scene-context.json`: fully resolved base/per-beat graphs, cameras, subjects,
  walk paths, bounds, materials, lighting, and coordinate conventions;
- `scene-context.md`: an agent-friendly creative/spatial brief;
- `scene-context.html`: a self-contained top-down schematic for every beat.

Use `vrm-video context ... --json` for stdout. The diagrams are **not final
renders** and do not validate lip-sync, spring bones, animation timing, or final
image quality. Inspect real frames after `build` as well.

### Legacy scenes

Old `environment: studio|outdoor|abstract|custom`, `hdri`, and `props` scenes
remain supported. When `scene.graph` is present, the generated graph is the
complete environment and those legacy visual fields are not instantiated, so
there is no duplicate ground, scenery, or lighting. New agent-authored work
should use `context + graph`, not a stock environment label.

## TTS chain

`project.tts.chain` is tried in order; the first *available* engine wins.
Cached by sha256(text|voice|emotion|rate) in `project.tts.cache_dir`.

| engine | needs | notes |
|---|---|---|
| `piper` (default) | `pip install piper-tts` | offline; voice auto-downloads from HF on first use |
| `edge_tts` | `pip install edge-tts` | free network API, no key |
| `elevenlabs` | `ELEVENLABS_API_KEY` | cloud, multilingual v2 |
| `azure` | `AZURE_SPEECH_KEY`+`AZURE_SPEECH_REGION` | SSML styles per emotion |
| `openai` | `OPENAI_API_KEY` | `gpt-4o-mini-tts` with per-emotion instructions |

Voice ids are provider-specific. The screenplay may name a Piper voice
(`en_US-amy-medium`); the Edge fallback maps it onto the matching neural
voice (`en-US-AriaNeural`) instead of failing the whole chain. `vrm-video
doctor` reports unavailable engines as `[skipped]` — they never fail the
check, the router just moves to the next engine.

Word timings: engines without timestamps get character-proportional estimates
refined against the audio energy envelope (`src/vrm_video/audio/align.py`);
visemes derive from an English letter-cluster map into the VRM presets
`aa/ih/ou/ee/oh` (documented assumption: English-centric; no phoneme parser).

## Architecture

```
src/vrm_video/
  schema.py     pydantic models: Screenplay, SceneGraph, ShotPlan contracts
  scene_context.py  voice-free scene JSON/Markdown/HTML previsualization
  planner.py    compile scene edits -> TTS -> timed walk/gesture/shot layout
  render/scene_env.py  graph inheritance, add/update/remove/replace, validation
  assets.py     VRM validation (glb container + VRMC extension), cache,
                generated graph asset inventory, procedural SFX/music/HDRI
  tts/          base -> piper | edge_tts | elevenlabs/azure/openai -> router
  audio/        align.py (energy onset snapping, visemes), mix.py (EBU R128,
                ducking, timeline stitch)
  motion/       gestures.py (keyframe library), locomotion.py (paths/speed),
                emotion.py (expressions + posture curves)
  render/       bridge.py (spawn Node driver, per-shot frames),
                ffmpeg.py (x264 shots -> concat/xfade -> captions -> mux ->
                loudnorm -> mp4/webm)
  review/       qa.py (frames/audio/motion/camera/scene/loudness checks),
                correct.py (targeted fixes, re-layout, re-render loops)
web/src/        main.ts (frame-accurate loop), scene.ts (graph or legacy env),
                environmentBuilder.ts (safe primitive/asset node instantiation),
                vrm.ts (load/springbones/blink), animation.ts (pose channels),
                lipSync.ts, camera.ts, atmosphere.ts, postfx.ts, driver.ts
                (Playwright harness: local HTTP + JPEG frame capture)
```

The renderer is *time-parameterized*: every frame index maps to a fixed
timestamp (`t = frame/fps`), so a shot re-renders pixel-stable given the same
seed and plan. The Python QA loop only re-renders shots it changed.

## Rendering notes / assumptions

- **Ground plane is y=0**; camera presets frame a 1.45 m head height
  (scaled by character `scale`). Keep procedural platform tops at y=0 unless the
  character track is intentionally raised as well.
- **Generated scenes are concrete graphs**: the same graph + shot seed renders
  the same layout. Scene edits require a replan; rendering does not regenerate
  the environment from prose.
- **Walk speed 1.1 m/s**, turn rate 240 deg/s, arrival snap 6 cm. Paths are
  straight and do not perform obstacle avoidance, so keep nodes out of walk paths.
- **Posing is model-independent**: the renderer drives three-vrm's normalized
  humanoid rig, so any VRM 0.x/1.0 model works regardless of its skeleton
  names (`J_Bip_R_UpperArm` and friends). The VRM rest pose is a T-pose; the
  renderer lowers the arms to the sides before gestures are applied.
- **MToon outlines** are inverted hulls and keep their back-face rendering.
  Do not force `FrontSide` on every material — the outline shell then covers
  the character in black.
- **Spring bones** integrate in world space. Their state is re-seated at the
  start of every shot, otherwise a character that teleports between shots
  flings its hair and cloth.
- **Generated sky/lighting**: use `scene.graph.sky` and `scene.graph.lighting`;
  no HDRI is needed. Increase `scene.graph.atmosphere.exposure` or adjust the
  explicit key/fill/rim values if the scene is too dark.
- **Legacy HDRI**: any `.hdr` equirectangular works when no graph is supplied;
  `vrm-video sample-assets` writes a tiny procedural one. The file uses the flat
  binary RGBE layout that three.js' `RGBELoader` expects. For a legacy custom
  scene, `scene.atmosphere.exposure` controls brightness.
- **Gestures** are additive pose channels (arm yaw/pitch, hands, lean) with
  ease-in/out envelopes; they never pop across cuts.
- **Emotions** map to VRM standard expressions + a small posture bias.
- Playwright launches Chromium with SwiftShader fallback
  (`--enable-unsafe-swiftshader`); set `render.gpu: off` to force CPU GL,
  `--headed` for debugging.

## Review/correct loop

`vrm-video build` renders, runs `review/qa.py`, and while there are fixable
errors and loops < `project.review.max_loops` (default 2) applies targeted
fixes (`review/correct.py`): extend shots that truncate audio, clamp/trim
gestures, repair incomplete cameras, then re-renders only changed shots.
`build/review.json` carries every finding + applied fix; `manifest.json`
records the timeline, seeds, assets and final video hash.

## Troubleshooting

| symptom | fix |
|---|---|
| `web/dist/... missing` | `npm --prefix web install && npm --prefix web run build` |
| `libatk-1.0.so.0` on launch | `python -m playwright install-deps chromium` |
| piper voice download fails | pre-fetch to `~/.cache/vrm-video/piper/<voice>.onnx(.json)` or set `PIPER_VOICE` |
| all TTS engines failed | the error lists every engine's failure; check the voice id for that provider |
| `cannot update/remove unknown scene node` | inspect `scene-context.json`; update IDs on the base graph, or use `replace` for a new location |
| generated asset missing | use a local GLB/GLTF path relative to the screenplay; `doctor` and context compilation check it before TTS |
| scene preview looks schematic | that is intentional; use real frames for visual-quality review |
| black/dark frames | raise the graph's `atmosphere.exposure`, inspect explicit light values, check `build/frames/<shot>/`, or try `render.gpu: off` |
| character renders black | an outline material was forced to front-face rendering; keep `BackSide` on `isOutline` materials |
| character in a T-pose | the model was posed by raw bone names; drive the normalized humanoid rig instead |
| hair flies apart between shots | spring-bone state was not re-seated; call `resetDynamics()` at each shot start |
| audio ahead of the shot | review auto-extends the shot; see `review.json.findings` |
| truncated .vrm error | the glb header vs file size is validated; re-copy the file |

## Tests

```bash
python -m pytest tests -q            # Python schema/planner/pipeline suite (fast)
npm --prefix web test                 # build + Three.js generated/legacy scene tests
```

## License

MIT. VRM assets keep their own licenses — check `examples/assets/*.vrm`.
