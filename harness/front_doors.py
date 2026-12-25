# SPDX-License-Identifier: GPL-3.0-or-later
"""The one door the game draws on an ordinary building (game/src/building-fabric.js), turned to the road.

The game puts it in the middle of the longest outer wall. This stage looks for a wall that faces a road or a path and writes
`fabric.door` where that is another one: the middle of the wall in metres [east, north] of the middle of the building's bounding
box, as `fabric.apartment_entrances` does. The game takes the outer wall nearest to it. A place outlives a change of the outline
better than the number of a wall, and a building without it looks as before.

The floor of a building is as high as the highest ground under its outline. Where the ground at the door is lower, `fabric.steps`
says how one gets up to it: a flight straight out from the door, along the wall to the left or the right as seen from outside, or
no flight and a door `down` at the ground."""

import math
from collections import Counter, defaultdict

import shapely
from shapely import STRtree
from shapely.geometry import LineString, Polygon

from .geo import LocalFrame
from .scene_tiles import elevation

WALL_M, SAME_M = 4, 0.01     # a door needs a longer wall; walls closer in length than this are equal, and the first one wins
DOOR_M, CLEAR_M = 1.65, 3    # the frame of the door, and the free ground in front of it
REACH_M = 80                 # a road farther away than this does not count
BACK_M = 20                  # a path, a service road or a track counts as this much farther away than a street
NEAR_M = 10                  # of the walls whose road is at most this much farther than the nearest one, the longest wins
AHEAD = 0.5                  # the cosine of the angle between the wall's normal and the way to the road, at most 60 degrees
NOT_WALKED = {"motorway", "motorway_link", "trunk", "trunk_link"}
BACK = {"service", "track"}
NO_DOOR = {"canopy", "service", "panel-balcony", "panel-loggia", "panel-relief", "panel-tower", "panel-renovated"}   # or stairwells

# The width of a bay by family (building-fabric.js bayWidths): the door is in the middle one. Schools have a wide lobby instead.
BAY_M = {"plaster": 3.2, "brick": 3.0, "timber": 2.8, "panel": 3.3, "office": 2.1, "hall": 6, "shopfront": 4, "rendered": 3.4}
SILL_M = 0.15                # the ground may be this much below the floor before there are steps
MOST_M = 2.2                 # a flight up to a floor higher than this is hard to believe
STRAIGHT_M = 0.6             # up to this height the steps rather go straight out, and above it along the wall
RISER_M, TREAD_M, LANDING_M, STEPS_M = 0.19, 0.3, 1.1, 1.7       # building-fabric.js doorSteps draws them
LOW_M = 1.9                  # a lower door has no steps: the game draws a hatch down to the ground


def walls_of(ring):
    """(a, b, length) of the walls of a closed ring."""
    return [(a, b, math.dist(a, b)) for a, b in zip(ring, ring[1:])]


def longest(walls):
    """The number of the longest wall. Rounding must not choose between equal ones, so the first of them wins."""
    best = None
    for k, (*_, length) in enumerate(walls):
        if best is None or length > walls[best][2] + SAME_M:
            best = k
    return best


def middle_of(ring):
    xs, ys = zip(*ring)
    return (min(xs) + max(xs)) / 2, (min(ys) + max(ys)) / 2


def door_wall(ring, door=None):
    """The number of the wall with the door, as the game picks it, or None. `ring` is closed, in metres east and south."""
    walls = walls_of(ring)
    if door:
        x, z = middle_of(ring)
        spot = shapely.Point(x + door[0], z - door[1])
        near = [(spot.distance(LineString([a, b])), k) for k, (a, b, length) in enumerate(walls) if length > WALL_M]
        if near:
            return min(near)[1]
    best = longest(walls)
    return best if best is not None and walls[best][2] > WALL_M else None


def streets_of(scene, frame):
    """The lines of (the streets, everything else people walk on)."""
    streets, back = [], []
    for feature in scene["geography"]["features"]:
        props, geometry = feature["properties"], feature.get("geometry") or {}
        if (props.get("kind") not in ("road", "path") or geometry.get("type") != "LineString" or props.get("highway") in NOT_WALKED
                or props.get("tunnel") or props.get("indoor") or props.get("foot") == "no"):
            continue
        line = LineString([frame.project(*c[:2]) for c in geometry["coordinates"]])
        (back if props["kind"] == "path" or props.get("highway") in BACK else streets).append(line)
    return streets, back


def turn_doors(scene):
    """Write `fabric.door` where a wall that faces a road is not the one with the door. Returns how many doors moved."""
    west, south, east, north = scene["bbox"]
    frame = LocalFrame([(west + east) / 2, (south + north) / 2])
    outlines, owners, spots, rows = [], [], [], []
    for feature in scene["buildings"]["features"]:
        geometry, fabric = feature["geometry"], feature["properties"].get("fabric")
        polygons = [geometry["coordinates"]] if geometry["type"] == "Polygon" else geometry["coordinates"]
        rings = [[[frame.project(*c[:2]) for c in ring] for ring in rings] for rings in polygons]
        outlines += [Polygon(shell, holes) for shell, *holes in rings]
        # One field cannot say where the doors of several parts are.
        if len(rings) > 1 or not fabric or fabric.get("family") in NO_DOOR:
            continue
        if fabric.get("apartment_entrances") or fabric.get("door"):
            continue                         # the real entrances are known
        ring, side = rings[0][0], 1 if outlines[-1].exterior.is_ccw else -1
        for k, (a, b, length) in enumerate(walls_of(ring)):
            if length > WALL_M + 0.1:        # a tile rounds its corners
                out = side * (b[1] - a[1]) / length, side * (a[0] - b[0]) / length
                owners.append((fabric, ring))
                spots.append(((a[0] + b[0]) / 2, (a[1] + b[1]) / 2))
                rows.append((k, length, out))
    near = defaultdict(dict)                 # the distance to the road that each wall faces, by building
    buildings = STRtree(outlines)
    for lines, farther in zip(streets_of(scene, frame), (0, BACK_M)):
        if not lines or not spots:
            continue
        found = {}
        points, tree = shapely.points(spots), STRtree(lines)
        for wall, line in sorted(zip(*(row.tolist() for row in tree.query_nearest(points, max_distance=REACH_M)))):
            found.setdefault(wall, line)
        for wall, line in found.items():
            (x, z), (k, length, out) = spots[wall], rows[wall]
            spot = lines[line].interpolate(lines[line].project(points[wall]))
            away = math.hypot(spot.x - x, spot.y - z)
            if away < 0.1 or (spot.x - x) * out[0] + (spot.y - z) * out[1] < AHEAD * away:
                continue
            start, clear, half = (x + 0.1 * out[0], z + 0.1 * out[1]), min(CLEAR_M, away), DOOR_M / 2
            front = Polygon([(start[0] - s * out[1] + d * out[0], start[1] + s * out[0] + d * out[1])
                             for s, d in ((-half, 0), (half, 0), (half, clear), (-half, clear))])
            way = LineString([start, (spot.x, spot.y)])
            if any(len(buildings.query(shape, predicate="intersects")) for shape in (front, way)):
                continue                     # a neighbour, an annex or another wing stands there
            fabric, ring = owners[wall]
            row = near[id(fabric)].setdefault(k, (away + farther, length, fabric, ring))
            if away + farther < row[0]:
                near[id(fabric)][k] = (away + farther, *row[1:])
    moved = 0
    for walls in near.values():
        limit = min(cost for cost, *_ in walls.values()) + NEAR_M
        best = None
        # Of equally long walls the one with the nearer road, then the first.
        for k, (cost, length, fabric, ring) in sorted(walls.items(), key=lambda row: (round(row[1][0], 2), row[0])):
            if cost <= limit and (best is None or length > best[1] + SAME_M):
                best = k, length, fabric, ring
        k, _, fabric, ring = best
        if k != door_wall(ring):
            (x, z), (a, b) = middle_of(ring), ring[k:k + 2]
            fabric["door"] = [round((a[0] + b[0]) / 2 - x, 1), round(z - (a[1] + b[1]) / 2, 1)]
            moved += 1
    return moved


def door_spot(family, wall):
    """The place of the door on its wall (a, b, length), in the middle of a bay."""
    a, b, length = wall
    bays = max(1, math.floor(length / BAY_M[family] + 0.5))
    bay = min(bays - 1, max(0, math.floor(((bays - 1) / 2 - 1) / 3 + 0.5) * 3 + 1)) if family == "shopfront" else bays // 2
    return tuple(p + (bay + 0.5) / bays * (q - p) for p, q in zip(a, b))


def flight(spot, out, side, floor, ground):
    """(outline of the steps on the ground, how many) from a door at `spot` up to `floor`, or None if they do not reach the ground.
    `side` is "out", "left" or "right"; `ground(x, z)` is the height of the terrain."""
    along = {"left": (-out[1], out[0]), "right": (out[1], -out[0])}.get(side)
    steps = 1
    while steps * RISER_M <= MOST_M + RISER_M:
        far = (steps - 1) * TREAD_M
        if along:                            # the landing in front of the door, then down along the wall
            foot = [spot[k] + along[k] * (STEPS_M / 2 + far) + out[k] * LANDING_M / 2 for k in (0, 1)]
        else:
            foot = [spot[k] + out[k] * (LANDING_M + far) for k in (0, 1)]
        if (floor - ground(*foot)) / steps <= RISER_M:
            u = along or (-out[1], out[0])
            wide, deep = STEPS_M / 2 + (far if along else 0), LANDING_M + (0 if along else far)
            corners = ((-STEPS_M / 2, 0.02), (wide, 0.02), (wide, deep), (-STEPS_M / 2, deep))
            return Polygon([(spot[0] + s * u[0] + d * out[0], spot[1] + s * u[1] + d * out[1]) for s, d in corners]), steps
        steps += 1
    return None


def set_steps(scene):
    """Write `fabric.steps` for the doors that stand higher than the ground before them. Returns how many of each kind."""
    west, south, east, north = scene["bbox"]
    frame, terrain, count = LocalFrame([(west + east) / 2, (south + north) / 2]), scene.get("terrain") or {}, Counter()
    datum = next((z for z in terrain.get("elevations") or () if z is not None and math.isfinite(z)), None)
    if datum is None:
        return count
    ground = lambda x, z: elevation(terrain, datum, *frame.unproject(x, z))  # noqa: E731
    outlines, doors, ways = [], [], []
    for feature in scene["buildings"]["features"]:
        geometry, props = feature["geometry"], feature["properties"]
        polygons = [geometry["coordinates"]] if geometry["type"] == "Polygon" else geometry["coordinates"]
        rings = [[[frame.project(*c[:2]) for c in ring] for ring in rings] for rings in polygons]
        outlines += [Polygon(shell, holes) for shell, *holes in rings]
        fabric = props.get("fabric") or {}
        if len(rings) > 1 or fabric.get("family") not in BAY_M or fabric.get("apartment_entrances") or fabric.get("steps"):
            continue
        ring = rings[0][0]
        walls = walls_of(ring)
        if (k := door_wall(ring, fabric.get("door"))) is None:
            continue
        (a, b, length), side, floor = walls[k], 1 if outlines[-1].exterior.is_ccw else -1, max(ground(*p) for p in ring)
        spot = door_spot(fabric["family"], walls[k])
        if floor - ground(*spot) > SILL_M:
            doors.append((fabric, spot, (side * (b[1] - a[1]) / length, side * (a[0] - b[0]) / length), floor))
    for feature in scene["geography"]["features"]:
        props, geometry = feature["properties"], feature.get("geometry") or {}
        if props.get("kind") in ("road", "path") and geometry.get("type") == "LineString" and not props.get("tunnel"):
            line = LineString([frame.project(*c[:2]) for c in geometry["coordinates"]])
            ways.append((line, line.buffer((props.get("width_m") or (6 if props["kind"] == "road" else 2.5)) / 2), props["kind"] == "path"))
    buildings, paved = STRtree(outlines), STRtree([area for _, area, _ in ways])

    def free(area, spot):
        if len(buildings.query(area, predicate="intersects")):
            return False
        for k in paved.query(area, predicate="intersects"):
            line, _, path = ways[k]
            # A path that ends at the door leads to its steps.
            if not (path and min(math.dist(spot, line.coords[i]) for i in (0, -1)) < LANDING_M + 2):
                return False
        return True

    for fabric, spot, out, floor in doors:
        drop, found = floor - ground(*spot), []
        for order, side in enumerate(("out", "left", "right")):
            if drop <= MOST_M and (made := flight(spot, out, side, floor, ground)) and free(made[0], spot):
                found.append(((side == "out") != (drop <= STRAIGHT_M), made[1], order, side))
        fabric["steps"] = min(found)[-1] if found else "down"
        count[fabric["steps"]] += 1
    return count
