# vrm-video-agent

Turn a structured screenplay (YAML) into a rendered VRM character video
(MP4/WebM): 3D environment, character movement, gestures, TTS voice lines,
atmosphere, editing, and an automated review/correction loop.

```
screenplay.yaml ─▶ ingest ─▶ plan ─▶ TTS ─▶ align ─▶ render (Chromium+WebGL)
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

# 3. Samples (SFX/music/HDRI are generated procedurally, no downloads)
vrm-video sample-assets --root .

# 4. Build the example video
vrm-video build examples/screenplay.yaml -o build
# -> build/plan.json, build/frames/, build/video/final.mp4, build/review.json
```

Lower-level commands:

```bash
vrm-video doctor examples/screenplay.yaml   # environment readiness
vrm-video render examples/screenplay.yaml   # frames only (reuses plan)
vrm-video edit examples/screenplay.yaml     # concat encoded shots
vrm-video review examples/screenplay.yaml   # QA + auto-fix plan
```

## Screenplay format

See `examples/screenplay.yaml`. Shape:

```yaml
project:    # title, resolution, fps, seed, tts chain, render + edit + review opts
characters: # id, vrm path, voice, default_emotion
scene:      # environment (studio|outdoor|abstract|custom), hdri, props, ground,
            # atmosphere: {fog, exposure, time_of_day, bloom, vignette, grain, dof}
beats:      # one beat = one shot
  - id: b1
    shot: wide | medium | close_up | extreme_close_up | over_shoulder | two_shot
    camera: { move: dolly_in, from: [x,y,z], to: [x,y,z] }   # optional
    character: hero
    action: walk_to          # optional; target: [x,y,z]
    emotion: happy           # neutral|happy|sad|angry|surprised|relaxed|thoughtful
    gesture: wave            # see motion/gestures.py for the library
    line: "Hello!"           # TTS text; duration derives from audio
    sfx: [footsteps]         # procedural WAVs from examples/assets
    duration: auto           # or seconds (never shorter than the line)
```

Durations marked `auto` are computed from the synthesized audio (line) plus
walk time and gesture windows, so the timeline is always in sync with speech.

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
  schema.py     pydantic models: Screenplay -> Plan (renderer contract)
  planner.py    beats -> shots: TTS first, then walk/gesture/gap layout
  assets.py     VRM validation (glb container + VRMC extension), cache,
                procedural SFX/music/HDRI generators (deterministic)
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
web/src/        main.ts (frame-accurate loop), scene.ts (HDRI/sky/ground/props),
                vrm.ts (load/springbones/blink), animation.ts (pose channels),
                lipSync.ts, camera.ts, atmosphere.ts, postfx.ts, driver.ts
                (Playwright harness: local HTTP + JPEG frame capture)
```

The renderer is *time-parameterized*: every frame index maps to a fixed
timestamp (`t = frame/fps`), so a shot re-renders pixel-stable given the same
seed and plan. The Python QA loop only re-renders shots it changed.

## Rendering notes / assumptions

- **Ground plane is y=0**; camera presets frame a 1.45 m head height
  (scaled by character `scale`).
- **Walk speed 1.1 m/s**, turn rate 240 deg/s, arrival snap 6 cm.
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
- **HDRI**: any `.hdr` equirectangular works; `vrm-video sample-assets`
  writes a tiny procedural one so the example runs offline. The generated
  file uses the flat binary RGBE layout that three.js' `RGBELoader` expects.
  For production, drop a real studio HDRI into `examples/assets/studio.hdr`.
- **Exposure**: the sample HDRI is dim; raise `scene.atmosphere.exposure`
  (e.g. 1.5–2.5) or provide a brighter studio HDRI for a well-lit look.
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
| black/dark frames | raise `atmosphere.exposure`; check `build/frames/<shot>/` directly; try `render.gpu: off` |
| character renders black | an outline material was forced to front-face rendering; keep `BackSide` on `isOutline` materials |
| character in a T-pose | the model was posed by raw bone names; drive the normalized humanoid rig instead |
| hair flies apart between shots | spring-bone state was not re-seated; call `resetDynamics()` at each shot start |
| audio ahead of the shot | review auto-extends the shot; see `review.json.findings` |
| truncated .vrm error | the glb header vs file size is validated; re-copy the file |

## Tests

```bash
python -m pytest tests -q            # unit suite (fast)
```

## License

MIT. VRM assets keep their own licenses — check `examples/assets/*.vrm`.
