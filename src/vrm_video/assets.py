"""Asset resolution, download, cache and validation.

- resolve(): map screenplay asset refs -> absolute paths (env expansion).
- VRM: validate a real glb (magic 'glTF'), parse JSON chunk for extensions.
- Sample generators: procedural WAV SFX/music and a tiny valid .hdr so the
  example pipeline runs with zero external downloads.
"""
from __future__ import annotations

import json
import os
import re
import struct
import subprocess
import urllib.request
from pathlib import Path

from .schema import Screenplay

ENV_RE = re.compile(r"\$\{([A-Z0-9_]+)\}")


class AssetError(Exception):
    pass


def _expand(p: str) -> str:
    return os.path.expandvars(os.path.expanduser(ENV_RE.sub(lambda m: os.environ.get(m.group(1), m.group(0)), p)))


def resolve(path_like: str, root: Path) -> Path:
    p = Path(_expand(path_like))
    if not p.is_absolute():
        p = root / p
    return p.resolve()


def resolve_all(sp: Screenplay, root: Path) -> dict[str, str]:
    """Collect every file-backed asset into {key: abs_path} (str keys are JSON-safe)."""
    out: dict[str, str] = {}

    def put(key: str, p: Path) -> None:
        out[key] = str(p)

    for ch in sp.characters:
        if ch.vrm:
            put(f"vrm:{ch.id}", str(resolve(ch.vrm, root)))
    if sp.scene.hdri:
        put("hdri", str(resolve(sp.scene.hdri, root)))
    for i, prop in enumerate(sp.scene.props):
        put(f"prop:{i}", str(resolve(prop.asset, root)))

    # Generated graphs can introduce assets both globally and inside beat
    # edits. The scene compiler writes absolute paths into each shot; this
    # inventory additionally preserves every source in plan.json/manifests.
    def put_node(scope: str, node) -> None:
        if node.kind == "asset" and node.asset:
            put(f"scene:{scope}:{node.id}", str(resolve(node.asset, root)))

    if sp.scene.graph:
        for node in sp.scene.graph.nodes:
            put_node("base", node)
    for beat in sp.beats:
        edit = beat.scene
        if not edit:
            continue
        if edit.replace:
            for node in edit.replace.nodes:
                put_node(beat.id, node)
        for node in edit.add:
            put_node(beat.id, node)
        for patch in edit.update:
            if patch.asset:
                put(f"scene:{beat.id}:{patch.id}", str(resolve(patch.asset, root)))
    if sp.scene.music:
        put("music", str(resolve(sp.scene.music, root)))
    return out


def validate_vrm(path: Path) -> dict:
    """Validate glb container + required glTF JSON, return parsed JSON.

    Raises AssetError with actionable text. Lightweight: no full GLTF parse.
    """
    p = Path(path)
    if not p.exists():
        raise AssetError(f"VRM file not found: {p}")
    data = p.read_bytes()
    if len(data) < 20 or data[:4] != b"glTF":
        raise AssetError(f"{p} is not a glTF-binary (missing 'glTF' magic)")
    version, length = struct.unpack_from("<II", data, 4)
    if version != 2:
        raise AssetError(f"{p}: unsupported glTF version {version} (need 2)")
    if length > len(data):
        raise AssetError(f"{p}: truncated glb (header says {length}B, file is {len(data)}B)")
    # first chunk = JSON
    clen, ctype = struct.unpack_from("<I4s", data, 12)
    if ctype != b"JSON":
        raise AssetError(f"{p}: first chunk is not JSON")
    try:
        js = json.loads(data[20 : 20 + clen].decode("utf-8"))
    except Exception as e:
        raise AssetError(f"{p}: invalid glTF JSON: {e}") from e
    exts = set(js.get("extensionsUsed", []) or [])
    if not any(e.startswith("VRMC") for e in exts):
        raise AssetError(f"{p}: no VRM extension (extensionsUsed={sorted(exts)[:8]}...) - not a VRM 1.0 model?")
    if not js.get("meshes"):
        raise AssetError(f"{p}: glTF has no meshes")
    return js


def vrm_summary(path: Path) -> dict:
    js = validate_vrm(path)
    return {
        "file": str(path),
        "version": js.get("asset", {}).get("version"),
        "extensions": sorted(e for e in js.get("extensionsUsed", []) if e.startswith("VRMC")),
        "meshes": len(js.get("meshes", [])),
        "materials": len(js.get("materials", [])),
        "animations": len(js.get("animations", [])),
    }


def sha256_of(path: Path, chunk: int = 1 << 20) -> str:
    import hashlib

    h = hashlib.sha256()
    with open(path, "rb") as f:
        while True:
            b = f.read(chunk)
            if not b:
                break
            h.update(b)
    return h.hexdigest()


# ------------------------------------------------------------------ downloads


def download(url: str, dest: Path, *, timeout: float = 60.0) -> Path:
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp = dest.with_suffix(dest.suffix + ".part")
    req = urllib.request.Request(url, headers={"User-Agent": "vrm-video-agent/0.1"})
    with urllib.request.urlopen(req, timeout=timeout) as r, open(tmp, "wb") as f:
        while True:
            b = r.read(1 << 16)
            if not b:
                break
            f.write(b)
    tmp.replace(dest)
    return dest


# ------------------------------------------------------- procedural generators


def make_sfx(name: str, dest: Path, duration: float = 1.2) -> Path:
    """Procedural SFX WAV (mono 48k). Deterministic; no network needed."""
    import numpy as np

    dest.parent.mkdir(parents=True, exist_ok=True)
    sr = 48000
    n = int(sr * duration)
    t = np.arange(n) / sr
    rng = np.random.default_rng(abs(hash(name)) % (2**32))
    sig = np.zeros(n)
    if name == "footsteps":
        # 3 soft thumps with noise transient
        for st in (0.05, 0.45, 0.85):
            i0 = int(st * sr)
            ln = int(0.09 * sr)
            if i0 + ln > n:
                continue
            env = np.exp(-np.linspace(0, 7, ln))
            thump = np.sin(2 * np.pi * 70 * np.linspace(0, 1, ln)) * env
            noise = rng.normal(0, 0.12, ln) * env * 0.5
            sig[i0 : i0 + ln] += thump + noise
    elif name == "whoosh":
        envl = np.hanning(n) ** 2
        sig = rng.normal(0, 1, n) * envl
        for _ in range(6):
            sig = np.convolve(sig, np.ones(5) / 5, mode="same")
    elif name == "chime":
        for i, f in enumerate((880.0, 1320.0, 1760.0)):
            seg = np.sin(2 * np.pi * f * t) * np.exp(-3.5 * t) * (0.5 / (i + 1))
            sig[: len(seg)] += seg[:n]
    elif name == "riser":
        f0, f1 = 120.0, 900.0
        phase = 2 * np.pi * (f0 * t + (f1 - f0) / (2 * duration) * t**2)
        sig = np.sin(phase) * np.linspace(0.05, 0.9, n)
    elif name == "thud":
        env = np.exp(-np.linspace(0, 9, n))
        sig = np.sin(2 * np.pi * 55 * t) * env
        sig += rng.normal(0, 0.2, n) * env * 0.4
    elif name == "click":
        ln = min(int(0.03 * sr), n)
        env = np.exp(-np.linspace(0, 12, ln))
        sig[:ln] = (rng.normal(0, 1, ln)) * env
    elif name in ("birdsong", "wind"):
        base = rng.normal(0, 1, n)
        for _ in range(4):
            base = np.convolve(base, np.ones(9) / 9, mode="same")
        sig = base * np.hanning(n) * 0.6
        if name == "birdsong":
            for st in np.linspace(0.1, max(0.2, duration - 0.2), 3):
                i0 = int(st * sr)
                ln = int(0.12 * sr)
                env = np.hanning(ln)
                sig[i0 : i0 + ln] += np.sin(2 * np.pi * 2400 * np.linspace(0, 1, ln)) * env * 0.3
    else:
        raise AssetError(f"no procedural generator for sfx {name!r}")
    peak = float(np.max(np.abs(sig))) or 1.0
    sig = (sig / peak * 0.85 * 32767).astype("<i2")
    import wave

    with wave.open(str(dest), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(sr)
        w.writeframes(sig.tobytes())
    return dest


def make_music(dest: Path, seconds: float = 24.0) -> Path:
    """Simple ambient pad loop (Cmaj arpeggio + slow LFO), 48k stereo WAV."""
    import numpy as np
    import wave

    dest.parent.mkdir(parents=True, exist_ok=True)
    sr = 48000
    t = np.arange(int(sr * seconds)) / sr
    sig = np.zeros_like(t)
    for i, f in enumerate((130.81, 164.81, 196.0, 261.63)):
        lfo = 0.5 + 0.5 * np.sin(2 * np.pi * (0.05 + 0.02 * i) * t + i)
        sig += np.sin(2 * np.pi * f * t) * lfo / (i + 2)
    sig *= 0.25
    # loop-safe seam: crossfade the last 0.5s into the start
    xf = int(0.5 * sr)
    ramp = np.linspace(0, 1, xf)
    sig[-xf:] = sig[-xf:] * (1 - ramp) + sig[:xf] * ramp
    st = np.stack([sig, np.roll(sig, 40)])
    st = (st / max(1e-9, np.max(np.abs(st))) * 0.6 * 32767).astype("<i2")
    with wave.open(str(dest), "wb") as w:
        w.setnchannels(2)
        w.setsampwidth(2)
        w.setframerate(sr)
        w.writeframes(st.T.tobytes())
    return dest


def make_hdri(dest: Path, width: int = 128, height: int = 64) -> Path:
    """Tiny valid RGBE .hdr (vertical gradient + bright sun disc).

    Keeps the example self-contained; replace with a real studio HDRI for
    production renders (see README).

    The pixel payload is written in the *flat binary* RGBE layout that
    three.js' RGBELoader expects: each pixel is 4 raw bytes (R, G, B, E)
    with no separators. ASCII digits are not a valid RGBE payload.
    """
    import numpy as np

    dest.parent.mkdir(parents=True, exist_ok=True)
    yy, xx = np.mgrid[0:height, 0:width]
    u = (xx + 0.5) / width
    v = (yy + 0.5) / height
    du = np.minimum(np.abs(u - 0.72), 1 - np.abs(u - 0.72))
    dv = v - 0.22
    d2 = du * du + dv * dv
    sun = np.exp(-d2 * 900.0) * 40.0
    sky_top = np.array([0.35, 0.55, 0.95])
    sky_bot = np.array([0.85, 0.72, 0.55])
    mix = np.clip(1 - v * 1.6, 0, 1)[..., None]
    rgb = (1 - mix) * sky_bot + mix * sky_top
    # lower hemisphere = dark ground plane (v > 0.5)
    ground = np.clip((v - 0.5) * 4, 0, 1)[..., None]
    rgb = rgb * (1 - ground) + ground * np.array([0.16, 0.15, 0.15])
    rgb = rgb + sun[..., None] * np.array([1.0, 0.95, 0.85])
    r, g, b = rgb[..., 0], rgb[..., 1], rgb[..., 2]
    m = np.maximum(r, np.maximum(g, b))
    # classic RGBE: e = 128 + ceil(log2 m); bytes = c / 2^(e-128) * 256
    # (decoders compute c = byte/256 * 2^(e-128))
    e = np.where(m > 1e-32, 128 + np.ceil(np.log2(np.maximum(m, 1e-32))), 0)
    e = e.astype(int).clip(0, 255)
    scale = np.where(e > 0, 256.0 / (2.0 ** (e.astype(float) - 128)), 0.0)
    rr = np.rint(r * scale).astype(int).clip(0, 255)
    gg = np.rint(g * scale).astype(int).clip(0, 255)
    bb = np.rint(b * scale).astype(int).clip(0, 255)
    pixels = np.stack([rr, gg, bb, e], axis=-1).astype(np.uint8)
    with open(dest, "wb") as f:
        f.write(f"#?RADIANCE\nFORMAT=32-bit_rle_rgbe\n\n-Y {height} +X {width}\n".encode())
        f.write(pixels.tobytes())
    return dest


def generate_samples(root: Path) -> dict[str, Path]:
    """Create examples/assets samples: SFX WAVs, music, HDRI."""
    ex = root / "examples" / "assets"
    made: dict[str, Path] = {}
    for name, dur in (
        ("footsteps", 1.2), ("whoosh", 0.7), ("chime", 1.6), ("riser", 1.5),
        ("thud", 0.6), ("click", 0.4), ("birdsong", 2.5), ("wind", 3.0),
    ):
        made[name] = make_sfx(name, ex / f"{name}.wav", dur)
    made["music"] = make_music(ex / "music.wav", 24.0)
    made["studio_hdr"] = make_hdri(ex / "studio.hdr")
    return made
