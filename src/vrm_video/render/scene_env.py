"""Compile agent-authored scene context and graphs into deterministic shot scenes.

New screenplays provide ``scene.context`` (the creative brief) and
``scene.graph`` (the agent's original environment design). Beats may patch the
base graph with explicit add/update/remove operations or replace it for a new
location. Legacy HDRI/prop scenes remain supported through the same interface.

Compilation is pure Python and happens before TTS. The renderer only receives
concrete JSON; it never interprets prose or invokes an agent.
"""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import TypeVar

from pydantic import BaseModel

from ..schema import (
    AtmosphereSpec, GroundSpec, SceneContextSpec, SceneGraphSpec, SceneOverrideSpec,
    SceneSpec, Screenplay, ShotPlan,
)

_TIME_OF_DAY = {
    "dawn":    {"sun_elev_deg": 8.0,  "sun_color": "#ffb27a", "ambient": "#7f8fb3", "intensity": 1.5},
    "day":     {"sun_elev_deg": 55.0, "sun_color": "#fff4e0", "ambient": "#bfd4ff", "intensity": 2.6},
    "evening": {"sun_elev_deg": 18.0, "sun_color": "#ff9d5c", "ambient": "#5c6b9e", "intensity": 1.8},
    "night":   {"sun_elev_deg": -6.0, "sun_color": "#9db4ff", "ambient": "#26304d", "intensity": 0.7},
}

ModelT = TypeVar("ModelT", bound=BaseModel)


@dataclass
class CompiledScene:
    context: SceneContextSpec
    graph: SceneGraphSpec | None
    ground: GroundSpec
    atmosphere: AtmosphereSpec


def sun_params(tod: str) -> dict:
    """Legacy time-of-day rig (not used for generated scene graphs)."""
    return dict(_TIME_OF_DAY.get(tod, _TIME_OF_DAY["evening"]))


def _merge_model(base: ModelT, patch: BaseModel | None) -> ModelT:
    """Deep-copy base and apply non-null fields explicitly present in patch."""
    if patch is None:
        return base.model_copy(deep=True)
    data = base.model_dump()
    data.update(patch.model_dump(exclude_unset=True, exclude_none=True))
    return type(base).model_validate(data)


def compile_scene(
    scene: SceneSpec,
    override: SceneOverrideSpec | None = None,
    root: Path | None = None,
) -> CompiledScene:
    """Resolve one beat's context and scene graph without mutating its source.

    Override order is replace -> remove -> update -> add. Partial sky, ground,
    lighting, atmosphere, context, and node updates only change explicitly set
    fields. A full ``replace`` starts a new location; all other edits inherit
    stable node IDs and transforms from the base graph.
    """
    context = _merge_model(scene.context, override.context if override else None)
    if scene.graph is None:
        if override and any((
            override.replace is not None,
            override.sky is not None,
            override.ground is not None,
            override.lighting is not None,
            override.atmosphere is not None,
            bool(override.add or override.update or override.remove),
        )):
            raise ValueError("beat scene edits require a base scene.graph")
        return CompiledScene(
            context=context,
            graph=None,
            ground=scene.ground.model_copy(deep=True),
            atmosphere=scene.atmosphere.model_copy(deep=True),
        )

    graph = (override.replace if override and override.replace is not None else scene.graph)
    graph = graph.model_copy(deep=True)
    if override:
        graph.sky = _merge_model(graph.sky, override.sky)
        graph.ground = _merge_model(graph.ground, override.ground)
        graph.lighting = _merge_model(graph.lighting, override.lighting)
        graph.atmosphere = _merge_model(graph.atmosphere, override.atmosphere)

    nodes = {node.id: node.model_copy(deep=True) for node in graph.nodes}
    if override:
        for node_id in override.remove:
            if node_id not in nodes:
                raise ValueError(f"cannot remove unknown scene node {node_id!r}")
            del nodes[node_id]
        for patch in override.update:
            if patch.id not in nodes:
                raise ValueError(f"cannot update unknown scene node {patch.id!r}")
            data = nodes[patch.id].model_dump()
            # Null in an update means "leave unchanged". This also keeps a
            # Screenplay -> JSON -> Screenplay round-trip from turning every
            # omitted optional patch field into an explicit null overwrite.
            changes = patch.model_dump(exclude_unset=True, exclude_none=True)
            changes.pop("id", None)
            data.update(changes)
            if changes.get("kind") not in (None, "asset"):
                data["asset"] = None
            from ..schema import SceneNodeSpec

            nodes[patch.id] = SceneNodeSpec.model_validate(data)
        for node in override.add:
            if node.id in nodes:
                raise ValueError(f"cannot add duplicate scene node {node.id!r}")
            nodes[node.id] = node.model_copy(deep=True)
    graph.nodes = list(nodes.values())

    if root is not None:
        from ..assets import resolve

        for node in graph.nodes:
            if node.kind != "asset" or not node.asset:
                continue
            path = resolve(node.asset, Path(root))
            if not path.is_file():
                raise ValueError(f"scene node {node.id!r}: asset missing: {path}")
            node.asset = str(path)

    # Revalidate after patches, including primitive/asset consistency and IDs.
    graph = SceneGraphSpec.model_validate(graph.model_dump())
    return CompiledScene(
        context=context,
        graph=graph,
        ground=graph.ground.model_copy(deep=True),
        atmosphere=graph.atmosphere.model_copy(deep=True),
    )


def graph_bounds(graph: SceneGraphSpec) -> dict[str, list[float]]:
    """Conservative XZ bounds for previews, lights, and agent diagnostics."""
    if not graph.nodes:
        return {"min": [-1.0, 0.0, -1.0], "max": [1.0, 3.0, 1.0]}
    lo = [float("inf"), float("inf"), float("inf")]
    hi = [float("-inf"), float("-inf"), float("-inf")]
    for node in graph.nodes:
        # Asset bounds are unknown before GLTF parsing; scale is a safe local
        # preview approximation. Primitive unit geometry fits within +/-scale.
        radius = max(abs(v) for v in node.scale)
        for axis in range(3):
            lo[axis] = min(lo[axis], node.position[axis] - radius)
            hi[axis] = max(hi[axis], node.position[axis] + radius)
    return {
        "min": [round(v, 3) for v in lo],
        "max": [round(v, 3) for v in hi],
    }


def shot_environment(shot: ShotPlan, scene: SceneSpec, root: Path) -> dict:
    """Resolve the renderer-independent environment payload for one shot."""
    return {
        "environment": shot.environment,
        "context": shot.scene_context.model_dump(),
        "graph": shot.scene_graph.model_dump() if shot.scene_graph else None,
        "hdri": shot.hdri,
        "ground": shot.ground.model_dump(),
        "props": [p.model_dump() for p in shot.props],
        "atmosphere": shot.atmosphere.model_dump(),
        "sun": sun_params(shot.atmosphere.time_of_day),
    }


def validate_scene(scene: SceneSpec, root: Path) -> list[str]:
    """Problems that block or degrade base-scene rendering (doctor + review)."""
    problems: list[str] = []
    if scene.graph:
        if not scene.context.description.strip():
            problems.append("scene.graph needs scene.context.description describing the visual brief")
        for node in scene.graph.nodes:
            if node.kind == "asset" and node.asset:
                from ..assets import resolve

                path = resolve(node.asset, root)
                if not path.is_file():
                    problems.append(f"scene node {node.id!r} missing: {path}")
        # Graph validation already covers the modern path; do not report
        # irrelevant legacy HDRI/prop fields that the renderer will ignore.
        return problems
    if scene.environment == "custom" and not scene.hdri:
        problems.append("environment 'custom' without scene.hdri: falls back to synthetic sky")
    if scene.hdri:
        p = Path(scene.hdri)
        if not p.is_absolute():
            p = root / p
        if not p.exists():
            problems.append(f"hdri missing: {p}")
    for i, prop in enumerate(scene.props):
        p = Path(prop.asset)
        if not p.is_absolute():
            p = root / p
        if not p.exists():
            problems.append(f"prop {i} missing: {p}")
    return problems


def validate_screenplay_scenes(sp: Screenplay, root: Path) -> list[str]:
    """Compile every beat early so bad scene edits fail before voice synthesis."""
    problems = validate_scene(sp.scene, root)
    for beat in sp.beats:
        try:
            compile_scene(sp.scene, beat.scene, root)
        except ValueError as exc:
            problems.append(f"beat {beat.id}: {exc}")
    return problems
