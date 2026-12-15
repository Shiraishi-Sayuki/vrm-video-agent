---
name: vrm-video-agent
description: >-
  Turn a structured screenplay (YAML) into a rendered VRM character video
  (MP4/WebM) with TTS voice lines, gestures, emotions, camera moves, 3D
  environments, editing, and an automated review/correction loop. Use when the
  user wants an avatar video generated from a script or beats list.
---

# vrm-video-agent

Render a screenplay into a finished VRM character video.

## When to use

- "Make a video of this character saying/doing X"
- "Turn this beat list / script into an animated avatar clip"
- "Regenerate shot 3 with a different emotion/gesture"

## Prerequisites (check with `vrm-video doctor`)

```bash
pip install -e ".[tts,dev]"            # python package + piper/edge TTS
python -m playwright install chromium  # headless WebGL renderer
python -m playwright install-deps chromium  # linux system libs
npm --prefix web install && npm --prefix web run build   # renderer bundles
vrm-video sample-assets --root .       # procedural SFX/music/HDRI (offline)
```

## Workflow

1. **Write the screenplay** (YAML). Minimal viable form:

```yaml
project:
  title: "My clip"
  resolution: [1280, 720]
  fps: 24
  tts: { chain: [piper, edge_tts, elevenlabs], default_voice: "en_US-amy-medium" }
characters:
  - id: hero
    vrm: assets/hero.vrm        # VRM 1.0 (.vrm) file; validated at build time
    voice: "en_US-amy-medium"
    default_emotion: happy
scene:
  environment: studio           # studio | outdoor | abstract | custom
  hdri: assets/studio.hdr       # any equirect .hdr; sample-assets generates one
  atmosphere: { time_of_day: evening, fog: 0.03, exposure: 1.05 }
beats:
  - id: b1
    shot: wide                  # wide|medium|close_up|extreme_close_up|over_shoulder|two_shot
    camera: { move: dolly_in }  # static|dolly_in|dolly_out|orbit|pan|tilt (auto-framed if omitted)
    character: hero
    action: walk_to             # optional; add target: [x, y, z] (ground is y=0)
    target: [0, 0, 0.6]
    emotion: happy              # neutral|happy|sad|angry|surprised|relaxed|thoughtful
    gesture: wave               # wave|point|nod|shake_head|shrug|think|clap|open_palms|fist_emphasis|self_refer|bow|arms_crossed
    line: "Hello! Welcome."     # spoken via TTS; timing derives from audio
    sfx: [footsteps]            # procedural: footsteps|whoosh|click|chime|thud|riser|birdsong|wind
    duration: auto              # or seconds; never shorter than the line
```

2. **Build** (plans, speaks, renders, edits, reviews, corrects):

```bash
vrm-video build examples/screenplay.yaml -o build
```

Outputs in `build/`: `plan.json` (shot plan), `frames/` (per-shot JPEGs),
`video/final.mp4` (+ `.webm` if `export_webm: true`), `audio/mix.wav`,
`review.json` (QA findings + applied fixes), `manifest.json` (timeline,
seeds, asset hashes).

3. **Iterate**: edit the screenplay and re-run `build`. Only changed shots
re-render meaningfully; the review loop (max 2) auto-fixes truncated audio
(extends shot), overlapping gestures, and broken cameras, then re-renders
affected shots.

## Key facts the agent must know

- **Timing is audio-driven**: with `duration: auto` a shot lasts
  line-lead + TTS duration + tail; word timings come from the TTS engine
  (or energy-envelope refinement for Piper) and drive lip-sync + gesture
  accents.
- **Voices**: Piper voices look like `en_US-amy-medium` (auto-downloaded to
  `~/.cache/vrm-video/piper/`); edge_tts voices like `en-US-AriaNeural`;
  ElevenLabs uses voice IDs and needs `ELEVENLABS_API_KEY` (see
  `.env.example`). The chain tries engines in order, first available wins.
- **Seeds**: `project.seed + shot index` drives per-shot randomness; same
  seed + plan = pixel-stable re-render.
- **Coordinates**: ground plane is y=0, +Z is "toward camera" by default;
  camera presets frame a 1.45 m head height. Walk speed 1.1 m/s.
- **Emotions** map to VRM standard expressions + posture bias; explicit
  `gesture` beats override the emotion's default gesture.

## Common commands

```bash
vrm-video doctor examples/screenplay.yaml   # env readiness + asset check
vrm-video build examples/screenplay.yaml    # full pipeline
vrm-video build ... --plan-only             # just plan.json (fast preview of timing)
vrm-video render examples/screenplay.yaml   # frames only (uses existing plan)
vrm-video review examples/screenplay.yaml   # QA + auto-fix plan, no render
vrm-video sample-assets --root .            # regenerate SFX/music/HDRI
```

## Troubleshooting

- **Black frames** → usually GPU/driver: set `render.gpu: off` (SwiftShader),
  or `--headed` to see the page. Check `build/frames/<shot>/` directly.
- **`web/dist missing`** → `npm --prefix web install && npm --prefix web run build`.
- **Voice download fails** → set `PIPER_VOICE` to a local .onnx or pre-fetch
  the HF file into `~/.cache/vrm-video/piper/`.
- **Line cut off** → review auto-extends the shot; check `review.json`.
- **Truncated/invalid .vrm** → `validate_vrm` reports glb header vs file size;
  re-copy the file (a 12 MB truncation of a 17 MB VRM was observed before).

## Files

- `src/vrm_video/planner.py` — beats → shots (timing, camera, tracks)
- `src/vrm_video/tts/` — engines + router (cache, fallback)
- `src/vrm_video/motion/` — gesture library, locomotion, emotion maps
- `web/src/` — three.js scene/VRM/animation/lip-sync/camera/postfx + Playwright driver
- `tests/` — pytest suite (`-m "not slow"` skips the render test)
