---
name: vrm-video-agent
description: >-
  Turn a structured screenplay (YAML) into a rendered VRM character video
  (MP4/WebM) with an original context-designed 3D environment, TTS voice lines,
  gestures, emotions, camera moves, editing, and automated review. Use when the
  user wants an avatar video generated from a script or beats list, or wants a
  scene/environment designed dynamically from story context.
---

# vrm-video-agent

Render a screenplay into a finished VRM character video with an environment the
agent designs for that specific story.

## Non-negotiable environment rule

**Build a fresh environment from the user's context. Do not select a stock
`studio`, `outdoor`, `abstract`, or `custom` environment and do not reach for the
sample HDRI by default.** Those fields remain only for backward compatibility.

For every new screenplay:

1. infer a creative brief from the user's setting, dialogue, action, emotion,
   era, genre, mood, and requested style;
2. write that brief in `scene.context`;
3. translate the brief into an original `scene.graph`: spatial layout, nodes,
   materials, sky, ground, explicit lights, and atmosphere;
4. give every beat a `visual_intent` and edit the graph when the story needs a
   visible environmental change.

**Context text is guidance for you, the agent; it is not a prompt interpreted by
the renderer.** If an object matters, create a concrete node. If the mood should
change visibly, edit geometry, materials, sky, lighting, or atmosphere. Merely
writing "cozy," "futuristic," or "sad" in a description changes no pixels.

Ask the user only when missing information blocks a critical requirement.
Otherwise make specific, story-appropriate choices rather than falling back to a
generic room. Reuse user-supplied assets when requested, but do not require
prebuilt environments.

## Prerequisites

Check with `vrm-video doctor <screenplay>` before a full build.

```bash
pip install -e ".[tts,dev]"
python -m playwright install chromium
python -m playwright install-deps chromium   # Linux system libraries
npm --prefix web install && npm --prefix web run build
vrm-video sample-assets --root .             # procedural SFX/music; optional legacy HDRI
```

## Required agent workflow

### 1. Turn context into a spatial design

Before writing YAML, decide:

- **Story anchor:** one or two visible objects or shapes that make this location
  specific (a telescope console, rain shelter, bakery counter, abstract archive
  ring—not a generic backdrop for every request).
- **Composition:** subject position, camera side, background depth, foreground
  accents, and the area that must remain free for walking/gestures.
- **Material language:** a small deliberate palette, roughness/metalness, and
  emissive practicals. Avoid making every object emissive.
- **Lighting motivation:** key direction, fill color, rim separation, sky colors,
  fog/exposure, and how these support the emotion.
- **Continuity:** which nodes remain stable and which story beats intentionally
  change them.

Write the base graph once with stable, semantic node IDs. Do not regenerate
unchanged scenery independently for each beat.

### 2. Preview the graph without TTS

```bash
vrm-video context screenplay.yaml -o build
# or machine-readable stdout:
vrm-video context screenplay.yaml --json
```

Inspect `build/scene-context.json` and `build/scene-context.md`. Open
`build/scene-context.html` when visual inspection tools are available. This step
uses neither TTS nor WebGL and is inexpensive enough to repeat while designing.

Check:

- the concrete graph actually expresses the brief;
- each beat's camera and subject are in the intended place;
- walk paths do not cross consoles, walls, plinths, or decorative nodes;
- backdrops are behind the subject (normally negative Z), not between the
  default +Z camera and the face;
- object bottoms and platform tops agree with ground y=0;
- close-up cameras are outside geometry and story anchors do not occlude faces;
- changed moods have corresponding visible graph changes, not just new prose.

The HTML is a top-down **schematic**, not a final render. It cannot validate
lip-sync, final framing, spring bones, animation timing, or rendered quality.
Do not claim otherwise.

### 3. Validate and plan

```bash
vrm-video doctor screenplay.yaml
vrm-video build screenplay.yaml -o build --plan-only
```

`doctor` checks generated assets and every beat's scene edits. `--plan-only`
compiles the scene and synthesizes speech for timing but does not render. Use
`context` instead when you only want spatial iteration without voice work.

### 4. Build and inspect real output

```bash
vrm-video build screenplay.yaml -o build
```

Read `build/review.json`, inspect representative images under
`build/frames/<shot>/`, and check `build/video/final.mp4`. Automated QA does not
replace visual judgment about composition, clipping, mood, or occlusion.

After scene/YAML edits, run `build` again or `render --replan`; plain `render`
can reuse a stale `plan.json`. Preserve stable IDs when refining the same scene.

## Screenplay pattern

```yaml
project:
  title: "The cloud archive"
  resolution: [1280, 720]
  fps: 24
  seed: 42
  tts: { chain: [piper, edge_tts], default_voice: "en_US-amy-medium" }
  render: { gpu: auto }
  edit: { transition: cut, caption_mode: burned }
  review: { auto_fix: true, max_loops: 2 }

characters:
  - id: hero
    vrm: assets/hero.vrm
    voice: "en_US-amy-medium"
    default_emotion: thoughtful

scene:
  context:
    location: "A small archive floating above the clouds"
    description: >-
      A circular reading platform, two index consoles, and a glowing catalog
      ring. The open center is reserved for the archivist and camera.
    mood: "quiet, curious, slightly mysterious"
    style: "hand-crafted cinematic miniature"
  graph:
    sky:
      top_color: "#10182f"
      horizon_color: "#75658a"
      bottom_color: "#171421"
    ground:
      size: 18
      color: "#252131"
      roughness: 0.7
      metalness: 0.08
    lighting:
      key_color: "#ffd2a1"
      key_intensity: 2.2
      key_position: [3, 5, 4]
      fill_color: "#7d9bd2"
      fill_intensity: 0.8
      rim_color: "#b69df2"
      rim_intensity: 1.5
      rim_position: [-3, 3, -2]
    atmosphere:
      fog: 0.015
      exposure: 1.25
      bloom: 0.3
      vignette: 0.25
      grain: 0.03
    nodes:
      - id: rear-wall
        kind: box
        role: "archive wall behind the speaker"
        position: [0, 1.5, -2.6]
        scale: [6, 3, 0.15]
        color: "#26334b"
        tags: [architecture, background]
      - id: catalog-ring
        kind: torus
        role: "story anchor and luminous catalog"
        position: [0, 1.6, -2.3]
        scale: [2.2, 2.2, 2.2]
        color: "#e6b86a"
        emissive: "#e6b86a"
        emissive_intensity: 1.5
        cast_shadow: false
      - id: reading-platform
        kind: cylinder
        role: "flush platform; its top is y=0"
        position: [0, -0.08, 0]
        scale: [3.2, 0.16, 3.2]
        color: "#252131"

beats:
  - id: arrival
    shot: wide
    visual_intent: "Establish the catalog ring before dollying toward the archivist."
    camera: { move: dolly_in }
    character: hero
    action: walk_to
    target: [0, 0, 0.6]
    emotion: thoughtful
    gesture: open_palms
    line: "Every story leaves a trace."
    duration: auto

  - id: discovery
    shot: close_up
    visual_intent: "The catalog answers with a violet light as the archivist understands."
    character: hero
    emotion: surprised
    gesture: point
    line: "There—this memory is still alive."
    scene:
      context: { mood: "lucid and awakened" }
      lighting: { key_intensity: 1.8, rim_intensity: 2.0 }
      update:
        - id: catalog-ring
          color: "#b69df2"
          emissive: "#b69df2"
      add:
        - id: memory-spark
          kind: sphere
          role: "small story accent away from the face"
          position: [-1.2, 1.7, -1.1]
          scale: [0.16, 0.16, 0.16]
          emissive: "#b69df2"
          emissive_intensity: 2.5
          cast_shadow: false
    duration: auto
```

## Scene graph contract

### Coordinates and geometry

- Units are metres; +Y is up; ground is y=0.
- The default subject faces +Z and auto-framed cameras sit on the +Z side.
- `position` is `[x, y, z]`; `rotation` is XYZ Euler **degrees**.
- Primitive nodes use unit geometry scaled in metres:
  - `box`: unit cube;
  - `cylinder`: diameter 1, height 1;
  - `sphere`: diameter 1;
  - `torus`: radius 0.5 with a 0.12 tube, initially in the XY plane facing +Z.
- Scale components must be greater than zero. Node IDs are unique and stable.
- Keep walking paths clear: locomotion is straight and has no obstacle avoidance.

### Node fields

Required: `id`, `kind`. Common optional fields:

| Field | Purpose |
|---|---|
| `role`, `tags` | Semantic intent visible in scene context/review |
| `position`, `rotation`, `scale` | World transform |
| `asset` | Local GLB/GLTF path; required only for `kind: asset` |
| `color`, `roughness`, `metalness` | Primitive material |
| `emissive`, `emissive_intensity` | Primitive glow; emissive alone is not a light source |
| `opacity` | 0–1 primitive opacity; prefer opaque geometry unless transparency is intentional |
| `cast_shadow`, `receive_shadow` | Shadow behavior |

Asset nodes retain their embedded GLTF materials. Primitive material colors do
not retint an asset. Colors are six-digit hex values such as `#65e6c4`.
Screenplay nodes are data only; never put Python or JavaScript in YAML.

### Sky, ground, lights, and atmosphere

- `sky.top_color`, `horizon_color`, and `bottom_color` create a procedural sky.
- `ground.size` is the ground-circle radius in metres.
- `lighting.key_position` and `rim_position` are world-space positions; fill is a
  hemisphere light. Generated lights do not follow the character automatically.
- Set `lighting.rim_intensity: 0` to omit rim light.
- `atmosphere` controls fog, exposure, bloom, vignette, grain, and DOF.
- Very large scenes need deliberate camera and light placement. Prefer compact,
  readable sets around the performance rather than huge empty worlds.

### Beat edits and continuity

Each beat starts from a deep copy of the **base** graph, not the previous beat's
edited graph. Operations are ordered `replace` → `remove` → `update` → `add`.

- `add: [node, ...]` adds new stable IDs; adding an existing ID is an error.
- `update: [{id: wall, color: "#..."}]` patches only supplied fields.
- `remove: [node-id]` removes inherited nodes; unknown IDs are errors.
- `replace: {sky: ..., ground: ..., lighting: ..., atmosphere: ..., nodes: [...]}`
  defines a completely new location instead of inheriting the base graph.
- `context`, `sky`, `ground`, `lighting`, and `atmosphere` patches are partial.
- A node ID may not appear in multiple operation lists in the same beat.

To preserve a previous beat's change in later beats, repeat the update in the
base graph (if permanent) or in each later beat that needs it. Do not assume
edits accumulate silently.

## Camera and performance quick reference

- Shots: `wide`, `medium`, `close_up`, `extreme_close_up`, `over_shoulder`,
  `two_shot`.
- Moves: `static`, `dolly_in`, `dolly_out`, `orbit`, `pan`, `tilt`.
- Emotions: `neutral`, `happy`, `sad`, `angry`, `surprised`, `relaxed`,
  `thoughtful`.
- Gestures: `wave`, `point`, `nod`, `shake_head`, `shrug`, `think`, `clap`,
  `open_palms`, `fist_emphasis`, `self_refer`, `bow`, `arms_crossed`, `idle`.
- Walk speed is 1.1 m/s. `duration: auto` derives timing from speech, walking,
  and gesture windows; explicit durations never truncate dialogue.
- Explicit beat gestures override emotion-suggested gestures.

## Commands

```bash
vrm-video context screenplay.yaml -o build  # scene graph + no-TTS schematic
vrm-video context screenplay.yaml --json   # resolved scene JSON to stdout
vrm-video doctor screenplay.yaml            # dependencies + assets + all scene edits
vrm-video build screenplay.yaml -o build    # full plan/render/edit/review loop
vrm-video build screenplay.yaml --plan-only # scene + TTS timing, no frames
vrm-video render screenplay.yaml --replan   # rebuild plan, then render frames
vrm-video review screenplay.yaml            # QA + auto-fix plan, no render
vrm-video sample-assets --root .            # SFX/music and optional legacy samples
```

Outputs include `plan.json`, `frames/`, `video/final.mp4`, optional WebM,
`audio/mix.wav`, `review.json`, `manifest.json`, and the three scene-context
artifacts when `context` is run.

## Troubleshooting

- **Generic-looking scene** → the graph is under-designed. Add story-specific
  geometry, material contrast, motivated light, and spatial depth; do not rename
  a legacy environment.
- **Description changed but pixels did not** → context is metadata. Make a
  corresponding graph/material/light edit and replan.
- **Unknown node update/remove** → inspect `scene-context.json`; node edits apply
  to the base (or that beat's `replace` graph), not the previous beat.
- **Missing generated asset** → use a local GLB/GLTF path relative to the
  screenplay. `doctor` and `context` report this before TTS.
- **Character collides with scenery** → inspect top-down maps and move nodes out
  of the straight walk path; there is no obstacle avoidance.
- **Black/dark frames** → inspect explicit light values and graph exposure;
  then try `render.gpu: off` and check real shot frames.
- **`web/dist` missing** → `npm --prefix web install && npm --prefix web run build`.
- **Voice download fails** → set `PIPER_VOICE` or pre-fetch the Piper model.
- **Legacy troubleshooting** → see README for HDRI, MToon outlines, spring bones,
  and older environment fields.

## Files

- `src/vrm_video/schema.py` — context, graph, node, override, and plan contracts
- `src/vrm_video/render/scene_env.py` — deterministic graph compiler/validation
- `src/vrm_video/scene_context.py` — no-TTS JSON/Markdown/HTML previsualization
- `src/vrm_video/planner.py` — scene compilation, TTS, timing, shots, tracks
- `web/src/environmentBuilder.ts` — safe primitive/asset node instantiation
- `web/src/scene.ts` — generated graph or legacy environment, never both
- `examples/screenplay.yaml` — complete original observatory-library example
- `tests/test_scene_graph.py` — graph, override, preview, and no-TTS coverage
- `web/tests/scene.test.mjs` — primitive, light, and legacy-isolation smoke tests
