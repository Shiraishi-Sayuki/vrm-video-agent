"""Voice-free scene context and schematic previsualization.

The agent authors an original graph; this module makes that graph inspectable
before speech synthesis or WebGL rendering. JSON is the machine-readable source,
Markdown is convenient for agent reasoning, and HTML provides a top-down spatial
schematic. The HTML is deliberately not presented as a final visual-quality
render.
"""
from __future__ import annotations

import html
import json
from pathlib import Path
from typing import Any

from .render.scene_env import compile_scene, graph_bounds
from .schema import Screenplay, Vec3


def _json_model(value: Any) -> Any:
    return value.model_dump(mode="json") if value is not None else None


def _vec(value: Vec3 | None) -> list[float] | None:
    return [round(float(v), 3) for v in value] if value is not None else None


def build_scene_context(sp: Screenplay, root: Path) -> dict[str, Any]:
    """Compile base/per-beat graphs and spatial beats without constructing TTS."""
    # Local import avoids making planner/TTS dependencies part of module import.
    from .motion import locomotion as loco_mod
    from .planner import _camera_plan, _shot_target

    root = Path(root)
    chars = {c.id: c for c in sp.characters}
    previous: dict[str, Vec3] = {}
    shots: list[dict[str, Any]] = []
    for index, beat in enumerate(sp.beats):
        compiled = compile_scene(sp.scene, beat.scene, root)
        char = chars.get(beat.character) if beat.character else None
        target = _shot_target(sp, beat, previous)
        start = previous.get(beat.character, (0.0, 0.0, 0.0)) if char else (0.0, 0.0, 0.0)
        path = (
            loco_mod.build_path(start, target)
            if beat.action in ("walk_to", "walk", "move_to") and char
            else []
        )
        emotion = beat.emotion or (char.default_emotion if char else "neutral")
        graph = compiled.graph
        environment = {
            "context": _json_model(compiled.context),
            "graph": _json_model(graph),
            "bounds": graph_bounds(graph) if graph else None,
        }
        if graph is None:
            environment["legacy"] = {
                "environment": sp.scene.environment,
                "hdri": sp.scene.hdri,
                "ground": _json_model(compiled.ground),
                "atmosphere": _json_model(compiled.atmosphere),
                "props": [_json_model(p) for p in sp.scene.props],
            }
        intent = beat.visual_intent or (
            f"{beat.shot.replace('_', ' ')} of {beat.character or 'the setting'}, "
            f"{emotion}; " + (f"{beat.action} to {list(target)}" if beat.action else "holding position")
        )
        shots.append({
            "id": f"s{index + 1:03d}_{beat.id}",
            "beat_id": beat.id,
            "index": index,
            "visual_intent": intent,
            "framing": beat.shot,
            "camera": _json_model(_camera_plan(beat, target, char.scale if char else 1.0)),
            "character": beat.character,
            "subject_from": _vec(start if path else target),
            "subject_to": _vec(target),
            "walk_path": [_vec(p) for p in path],
            "action": beat.action,
            "emotion": emotion,
            "gesture": beat.gesture,
            "line": beat.line,
            "environment": environment,
        })
        if beat.character:
            previous[beat.character] = target

    return {
        "schema_version": 1,
        "kind": "vrm-video/scene-context",
        "project": {
            "title": sp.project.title,
            "resolution": list(sp.project.resolution),
            "fps": sp.project.fps,
            "seed": sp.project.seed,
        },
        "coordinate_system": {
            "units": "metres",
            "up": "+Y",
            "ground_y": 0.0,
            "default_subject_facing": "+Z",
            "default_camera_side": "+Z",
            "node_rotation": "XYZ Euler degrees",
            "primitive_scale": "unit geometry scaled in metres",
        },
        "base_context": _json_model(sp.scene.context),
        "base_graph": _json_model(sp.scene.graph),
        "shots": shots,
        "limitations": [
            "Top-down diagrams are spatial schematics, not final renders.",
            "Voice timing, lip-sync, blinking, spring bones, and post-processing need a full build.",
            "Asset-node dimensions are approximated until the GLTF is loaded by the renderer.",
        ],
    }


def _fmt_vec(value: Any) -> str:
    if not value:
        return "—"
    return "[" + ", ".join(f"{float(v):.2f}" for v in value) + "]"


def _node_rows(graph: dict[str, Any] | None) -> str:
    if not graph or not graph["nodes"]:
        return "| — | — | No authored objects; only sky, ground, and lights | — | — |"
    rows = []
    for node in graph["nodes"]:
        role = node.get("role") or "—"
        if node.get("tags"):
            role += " (" + ", ".join(node["tags"]) + ")"
        rows.append(
            f"| `{node['id']}` | {node['kind']} | {role} | "
            f"{_fmt_vec(node['position'])} | {_fmt_vec(node['scale'])} |"
        )
    return "\n".join(rows)


def render_markdown(context: dict[str, Any]) -> str:
    """Human/agent-readable scene brief with fully resolved per-beat graphs."""
    project = context["project"]
    base = context["base_context"]
    lines = [
        f"# Scene context: {project['title']}",
        "",
        "> Spatial previsualization only. This document is generated without TTS or WebGL;",
        "> final framing, animation, and image quality still require a rendered build.",
        "",
        "## Creative brief",
        "",
        f"- **Location:** {base.get('location') or 'unspecified'}",
        f"- **Mood:** {base.get('mood') or 'unspecified'}",
        f"- **Style:** {base.get('style') or 'unspecified'}",
        f"- **Description:** {base.get('description') or 'unspecified'}",
        "",
        "## Spatial convention",
        "",
        "Metres; +Y is up; ground is y=0; subjects face +Z and the default camera sits on the +Z side.",
        "Primitive nodes are unit shapes scaled in metres. Rotation is XYZ Euler degrees.",
        "Beat edits inherit the base graph unless they explicitly `replace` it.",
        "",
        "## Beats",
        "",
    ]
    for shot in context["shots"]:
        env = shot["environment"]
        graph = env["graph"]
        cam = shot["camera"]
        lines += [
            f"### {shot['id']}",
            "",
            shot["visual_intent"],
            "",
            f"- **Framing:** {shot['framing']}; camera `{cam['move']}`",
            f"- **Camera:** from {_fmt_vec(cam['from_pos'])} to {_fmt_vec(cam['to_pos'])}; "
            f"look at {_fmt_vec(cam['look_at'])}; FOV {cam['fov']}°",
            f"- **Subject:** {shot['character'] or 'none'}; "
            f"from {_fmt_vec(shot['subject_from'])} to {_fmt_vec(shot['subject_to'])}",
            f"- **Performance:** {shot['action'] or 'idle'}; {shot['emotion']}; "
            f"{shot['gesture'] or 'no explicit gesture'}",
        ]
        if shot["line"]:
            lines.append(f"- **Line:** “{shot['line']}”")
        lines += [
            f"- **Scene mood:** {env['context'].get('mood') or 'unspecified'}",
            "",
        ]
        if graph:
            light = graph["lighting"]
            sky = graph["sky"]
            ground = graph["ground"]
            atmosphere = graph["atmosphere"]
            lines += [
                f"**Generated graph:** {len(graph['nodes'])} nodes; "
                f"bounds {_fmt_vec(env['bounds']['min'])} → {_fmt_vec(env['bounds']['max'])}",
                "",
                f"- **Sky:** {sky['top_color']} / {sky['horizon_color']} / {sky['bottom_color']}",
                f"- **Ground:** {ground['color']}, radius {ground['size']} m, "
                f"roughness {ground['roughness']}, metalness {ground['metalness']}",
                f"- **Key:** {light['key_color']} at {_fmt_vec(light['key_position'])}, "
                f"intensity {light['key_intensity']}",
                f"- **Fill/rim:** {light['fill_color']} × {light['fill_intensity']}; "
                f"{light['rim_color']} × {light['rim_intensity']} at {_fmt_vec(light['rim_position'])}",
                f"- **Atmosphere:** fog {atmosphere['fog']}, exposure {atmosphere['exposure']}, "
                f"bloom {atmosphere['bloom']}, vignette {atmosphere['vignette']}, "
                f"grain {atmosphere['grain']}",
                "",
                "| ID | Kind | Role / tags | Position | Scale |",
                "|---|---|---|---|---|",
                _node_rows(graph),
                "",
            ]
        else:
            lines += ["**Legacy environment:** this beat does not use a generated scene graph.", ""]
    lines += ["## Preview limitations", ""]
    lines += [f"- {item}" for item in context["limitations"]]
    return "\n".join(lines) + "\n"


def _svg_node(node: dict[str, Any], project) -> str:
    x, y = project(node["position"])
    sx = max(4.0, abs(node["scale"][0]) * project.scale)
    sy = max(4.0, abs(node["scale"][2]) * project.scale)
    color = node.get("color") or "#808080"
    label = html.escape(f"{node['id']}: {node.get('role') or node['kind']}")
    title = f"<title>{label}</title>"
    if node["kind"] in ("sphere", "cylinder", "torus"):
        shape = (
            f'<ellipse cx="{x:.1f}" cy="{y:.1f}" rx="{sx / 2:.1f}" ry="{sy / 2:.1f}" '
            f'fill="{color}" fill-opacity=".72" stroke="#ffffff" stroke-opacity=".35"/>'
        )
    else:
        shape = (
            f'<rect x="{x - sx / 2:.1f}" y="{y - sy / 2:.1f}" width="{sx:.1f}" height="{sy:.1f}" '
            f'fill="{color}" fill-opacity=".72" stroke="#ffffff" stroke-opacity=".35"/>'
        )
    return f"<g>{title}{shape}</g>"


class _MapProjection:
    def __init__(self, points: list[Vec3], width: int = 360, height: int = 210):
        self.width, self.height = width, height
        xs = [p[0] for p in points] or [-1.0, 1.0]
        zs = [p[2] for p in points] or [-1.0, 1.0]
        cx, cz = (min(xs) + max(xs)) / 2, (min(zs) + max(zs)) / 2
        span_x, span_z = max(3.0, max(xs) - min(xs) + 1.5), max(3.0, max(zs) - min(zs) + 1.5)
        self.scale = min((width - 36) / span_x, (height - 36) / span_z)
        self.cx, self.cz = cx, cz

    def __call__(self, point: Vec3 | list[float]) -> tuple[float, float]:
        return (
            self.width / 2 + (float(point[0]) - self.cx) * self.scale,
            self.height / 2 + (float(point[2]) - self.cz) * self.scale,
        )


def _map_nodes(shot: dict[str, Any]) -> list[dict[str, Any]]:
    """Generated nodes, or legacy props adapted for schematic display."""
    graph = shot["environment"]["graph"]
    if graph:
        return graph["nodes"]
    props = shot["environment"].get("legacy", {}).get("props", [])
    return [{
        "id": f"prop-{index + 1}", "kind": "asset", "role": prop["asset"],
        "position": prop["position"], "scale": prop["scale"], "color": "#808080",
        "tags": ["legacy-prop"],
    } for index, prop in enumerate(props)]


def _shot_map_svg(shot: dict[str, Any]) -> str:
    graph = shot["environment"]["graph"]
    nodes = _map_nodes(shot)
    points: list[Vec3] = []
    for value in (shot["subject_from"], shot["subject_to"], shot["camera"]["from_pos"], shot["camera"]["to_pos"]):
        if value:
            points.append(tuple(value))
    for node in nodes:
        x, y, z = node["position"]
        sx, _, sz = node["scale"]
        points += [tuple(node["position"]), (x - sx, y, z - sz), (x + sx, y, z + sz)]
    project = _MapProjection(points)
    ground = (graph or shot["environment"].get("legacy", {}).get("ground", {})).get("color", "#20242c")
    out = [
        f'<svg viewBox="0 0 {project.width} {project.height}" role="img" '
        f'aria-label="Top-down scene map for {html.escape(shot["id"])}">',
        f'<rect width="100%" height="100%" rx="10" fill="{ground}"/>',
        '<path d="M12 24V12h12 M336 12h12v12 M12 186v12h12 M336 198h12v-12" '
        'fill="none" stroke="#ffffff" stroke-opacity=".12"/>',
    ]
    for node in nodes:
        out.append(_svg_node(node, project))
    path = shot["walk_path"]
    if path:
        coords = " ".join(f"{x:.1f},{y:.1f}" for x, y in (project(p) for p in path))
        out.append(f'<polyline points="{coords}" fill="none" stroke="#65e6c4" stroke-width="2" stroke-dasharray="5 4"/>')
    camera = shot["camera"].get("from_pos")
    target = shot["camera"].get("look_at") or shot["subject_to"]
    if camera and target:
        cx, cy = project(camera)
        tx, ty = project(target)
        out += [
            f'<line x1="{cx:.1f}" y1="{cy:.1f}" x2="{tx:.1f}" y2="{ty:.1f}" '
            'stroke="#ffbf69" stroke-width="1.5" stroke-dasharray="4 3"/>',
            f'<circle cx="{cx:.1f}" cy="{cy:.1f}" r="6" fill="#ffbf69" stroke="#211809" stroke-width="2">'
            '<title>Camera start</title></circle>',
        ]
    subject = shot["subject_to"]
    if subject and shot["character"]:
        x, y = project(subject)
        out.append(
            f'<circle cx="{x:.1f}" cy="{y:.1f}" r="7" fill="#f5f7ff" stroke="#65e6c4" stroke-width="3">'
            f'<title>{html.escape(shot["character"])}</title></circle>'
        )
    out += [
        '<text x="14" y="24" fill="#ffffff" fill-opacity=".7" font-size="10">TOP VIEW · +Z ↓</text>',
        '<text x="14" y="196" fill="#ffbf69" font-size="10">● camera</text>',
        '<text x="85" y="196" fill="#ffffff" font-size="10">● subject</text>',
        "</svg>",
    ]
    return "".join(out)


def render_html(context: dict[str, Any]) -> str:
    """Standalone, script-free HTML with one spatial map per beat."""
    project = context["project"]
    base = context["base_context"]
    cards: list[str] = []
    for shot in context["shots"]:
        graph = shot["environment"]["graph"]
        env = shot["environment"]
        nodes = _map_nodes(shot)
        node_html = "".join(
            f"<li><code>{html.escape(node['id'])}</code> <span>{html.escape(node['kind'])}</span>"
            f"<small>{html.escape(node.get('role') or 'unlabelled role')} · "
            f"position {_fmt_vec(node['position'])} · scale {_fmt_vec(node['scale'])}</small></li>"
            for node in nodes
        ) or "<li>No generated nodes or legacy props; sky, ground, and lights only.</li>"
        node_kind_label = "generated scene" if graph else "legacy prop"
        lighting = ""
        if graph:
            light = graph["lighting"]
            lighting = (
                f"<p><b>Light</b> key {light['key_color']} × {light['key_intensity']} at "
                f"{_fmt_vec(light['key_position'])}; fill {light['fill_color']} × "
                f"{light['fill_intensity']}; rim {light['rim_color']} × {light['rim_intensity']}</p>"
            )
        line = f"<blockquote>{html.escape(shot['line'])}</blockquote>" if shot["line"] else ""
        cards.append(f"""
<article class="card">
  <div class="map">{_shot_map_svg(shot)}</div>
  <div class="details">
    <p class="eyebrow">BEAT {shot['index'] + 1:02d} · {html.escape(shot['framing']).upper()}</p>
    <h2>{html.escape(shot['id'])}</h2>
    <p class="intent">{html.escape(shot['visual_intent'])}</p>
    {line}
    <p><b>Performance</b> {html.escape(shot['character'] or 'no character')} ·
       {html.escape(shot['emotion'])} · {html.escape(shot['action'] or 'idle')} ·
       {html.escape(shot['gesture'] or 'no explicit gesture')}</p>
    <p><b>Camera</b> {html.escape(shot['camera']['move'])} ·
       {_fmt_vec(shot['camera']['from_pos'])} → {_fmt_vec(shot['camera']['to_pos'])};
       look at {_fmt_vec(shot['camera']['look_at'])}</p>
    <p><b>Scene mood</b> {html.escape(env['context'].get('mood') or 'unspecified')}</p>
    {lighting}
    <details><summary>{len(nodes)} {node_kind_label} nodes</summary><ul>{node_html}</ul></details>
  </div>
</article>""")
    limitations = "".join(f"<li>{html.escape(item)}</li>" for item in context["limitations"])
    return f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>{html.escape(project['title'])} · scene context</title>
<style>
:root{{color-scheme:dark;--bg:#0b0e14;--panel:#141924;--muted:#9aa7bd;--accent:#65e6c4}}
*{{box-sizing:border-box}}body{{margin:0;background:var(--bg);color:#edf2ff;font:15px/1.55 system-ui,sans-serif}}
main{{max-width:1180px;margin:auto;padding:42px 24px}}h1{{font-size:clamp(28px,5vw,48px);margin:.2em 0}}
h2{{font-size:20px;margin:.15em 0}}p{{margin:.55em 0}}.eyebrow{{color:var(--accent);font-size:11px;letter-spacing:.14em;font-weight:700}}
.lede{{max-width:800px;color:var(--muted);font-size:17px}}.brief{{border-left:3px solid var(--accent);padding:8px 18px;margin:24px 0}}
.card{{display:grid;grid-template-columns:minmax(280px,360px) 1fr;gap:24px;background:var(--panel);border:1px solid #263044;border-radius:16px;padding:18px;margin:20px 0}}
.map svg{{width:100%;height:auto;display:block}}.intent{{font-size:17px;color:#fff}}blockquote{{margin:12px 0;color:#ced8ed;font-style:italic}}
.details>p:not(.eyebrow):not(.intent){{color:var(--muted);font-size:13px}}details{{margin-top:14px}}summary{{cursor:pointer;color:var(--accent)}}
ul{{padding-left:20px}}li{{margin:8px 0}}li span{{color:var(--muted)}}li small{{display:block;color:var(--muted)}}code{{color:#ffbf69}}
.notice{{font-size:12px;color:var(--muted);border-top:1px solid #263044;margin-top:30px;padding-top:20px}}
@media(max-width:760px){{.card{{grid-template-columns:1fr}}main{{padding:24px 14px}}}}
</style></head><body><main>
<p class="eyebrow">GENERATED ENVIRONMENT · VOICE-FREE PREVISUALIZATION</p>
<h1>{html.escape(project['title'])}</h1>
<p class="lede">An original scene graph authored from context. These maps expose layout and intent before TTS or rendering; they are not final frames.</p>
<div class="brief"><b>{html.escape(base.get('location') or 'Unspecified location')}</b><br>
{html.escape(base.get('description') or 'No context description supplied.')}<br>
<small>{html.escape(base.get('mood') or 'unspecified')} · {html.escape(base.get('style') or 'unspecified')}</small></div>
{''.join(cards)}
<div class="notice"><b>Preview limitations</b><ul>{limitations}</ul></div>
</main></body></html>"""


def write_scene_context(sp: Screenplay, root: Path, out: Path) -> dict[str, Path]:
    """Write scene-context.json, .md, and .html and return their paths."""
    out = Path(out)
    out.mkdir(parents=True, exist_ok=True)
    context = build_scene_context(sp, Path(root))
    paths = {
        "json": out / "scene-context.json",
        "markdown": out / "scene-context.md",
        "html": out / "scene-context.html",
    }
    paths["json"].write_text(json.dumps(context, indent=2) + "\n", encoding="utf-8")
    paths["markdown"].write_text(render_markdown(context), encoding="utf-8")
    paths["html"].write_text(render_html(context), encoding="utf-8")
    return paths
