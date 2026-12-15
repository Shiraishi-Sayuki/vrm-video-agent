"""Locomotion: waypoint paths, timing from walk speed, arrival, idle hold.

Assumptions (documented in README):
- ground is y=0; characters stand upright (VRM hip height handled by renderer)
- default walk speed 1.1 m/s, turn rate 240 deg/s, arrival snap 6 cm
- paths are straight segments between waypoints (no obstacle avoidance);
  planner keeps targets clear of props
"""
from __future__ import annotations

import math

from ..schema import Vec3, dist

WALK_SPEED = 1.1          # m/s
TURN_RATE_DEG = 240.0     # deg/s
ARRIVE_EPS = 0.06         # m


def path_length(path: list[Vec3]) -> float:
    total = 0.0
    for a, b in zip(path, path[1:]):
        total += dist(a, b)
    return total


def walk_duration(path: list[Vec3], speed: float = WALK_SPEED) -> float:
    return path_length(path) / max(0.05, speed)


def turn_duration(from_dir: Vec3, to_dir: Vec3) -> float:
    a = math.degrees(math.atan2(from_dir[0], from_dir[2]))
    b = math.degrees(math.atan2(to_dir[0], to_dir[2]))
    return abs(a - b) / TURN_RATE_DEG


def segment_dirs(path: list[Vec3]) -> list[Vec3]:
    dirs: list[Vec3] = []
    for a, b in zip(path, path[1:]):
        dx, dz = b[0] - a[0], b[2] - a[2]
        n = math.hypot(dx, dz) or 1.0
        dirs.append((dx / n, 0.0, dz / n))
    return dirs


def sample_path(path: list[Vec3], t: float, total: float) -> tuple[Vec3, float]:
    """Position + facing yaw (radians, atan2 convention) at normalized t."""
    if not path or total <= 0:
        return (path[0] if path else (0, 0, 0)), 0.0
    if len(path) == 1:
        return path[0], 0.0
    target_len = max(0.0, min(1.0, t)) * total
    acc = 0.0
    for a, b, d in zip(path, path[1:], segment_dirs(path)):
        seg = dist(a, b)
        if acc + seg >= target_len - 1e-9:
            u = (target_len - acc) / max(seg, 1e-9)
            pos = (a[0] + (b[0] - a[0]) * u, a[1] + (b[1] - a[1]) * u,
                   a[2] + (b[2] - a[2]) * u)
            return pos, math.atan2(d[0], d[2])
        acc += seg
    last = path[-1]
    d = segment_dirs(path)[-1]
    return last, math.atan2(d[0], d[2])


def default_character_position(sp, beat_index: int) -> Vec3:
    """Starting positions when a beat gives no explicit position:
    fan characters around the origin so two-shots don't overlap."""
    n = max(1, len(sp.characters))
    slot = beat_index % max(1, n)
    if n == 1:
        return (0.0, 0.0, 0.0)
    angle = (slot / n) * math.pi * 2
    r = 0.9
    return (math.sin(angle) * r, 0.0, math.cos(angle) * r)


def build_path(start: Vec3, target: Vec3) -> list[Vec3]:
    """Straight segment; snaps target into the arrival epsilon."""
    if dist(start, target) <= ARRIVE_EPS:
        return [start]
    return [start, target]
