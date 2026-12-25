# SPDX-License-Identifier: GPL-3.0-or-later

"""Scene format version 3: split version 1 scenes into configurable square tiles.

Each tile has a render file with only the properties the game generators read and a properties file with
everything else keyed by feature id. Merging both files of every tile, without the context copies, gives
back the version 1 feature set exactly.
"""

from . import city_defaults as defaults
import gzip
import hashlib
import json
import math
import re
import shutil
import subprocess
from collections import defaultdict
from pathlib import Path

from shapely import STRtree, get_parts, union_all
from shapely.geometry import LineString, Point, box, mapping, shape

from deploy.scene_assets import calendar_area_files, decoration_references

from . import tile_binary, tile_trim
from .atlas_io import read_detail
from .buildings import _as_polygon
from .context import ROOT, area, write_bytes, write_json
from .geo import METRES_PER_DEGREE_LAT as METRES_LAT, METRES_PER_DEGREE_LON_EQUATOR as METRES_LON_EQUATOR, LocalFrame
from .tile_memory import Ground, memory_bytes

VERSION = 3
KIND = "city-tiles"
TILE_SIZE_M = 500
CONTEXT_RADIUS_M = 30
# transport-stops.js curbFrame looks for the nearest road within 38 m of a stop.
PLATFORM_CONTEXT_RADIUS_M = 40
COMPRESSED_BUDGET = 1.5 * 1024 * 1024
# Radius queries run from these owned features (street-space.js, vegetation.js) ...
QUERY_KINDS = {"road", "path", "platform", "crossing", "signal", "sign"}
# ... and only ever read these indexed features (segment grid, paving strips, mapped paths).
CONTEXT_KINDS = {"road", "path"}
CONTEXT_BUCKET_M = 100
# Shorelines reach this far past the tile square: the ground raster window plus one 64-texel block.
SHORELINE_MARGIN_M = 160
# Same-name bridge / deck-outline features are one deck group only within this distance of the outline.
NAME_LINK_M = 50

# Single render allow-list. Keep in sync with the scene consumer.
# (tests/test_scene_tiles.py compares them). Dotted paths split nested objects; everything not listed goes
# to the properties file. Deviations from the research file: architecture.monument_deck is a render input
# (geometry.js monumentDecks lookup for sculptures on a bridge deck) that the research list missed, and
# geography.pavingFinish is narrowed to what plaza-material.js reads so its sourceUrl and status fields stay
# in the properties file.
FEATURE_TOP = ("type", "id", "geometry")
RENDER_ALLOWLIST = {
    "buildings": (
        "height_m",
        "height_status",
        "floors",
        "buildingLight",
        "roof_shape",
        "fabric.family",
        "fabric.roof",
        # What a city variant or the city defaults chose for the look: building-fabric.js reads them in the detailed view.
        "fabric.wall_color",
        "fabric.roof_color",
        "fabric.roof_fixtures",
        "fabric.roof_muted_lids",
        "fabric.roof_caps",
        "fabric.roof_housings",
        "fabric.gable_color",
        "fabric.balcony_color",
        "fabric.entrance_color",
        "fabric.panel_entrances",
        "fabric.apartment_entrances",
        "fabric.door",
        "fabric.steps",
        "fabric.wall_finish",
        "fabric.roof_finish",
        "fabric.chimney",
        "fabric.storey_m",
        "finish.roof_material",
        "finish.roof_color",
        "finish.wall_color",
        "roof_plan.finish",
        "roof_plan.color",
        "roof_plan.runs",
        "roof_plan.zones",
        "vacant_treatment",
        "wall_art",
    ),
    "geography": (
        "kind",
        "hydroSurface",
        "structure",
        "tunnel",
        "tunnel_type",
        "indoor",
        "location",
        "layer",
        "architecture_target",
        "deck_axis",
        "bank_samples",
        "deck_outline_id",
        "deck_stair",
        "start_deck_join",
        "end_deck_join",
        "roof_access",
        "width",
        "width_m",
        "lanes",
        "highway",
        "footway",
        "bicycle",
        "segregated",
        "foot",
        "surface",
        "cycleSurface",
        "footSurface",
        "sidewalk",
        "sidewalkSurface",
        "cycleway",
        "transitLanes",
        "laneFinish",
        "plazaPavingSpans",
        "trolleyWire",
        "motorDirections",
        "maxspeed",
        "maxspeed:forward",
        "maxspeed:backward",
        "gauge_mm",
        "sport",
        "pavingFinish.slab_m",
        "pavingFinish.bands",
        "bearing",
        "purpose",
        "plateIndex",
        "code",
        "roadBearing",
        "roadWidth",
        "shelter",
        "markings",
        "crossing",
        # stops (transport-stops.js, street-space.js), kerb frames and footbridge decks (geometry.js)
        "platformVersion",
        "shelterOutlines",
        "equipment",
        "adPanels",
        "shelterFamily",
        "roofProfile",
        "bridge",
        "deck_lift_m",
        "standalone_deck",
        "deck_profile",
        # vehicle fleet demo stop (fleet-demo.js boardingLane)
        "gtfsXY",
        "platformCode",
        # trolleybus wire directions and spans, signal supports and mounted heads (trolley_wires.py,
        # signal_supports.py); read once the street renderer draws supports and spans
        "trolleyWireDirections",
        "supportId",
        "mount",
        "stackIndex",
        "armEnd",
        "armLength_m",
        "height_m",
        "wireHeight_m",
        "anchors",
        "colour",
        # transit turn fillets (transit_sweep.py)
        "turnRadius_m",
        "innerRadius_m",
        "outerRadius_m",
        "turnCentre",
        "turnAngle_deg",
        "sweptWidth_m",
    ),
    "vegetation": (
        "kind",
        "form",
        "leaf_type",
        "height_m",
        "crown_diameter_m",
        "trunk_diameter_m",
        "tunnel",
        "indoor",
        "location",
    ),
    "land_cover": ("cover",),
    "street_lighting": ("style", "heads", "height", "material", "streetBearing", "bridgeOutline"),
    "outdoor_advertising": (
        "kind",
        "mount",
        "renderable",
        "rotation_deg",
        "width_m",
        "height_m",
        "base_height_m",
        "total_height_m",
        "cap",
        "faces",
        "support_count",
        "lighting",
        "creativeId",
    ),
    # Business signs (business_signs.py): the tile carries ONE merged model (merge_business_signs); a sign's own
    # record, parts included, stays in props.business_signs[id] for the inspector and the round trip.
    "business_signs": ("kind",),
    "architecture": (
        "target",
        "origin",
        "parts",
        "overlay",
        "ground_anchor",
        "massing_height_m",
        "body_color",
        "monument_deck",
    ),
}
# geography.name is a render input only for bridge decks (centerline <-> deck-outline match by name) and
# stops (transport-stops.js stop name plate); elsewhere it is an inspector heading.
NAMED_KINDS = {"bridge", "platform"}
NAMED_STRUCTURES = {"deck-outline"}
FEATURE_SECTIONS = (
    "buildings",
    "geography",
    "vegetation",
    "land_cover",
    "street_lighting",
    "outdoor_advertising",
    "business_signs",
)
# Layers of compact rows instead of features (docs/SCENES.md): the scene holds {columns, rows, ...}, a tile's render
# file holds only the rows it owns under the same key (the column legend is in the manifest), and a row's first
# column is its ID. A row whose square has no tile goes to the unplaced file.
ROW_LAYERS = ("airfield_lights", "airfield_objects")
# Sections whose tile render record is one merged model instead of a feature list (detail level only: the game never
# copies them into parents or the base layer).
MERGED_SECTIONS = {"business_signs"}
DEFAULT_CITY = defaults.CITY


def allow_tree(paths):
    tree = {}
    for path in paths:
        node = tree
        *parents, leaf = path.split(".")
        for key in parents:
            node = node.setdefault(key, {})
        node[leaf] = True
    return tree


ALLOW_TREES = {section: allow_tree(paths) for section, paths in RENDER_ALLOWLIST.items()}
GEOGRAPHY_NAMED_TREE = {**ALLOW_TREES["geography"], "name": True}
# road-flow.js keys traffic junctions on road name || osmId: both stay in render files for kind=road only.
ROAD_IDENTITY_KINDS = {"road"}
GEOGRAPHY_ROAD_TREE = {**ALLOW_TREES["geography"], "name": True, "osmId": True}


def split(value, tree):
    """Split a dict into (render, rest) by an allow tree; nested objects split by their sub-tree."""
    render, rest = {}, {}
    for key, item in value.items():
        rule = tree.get(key)
        if rule is True or (isinstance(rule, dict) and not isinstance(item, dict)):
            render[key] = item
        elif isinstance(rule, dict):
            inner, outer = split(item, rule)
            if inner or not outer:
                render[key] = inner
            if outer:
                rest[key] = outer
        else:
            rest[key] = item
    return render, rest


def merge(render, rest):
    """Inverse of split."""
    result = dict(render)
    for key, item in rest.items():
        if key in result and isinstance(result[key], dict) and isinstance(item, dict):
            result[key] = merge(result[key], item)
        else:
            result[key] = item
    return result


def split_feature(section, feature):
    props = feature.get("properties") or {}
    tree = ALLOW_TREES[section]
    if section == "geography" and props.get("kind") in ROAD_IDENTITY_KINDS:
        tree = GEOGRAPHY_ROAD_TREE
    elif section == "geography" and (
        props.get("kind") in NAMED_KINDS or props.get("structure") in NAMED_STRUCTURES
    ):
        tree = GEOGRAPHY_NAMED_TREE
    render_props, rest_props = split(props, tree)
    # A metadata-only plan disappears from the render tile. Omit the derived
    # details it would have suppressed, so the tile matches the full scene.
    if section == "buildings" and "roof_plan" in rest_props and "roof_plan" not in render_props:
        fabric = render_props.get("fabric")
        if isinstance(fabric, dict):
            for key in ("roof_color", "roof_fixtures", "roof_muted_lids", "roof_caps", "roof_housings"):
                if key in fabric:
                    rest_props.setdefault("fabric", {})[key] = fabric.pop(key)
    render = {k: feature[k] for k in FEATURE_TOP if k in feature}
    render["properties"] = render_props
    rest = {k: v for k, v in feature.items() if k not in FEATURE_TOP and k != "properties"}
    if "properties" not in feature:
        rest["no_properties"] = True
    if rest_props:
        rest["properties"] = rest_props
    return render, rest


def merge_business_signs(frame, cell, members):
    """One leaf's business signs as one model: every sign's parts, moved from the sign's own origin to the leaf's
    origin (the square's centre), in the bundle frame (east, up, south metres). members: [(render record, full
    feature)] in placement order. The model keeps each sign's part range for the inspector."""
    from .business_signs import vertices_of

    square = frame.square(*cell)
    ox, oz = (square[0] + square[2]) / 2, (square[1] + square[3]) / 2
    parts, ranges = [], []
    for render, feature in members:
        x, z = frame.project(*feature["geometry"]["coordinates"][:2])
        dx, dz = x - ox, z - oz
        start = len(parts)
        for part in feature["properties"]["parts"]:
            moved = dict(part)
            cx, cy, cz = part["center"]
            moved["center"] = [round(cx + dx, 3), cy, round(cz + dz, 3)]
            parts.append(moved)
        ranges.append(dict(render, start=start, count=len(parts) - start))
    return dict(
        kind="business_signs",
        origin=list(frame.unproject(ox, oz)),
        parts=parts,
        members=ranges,
        vertices=sum(vertices_of(part) for part in parts),
    )


def merge_feature(render, rest):
    feature = {k: v for k, v in render.items() if k not in {"properties", "context", "order"}}
    feature.update({k: v for k, v in (rest or {}).items() if k not in {"properties", "no_properties"}})
    if not (rest or {}).get("no_properties"):
        feature["properties"] = merge(render.get("properties", {}), (rest or {}).get("properties", {}))
    return feature


def split_spec(spec):
    return split(spec, ALLOW_TREES["architecture"])


# ---------------------------------------------------------------------------------------------- city frame


class Frame(LocalFrame):
    """The city metric frame (geo.LocalFrame) cut into tiles: column = floor(x / size), row = floor(z / size)."""

    def __init__(self, origin, size=TILE_SIZE_M):
        super().__init__(origin)
        self.size = size

    def cell(self, lon, lat):
        x, z = self.project(lon, lat)
        return math.floor(x / self.size), math.floor(z / self.size)

    def metric(self, bounds):
        """lon/lat [w, s, e, n] -> metric [x0, z0, x1, z1]."""
        x0, z1 = self.project(bounds[0], bounds[1])
        x1, z0 = self.project(bounds[2], bounds[3])
        return [x0, z0, x1, z1]

    def geographic(self, metric):
        w, n = self.unproject(metric[0], metric[1])
        e, s = self.unproject(metric[2], metric[3])
        return [w, s, e, n]

    def square(self, column, row):
        size = self.size
        return [column * size, row * size, (column + 1) * size, (row + 1) * size]

    def cells(self, metric):
        size = self.size
        for column in range(math.floor(metric[0] / size), math.floor(metric[2] / size) + 1):
            for row in range(math.floor(metric[1] / size), math.floor(metric[3] / size) + 1):
                yield column, row


def city_frame(city=DEFAULT_CITY):
    """(origin, tile size) of the city metric frame; origin defaults to the bbox centre like geometryFor."""
    if not city:
        raise ValueError("A city frame needs an area configuration")
    config = area(city)
    origin = config.get("origin")
    if origin is None:
        w, s, e, n = config["bbox"]
        origin = [(w + e) / 2, (s + n) / 2]
    size = config.get("tile_size_m", TILE_SIZE_M)
    if type(size) not in (int, float) or not math.isfinite(size) or size <= 0:
        raise ValueError("tile_size_m must be positive")
    return origin, size


# ---------------------------------------------------------------------------------------------- geometry


def positions(geometry):
    """Every [lon, lat] position of a GeoJSON geometry, in order."""
    if not geometry:
        return
    if geometry.get("type") == "GeometryCollection":
        for part in geometry.get("geometries", []):
            yield from positions(part)
        return

    def walk(value):
        if value and isinstance(value[0], (int, float)):
            yield value[0], value[1]
        else:
            for item in value:
                yield from walk(item)

    yield from walk(geometry.get("coordinates") or [])


def first_vertex(geometry):
    return next(positions(geometry), None)


def street_cell(frame, feature):
    """Use the interior of a clipped margin segment, even if its rounded start falls in an absent leaf."""
    geometry = feature["geometry"]
    if feature["properties"].get("margin") and geometry["type"] == "LineString":
        point = shape(geometry).interpolate(0.5, normalized=True)
        return frame.cell(point.x, point.y)
    point = first_vertex(geometry)
    return frame.cell(*point) if point else None


def metric_bounds(frame, points):
    xs, zs = [], []
    for lon, lat in points:
        x, z = frame.project(lon, lat)
        xs.append(x)
        zs.append(z)
    if not xs:
        return None
    return [min(xs), min(zs), max(xs), max(zs)]


def segment_bounds(frame, geometry):
    """Metric bounds of every segment of every line or ring (a point gives a zero-size box)."""
    if not geometry:
        return
    kind = geometry.get("type")
    coordinates = geometry.get("coordinates")
    if kind == "Point":
        parts = [[coordinates]]
    elif kind in {"LineString", "MultiPoint"}:
        parts = [coordinates]
    elif kind in {"Polygon", "MultiLineString"}:
        parts = coordinates
    elif kind == "MultiPolygon":
        parts = [ring for polygon in coordinates for ring in polygon]
    else:
        parts = [list(positions(geometry))]
    for part in parts:
        points = [frame.project(p[0], p[1]) for p in part]
        if len(points) == 1:
            x, z = points[0]
            yield [x, z, x, z]
        for (x0, z0), (x1, z1) in zip(points, points[1:]):
            yield [min(x0, x1), min(z0, z1), max(x0, x1), max(z0, z1)]


def union(a, b):
    if a is None:
        return b
    if b is None:
        return a
    return [min(a[0], b[0]), min(a[1], b[1]), max(a[2], b[2]), max(a[3], b[3])]


def intersect(a, b):
    result = [max(a[0], b[0]), max(a[1], b[1]), min(a[2], b[2]), min(a[3], b[3])]
    return result if result[0] <= result[2] and result[1] <= result[3] else None


def grow(bounds, distance):
    return [bounds[0] - distance, bounds[1] - distance, bounds[2] + distance, bounds[3] + distance]


def overlaps(a, b):
    return a[0] <= b[2] and b[0] <= a[2] and a[1] <= b[3] and b[1] <= a[3]


def spec_bounds(frame, spec):
    """Metric bounds of an architecture spec from its origin and parts (local x east, z south)."""
    ox, oz = frame.project(*spec["origin"][:2])
    xs, zs, margin = [ox], [oz], 0.0
    for part in spec.get("parts", []):
        points = [part[k] for k in ("center", "start", "end") if part.get(k)] + list(part.get("vertices", []))
        for point in points:
            xs.append(ox + point[0])
            zs.append(oz + point[2])
        sizes = [abs(v) for v in part.get("size", [])] + [
            abs(part.get(k) or 0) for k in ("radius", "top", "bottom")
        ]
        margin = max(margin, max(sizes, default=0))
    return grow([min(xs), min(zs), max(xs), max(zs)], margin)


# ---------------------------------------------------------------------------------------------- terrain


class Lattice:
    """A scene terrain grid: rows from north to south, columns from west to east (geometry.js elevation)."""

    def __init__(self, terrain, index=0, edge_margin=0):
        self.index = index
        self.edge_margin = edge_margin
        self.terrain = terrain
        self.bbox = terrain["bbox"]
        self.rows = terrain["rows"]
        self.columns = terrain["columns"]
        self.elevations = terrain["elevations"]
        left, bottom, right, top = self.bbox
        self.dx = (right - left) / (self.columns - 1)
        self.dy = (top - bottom) / (self.rows - 1)
        self.datum_m = next((v for v in self.elevations if v is not None and math.isfinite(v)), 0)

    def window(self, bounds):
        """Sample window covering bounds plus three samples, clipped to the lattice."""
        left, bottom, right, top = self.bbox
        c0 = max(0, min(self.columns - 2, math.floor((bounds[0] - left) / self.dx) - 3))
        c1 = min(self.columns - 1, max(c0 + 1, math.ceil((bounds[2] - left) / self.dx) + 3))
        r0 = max(0, min(self.rows - 2, math.floor((top - bounds[3]) / self.dy) - 3))
        r1 = min(self.rows - 1, max(r0 + 1, math.ceil((top - bounds[1]) / self.dy) + 3))
        elevations = [
            self.elevations[r * self.columns + c] for r in range(r0, r1 + 1) for c in range(c0, c1 + 1)
        ]
        return dict(
            bbox=[left + c0 * self.dx, top - r1 * self.dy, left + c1 * self.dx, top - r0 * self.dy],
            columns=c1 - c0 + 1,
            rows=r1 - r0 + 1,
            elevations=elevations,
            lattice=dict(index=self.index, column=c0, row=r0),
        )

    def covers(self, bounds):
        return overlaps(self.bbox, bounds)


def elevation(terrain, datum_m, lon, lat):
    """Python port of geometry.js elevation() on lon/lat, with an explicit datum."""
    left, bottom, right, top = terrain["bbox"]
    columns, rows, values = terrain["columns"], terrain["rows"], terrain["elevations"]
    column = min(max((lon - left) / (right - left) * (columns - 1), 0), columns - 1)
    row = min(max((top - lat) / (top - bottom) * (rows - 1), 0), rows - 1)
    lc = min(math.floor(column), columns - 2)
    tr_ = min(math.floor(row), rows - 2)
    h, v = column - lc, row - tr_

    def value(c, r):
        z = values[r * columns + c]
        return z - datum_m if z is not None and math.isfinite(z) else 0

    tl, tr, bl, br = value(lc, tr_), value(lc + 1, tr_), value(lc, tr_ + 1), value(lc + 1, tr_ + 1)
    if h + v <= 1:
        return tl + (tr - tl) * h + (bl - tl) * v
    return br + (bl - br) * (1 - h) + (tr - br) * (1 - v)


def terrain_weld_sampler(terrain, detail, frame):
    """Sample the emitted tile height, including its optional local height patch."""
    values = None
    if detail:
        import base64
        import struct

        raw = base64.b64decode(detail["heights_i16le"], validate=True)
        count = detail["width"] * detail["height"]
        if len(raw) != count * 2:
            raise ValueError("Invalid terrain detail height data")
        values = struct.unpack(f"<{count}h", raw)

    def sample(lon, lat):
        h = elevation(terrain, 0, lon, lat)
        if values is None:
            return h
        w, s, e, n = detail["bbox"]
        if not (w < lon < e and s < lat < n):
            return h
        cols, rows = detail["width"], detail["height"]
        u, v = (lon - w) / (e - w) * (cols - 1), (n - lat) / (n - s) * (rows - 1)
        i, j = min(math.floor(u), cols - 2), min(math.floor(v), rows - 2)
        a, b = u - i, v - j
        z = (
            detail["origin_m"]
            + (
                values[j * cols + i] * (1 - a) * (1 - b)
                + values[j * cols + i + 1] * a * (1 - b)
                + values[(j + 1) * cols + i] * (1 - a) * b
                + values[(j + 1) * cols + i + 1] * a * b
            )
            / 100
        )
        mx = METRES_LON_EQUATOR * math.cos((s + n) * math.pi / 360)
        distance = min((lon - w) * mx, (e - lon) * mx, (lat - s) * METRES_LAT, (n - lat) * METRES_LAT)
        t = min(1, distance / detail["fade_m"])
        return h + (z - h) * t * t * (3 - 2 * t)

    return sample


def check_terrain_weld(frame, size, cell, sample, previous, tolerance=0.01):
    """Reject visible height disagreement at adjacent tile boundaries, not steep slopes."""
    col, row = cell
    for dc, dr in ((-1, 0), (0, -1)):
        other = previous.get((col + dc, row + dr))
        if other is None:
            continue
        # A quarter of a standard city grid step captures the piecewise-linear edge,
        # including a locally refined patch; endpoints alone can miss an interior peak.
        samples = max(1, math.ceil(size / 2.0))
        for k in range(samples + 1):
            offset = size * k / samples
            x = col * size if dc else col * size + offset
            z = row * size if dr else row * size + offset
            lon, lat = frame.unproject(x, z)
            difference = abs(sample(lon, lat) - other(lon, lat))
            if difference > tolerance:
                raise ValueError(
                    f"Terrain weld exceeds {tolerance:g} m between {cell} and {(col + dc, row + dr)}: {difference:.3f} m"
                )


class CachedSkadi:
    """Bilinear HGT sampling from the verified external acquisition cache."""

    def __init__(self, context):
        self.context = context
        self.tiles = {}

    def __call__(self, lon, lat):
        import numpy as np

        x, y = math.floor(lon), math.floor(lat)
        name = f"{'N' if y >= 0 else 'S'}{abs(y):02d}{'E' if x >= 0 else 'W'}{abs(x):03d}"
        if name not in self.tiles:
            path = self.context.fetch(
                f"skadi/{name}.hgt.gz",
                f"https://s3.amazonaws.com/elevation-tiles-prod/skadi/{name[:3]}/{name}.hgt.gz",
            )
            with gzip.open(path, "rb") as stream:
                raw = np.frombuffer(stream.read(), dtype=">i2")
            size = math.isqrt(raw.size)
            if size < 2 or size * size != raw.size:
                raise ValueError(f"Invalid Skadi raster {name}")
            self.tiles[name] = raw.reshape(size, size)
        grid = self.tiles[name]
        size = len(grid)
        u, v = (lon - x) * (size - 1), (y + 1 - lat) * (size - 1)
        col, row = min(int(u), size - 2), min(int(v), size - 2)
        dx, dy = u - col, v - row
        a, b, c, d = (
            int(grid[row, col]),
            int(grid[row, col + 1]),
            int(grid[row + 1, col]),
            int(grid[row + 1, col + 1]),
        )
        if min(a, b, c, d) == -32768:
            raise ValueError(f"Missing Skadi samples in {name}")
        return (a * (1 - dx) + b * dx) * (1 - dy) + (c * (1 - dx) + d * dx) * dy


class CityLattice:
    """One terrain lattice for a merged city bundle: nodes at x = i * step, z = j * step in the city frame.

    Each node uses the highest configured source priority that contains it, with scene order breaking ties;
    outside coverage it uses the configured fallback. A node depends only on (i, j), so neighbouring
    tiles share identical samples. Lower-priority sources receive a smooth edge correction.
    """

    def __init__(
        self, frame, lattices, step_m=None, fallback=None, fallback_blend_m=120, source_priority=None
    ):
        self.frame = frame
        self.lattices = lattices
        finest = min(min(l.dx * frame.metres_lon, l.dy * METRES_LAT) for l in lattices)
        self.step = step_m or math.floor(finest * 10 + 1e-6) / 10
        self.values = {}
        self.fallback = fallback
        self.fallback_blend_m = fallback_blend_m
        priorities = source_priority or {}
        self.source_priority = priorities
        unknown_priority = max(priorities.values(), default=-1) + 1
        ordered = sorted(
            lattices, key=lambda l: (priorities.get(l.terrain.get("source"), unknown_priority), l.index)
        )
        self.order = {l.index: i for i, l in enumerate(ordered)}
        self.boxes = [(l, frame.metric(l.bbox)) for l in ordered]
        self.regular = [(l, bounds) for l, bounds in self.boxes if not l.edge_margin]
        self.infill = [(l, bounds) for l, bounds in self.boxes if l.edge_margin]
        self.blends = {}
        for lattice, bounds in self.boxes:
            # The first containing scene owns overlaps. Every later scene must meet that
            # boundary, not only explicitly configured low-resolution infill: independent
            # lidar grids can otherwise create a vertical wall at the priority change.
            width = lattice.terrain.get("seamBlendM", 120.0)
            earlier = [
                (fine, boundary)
                for fine, boundary in self.boxes
                if self.order[fine.index] < self.order[lattice.index]
                and overlaps(grow(bounds, width), boundary)
            ]
            if earlier:
                self.blends[lattice.index] = (width, earlier)

    def value(self, i, j):
        key = (i, j)
        if key not in self.values:
            x, z = i * self.step, j * self.step

            def gap(entry):
                b = entry[1]
                return math.hypot(max(b[0] - x, 0, x - b[2]), max(b[1] - z, 0, z - b[3]))

            entry = min(self.regular or self.boxes, key=lambda e: (gap(e), self.order[e[0].index]))
            height = self.sample(entry[0], x, z)
            if self.fallback and all(gap(e) > 0 for e in self.boxes):
                lon, lat = self.frame.unproject(x, z)
                height = self.fallback(lon, lat)
                corrections, total_weight, max_fade = 0.0, 0.0, 0.0
                for lattice, b in self.boxes:
                    distance = gap((lattice, b))
                    if distance >= self.fallback_blend_m:
                        continue
                    ex, ez = min(b[2], max(b[0], x)), min(b[3], max(b[1], z))
                    edge_lon, edge_lat = self.frame.unproject(ex, ez)
                    fraction = distance / self.fallback_blend_m
                    fade = (1 - fraction) ** 2 * (1 + 2 * fraction)
                    weight = (fade / distance) ** 2
                    corrections += (self.sample(lattice, ex, ez) - self.fallback(edge_lon, edge_lat)) * weight
                    total_weight += weight
                    max_fade = max(max_fade, fade)
                if total_weight:
                    height += corrections / total_weight * max_fade
                self.values[key] = round(height, 3)
                return self.values[key]
            # Use the original nearest-grid fallback beyond the infill's outer margin.
            if self.regular and self.infill:
                containing = next((e[0] for e in self.infill if gap(e) == 0), None)
                outside = gap(entry) > 0
                if containing and (outside or self.order[containing.index] < self.order[entry[0].index]):
                    height = self.sample(containing, x, z)
                elif outside:
                    for infill, boundary in reversed(self.infill):
                        distance = gap((infill, boundary))
                        if distance < infill.edge_margin:
                            fraction = distance / infill.edge_margin
                            fade = (1 - fraction) ** 2 * (1 + 2 * fraction)
                            height += (self.sample(infill, x, z) - height) * fade
            self.values[key] = round(height, 3)
        return self.values[key]

    def sample(self, lattice, x, z):
        lon, lat = self.frame.unproject(x, z)
        height = elevation(lattice.terrain, 0, lon, lat)
        return height + self.edge_correction(lattice, x, z) if lattice.index in self.blends else height

    def edge_correction(self, lattice, x, z):
        width, earlier = self.blends[lattice.index]
        weighted_delta, total_weight, max_fade = 0.0, 0.0, 0.0
        for fine, (west, north, east, south) in earlier:
            edge_x = min(east, max(west, x))
            edge_z = min(south, max(north, z))
            distance = math.hypot(edge_x - x, edge_z - z)
            if distance >= width:
                continue
            edge_lon, edge_lat = self.frame.unproject(edge_x, edge_z)
            delta = elevation(fine.terrain, 0, edge_lon, edge_lat) - elevation(
                lattice.terrain, 0, edge_lon, edge_lat
            )
            if distance == 0:
                return delta
            fraction = distance / width
            fade = (1 - fraction) ** 2 * (1 + 2 * fraction)
            weight = (fade / distance) ** 2
            max_fade = max(max_fade, fade)
            weighted_delta += weight * delta
            total_weight += weight
        return max_fade * weighted_delta / total_weight if total_weight else 0.0

    def window(self, metric):
        step = self.step
        i0, i1 = math.floor(metric[0] / step) - 3, math.ceil(metric[2] / step) + 3
        j0, j1 = math.floor(metric[1] / step) - 3, math.ceil(metric[3] / step) + 3
        west, north = self.frame.unproject(i0 * step, j0 * step)
        east, south = self.frame.unproject(i1 * step, j1 * step)
        return dict(
            bbox=[west, south, east, north],
            columns=i1 - i0 + 1,
            rows=j1 - j0 + 1,
            elevations=[self.value(i, j) for j in range(j0, j1 + 1) for i in range(i0, i1 + 1)],
            lattice=dict(kind="city", column=i0, row=j0),
        )

    def describe(self):
        description = dict(
            kind="city",
            origin=[self.frame.lon0, self.frame.lat0],
            step_m=self.step,
            step_lon=self.step / self.frame.metres_lon,
            step_lat=self.step / METRES_LAT,
            rule="node (i, j) at x = i * step_m east, z = j * step_m south of origin; row 0 of a tile "
            "grid is its northernmost row j; resampled bilinearly from the district grids",
        )
        if self.blends:
            description["seam_blend_widths_m"] = {
                str(index): blend[0] for index, blend in self.blends.items()
            }
        if self.source_priority:
            description["source_priority"] = self.source_priority
        if self.infill:
            description["infill_edge_margins_m"] = {
                str(lattice.index): lattice.edge_margin for lattice, _ in self.infill
            }
        if self.fallback:
            description["outside_coverage"] = dict(
                source="Mapzen Terrain Tiles (Skadi)",
                url="https://registry.opendata.aws/terrain-tiles/",
                blend_m=self.fallback_blend_m,
                receipts=list(self.fallback.context.records.values())
                if isinstance(self.fallback, CachedSkadi)
                else [],
                rule="Skadi with a smooth weighted local edge-height correction to nearby detailed grids; "
                "inside detailed coverage the original source retains priority",
                caveat="Source mosaic vertical agreement with local lidar is unverified.",
            )
        return description


# ---------------------------------------------------------------------------------------------- export


def encode(value):
    return (
        json.dumps(value, ensure_ascii=False, allow_nan=False, sort_keys=True, separators=(",", ":")).encode()
        + b"\n"
    )


def store(directory, prefix, value, binary=None):
    """`binary`: tile_binary.settings for a render file in that format, else the file is JSON."""
    return store_file(directory, prefix, render_file(value, binary))


def render_file(value, binary=None):
    return tile_binary.encode(value, binary["mesh_units_per_m"]) if binary else encode(tile_trim.compact(value))


def store_file(directory, prefix, data):
    checksum = hashlib.sha256(data).hexdigest()
    name = f"{prefix}-{checksum[:16]}{tile_binary.SUFFIX if tile_binary.is_binary(data) else '.json'}"
    path = directory / name
    if path.is_symlink() or not path.exists() or hashlib.sha256(path.read_bytes()).hexdigest() != checksum:
        write_bytes(path, data)
    return name, len(data), len(gzip.compress(data, compresslevel=6, mtime=0)), checksum


def store_pair(directory, cell, entry, render, props, ground=None, binary=None):
    """Fill one manifest entry and retain the full checksums for the next build. `ground`: tile_memory.Ground."""
    suffix = f"{cell[0]}-{cell[1]}"
    data = render_file(render, binary)
    name, raw, packed, sha = store_file(directory, "tile-" + suffix, data)
    props_name, props_raw, props_packed, props_sha = store(directory, "props-" + suffix, props)
    entry.update(
        file=name,
        bytes=raw,
        gzip_bytes=packed,
        **({"memory_bytes": memory_bytes(render, data, ground)} if ground else {}),
        props=props_name,
        props_bytes=props_raw,
        props_gzip_bytes=props_packed,
    )
    return entry, sha, props_sha


class Source:
    """One version 1 scene taking part in an export."""

    def __init__(self, scene, index, key=None, folder=None, calendar_sources=()):
        """`calendar_sources`: those of the scene's sources that it has only for its decorations and its calendar."""
        rest = list(scene.get("sources", ()))
        self.calendar_sources = []
        for record in calendar_sources:
            if record in rest:  # once: another stage may have added the same record for itself
                rest.remove(record)
                self.calendar_sources.append(record)
        self.scene = dict(scene, sources=rest) if self.calendar_sources else scene
        self.key = key
        self.folder = folder  # of the files the scene names
        self.lattice = None
        if scene.get("terrain", {}).get("rows", 0) >= 2:
            edge_margin = scene.get("atlas_join", {}).get("terrain_edge_margin_m", 0)
            self.lattice = Lattice(scene["terrain"], index, edge_margin=edge_margin)


def union_find():
    parent = {}

    def find(x):
        parent.setdefault(x, x)
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    def join(a, b):
        ra, rb = find(a), find(b)
        if ra != rb:
            parent[max(ra, rb)] = min(ra, rb)

    return find, join, parent


def lamp_reach_m(frame, lamp, x, z):
    """Radius around a lamp that its irradiance footprint can reach (street-lighting.js paint())."""
    props = lamp.get("properties") or {}
    height = props.get("height") or 0
    reach = 0.0
    for head in props.get("heads") or []:
        h = max(height, head.get("mountHeight") or 0) + 1  # optical height plus bracket and deck allowance
        ahead = 0.55 * h
        if head.get("target"):
            tx, tz = frame.project(*head["target"][:2])
            ahead = math.hypot(tx - x, tz - z)
        reach = max(reach, ahead + 2.45 * h)
    return reach + 1


def deck_refs(props):
    refs = [props.get("deck_outline_id")]
    for key in ("deck_stair", "start_deck_join", "end_deck_join"):
        value = props.get(key)
        if isinstance(value, dict):
            refs.append(value.get("target"))
    return [r for r in refs if r is not None]


def street_way(feature):
    """Identify clipped transport lines that can continue across district boundaries."""
    p = feature["properties"]
    if (
        p.get("osmType") == "way"
        and p.get("osmId") is not None
        and (
            p["kind"] in {"road", "path", "rail"} or (p["kind"] == "bridge" and p.get("highway") == "footway")
        )
        and feature["geometry"]["type"] == "LineString"
    ):
        return p["osmId"], p["kind"]
    return None


def remaining_street(feature, covered, source_index):
    """Keep the later district's continuation outside the earlier scene rectangles."""
    line = shape(feature["geometry"])
    remainder = line.difference(union_all(covered))
    for index, part in enumerate(get_parts(remainder)):
        if part.geom_type != "LineString" or part.is_empty:
            continue
        start = line.project(Point(part.coords[0]), normalized=True)
        end = line.project(Point(part.coords[-1]), normalized=True)
        if part.is_closed:
            end = 1.0
        if start > end:
            start, end = end, start
            part = LineString(reversed(part.coords))
        if not math.isclose(start, end):
            props = feature["properties"].copy()
            if start > 1e-8:
                props.pop("start_deck_join", None)
            if end < 1 - 1e-8:
                props.pop("end_deck_join", None)
            if spans := props.pop("plazaPavingSpans", []):
                clipped = [
                    [(max(start, a) - start) / (end - start), (min(end, b) - start) / (end - start)]
                    for a, b in spans
                    if max(start, a) < min(end, b)
                ]
                if clipped:
                    props["plazaPavingSpans"] = clipped
            fid = f"{feature['id']}-continuation-{source_index}-{index}"
            yield dict(feature, id=fid, geometry=mapping(part), properties=props)


def export(
    sources,
    directory,
    origin,
    *,
    title=None,
    bbox=None,
    details=None,
    size=TILE_SIZE_M,
    name_link_m=None,
    origin_kind="city",
    experience=None,
    geometry=None,
    city_rail_station=None,
    city_fountains=None,
    city_fountain_views=None,
    terrain_fallback=None,
    terrain_source_priority=None,
    margin_streets=None,
    writer=None,
    trim_tiles=False,
    binary_tiles=None,
):
    """Write a version 3 bundle for one or more version 1 scenes. Returns the manifest.

    margin_streets: render-only street features for the ground margin outside every district (margin_streets.py),
    each placed like a district's street and attributed to the nearest district.
    trim_tiles: leave out the parcel vertices and terrain a tile cannot show (tile_trim.py).
    binary_tiles: tile_binary.settings to write the render files in that format."""
    directory = Path(directory)
    directory.mkdir(parents=True, exist_ok=True)
    frame = Frame(origin, size)
    first = sources[0].scene
    name_link_m = NAME_LINK_M if name_link_m is None else name_link_m

    # Collect features, first scene wins on duplicate ids (overlapping districts).
    seen = {section: set() for section in FEATURE_SECTIONS}
    features = {section: [] for section in FEATURE_SECTIONS}
    cover_fragments = defaultdict(list)
    cover_indices = {}
    specs, spec_targets = [], set()
    street_owners = defaultdict(list)
    join_streets = len(sources) > 1 and any(
        s.scene.get("atlas_join", {}).get("continue_streets") for s in sources
    )
    # Replace generic bridge members in their existing order, using the reviewed source frame.
    geography_replacements = {}
    replaced_geography = set()
    if len(sources) > 1:
        for source in sources:
            identifiers = set(source.scene.get("atlas_join", {}).get("replace_geography", []))
            if not identifiers:
                continue
            bounds = box(*source.scene["bbox"])
            for feature in source.scene["geography"]["features"]:
                if feature["id"] in identifiers:
                    geography_replacements.setdefault(feature["id"], (source, feature, bounds))
    for source_index, source in enumerate(sources):
        join = source.scene.get("atlas_join", {}) if len(sources) > 1 else {}
        existing_shells = join.get("existing_building_shells", {})
        suppressed = {
            fid
            for fid, hosts in existing_shells.items()
            if hosts and all(host in seen["buildings"] for host in hosts)
        }
        local_streets = set()
        street_gaps = set(join.get("continue_street_gaps", []))
        earlier_lines = defaultdict(list)
        if street_gaps:
            # Some ways were edited after the earlier survey. Use the existing
            # lines for these ways so the old rectangles cannot hide new turns.
            for _, feature in features["geography"]:
                if (way := street_way(feature)) and way[0] in street_gaps:
                    earlier_lines[way].append(shape(feature["geometry"]).buffer(1e-8, cap_style="flat"))
        earlier_cover = None
        if join.get("continue_land_cover"):
            bounds = box(*source.scene["bbox"])
            parcels = [shape(f["geometry"]) for _, f in features["land_cover"]]
            earlier_cover = STRtree([parcel for parcel in parcels if bounds.intersects(parcel)])
        for section in FEATURE_SECTIONS:
            for feature in (source.scene.get(section) or {}).get("features", []):
                if section == "buildings" and feature["id"] in suppressed:
                    continue
                replacement = geography_replacements.get(feature["id"]) if section == "geography" else None
                if replacement:
                    if feature["id"] not in replaced_geography:
                        owner, reviewed, bounds = replacement
                        features[section].append((owner, reviewed))
                        replaced_geography.add(feature["id"])
                        if way := street_way(reviewed):
                            street_owners[way].append(bounds)
                    continue
                way = street_way(feature) if join_streets and section == "geography" else None
                if way and join.get("continue_streets") and street_owners[way]:
                    covered = earlier_lines[way] if way[0] in street_gaps else street_owners[way]
                    features[section].extend(
                        (source, part) for part in remaining_street(feature, covered, source_index)
                    )
                    local_streets.add(way)
                    continue
                identifier = feature["id"]
                if section == "land_cover" and earlier_cover is not None:
                    # Keep already painted parcels, then use the new source's
                    # resolved geometry to fill gaps in the earlier surveys.
                    parcel = shape(feature["geometry"])
                    overlaps_cover = earlier_cover.query(parcel, predicate="intersects")
                    if len(overlaps_cover):
                        remainder = parcel.difference(
                            union_all(earlier_cover.geometries.take(overlaps_cover))
                        )
                        # Overlay can retain boundary line fragments in a geometry
                        # collection. The parcel raster accepts polygonal areas.
                        parcel = _as_polygon(remainder)
                        if parcel is None:
                            continue
                        feature = dict(feature, geometry=mapping(parcel))
                    if identifier in seen[section]:
                        feature = dict(feature, id=f"{identifier}-continuation-{source_index}")
                elif identifier in seen[section]:
                    if section == "land_cover" and identifier in cover_indices and feature.get("geometry"):
                        cover_fragments[identifier].append(shape(feature["geometry"]))
                    continue
                seen[section].add(identifier)
                if section == "land_cover" and earlier_cover is None and feature.get("geometry"):
                    cover_indices[identifier] = len(features[section])
                    cover_fragments[identifier].append(shape(feature["geometry"]))
                if way:
                    local_streets.add(way)
                features[section].append((source, feature))
        if local_streets:
            bounds = box(*source.scene["bbox"])
            for way in local_streets:
                street_owners[way].append(bounds)
        for spec in source.scene.get("architecture", []):
            if spec["target"] in spec_targets or spec["target"] in suppressed:
                continue
            spec_targets.add(spec["target"])
            specs.append((source, spec))
    light_rows, light_meta = {}, None
    for source in sources:
        layer = source.scene.get("airfield_lights")
        if not layer:
            continue
        light_meta = light_meta or {k: v for k, v in layer.items() if k != "rows"}
        for row in layer["rows"]:
            light_rows.setdefault(row[0], row)
    # The taxi network of an airfield (airfield_network.py) is one block in the always-loaded manifest: the windows' blocks are
    # joined into the frame of the city origin, a node, an edge, a stand or a runway seen by two windows once.
    network = None
    if any(source.scene.get("airfield_network") for source in sources):
        from .airfield_network import join_blocks

        network = join_blocks([source.scene.get("airfield_network") for source in sources], origin)
    object_rows, object_meta, object_services = {}, None, []
    for source in sources:
        layer = source.scene.get("airfield_objects")
        if not layer:
            continue
        object_meta = object_meta or {k: v for k, v in layer.items() if k not in ("rows", "service")}
        if layer.get("service"):
            object_services.append(layer["service"])
        for row in layer["rows"]:
            object_rows.setdefault(row[0], row)
    if object_services:
        # The stand service table (airfield_service.py) is small (a few hundred bytes a stand) and the game reads it whole:
        # it is never split by tile. The tables of windows that overlap merge into one.
        from .airfield_service import merge_service

        object_meta["service"] = object_services[0] if len(object_services) == 1 else merge_service(object_services)
    object_far_rows, object_far_report = [], []
    if object_rows:
        # The same for the objects (airfield_objects.py): one row per object across windows, a far set per airfield with the
        # towers and the masts, and the leaf tiles carry the rest.
        from .airfield_objects import dedupe_rows as dedupe_objects, far_set as far_objects

        deduped = dedupe_objects(object_rows.values())
        object_far_rows, rest, object_far_report = far_objects(deduped)
        object_rows = {row[0]: row for row in deduped}
        tile_object_rows = {row[0]: row for row in rest}
    else:
        tile_object_rows = {}
    far_rows, far_report = [], []
    if light_rows:
        # Windows that overlap light the same fixture twice, under ids that may differ: one row per fixture. Each airfield
        # keeps a thinned far set in the manifest, always loaded; the tiles carry the other rows (airfield_lights.py).
        from .airfield_lights import dedupe_rows, far_set

        deduped = dedupe_rows(light_rows.values())
        far_rows, tile_rows, far_report = far_set(deduped)
        light_rows = {row[0]: row for row in deduped}
        tile_light_rows = {row[0]: row for row in tile_rows}
    else:
        tile_light_rows = {}
    for feature in margin_streets or []:
        if feature["id"] in seen["geography"]:
            continue
        line = shape(feature["geometry"])
        nearest = min(sources, key=lambda source: box(*source.scene["bbox"]).distance(line))
        seen["geography"].add(feature["id"])
        features["geography"].append((nearest, feature))
    for fid, fragments in cover_fragments.items():
        if len(fragments) < 2:
            continue
        index = cover_indices[fid]
        source, feature = features["land_cover"][index]
        # Union removes the overlapping area, retaining one ID and its original
        # provenance while preserving continuations beyond the first district.
        features["land_cover"][index] = (source, dict(feature, geometry=mapping(union_all(fragments))))
    has_vegetation = any("vegetation" in s.scene for s in sources)

    tiles = defaultdict(
        lambda: dict(
            render={s: [] for s in FEATURE_SECTIONS},
            architecture=[],
            props={s: {} for s in (*FEATURE_SECTIONS, "architecture")},
            lights=[],
            objects=[],
            unrendered={},
            bounds=None,
            sources=defaultdict(int),
        )
    )
    unplaced = defaultdict(dict)

    def unrendered(feature):
        kind = feature["properties"].get("kind")
        return kind == "regulated" or (kind == "tree" and has_vegetation)

    # Bridge deck groups: deck_axis <- refs, and same-name bridge / deck-outline features.
    geography = {f["id"]: f for _, f in features["geography"]}
    find, join, _ = union_find()
    outline_names = {
        f["properties"].get("name")
        for f in geography.values()
        if f["properties"].get("structure") == "deck-outline"
    } - {None, ""}
    outlines = defaultdict(list)  # name -> [(id, metric bounds)] of deck outlines
    named = []
    for fid, feature in geography.items():
        props = feature["properties"]
        for target in deck_refs(props):
            if target in geography:
                join(fid, target)
        name = props.get("name")
        if name in outline_names and (
            props.get("kind") == "bridge" or props.get("structure") == "deck-outline"
        ):
            bounds = metric_bounds(frame, positions(feature.get("geometry")))
            named.append((fid, name, bounds))
            if props.get("structure") == "deck-outline":
                outlines[name].append((fid, bounds))
    # Same-name bridge features join a deck outline only within name_link_m of it (bbox gap), so equally
    # named bridges far apart in the city stay separate groups.
    for fid, name, bounds in named:
        for outline, other in outlines[name]:
            if outline != fid and bounds and other and overlaps(grow(bounds, name_link_m), other):
                join(fid, outline)
    members = defaultdict(list)
    for fid in geography:
        members[find(fid)].append(fid)
    anchor = {}
    for root, ids in members.items():
        if len(ids) < 2:
            continue
        lead = (
            next((i for i in ids if geography[i]["properties"].get("deck_axis")), None)
            or next((i for i in ids if geography[i]["properties"].get("structure") == "deck-outline"), None)
            or ids[0]
        )
        for i in ids:
            anchor[i] = lead

    def natural_cell(section, feature):
        geometry = feature.get("geometry")
        if not geometry:
            return None
        if section == "buildings":
            centroid = shape(geometry).centroid
            return frame.cell(centroid.x, centroid.y)
        return street_cell(frame, feature)

    from .education import duplicate_shells

    protected = {spec["target"] for _, spec in specs}
    protected.update((f["properties"].get("roof_access") or {}).get("target") for f in geography.values())
    protected.update(f["id"] for _, f in features["buildings"] if f["properties"].get("roof_plan"))
    duplicate_education = duplicate_shells(features["buildings"], protected) if len(sources) > 1 else set()

    def place(section, source, feature, cell, order):
        tile = tiles[cell]
        tile["sources"][source.lattice.index if source.lattice else -1] += 1
        if (section == "geography" and unrendered(feature)) or (
            section == "buildings" and feature["id"] in duplicate_education
        ):
            tile["unrendered"].setdefault(section, {})[feature["id"]] = feature
            return
        render, rest = split_feature(section, feature)
        render["order"] = order
        tile["render"][section].append(render)
        if rest:
            tile["props"][section][feature["id"]] = rest
        tile["bounds"] = union(tile["bounds"], metric_bounds(frame, positions(feature.get("geometry"))))

    buildings = {}
    for source, feature in features["buildings"]:
        cell = natural_cell("buildings", feature)
        buildings[feature["id"]] = cell
    geography_cell = {fid: natural_cell("geography", f) for fid, f in geography.items()}
    for fid, lead in anchor.items():
        geography_cell[fid] = geography_cell[lead]
    # A stop hides the mapped building its shelter replaces (geometry.js shelterOutlines): keep them together.
    for fid, feature in geography.items():
        for outline in feature["properties"].get("shelterOutlines") or []:
            building = f"building-osm-way-{outline.get('way')}" if isinstance(outline, dict) else None
            if building in buildings and geography_cell[fid] is not None:
                buildings[building] = geography_cell[fid]
    for fid, feature in geography.items():
        target = (feature["properties"].get("roof_access") or {}).get("target")
        if target in buildings:
            geography_cell[fid] = buildings[target]
        elif target in geography_cell and target not in anchor:
            geography_cell[fid] = geography_cell[target]

    # Street lighting: a lamp on a bridge deck goes to the deck group's tile. street-lighting.js attaches a
    # railing lamp by bridgeOutline (deck id osm-way-<bridgeOutline>-bridge-0) and any lamp by containment
    # in a deck-outline polygon, and reads the deck height from roadDecks / monumentDecks there.
    from shapely.prepared import prep

    deck_outlines = [
        (fid, prep(shape(f["geometry"])))
        for fid, f in geography.items()
        if f["properties"].get("structure") == "deck-outline"
        and f.get("geometry")
        and f["geometry"]["type"] in {"Polygon", "MultiPolygon"}
        and geography_cell[fid] is not None
    ]

    def lamp_deck(feature):
        props = feature.get("properties") or {}
        if props.get("bridgeOutline") is not None:
            ref = f"osm-way-{props['bridgeOutline']}-bridge-0"
            if geography_cell.get(ref) is not None:
                return ref
        point = first_vertex(feature.get("geometry"))
        if point:
            from shapely.geometry import Point

            here = Point(point)
            for fid, polygon in deck_outlines:
                if polygon.contains(here):
                    return fid
        return None

    district_cells = {cell for source in sources for cell in frame.cells(frame.metric(source.scene["bbox"]))}
    for section in FEATURE_SECTIONS:
        for order, (source, feature) in enumerate(features[section]):
            if section == "buildings":
                cell = buildings[feature["id"]]
            elif section == "geography":
                cell = geography_cell[feature["id"]]
                if (
                    feature["properties"].get("margin")
                    and cell not in district_cells
                    and (
                        cell not in tiles
                        or not any(tiles[cell]["render"][s] for s in ("buildings", "geography"))
                    )
                ):
                    continue  # a margin street goes only into a leaf the districts make (content or their squares)
            elif section == "street_lighting":
                deck = lamp_deck(feature)
                cell = geography_cell[deck] if deck else natural_cell(section, feature)
            elif section == "land_cover":
                cell = None
                if feature.get("geometry"):
                    polygon = shape(feature["geometry"])
                    extent = frame.metric(polygon.bounds)
                    hits = []
                    for candidate in frame.cells(extent):
                        square = box(*frame.geographic(frame.square(*candidate)))
                        try:
                            hit = polygon.intersects(square) and not polygon.touches(square)
                        except Exception:  # invalid ring: fall back to the bounding box
                            hit = True
                        if hit:
                            hits.append(candidate)
                    if not hits:
                        hits = [natural_cell(section, feature)]
                    for candidate in hits:
                        render, rest = split_feature(section, feature)
                        render["order"] = order
                        tile = tiles[candidate]
                        tile["render"][section].append(render)
                        if rest:
                            tile["props"][section][feature["id"]] = rest
                        clipped = intersect(extent, frame.square(*candidate))
                        tile["bounds"] = union(tile["bounds"], clipped)
                    continue
            else:
                cell = natural_cell(section, feature)
            if cell is None:
                unplaced[section][feature["id"]] = feature
                continue
            place(section, source, feature, cell, order)

    for source, spec in specs:
        target = spec["target"]
        cell = buildings.get(target) or geography_cell.get(target) or frame.cell(*spec["origin"][:2])
        render, rest = split_spec(spec)
        tile = tiles[cell]
        tile["architecture"].append(render)
        if rest:
            tile["props"]["architecture"][target] = rest
        tile["bounds"] = union(tile["bounds"], spec_bounds(frame, spec))

    # Every square that intersects a source scene gets a tile so the ground stays continuous.
    for source in sources:
        for cell in frame.cells(frame.metric(source.scene["bbox"])):
            tiles[cell]
            if source.lattice:
                tiles[cell]["sources"][source.lattice.index] += 0

    # Airfield lights: a row belongs to the square it stands in, if the area has that square.
    for identifier in sorted(tile_light_rows):
        row = tile_light_rows[identifier]
        cell = frame.cell(row[1], row[2])
        if cell in tiles:
            tiles[cell]["lights"].append(row)
        else:
            unplaced["airfield_lights"][identifier] = row

    # Airfield objects: a row belongs to the square it stands in, if the area has that square.
    for identifier in sorted(tile_object_rows):
        row = tile_object_rows[identifier]
        cell = frame.cell(row[1], row[2])
        if cell in tiles:
            tiles[cell]["objects"].append(row)
        else:
            unplaced["airfield_objects"][identifier] = row

    # A tile raster includes a 64-texel mip-aligned margin beyond its square.
    # Supply nearby parcels to existing tiles as raster context, without creating
    # new tiles or enlarging their visible bounds. At the normal 1.6 px/m density
    # this covers the largest possible aligned window (under 80 metres).
    cover_halo_m = 100
    cover_ids = {
        cell: {row.get("id") for row in tile["render"]["land_cover"]} for cell, tile in tiles.items()
    }
    for order, (_, feature) in enumerate(features["land_cover"]):
        if not feature.get("geometry"):
            continue
        polygon = shape(feature["geometry"])
        extent = frame.metric(polygon.bounds)
        expanded = [
            extent[0] - cover_halo_m,
            extent[1] - cover_halo_m,
            extent[2] + cover_halo_m,
            extent[3] + cover_halo_m,
        ]
        for cell in frame.cells(expanded):
            if cell not in tiles:
                continue
            square = frame.square(*cell)
            halo = [
                square[0] - cover_halo_m,
                square[1] - cover_halo_m,
                square[2] + cover_halo_m,
                square[3] + cover_halo_m,
            ]
            if not polygon.intersects(box(*frame.geographic(halo))):
                continue
            entries = tiles[cell]["render"]["land_cover"]
            if feature.get("id") in cover_ids[cell]:
                continue
            render, rest = split_feature("land_cover", feature)
            render["order"] = order
            entries.append(render)
            cover_ids[cell].add(feature.get("id"))
            if rest:
                tiles[cell]["props"]["land_cover"][feature["id"]] = rest
    for tile in tiles.values():
        tile["render"]["land_cover"].sort(key=lambda row: row["order"])
    if binary_tiles:
        tile_binary.round_records([tile["render"] for tile in tiles.values()])
    if trim_tiles:
        tile_trim.trim_parcels(
            {cell: tile["render"]["land_cover"] for cell, tile in tiles.items()},
            {cell: grow(frame.square(*cell), cover_halo_m) for cell in tiles},
            frame.project,
        )

    # Context: render roads and paths of other tiles within CONTEXT_RADIUS_M of the tile's street features
    # and trees (the only radius queries: mappedPath, platform orientation, pavingAt), road junction
    # partners, and features referenced by id (deck joins, monument decks) that live in another tile.
    rendered = {}
    owner = {}
    for cell, tile in tiles.items():
        for feature in tile["render"]["geography"]:
            rendered[feature["id"]] = feature
            owner[feature["id"]] = cell
    grid = Frame(origin, CONTEXT_BUCKET_M)
    buckets = defaultdict(list)
    for fid, feature in rendered.items():
        if feature["properties"].get("kind") in CONTEXT_KINDS:
            for bounds in segment_bounds(frame, feature.get("geometry")):
                for cell in grid.cells(bounds):
                    buckets[cell].append((fid, bounds))
    vertices = defaultdict(set)
    for fid, feature in rendered.items():
        props = feature["properties"]
        if props.get("kind") == "road":
            for point in positions(feature.get("geometry")):
                vertices[(point[0], point[1], props.get("layer"))].add(fid)

    # Lamps light the street surfaces of neighbouring tiles (street-lighting.js paints an elliptical footprint
    # up to 0.55 h ahead of the head and 2.45 h long). Each lamp whose reach box touches another tile's
    # ground square or one of its street segments is listed there as street_lighting_context (irradiance only).
    lamp_reach = {}
    lamp_buckets = defaultdict(list)
    for cell, tile in tiles.items():
        for lamp in tile["render"]["street_lighting"]:
            point = first_vertex(lamp.get("geometry"))
            if not point:
                continue
            x, z = frame.project(*point)
            reach = lamp_reach_m(frame, lamp, x, z)
            bounds = [x - reach, z - reach, x + reach, z + reach]
            lamp_reach[lamp["id"]] = (cell, bounds, lamp)
            for bucket in grid.cells(bounds):
                lamp_buckets[bucket].append(lamp["id"])

    # A merged bundle resamples onto one city lattice; a single scene keeps exact windows of its own grid.
    source_lattices = [s.lattice for s in sources if s.lattice]
    city_lattice = (
        CityLattice(
            frame, source_lattices, fallback=terrain_fallback, source_priority=terrain_source_priority
        )
        if len(sources) > 1 and source_lattices
        else None
    )

    from .hydrography import merged_water

    hydro = merged_water([source.scene for source in sources])
    shorelines = [
        shape(f["geometry"])
        for f in hydro.get("features", [])
        if f["properties"]["role"] == "surface" and not f["properties"].get("underground")
    ]
    manifest_tiles = []
    terrain_welds = {}
    order = {fid: i for i, fid in enumerate(rendered)}
    texture = Ground(frame, bbox or first["bbox"], bool(city_lattice) or len(source_lattices) > 1)
    if writer:
        writer.start(origin, size, texture, trim_tiles, binary_tiles)
    for cell in sorted(tiles):
        tile = tiles[cell]
        column, row = cell
        square = frame.square(column, row)
        content = tile["bounds"]
        terrain = None
        if city_lattice:
            terrain = city_lattice.window(union(square, content))
            terrain["datum_m"] = source_lattices[0].datum_m
        elif source_lattices:
            weights = tile["sources"]
            ground = frame.geographic(union(square, content))
            candidates = [l for l in source_lattices if l.covers(ground)] or source_lattices
            lattice = max(candidates, key=lambda l: (weights.get(l.index, 0), -l.index))
            terrain = lattice.window(ground)
            terrain["datum_m"] = sources[0].lattice.datum_m if sources[0].lattice else lattice.datum_m

        if writer and (previous := writer.reuse(cell, tile, terrain)):
            manifest_tiles.append(previous)
            continue
        context = set()
        queries = [f for f in tile["render"]["geography"] if f["properties"].get("kind") in QUERY_KINDS]
        queries += tile["render"]["vegetation"]
        for query in queries:
            radius = (
                PLATFORM_CONTEXT_RADIUS_M
                if query["properties"].get("kind") == "platform"
                else CONTEXT_RADIUS_M
            )
            for bounds in segment_bounds(frame, query.get("geometry")):
                reach = grow(bounds, radius)
                for bucket in grid.cells(reach):
                    for fid, other in buckets.get(bucket, ()):
                        if owner[fid] != cell and fid not in context and overlaps(other, reach):
                            context.add(fid)
        for feature in tile["render"]["geography"]:
            props = feature["properties"]
            if props.get("kind") == "road":
                for point in positions(feature.get("geometry")):
                    context.update(
                        f for f in vertices[(point[0], point[1], props.get("layer"))] if owner[f] != cell
                    )
            for target in deck_refs(props):
                if target in owner and owner[target] != cell:
                    context.add(target)
        for spec in tile["architecture"]:
            target = spec.get("monument_deck")
            if target in owner and owner[target] != cell:
                context.add(target)
                lead = anchor.get(target)
                context.update(i for i, a in anchor.items() if a == lead and i in owner and owner[i] != cell)
        context_features = [dict(rendered[fid], context=True) for fid in sorted(context, key=order.get)]
        # Receivers: the tile's ground square and every segment of its own street-space features.
        receivers = [square] + [
            bounds for f in tile["render"]["geography"] for bounds in segment_bounds(frame, f.get("geometry"))
        ]
        lit = set()
        for receiver in receivers:
            for bucket in grid.cells(receiver):
                for lid in lamp_buckets.get(bucket, ()):
                    home, bounds, _ = lamp_reach[lid]
                    if home != cell and lid not in lit and overlaps(bounds, receiver):
                        lit.add(lid)
        lamp_context = sorted(
            (dict(lamp_reach[lid][2], context=True) for lid in lit), key=lambda f: f["order"]
        )

        for section in MERGED_SECTIONS:
            members = [
                (r, merge_feature(r, tile["props"][section].get(r["id"]))) for r in tile["render"][section]
            ]
            tile["render"][section] = merge_business_signs(frame, cell, members) if members else None
        render = dict(
            version=VERSION,
            column=column,
            row=row,
            bbox=frame.geographic(square),
            content_bounds=frame.geographic(content) if content else None,
            buildings=tile["render"]["buildings"],
            geography=tile["render"]["geography"],
            vegetation=tile["render"]["vegetation"],
            land_cover=tile["render"]["land_cover"],
            street_lighting=tile["render"]["street_lighting"],
            outdoor_advertising=tile["render"]["outdoor_advertising"],
            architecture=tile["architecture"],
            context=context_features,
            street_lighting_context=lamp_context,
            terrain=terrain,
        )
        if tile["render"]["business_signs"]:
            render["business_signs"] = tile["render"]["business_signs"]
        if tile["lights"]:
            render["airfield_lights"] = tile["lights"]
        if tile["objects"]:
            render["airfield_objects"] = tile["objects"]
        patch = next(
            (
                s.scene.get("terrain_detail_normal")
                for s in sources
                if s.scene.get("terrain_detail_normal")
                and overlaps(square, frame.metric(s.scene["terrain_detail_normal"]["bbox"]))
            ),
            None,
        )
        if patch:
            render["terrain_detail_normal"] = patch
        height_patch = next(
            (
                s.scene.get("terrain_detail_height")
                for s in sources
                if s.scene.get("terrain_detail_height")
                and overlaps(square, frame.metric(s.scene["terrain_detail_height"]["bbox"]))
            ),
            None,
        )
        if height_patch:
            render["terrain_detail_height"] = height_patch
        if city_lattice and terrain:
            sampler = terrain_weld_sampler(terrain, height_patch, frame)
            check_terrain_weld(frame, size, cell, sampler, terrain_welds)
            terrain_welds[cell] = sampler
        if shorelines:
            from .hydrography import parts

            # The ground samples a window of the scene raster that reaches up to 128 texels (80 m) past the
            # tile square (64-texel mip blocks, land-cover.js / geometry.js). Clipping the water at the square
            # left unsubmerged texels in that margin, and the river bed showed through as a line on the seam.
            extent = box(*frame.geographic(grow(square, SHORELINE_MARGIN_M)))
            render["shorelines"] = [
                mapping(part)
                for g in shorelines
                if extent.intersects(g)
                for part in parts(g.intersection(extent), "Polygon")
            ]
        props = {k: v for k, v in tile["props"].items() if v}
        if tile["unrendered"]:
            props["unrendered"] = tile["unrendered"]
        if trim_tiles:
            render = tile_trim.trim_terrain(render)
        manifest_tiles.append(
            dict(
                column=column,
                row=row,
                bbox=render["bbox"],
                content_bounds=render["content_bounds"],
                counts=dict(
                    buildings=len(render["buildings"]),
                    geography=len(render["geography"]),
                    vegetation=len(render["vegetation"]),
                    land_cover=len(render["land_cover"]),
                    street_lighting=len(render["street_lighting"]),
                    outdoor_advertising=len(render["outdoor_advertising"]),
                    business_signs=len(render["business_signs"]["members"])
                    if render.get("business_signs")
                    else 0,
                    business_sign_vertices=render["business_signs"]["vertices"]
                    if render.get("business_signs")
                    else 0,
                    architecture=len(render["architecture"]),
                    **({"airfield_lights": len(tile["lights"])} if tile["lights"] else {}),
                    **({"airfield_objects": len(tile["objects"])} if tile["objects"] else {}),
                    context=len(context_features),
                    street_lighting_context=len(lamp_context),
                    unrendered=sum(len(v) for v in tile["unrendered"].values()),
                ),
            )
        )

        if writer:
            writer.write(cell, manifest_tiles[-1], render, props)
        else:
            store_pair(directory, cell, manifest_tiles[-1], render, props, texture, binary_tiles)
    if writer:
        writer.finish()

    joined = bool(details) or len(sources) > 1
    manifest = {
        k: v
        for k, v in first.items()
        if k
        not in {
            *FEATURE_SECTIONS,
            *ROW_LAYERS,
            "airfield_network",
            "architecture",
            "terrain",
            "terrain_detail_normal",
            "terrain_detail_height",
            "version",
            # Those of the first district only. A joined city has them all in its calendar areas.
            *(("decorations", "calendar") if joined else ()),
        }
    }
    if len(sources) > 1:
        manifest.update(merged_manifest(sources))
    if hydro:
        manifest["hydrography"] = hydro
    if light_meta:
        far_bytes = len(encode(far_rows)) - 1 if far_rows else 0
        manifest["airfield_lights"] = dict(light_meta, count=len(light_rows), far=far_rows, farBytes=far_bytes,
                                           farGzipBytes=len(gzip.compress(encode(far_rows), 9, mtime=0)) if far_rows else 0,
                                           farAirfields=far_report, unplaced=len(unplaced["airfield_lights"]))
    if object_meta:
        far_bytes = len(encode(object_far_rows)) - 1 if object_far_rows else 0
        manifest["airfield_objects"] = dict(object_meta, count=len(object_rows), far=object_far_rows, farBytes=far_bytes,
                                            farGzipBytes=len(gzip.compress(encode(object_far_rows), 9, mtime=0)) if object_far_rows else 0,
                                            farAirfields=object_far_report, unplaced=len(unplaced["airfield_objects"]))
    if network:
        manifest["airfield_network"] = network
    if city_rail_station is not None and "rail_stations" not in manifest:
        manifest["rail_station"] = city_rail_station
    if city_fountains is not None:
        manifest["fountains"] = city_fountains
        manifest["fountain_views"] = city_fountain_views or []
    manifest.update(
        version=VERSION,
        kind=KIND,
        origin=list(origin),
        origin_kind=origin_kind,
        tile_size_m=size,
        title=title or first.get("title"),
        bbox=bbox or first["bbox"],
        tiles=manifest_tiles,
        **({"binary_tiles": dict(binary_tiles, version=tile_binary.VERSION)} if binary_tiles else {}),
        has_architecture=bool(specs),
        has_water_or_bridge=any(
            f["properties"].get("kind") in {"water", "bridge"} for f in geography.values()
        ),
        totals={section: len(features[section]) for section in FEATURE_SECTIONS}
        | {"architecture": len(specs)}
        | ({"airfield_lights": len(light_rows)} if light_rows else {})
        | ({"airfield_objects": len(object_rows)} if object_rows else {}),
    )
    lattices = [s.lattice for s in sources if s.lattice]
    if lattices:
        terrain_meta = {
            k: v
            for k, v in first.get("terrain", {}).items()
            if k not in {"elevations", "bbox", "rows", "columns"}
        }
        manifest["terrain"] = dict(
            terrain_meta,
            datum_m=lattices[0].datum_m,
            lattices=[
                dict(index=l.index, bbox=l.bbox, rows=l.rows, columns=l.columns, scene=sources[l.index].key)
                for l in lattices
            ],
        )
        if city_lattice:
            manifest["terrain"]["city_lattice"] = city_lattice.describe()
    if joined:
        from .calendar_areas import compile_areas

        def ground(lon, lat):
            return terrain_welds[frame.cell(lon, lat)](lon, lat) - lattices[0].datum_m

        # Without a city lattice the bundle keeps the one ground of its district, or has none.
        if areas := compile_areas(sources, directory, manifest, ground if city_lattice else None):
            manifest["calendar_areas"] = areas
    # Views placed on a bridge deck need the deck's tile (roadDecks / monumentDecks) before the camera moves.
    requires = {}
    for key in (
        "landmarks",
        "street_views",
        "road_views",
        "monument_views",
        "water_views",
        "fuel_views",
        "education_views",
    ):
        for view in manifest.get(key) or []:
            cells = set()
            for ref in (view.get("deck"), view.get("monument_deck")):
                if ref in geography_cell and geography_cell[ref] is not None:
                    cells.add(geography_cell[ref])
                    lead = anchor.get(ref)
                    cells.update(geography_cell[i] for i, a in anchor.items() if lead and a == lead)
            if cells:
                requires[view["id"]] = [list(c) for c in sorted(cells)]
    if requires:
        manifest["requires_tiles"] = requires
    if details:
        manifest["details"] = details
    if unplaced:
        name, raw, packed, _ = store(directory, "unplaced", dict(unplaced))
        manifest["unplaced"] = dict(file=name, bytes=raw, counts={k: len(v) for k, v in unplaced.items()})
    manifest["collections"] = {
        section: {k: v for k, v in first[section].items() if k != "features"}
        for section in FEATURE_SECTIONS
        if isinstance(first.get(section), dict)
    }
    # Home view, camera bounds, zoom range and opening hour for the game (harness/experience.py).
    from .experience import derive as derive_experience
    from .experience import load_districts
    from .experience import validate as validate_experience

    if defaults.CITY or experience is not None or len(sources) > 1 or "experience" not in manifest:
        manifest["experience"] = derive_experience(manifest, experience, load_districts(directory))
    for warning in validate_experience(manifest["experience"], manifest):
        print(f"experience: {warning}", flush=True)
    # Viewer geometry settings come from the configuration only: a rebuild without them drops the block.
    settings = geometry_settings(geometry)
    if settings:
        manifest["geometry"] = settings
    else:
        manifest.pop("geometry", None)
    previous = directory / "scene.json"
    if previous.is_file():
        try:
            base = json.loads(previous.read_text()).get("base")
        except ValueError:
            base = None
        if base:
            name = base.get("file", "")
            if name and Path(name).name == name and (directory / name).is_file() and not (directory / name).is_symlink():
                manifest["base"] = dict(base, carried_over=True)
                print("Rebuild the retained base layer to conform to the new terrain", flush=True)
    manifest["layers"] = layer_index(manifest)
    write_json(directory / "scene.json", manifest)
    prune(directory, manifest)
    return manifest


# Where each layer lives in a version 3 bundle. Tiled layers are in tiles[].file (render) and tiles[].props.
TILED_LAYERS = {
    "buildings": "render buildings[]; centroid tile; props.buildings[id]",
    "geography": "render geography[]; first-vertex tile, deck groups, roof ramps and stop shelters joined; "
    "neighbours' roads and paths in context[]; props.geography[id]",
    "vegetation": "render vegetation[]; containing tile; props.vegetation[id]",
    "land_cover": "render land_cover[]; every intersected tile; props.land_cover[id] in each",
    "street_lighting": "render street_lighting[]; containing tile, or the deck group's tile for a lamp with "
    "bridgeOutline or inside a deck outline; neighbours' lamps whose light reaches the tile in "
    "street_lighting_context[] (irradiance only); props.street_lighting[id]",
    "outdoor_advertising": "render outdoor_advertising[] in the point's tile; props.outdoor_advertising[id]",
    "business_signs": "render business_signs: one merged model per leaf (origin at the square's centre, parts, members "
    "with each sign's part range), the point's tile; props.business_signs[id] keeps the sign's own "
    "record; detail level only: not in parents, not in the base layer",
    "architecture": "render architecture[]; the target's tile; props.architecture[target]",
    "airfield_lights": "render airfield_lights[]: the rows (id, lon, lat, kind, bearing, fwd, back, angle, status, "
    "angleStatus) of the lights standing in the tile's square; the column legend is in the manifest; a row whose "
    "square has no tile is in the unplaced file",
    "airfield_objects": "render airfield_objects[]: the rows (id, lon, lat, kind, heading, p1, p2, p3, status, paramStatus) of the "
    "control tower, windsocks, jet bridges, masts, fence pieces and ground vehicles standing in the tile's square; the "
    "column legend is in the manifest; towers and masts are in the far set; a row whose square has no tile is in the "
    "unplaced file",
    "terrain": "render terrain (window of the scene grid, or of the city lattice in a merged bundle)",
    "shorelines": "render shorelines[]: hydrography surface polygons clipped to the tile square grown by SHORELINE_MARGIN_M",
}
GLOBAL_REASONS = {
    "hydrography": "whole layer: channels, flow and the boat route are continuous across tiles; small "
    "(see bytes); tiles carry clipped shorelines[]",
    "landmarks": "camera preset, needed before any tile loads",
    "street_views": "camera preset",
    "road_views": "camera preset",
    "monument_views": "camera preset",
    "water_views": "camera preset",
    "education_views": "representative education building camera presets",
    "fuel_views": "mapped fuel station camera presets in detailed districts",
    "airfield_lights": "the legend of the tiled light rows (columns, kinds, colours, statuses) and their count; the "
    "rows are tiled",
    "airfield_objects": "the legend of the tiled object rows (columns, kinds, parameters, statuses), their count and the far "
    "set of each airfield (towers and masts), and the stand service table of each airfield, whole; the other rows are tiled",
    "airfield_network": "the taxi graph, runway ends, stands, holding positions and exits of each airfield, one bounded block "
    "per airfield in the city frame (docs/SCENES.md): needed whole by the planner of the flights, whichever tiles are loaded",
    "rail_station": "directed track, platform and timetable for the reviewed station; kept whole",
    "rail_stations": "reviewed station profiles from multiple districts; kept whole",
    "fountains": "mapped fountain basins and jets; kept whole in the city manifest",
    "fountain_views": "representative fountain camera presets",
    "requires_tiles": "tiles a deck-mounted view needs before the camera moves",
    "clock": "scene clock configuration (service date, time zone)",
    "window_profiles": "estimated lit window share by building use and hour",
    "vehicleFleet": "vehicle catalogue, palette and demo stop; not spatial",
    "roadTraffic": "traffic parameters; not spatial",
    "liveTransit": "reference to a separate file copied next to the manifest",
    "trafficNetwork": "reference to an offline lane network copied next to the manifest",
    "transitSetbacks": "reference to derived transit hold setbacks copied next to the manifest",
    "decorations": "references to the decorations of some days of the year, with their first and last day, copied next to the manifest",
    "calendar": "when installations and activities stand, are lit, are open and perform; rules only, no geometry",
    "calendar_areas": "one row per district with decorations or a calendar: its bounds and its file, read when the camera comes near",
    "sources": "attribution and terms",
    "metrics": "build reports; the viewer does not read them",
    "details": "merged district scenes and their checksums (provenance)",
    "terrain": "datum, source, coverage and lattice description",
    "unplaced": "features without geometry (separate file)",
    "collections": "FeatureCollection-level fields of the tiled sections (type, version)",
    "experience": "game home view, camera bounds, zoom range and opening hour (harness/experience.py)",
    "geometry": "viewer geometry settings from the configuration (GEOMETRY_SETTINGS)",
    "base": "optional external base layer",
    "hlod": "optional precomputed parent geometry",
}
# Viewer geometry settings a configuration may set in its `geometry` block; they are copied to the manifest, where
# game/src/tile-build.js (tileInfo) reads them (docs/GEOMETRY-AUDIT.md). Each check returns True for a valid value.
GEOMETRY_SETTINGS = {
    "roof_detail": lambda value: value in ("exact",),
    "roof_tolerance_m": lambda value: (
        isinstance(value, (int, float)) and not isinstance(value, bool) and value > 0
    ),
    "strip_tolerance_m": lambda value: (
        isinstance(value, (int, float)) and not isinstance(value, bool) and value > 0
    ),
    # Size tiers of leaf landmarks (game/src/landmark-tiers.js): only the boolean true turns them on.
    "landmark_tiers": lambda value: value is True,
}


def geometry_settings(block):
    """The `geometry` block of a configuration, validated. None or empty gives None (no manifest block)."""
    if not block:
        return None
    if not isinstance(block, dict):
        raise ValueError("geometry must be an object")
    for key, value in block.items():
        if key not in GEOMETRY_SETTINGS:
            raise ValueError(
                f"Unknown geometry setting: {key} (known: {', '.join(sorted(GEOMETRY_SETTINGS))})"
            )
        if not GEOMETRY_SETTINGS[key](value):
            raise ValueError(f"Invalid geometry.{key}: {value!r}")
    return dict(sorted(block.items()))


MANIFEST_FIELDS = {
    "version",
    "kind",
    "origin",
    "origin_kind",
    "tile_size_m",
    "title",
    "bbox",
    "tiles",
    "binary_tiles",
    "has_architecture",
    "has_water_or_bridge",
    "totals",
    "layers",
}


def layer_index(manifest):
    """Manifest section listing which layers are tiled and which stay global, with sizes and reasons."""
    global_layers = {}
    for key in sorted(manifest):
        if key in MANIFEST_FIELDS:
            continue
        global_layers[key] = dict(
            bytes=len(encode(manifest[key])) - 1,
            reason=GLOBAL_REASONS.get(key, "passed through from the version 1 scene unchanged"),
        )
    # The light rows are described only where the bundle has them: an area without lights builds as it always did.
    tiled = {k: v for k, v in TILED_LAYERS.items() if k not in ROW_LAYERS or k in manifest}
    return {"tiled": tiled, "global": global_layers}


def record_key(item, by):
    """What tells a record of the manifest from the others. Two sources without a URL are two sources, unless they are the same."""
    return item.get(by) or encode(item)


def merged_manifest(sources):
    def unique(section, by):
        out, seen = [], set()
        for source in sources:
            for item in source.scene.get(section, []):
                key = record_key(item, by)
                if key not in seen:
                    seen.add(key)
                    out.append(item)
        return out

    result = dict(sources=unique("sources", "url"), metrics={s.key: s.scene.get("metrics") for s in sources})
    from .terrain_texture import sources_for_bounds

    known = {item.get("url") for item in result["sources"]}
    for source in sources:
        for item in sources_for_bounds(source.scene["bbox"]):
            if item["url"] not in known:
                result["sources"].append(item)
                known.add(item["url"])
    stations = [source.scene["rail_station"] for source in sources if "rail_station" in source.scene]
    if stations:
        by_id = {}
        for station in stations:
            if station["id"] in by_id and by_id[station["id"]] != station:
                raise ValueError(f"Conflicting rail station profiles: {station['id']}")
            by_id[station["id"]] = station
        if len(by_id) == 1:
            result["rail_station"] = next(iter(by_id.values()))
        else:
            result["rail_stations"] = [by_id[key] for key in sorted(by_id)]
    for key in (
        "landmarks",
        "street_views",
        "road_views",
        "monument_views",
        "water_views",
        "fuel_views",
        "education_views",
        "fountain_views",
    ):
        merged = unique(key, "id")
        if merged:
            result[key] = merged
    return result


TILE_NAME = re.compile(r"^(tile|props|unplaced|pack)-(-?\d+--?\d+-)?[0-9a-f]{16}\.(json|ctb)$")
AREA_NAME = re.compile(r"^(calendar-area|decorations)-[0-9a-f]{16}\.json$")


def prune(directory, manifest):
    from .tile_packs import pack_names

    keep = {t["file"] for t in manifest["tiles"]} | {t["props"] for t in manifest["tiles"]} | pack_names(manifest)
    if "unplaced" in manifest:
        keep.add(manifest["unplaced"]["file"])
    named = TILE_NAME
    if manifest.get("details"):  # a joined city writes these files itself (calendar_areas.py)
        keep |= calendar_area_files(directory, manifest)
        named = re.compile(rf"{TILE_NAME.pattern}|{AREA_NAME.pattern}")
    for path in Path(directory).iterdir():
        if named.match(path.name) and path.name not in keep and path.is_file():
            path.unlink()


# ---------------------------------------------------------------------------------------------- reading


def load_bundle(directory):
    directory = Path(directory)
    from .tile_packs import Reader

    manifest = json.loads((directory / "scene.json").read_text())
    reader = Reader(directory)
    tiles = []
    for entry in manifest["tiles"]:
        tiles.append((entry, reader.json(entry), reader.json(entry, "props")))
    return manifest, tiles


def merge_tile(render, props, result, architecture, rows=None):
    """Merge a decoded tile, including when it has just been checksum-verified. `rows` collects the tile's rows of the
    ROW_LAYERS as {layer: {id: row}}."""
    if rows is not None:
        for layer in ROW_LAYERS:
            for row in render.get(layer) or []:
                rows.setdefault(layer, {})[row[0]] = row
    for section in FEATURE_SECTIONS:
        records = render.get(section) or []
        if section in MERGED_SECTIONS:
            records = (
                [{k: v for k, v in m.items() if k not in {"start", "count"}} for m in records["members"]]
                if records
                else []
            )
        for feature in records:
            assert not feature.get("context")
            whole = merge_feature(feature, props.get(section, {}).get(feature["id"]))
            if "kept" in whole and (known := result[section].get(feature["id"])):
                whole = tile_trim.join(known, whole)  # a trimmed tile has only the vertices it needs of a parcel
            result[section][feature["id"]] = whole
    for spec in render["architecture"]:
        architecture[spec["target"]] = merge(spec, props.get("architecture", {}).get(spec["target"], {}))
    for section, records in props.get("unrendered", {}).items():
        result[section].update(records)


def reassemble(directory):
    """Merge every tile's render and properties records back into version 1 feature collections."""
    manifest, tiles = load_bundle(directory)
    result = {section: {} for section in FEATURE_SECTIONS}
    architecture = {}
    for _, render, props in tiles:
        merge_tile(render, props, result, architecture)
    if "unplaced" in manifest:
        for section, records in json.loads(
            (Path(directory) / manifest["unplaced"]["file"]).read_text()
        ).items():
            if section not in ROW_LAYERS:
                result[section].update(records)
    return manifest, result, architecture


def reassemble_rows(directory):
    """The rows of the ROW_LAYERS of a version 3 bundle, joined: {layer: {id: row}} (the rows of the tiles and of the
    unplaced file). Together with `reassemble` this gives back everything the scene's layers held."""
    manifest, tiles = load_bundle(directory)
    rows = {}
    for _, render, _ in tiles:
        for layer in ROW_LAYERS:
            for row in render.get(layer) or []:
                rows.setdefault(layer, {})[row[0]] = row
    for layer in ROW_LAYERS:                      # the far set of an airfield is in the manifest, not in a tile
        for row in (manifest.get(layer) or {}).get("far") or []:
            rows.setdefault(layer, {})[row[0]] = row
    if "unplaced" in manifest:
        unplaced = json.loads((Path(directory) / manifest["unplaced"]["file"]).read_text())
        for layer in ROW_LAYERS:
            rows.setdefault(layer, {}).update(unplaced.get(layer, {}))
    return {layer: records for layer, records in rows.items() if records}


# ---------------------------------------------------------------------------------------------- entry points


def resolve_scene(value, builds=ROOT / "generated"):
    path = Path(value)
    if path.is_dir():
        path = path / "scene.json"
    if not path.is_file():
        path = Path(builds) / value / "scene.json"
    if not path.is_file():
        raise ValueError(f"No scene found for {value}. Build it first.")
    return path


def supplement_atlas_advertising(sources, atlas):
    collection = atlas.get("outdoor_advertising")
    if not collection or collection.get("version") != 1:
        return
    from shapely import Point

    from .outdoor_advertising import PlacementGeometry, advertising_coverage

    # Local survey decisions win even when the structure was withheld. The atlas can add ground
    # placements only where an existing detailed scene actually has terrain and building coverage.
    known = {
        feature["id"]
        for source in sources
        for feature in source.scene.get("outdoor_advertising", {}).get("features", [])
    }
    citywide = [
        (feature, Point(feature["geometry"]["coordinates"]))
        for feature in collection["features"]
        if feature["id"] not in known
        and feature["geometry"]["type"] == "Point"
        and feature["properties"]["renderable"]
        and feature["properties"]["mount"] == "freestanding"
    ]
    placements, conflicts = {}, set()
    for source in sources:
        if source.lattice is None:
            continue
        bounds = box(*source.scene["bbox"]).intersection(box(*source.lattice.bbox))
        within = [(feature, point) for feature, point in citywide if bounds.covers(point)]
        if not within:
            continue
        streets = source.scene.get("geography", {}).get("features", [])
        buildings = source.scene.get("buildings", {}).get("features", [])
        geometry = PlacementGeometry(source.scene["bbox"], streets, buildings)
        for feature, point in within:
            p = feature["properties"]
            metric = Point(geometry.project(point.coords[0]))
            if geometry.conflict(metric, p["width_m"], p["rotation_deg"], p["kind"]):
                conflicts.add(feature["id"])
            placements.setdefault(feature["id"], (source, feature))
    for fid, (source, feature) in placements.items():
        if fid not in conflicts:
            layer = source.scene.setdefault(
                "outdoor_advertising", {"type": "FeatureCollection", "version": 1, "features": []}
            )
            layer["features"].append(feature)
    for source in sources:
        if layer := source.scene.get("outdoor_advertising"):
            source.scene.setdefault("metrics", {})["outdoor_advertising"] = advertising_coverage(
                layer["features"]
            )


def sources_for(path, scene=None):
    if scene is None:
        scene = json.loads(Path(path).read_bytes())
    if scene.get("version") == 1:
        return [Source(scene, 0, scene.get("title"))], {}
    if scene.get("version") == 2 and scene.get("kind") == "street-atlas":
        sources, details = [], []
        for index, detail in enumerate(scene["details"]):
            detail_scene = read_detail(Path(path).parent, detail)
            carried = [k for k in ("decorations", "calendar") if detail_scene.get(k)]
            if (any(detail.get(k) != detail_scene.get(k) for k in ("decorations", "calendar"))
                    or carried and "calendar_sources" not in detail):
                raise ValueError(f"The atlas does not carry the decorations or the calendar of {detail['id']!r}. Build it again")
            sources.append(Source(detail_scene, index, detail["id"], Path(path).parent, detail.get("calendar_sources", ())))
            details.append(
                dict(id=detail["id"], title=detail["title"], bbox=detail["bbox"], sha256=detail["sha256"])
            )
        supplement_atlas_advertising(sources, scene)
        return sources, dict(title=scene["title"], bbox=scene["bbox"], details=details)
    raise ValueError(f"Cannot export scene version {scene.get('version')} ({scene.get('kind')}) to tiles.")


def export_path(scene_path, out, city=DEFAULT_CITY, origin_kind=None, cache=None, *, primary=None, writer=None):
    """origin_kind "scene": the v1 scene's own bbox centre, exactly as geometryFor projects it (default for a
    single district, so the tiles are geometrically identical to v1); "city": the city configuration origin
    (default for a merged bundle, required there because the districts must share one frame)."""
    if primary is None:
        primary = json.loads(Path(scene_path).read_bytes())
    sources, extra = sources_for(scene_path, primary)
    if writer and primary.get("version") != 1:
        raise ValueError("Incremental tile builds need a single district")
    if not sources:
        raise ValueError("The scene has no version 1 content to tile.")
    origin, size = city_frame(city) if city else (None, TILE_SIZE_M)
    if not city and (origin_kind == "city" or len(sources) > 1):
        raise ValueError("Specify --city with a shared profile for a city origin")
    origin_kind = origin_kind or ("city" if len(sources) > 1 else "scene")
    if origin_kind == "scene":
        if len(sources) > 1:
            raise ValueError("A merged bundle needs the city origin (--origin city).")
        w, s, e, n = sources[0].scene["bbox"]
        origin = [(w + e) / 2, (s + n) / 2]
    elif origin_kind != "city":
        raise ValueError(f"Unknown origin: {origin_kind}")
    companions = [(key, primary.get(key)) for key in ("liveTransit", "trafficNetwork", "transitSetbacks")]
    for key, reference in companions + [(None, group) for group in decoration_references(primary)]:
        if reference:
            from shutil import copyfile

            name = reference["file"]
            if Path(name).name != name or not name.endswith(".json"):
                raise ValueError(f"Bad sidecar filename: {name}")
            out = Path(out)
            out.mkdir(parents=True, exist_ok=True)
            source_file = Path(scene_path).parent / name
            if source_file.is_symlink() or (out / name).is_symlink():
                raise ValueError(f"Refusing a linked sidecar: {name}")
            if hashlib.sha256(source_file.read_bytes()).hexdigest() != reference["sha256"]:
                raise ValueError(f"Checksum mismatch: {name}")
            if source_file.resolve() != (out / name).resolve():
                copyfile(source_file, out / name)
            if key:
                sources[0].scene[key] = reference
    if defaults.CITY:
        from .experience import config_overrides
        overrides, used = config_overrides(Path(scene_path).parent.name, city if len(sources) > 1 else None)
        geometry = area(used).get("geometry") if used else None
    else:
        overrides = area(city).get("experience") if city else None
        geometry = area(city).get("geometry") if city else None
    fallback = None
    config = area(city) if city else {}
    if len(sources) > 1 and config.get("terrain_fallback_source") == "skadi":
        import os

        from .context import DEFAULT_CACHE, BuildContext

        fallback = CachedSkadi(
            BuildContext(config, cache or os.environ.get("CITY_CACHE", DEFAULT_CACHE), offline=True)
        )
    margin, margin_report = None, None
    if len(sources) > 1 and config.get("inventory"):
        # Streets in the ground margin the game draws beyond each district (margin_streets.py).
        import os

        from .context import DEFAULT_CACHE, BuildContext
        from .margin_streets import margin_streets

        context = BuildContext(config, cache or os.environ.get("CITY_CACHE", DEFAULT_CACHE), offline=True)
        osm = json.loads(context.reference(config["inventory"]).read_text())["sources"]["osm"]
        city_frame_ = Frame(origin, size)
        rects = [city_frame_.metric(source.scene["bbox"]) for source in sources]
        # Export creates a leaf for every district square, including squares
        # containing only terrain or vegetation. Their margins also hide the base.
        cells = {cell for rect in rects for cell in city_frame_.cells(rect)}
        for source in sources:
            for section in ("buildings", "geography"):
                for feature in (source.scene.get(section) or {}).get("features", []):
                    if not feature.get("geometry"):
                        continue
                    point = shape(feature["geometry"]).centroid if section == "buildings" else None
                    point = (point.x, point.y) if point is not None else first_vertex(feature["geometry"])
                    if point:
                        cells.add(city_frame_.cell(*point))
        crossings = defaultdict(list)
        for source, rect in zip(sources, rects):
            reviewed = config.get("margin_crossings", {}).get(source.key, [])
            if reviewed:
                present = {str(f["properties"].get("osmId")) for f in source.scene["geography"]["features"]}
                for way in reviewed:
                    if str(way) not in present:
                        crossings[way].append(rect)
        margin, margin_report = margin_streets(
            context.fetch(osm["key"], osm["url"]),
            city_frame_,
            rects,
            size=size,
            cells=cells,
            structures=config.get("margin_structures"),
            crossings=crossings,
            short_links=config.get("margin_short_links", ()),
        )
        margin_report["source"] = dict(context.records[osm["key"]], terms=osm.get("terms"))
        print(f"Margin streets: {margin_report['features']} pieces, {margin_report['km']} km", flush=True)
    binary = tile_binary.settings(config.get("binary_tiles"))
    manifest = export(
        sources,
        out,
        origin,
        size=size,
        origin_kind=origin_kind,
        experience=overrides,
        geometry=geometry,
        city_rail_station=primary.get("rail_station"),
        city_fountains=primary.get("fountains"),
        city_fountain_views=primary.get("fountain_views"),
        terrain_fallback=fallback,
        terrain_source_priority=config.get("terrain_source_priority"),
        margin_streets=margin,
        writer=writer,
        trim_tiles=tile_trim.settings(config.get("trim_tiles", bool(binary))),
        binary_tiles=binary,
        **extra,
    )
    if margin_report is not None:
        manifest.setdefault("metrics", {})["margin_streets"] = margin_report
        write_json(Path(out) / "scene.json", manifest)
    # The lane network comes from the street atlas; its bridge lanes must name the decks these tiles draw.
    if manifest.get("trafficNetwork"):
        print(f"Lane decks bound to the scene: {bind_lane_decks(out)}")
        manifest = json.loads((Path(out) / "scene.json").read_text(encoding="utf-8"))
    return manifest


def scene_geography(directory, manifest):
    """The geography features of every leaf tile of a bundle, once each (context copies left out)."""
    from .tile_packs import Reader

    reader = Reader(directory)
    seen, features = set(), []
    for entry in manifest["tiles"]:
        for f in reader.json(entry).get("geography", []):
            if f["id"] not in seen:
                seen.add(f["id"])
                features.append(f)
    return features


def bind_lane_decks(directory):
    """Bind the bundle's lane network decks to the features its tiles draw (traffic_network.bind_scene_decks) and
    store the network again, with its transit setbacks, when that changed it. Returns the binding counts."""
    from .bundle_io import store as store_reference
    from .traffic_network import bind_scene_decks

    directory = Path(directory)
    manifest = json.loads((directory / "scene.json").read_text(encoding="utf-8"))
    previous = manifest.get("trafficNetwork")
    if not previous:
        return None
    network = json.loads((directory / previous["file"]).read_text(encoding="utf-8"))
    counts = bind_scene_decks(network, scene_geography(directory, manifest))
    reference = store_reference(directory, "traffic-network", network)
    if reference["file"] != previous["file"]:
        manifest["trafficNetwork"] = dict(previous, **reference)
        # A stale transit binding cannot describe a re-bound network.
        if manifest.pop("transitSetbacks", None):
            from .transit_setbacks import derive
            if replacement := derive(directory, manifest):
                manifest["transitSetbacks"] = replacement
        write_json(directory / "scene.json", manifest)
    return counts


def summary(manifest, out=None):
    tiles = manifest["tiles"]
    largest = max(tiles, key=lambda t: t["gzip_bytes"])
    total = sum(t["bytes"] + t["props_bytes"] for t in tiles)
    lines = [
        f"{out or ''}/scene.json: version 3, {len(tiles)} tiles of {manifest['tile_size_m']} m, "
        f"render {sum(t['bytes'] for t in tiles) / 1e6:.2f} MB ({sum(t['gzip_bytes'] for t in tiles) / 1e6:.2f} MB gzip), "
        f"properties {sum(t['props_bytes'] for t in tiles) / 1e6:.2f} MB, total {total / 1e6:.2f} MB",
        f"largest render tile {largest['column']},{largest['row']}: {largest['bytes'] / 1e6:.2f} MB, "
        f"{largest['gzip_bytes'] / 1e6:.2f} MB gzip (budget {COMPRESSED_BUDGET / 1e6:.2f} MB)",
    ]
    if lights := manifest.get("airfield_lights"):
        owners = sum(1 for t in tiles if t["counts"].get("airfield_lights"))
        lost = lights.get("unplaced")
        lines.append(f"airfield lights: {lights['count']} rows, {len(lights.get('far', ()))} in the far set "
                     f"({lights.get('farBytes', 0)} bytes, {lights.get('farGzipBytes', 0)} gzip, in scene.json) and "
                     f"{lights['count'] - len(lights.get('far', ()))} in {owners} tiles"
                     + (f", {lost} outside every tile (not drawn by the game)" if lost else ""))
        from .airfield_lights import FAR_MAX_ROWS

        for n, field in enumerate(lights.get("farAirfields", ()), 1):
            if field["step"] > 1 or field["over"]:
                lines.append(f"airfield {n} far set: {field['rows']} of {field['of']} rows, thinned to step {field['step']}"
                             + (" and still over the cap" if field["over"] else "") + f" (cap {FAR_MAX_ROWS})")
    if objects := manifest.get("airfield_objects"):
        owners = sum(1 for t in tiles if t["counts"].get("airfield_objects"))
        lost = objects.get("unplaced")
        lines.append(f"airfield objects: {objects['count']} rows, {len(objects.get('far', ()))} in the far set "
                     f"({objects.get('farBytes', 0)} bytes, {objects.get('farGzipBytes', 0)} gzip, in scene.json) and "
                     f"{objects['count'] - len(objects.get('far', ()))} in {owners} tiles"
                     + (f", {lost} outside every tile (not drawn by the game)" if lost else ""))
    if network := manifest.get("airfield_network"):
        from .airfield_network import block_bytes, unpack_airfield

        raw, packed = block_bytes(network)
        for packed_field in network["airfields"]:
            field = unpack_airfield(packed_field)
            stands = field["stands"]
            lines.append(f"airfield network {field['id']}: {len(field['nodes'])} nodes, {len(field['edges'])} edges, {len(stands)} stands "
                         f"({sum(1 for s in stands if s['connected'])} connected), {len(field['holds'])} holds, {len(field['exits'])} exits "
                         f"({raw} bytes, {packed} gzip, in scene.json)")
    return "\n".join(lines)


BAKE_SCRIPT = ROOT / "game" / "scripts" / "bake-parents.mjs"
BAKED_NAME = re.compile(r"^hlod-l\d+-(-?\d+)-(-?\d+)-[0-9a-f]{16}\.bin$")
MIN_BAKE_LEVEL = 3


def bake_parents(directory, min_level=MIN_BAKE_LEVEL):
    """Bake the HLOD parents of level `min_level` and up of a version 3 bundle (docs/MUNICIPAL.md) with the
    viewer's own JavaScript generator in Node (game/scripts/bake-parents.mjs) and record them in scene.json as
    `hlod`; lower parents are built by the viewer at runtime. Parents whose leaves, computeTile info and generator
    are unchanged keep their files (no re-bake). Without Node or game/node_modules the bundle stays without baked
    parents and the viewer builds them at runtime."""
    directory = Path(directory)
    manifest = json.loads((directory / "scene.json").read_text())
    if shutil.which("node") is None or not (ROOT / "game" / "node_modules" / "three").is_dir():
        print("hlod: node or game/node_modules missing; HLOD parents will be built at runtime", flush=True)
        return remove_baked(directory)
    result = subprocess.run(
        ["node", str(BAKE_SCRIPT), str(directory), "--min-level", str(int(min_level))],
        capture_output=True,
        text=True,
        check=False,
    )
    if result.returncode:
        raise ValueError(f"Baking HLOD parents failed:\n{result.stderr.strip()[-4000:]}")
    report = json.loads(result.stdout)
    manifest = json.loads((directory / "scene.json").read_text())
    if report["hlod"]["parents"]:
        manifest["hlod"] = report["hlod"]
    else:
        manifest.pop("hlod", None)
    manifest["layers"] = layer_index(manifest)
    write_json(directory / "scene.json", manifest)
    stats, parents = report["stats"], report["hlod"]["parents"].values()
    print(
        f"hlod: {stats['parents']} parents of L{int(min_level)}+, baked {stats['baked']}, reused {stats['reused']}, "
        f"removed {stats['removed']} in {stats['seconds']:.1f} s (generator {report['hlod']['generator']}); "
        f"{sum(p['bytes'] for p in parents) / 1e6:.1f} MB gzip ({sum(p['raw_bytes'] for p in parents) / 1e6:.1f} MB decoded)",
        flush=True,
    )
    return manifest


def remove_baked(directory):
    """Without baking: delete the hlod-*.bin files of an earlier bake and drop `hlod` from scene.json, so the
    viewer builds every parent at runtime and the bundle holds no stale files."""
    directory = Path(directory)
    manifest = json.loads((directory / "scene.json").read_text())
    removed = [path for path in directory.iterdir() if BAKED_NAME.match(path.name) and path.is_file()]
    for path in removed:
        path.unlink()
    if "hlod" in manifest:
        manifest.pop("hlod")
        manifest["layers"] = layer_index(manifest)
        write_json(directory / "scene.json", manifest)
    if removed:
        print(f"hlod: not baked; removed {len(removed)} baked parents of an earlier build", flush=True)
    return manifest


BUDGET_SCRIPT = ROOT / "game" / "scripts" / "tile-budget.mjs"


def tile_budget(directory, strict=False):
    """Check every leaf of a version 3 bundle against the phone geometry budget (docs/FIELDWORK.md, roof
    geometry budget): game/scripts/tile-budget.mjs runs the viewer's computeTile in Node with the phone's lean
    info and reports vertices and geometry MB per leaf. The report goes into scene.json as metrics.tile_geometry
    (a build report; the viewer does not read it). Leaves over budget are printed; with `strict` they fail the
    build. Without Node or game/node_modules the check is skipped and says so."""
    directory = Path(directory)
    if shutil.which("node") is None or not (ROOT / "game" / "node_modules" / "three").is_dir():
        print("tile budget: node or game/node_modules missing; leaf geometry not checked", flush=True)
        return None
    result = subprocess.run(
        ["node", str(BUDGET_SCRIPT), str(directory)], capture_output=True, text=True, check=False
    )
    if result.returncode:
        raise ValueError(f"Tile budget check failed:\n{result.stderr.strip()[-4000:]}")
    report = json.loads(result.stdout)
    manifest = json.loads((directory / "scene.json").read_text())
    manifest.setdefault("metrics", {})["tile_geometry"] = report
    write_json(directory / "scene.json", manifest)
    leaves, budget = report["leaves"], report["budget"]
    heaviest = next(iter(leaves.items()), None)
    line = (
        f"tile budget: {len(leaves)} leaves in {report['seconds']:.1f} s; budget {budget['vertices'] // 1000} k vertices, "
        f"{budget['mb']} MB per leaf"
    )
    if heaviest:
        line += f"; heaviest {heaviest[0]}: {heaviest[1]['vertices'] // 1000} k, {heaviest[1]['mb']} MB"
    print(line, flush=True)
    failed = report.get("failed") or {}
    if failed:
        message = f"tile budget: {len(failed)} leaves the generator could not build: " + "; ".join(
            f"{k}: {v}" for k, v in failed.items()
        )
        if strict:
            raise ValueError(message)
        print(message[:2000], flush=True)
    if report["over"]:
        names = ", ".join(
            f"{key} ({leaves[key]['vertices'] // 1000} k, {leaves[key]['mb']} MB)" for key in report["over"]
        )
        message = f"tile budget: {len(report['over'])} leaves over budget: {names}"
        if strict:
            raise ValueError(message + ". Use a coarser family or split the tile (docs/FIELDWORK.md).")
        print(message, flush=True)
    return report


def export_command(args):
    path = resolve_scene(args.scene, args.builds)
    manifest = export_path(
        path, Path(args.out), args.city, getattr(args, "origin", None), getattr(args, "cache", None)
    )
    print(summary(manifest, args.out), flush=True)
    if getattr(args, "bake", False):
        manifest = bake_parents(args.out, getattr(args, "bake_min_level", MIN_BAKE_LEVEL))
    else:
        manifest = remove_baked(args.out)
    if getattr(args, "tile_budget", True):
        tile_budget(args.out, strict=getattr(args, "strict_tile_budget", False))
        manifest = json.loads((Path(args.out) / "scene.json").read_text())
    return manifest
