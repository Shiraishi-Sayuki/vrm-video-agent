"""Context-driven scene graph compilation and voice-free preview tests."""
from __future__ import annotations

import json
from pathlib import Path

import pytest
import yaml

from vrm_video.cli import main
from vrm_video.render.scene_env import compile_scene
from vrm_video.scene_context import build_scene_context, render_html, write_scene_context
from vrm_video.schema import SceneGraphSpec, SceneNodeSpec, Screenplay


def _screenplay() -> Screenplay:
    return Screenplay.model_validate({
        "project": {
            "title": "A <generated> place",
            "tts": {"chain": []},
        },
        "characters": [{"id": "hero", "vrm": "hero.vrm"}],
        "scene": {
            "context": {
                "location": "An impossible library above the clouds",
                "description": "A quiet circular reading space with floating index lights.",
                "mood": "curious and calm",
                "style": "miniature cinematic realism",
            },
            "graph": {
                "sky": {
                    "top_color": "#10182f",
                    "horizon_color": "#75658a",
                    "bottom_color": "#171421",
                },
                "ground": {"size": 18, "color": "#252131", "roughness": 0.7},
                "lighting": {
                    "key_color": "#ffd2a1",
                    "key_position": [3, 5, 2],
                    "fill_color": "#7d9bd2",
                },
                "atmosphere": {"fog": 0.015, "exposure": 1.4},
                "nodes": [
                    {
                        "id": "backdrop", "kind": "box", "role": "curved-library-wall",
                        "position": [0, 1.5, -2.5], "scale": [6, 3, 0.15],
                        "color": "#26334b", "tags": ["background", "architecture"],
                    },
                    {
                        "id": "index-ring", "kind": "torus", "role": "floating-index",
                        "position": [0, 1.6, -2.2], "scale": [2, 2, 2],
                        "color": "#e6b86a", "emissive": "#e6b86a", "emissive_intensity": 1.2,
                    },
                    {
                        "id": "orb", "kind": "sphere", "role": "reading-light",
                        "position": [1.8, 1.8, -0.8], "scale": [0.25, 0.25, 0.25],
                    },
                    {
                        "id": "plinth", "kind": "cylinder", "role": "reading-platform",
                        "position": [0, -0.08, 0], "scale": [3, 0.16, 3],
                    },
                ],
            },
        },
        "beats": [
            {
                "id": "arrival", "shot": "wide", "character": "hero",
                "target": [0, 0, 0.4], "visual_intent": "Reveal the impossible library.",
            },
            {
                "id": "discovery", "shot": "close_up", "character": "hero",
                "visual_intent": "A <safe> discovery, framed by the glowing index.",
                "scene": {
                    "lighting": {"key_intensity": 3.4},
                    "update": [{"id": "backdrop", "color": "#3c2454"}],
                    "remove": ["orb"],
                    "add": [{
                        "id": "discovery-marker", "kind": "box", "role": "story-accent",
                        "position": [-1.2, 1.2, -1], "scale": [0.08, 0.8, 0.08],
                        "emissive": "#65e6c4", "emissive_intensity": 2,
                    }],
                },
            },
        ],
    })


def test_scene_compiler_preserves_base_and_applies_partial_beat_edits():
    sp = _screenplay()
    base = compile_scene(sp.scene)
    discovery = compile_scene(sp.scene, sp.beats[1].scene)

    assert base.graph is not None and discovery.graph is not None
    assert len(base.graph.nodes) == 4
    assert [node.id for node in discovery.graph.nodes] == [
        "backdrop", "index-ring", "plinth", "discovery-marker",
    ]
    changed = next(node for node in discovery.graph.nodes if node.id == "backdrop")
    original = next(node for node in base.graph.nodes if node.id == "backdrop")
    assert changed.color == "#3c2454"
    assert original.color == "#26334b"  # no mutation/shared nested state
    assert discovery.graph.lighting.key_intensity == 3.4
    assert discovery.graph.lighting.key_color == "#ffd2a1"  # partial merge
    assert discovery.context.location == base.context.location
    assert sp.scene.graph is not None and len(sp.scene.graph.nodes) == 4


def test_scene_replace_starts_a_new_location():
    from vrm_video.schema import SceneOverrideSpec

    sp = _screenplay()
    override = SceneOverrideSpec(
        replace=SceneGraphSpec(nodes=[SceneNodeSpec(id="new-floor-marker", kind="cylinder")]),
    )
    compiled = compile_scene(sp.scene, override)
    assert compiled.graph is not None
    assert [node.id for node in compiled.graph.nodes] == ["new-floor-marker"]
    # Inherited library nodes are gone; replacement defines a new location.


def test_unknown_scene_edit_and_bad_scale_are_actionable():
    sp = _screenplay()
    bad = sp.beats[1].scene.model_copy(update={
        "add": [], "update": [], "remove": ["not-there"],
    })
    with pytest.raises(ValueError, match="unknown scene node 'not-there'"):
        compile_scene(sp.scene, bad)
    with pytest.raises(ValueError, match="scale components must be > 0"):
        SceneNodeSpec(id="flat", kind="box", scale=[1, 0, 1])


def test_generated_asset_node_resolves_before_tts(tmp_path):
    sp = _screenplay()
    asset = tmp_path / "reading-desk.glb"
    asset.write_bytes(b"test")
    graph = sp.scene.graph.model_copy(update={
        "nodes": [SceneNodeSpec(id="desk", kind="asset", asset="reading-desk.glb")],
    })
    scene = sp.scene.model_copy(update={"graph": graph})
    compiled = compile_scene(scene, root=tmp_path)
    assert compiled.graph.nodes[0].asset == str(asset.resolve())

    missing = scene.graph.nodes[0].model_copy(update={"asset": "missing.glb"})
    scene.graph.nodes = [missing]
    with pytest.raises(ValueError, match="asset missing"):
        compile_scene(scene, root=tmp_path)


def test_context_preview_is_voice_free_and_writes_all_views(tmp_path, monkeypatch):
    import vrm_video.tts.router as router_module

    def no_tts(*args, **kwargs):
        raise AssertionError("scene preview must not construct TTS")

    monkeypatch.setattr(router_module.TTSRouter, "__init__", no_tts)
    sp = _screenplay()
    context = build_scene_context(sp, tmp_path)
    assert context["kind"] == "vrm-video/scene-context"
    assert len(context["shots"]) == 2
    assert context["shots"][0]["environment"]["graph"]["nodes"][0]["id"] == "backdrop"
    assert context["shots"][1]["visual_intent"].startswith("A <safe> discovery")
    assert context["shots"][1]["camera"]["preset"] == "close_up"

    paths = write_scene_context(sp, tmp_path, tmp_path / "preview")
    assert all(path.is_file() for path in paths.values())
    data = json.loads(paths["json"].read_text())
    assert data["shots"][1]["environment"]["graph"]["lighting"]["key_intensity"] == 3.4
    markdown = paths["markdown"].read_text()
    assert "impossible library" in markdown
    assert "discovery-marker" in markdown
    page = paths["html"].read_text()
    assert "A &lt;safe&gt; discovery" in page
    assert "A <safe> discovery" not in page
    assert "TOP VIEW" in page
    assert "<script" not in page.lower()


def test_legacy_preview_keeps_props_visible(tmp_path):
    sp = Screenplay.model_validate({
        "scene": {"props": [{"asset": "old-set.glb", "position": [2, 0, -1]}]},
        "beats": [{"id": "legacy"}],
    })
    context = build_scene_context(sp, tmp_path)
    page = render_html(context)
    assert "1 legacy prop nodes" in page
    assert "prop-1: old-set.glb" in page


def test_context_cli_json_does_not_build_a_plan(tmp_path, monkeypatch, capsys):
    import vrm_video.tts.router as router_module

    monkeypatch.setattr(router_module.TTSRouter, "__init__", lambda *a: (_ for _ in ()).throw(
        AssertionError("TTS constructed")))
    path = tmp_path / "screenplay.yaml"
    path.write_text(yaml.safe_dump(_screenplay().model_dump(mode="json")))
    assert main(["context", str(path), "--json"]) == 0
    payload = json.loads(capsys.readouterr().out)
    assert [shot["beat_id"] for shot in payload["shots"]] == ["arrival", "discovery"]


def test_plan_stores_fully_resolved_generated_graph(tmp_path):
    from vrm_video.planner import plan_screenplay

    sp = _screenplay()
    plan = plan_screenplay(sp, tmp_path, tmp_path / "work")
    assert plan.shots[0].scene_graph is not None
    assert plan.shots[0].scene_context.location.startswith("An impossible")
    assert plan.shots[0].visual_intent == "Reveal the impossible library."
    assert plan.shots[0].ground == plan.shots[0].scene_graph.ground
    assert plan.shots[1].atmosphere == plan.shots[1].scene_graph.atmosphere
    assert len(plan.shots[0].scene_graph.nodes) == 4
    assert len(plan.shots[1].scene_graph.nodes) == 4
    assert plan.shots[0].scene_graph.nodes[0].color != plan.shots[1].scene_graph.nodes[0].color
