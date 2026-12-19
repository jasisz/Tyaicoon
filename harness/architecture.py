# SPDX-License-Identifier: GPL-3.0-or-later
"""Compile landmark recipes into self-contained, metre-based scene geometry."""

import json
import math
import re

from shapely.geometry import Point, Polygon, shape

from .geography_osm import _coordinates, _tags, area_document
from .geo import METRES_PER_DEGREE_LAT, metres_per_degree_lon


def _number(value):
    value = float(value)
    if not math.isfinite(value):
        raise ValueError("A model coordinate must be finite.")
    return round(value, 4)


def _point(values):
    if len(values) != 3:
        raise ValueError("A model point needs three coordinates.")
    return [_number(v) for v in values]


class Model:
    """Local Y is up. Each primitive carries its own exterior material color."""

    def __init__(self):
        self.parts = []
        # What a recipe declares for the far city (harness/landmark_generic.py massing_proxy): body height and
        # roof, and the vertical elements; never written to the scene.
        self.massing = {}

    def _add(self, kind, color, **fields):
        if not re.fullmatch(r"#[a-fA-F0-9]{6}", color):
            raise ValueError(f"Expected a six-digit material color, got {color!r}.")
        self.parts.append(dict(kind=kind, color=color, **fields))

    def box(self, center, size, color, yaw=0):
        self._add("box", color, center=_point(center), size=_point(size), yaw=_number(yaw))

    def cylinder(self, center, radius_top, radius_bottom, height, color, sides=24, yaw=0):
        self._add(
            "cylinder",
            color,
            center=_point(center),
            top=_number(radius_top),
            bottom=_number(radius_bottom),
            height=_number(height),
            sides=int(sides),
            yaw=_number(yaw),
        )

    def beam(self, start, end, radius, color, sides=8):
        self._add(
            "beam", color, start=_point(start), end=_point(end), radius=_number(radius), sides=int(sides)
        )

    def sphere(self, center, size, color, sides=16):
        self._add("sphere", color, center=_point(center), size=_point(size), sides=int(sides))

    def mesh(self, vertices, faces, color):
        vertices = [_point(vertex) for vertex in vertices]
        triangles = [[int(index) for index in face] for face in faces]
        if not triangles or any(
            len(face) != 3 or min(face) < 0 or max(face) >= len(vertices) for face in triangles
        ):
            raise ValueError("A mesh must reference valid triangles.")
        self._add("mesh", color, vertices=vertices, faces=triangles)


def catalog_entries(entries, area):
    """A shared catalogue can include a landmark outside a smaller neighbouring window."""
    return [s for s in entries if "areas" not in s or area in s["areas"]]


def architecture_catalogs(config, reference):
    """Load an area's own entries and explicit hosts shared from other study windows."""
    area = config.get("id")
    primary = config.get("architecture_file")
    if primary:
        path = reference(primary)
        yield path, catalog_entries(json.loads(path.read_text()), area)
    for name, targets in config.get("architecture_imports", {}).items():
        if not isinstance(targets, list) or not targets or len(set(targets)) != len(targets):
            raise ValueError(f"Expected a non-empty list of unique architecture targets from {name}")
        path = reference(name)
        entries = [s for s in catalog_entries(json.loads(path.read_text()), area) if s["target"] in targets]
        if sorted(s["target"] for s in entries) != sorted(targets):
            raise ValueError(f"Missing or ambiguous architecture target for {area} in {name}")
        yield path, entries


def compile_architecture(context, buildings, geography):
    """Resolve recipes against stable geographic IDs before the game loads."""
    if not (context.config.get("architecture_file") or context.config.get("architecture_imports")):
        return []
    from .landmark_generic import GENERIC
    from .landmark_ribbon import ribbon_block

    from .city_defaults import LANDMARKS, DECK_RECIPES, FIT_DECK
    recipes = dict(GENERIC, ribbon_block=ribbon_block)
    if LANDMARKS:
        recipes.update(LANDMARKS())
    features = {f["id"]: f for layer in (buildings, geography) for f in layer["features"]}
    _, south, _, north = context.bbox
    metres_lon = metres_per_degree_lon((south + north) / 2)
    result = []
    targets = set()
    osm = None
    catalogs = architecture_catalogs(context.config, context.reference)
    for spec in (entry for _, entries in catalogs for entry in entries):
        target = spec["target"]
        if target in targets or target not in features:
            raise ValueError(f"Expected exactly one mapped object for landmark target {target}.")
        targets.add(target)
        feature = features[target]
        footprint = shape(feature["geometry"])
        point_model = footprint.geom_type == "Point" and feature["properties"].get("kind") == "memorial"
        if not point_model and footprint.geom_type != "Polygon":
            raise ValueError(f"Expected one polygon for landmark {target}.")
        lon, lat = footprint.centroid.coords[0]

        def local(coords):
            return [[(x - lon) * metres_lon, (lat - y) * METRES_PER_DEGREE_LAT] for x, y in coords]

        ring = local(footprint.coords if point_model else footprint.exterior.coords)
        x, z = zip(*ring)
        frame = dict(
            ring=ring,
            width=max(x) - min(x),
            depth=max(z) - min(z),
            id=target,
            height=feature["properties"].get("height_m", 0),
            floors=feature["properties"].get("floors"),
        )
        frame["courtyards"] = [] if point_model else [local(hole.coords) for hole in footprint.interiors]
        if not point_model and footprint.interiors:
            frame["interior_rings"] = [local(hole.coords) for hole in footprint.interiors]
        frame["anchors"] = {name: local([coords])[0] for name, coords in spec.get("anchors", {}).items()}
        if "params" in spec:
            frame["params"] = spec["params"]
        if spec.get("mapped_paths"):
            frame["mapped_paths"] = {}
            for name, feature_id in spec["mapped_paths"].items():
                path = features.get(feature_id)
                if (
                    not path
                    or path["geometry"]["type"] != "LineString"
                    or path["properties"].get("kind") != "path"
                    or not footprint.buffer(0.00008).covers(shape(path["geometry"]))
                ):
                    raise ValueError(f"Mapped building access path does not match {target}: {feature_id}")
                path["properties"]["architecture_target"] = target
                frame["mapped_paths"][name] = local(path["geometry"]["coordinates"])
        if deck_axis := feature["properties"].get("deck_axis"):
            frame["line"] = local(deck_axis)
            frame["deck_lift_m"] = feature["properties"].get("deck_lift_m", 0)
            frame["carriageway_width_m"] = feature["properties"]["carriageway_width_m"]
        if spec["recipe"] in DECK_RECIPES:
            def geographic(point):
                return [lon + point[0] / metres_lon, lat - point[1] / METRES_PER_DEGREE_LAT]

            FIT_DECK(frame, feature, geography["features"], local, geographic)
        frame["part_rings"], frame["part_attributes"] = {}, {}
        for name, way_id in spec.get("osm_building_parts", {}).items():
            if osm is None:
                osm = area_document(context)
            nodes, ways, _ = osm
            way = ways.get(str(way_id))
            if way is None or _tags(way).get("building:part", "no") == "no":
                raise ValueError(f"Missing OSM building part {way_id} for {target}.")
            coords = _coordinates(way, nodes)
            if len(coords) < 4 or coords[0] != coords[-1]:
                raise ValueError(f"Expected a closed ring for OSM building part {way_id}.")
            part = Polygon(coords)
            overlap = spec.get("osm_part_minimum_overlap", 0.9)
            if (
                not 0.8 <= overlap <= 1
                or not part.is_valid
                or part.area == 0
                or part.intersection(footprint).area < overlap * part.area
            ):
                raise ValueError(f"OSM building part {way_id} does not match {target}.")
            frame["part_rings"][name] = local(coords)
            frame["part_attributes"][name] = _tags(way)
        centerline = spec.get("centerline")
        if centerline:
            line = features.get(centerline)
            if not line or line["geometry"]["type"] != "LineString":
                raise ValueError(f"Missing deck alignment for {target}.")
            frame["line"] = local(line["geometry"]["coordinates"])
        if access := spec.get("roof_access"):
            for ramp in [access, *access.get("other_ramps", [])]:
                drive = features.get(ramp["feature"])
                if not drive or drive["geometry"]["type"] != "LineString":
                    raise ValueError(f"Missing roof access line for {target}.")
                descending = ramp.get("descending", False)
                endpoint = drive["geometry"]["coordinates"][0 if descending else -1]
                if footprint.distance(Point(endpoint)) > 0.00001:
                    raise ValueError(f"Roof access does not meet {target}.")
                attrs = dict(target=target, origin=[lon, lat], height_m=access["height_m"])
                drive["properties"]["roof_access"] = dict(attrs, descending=True) if descending else attrs
            frame["roof_aisles"] = []
            for aisle_id in access.get("aisles", []):
                aisle = features.get(aisle_id)
                if (
                    not aisle
                    or aisle["geometry"]["type"] != "LineString"
                    or not footprint.buffer(1e-7).covers(shape(aisle["geometry"]))
                ):
                    raise ValueError(f"Roof parking aisle outside {target}: {aisle_id}")
                aisle["properties"]["roof_access"] = dict(attrs, level=True)
                frame["roof_aisles"].append(local(aisle["geometry"]["coordinates"]))
        if spec["recipe"] not in recipes:
            raise ValueError(f"Unknown recipe {spec['recipe']!r} for {target}. Choose from {sorted(recipes)}")

        def compile_model():
            model = Model()
            recipes[spec["recipe"]](model, frame)
            if not model.parts:
                raise ValueError(f"Empty landmark model for {target}.")
            return model.parts

        if root := getattr(context, "build_cache", None):
            from .build_cache import recipe

            parts = recipe(root, spec, feature, frame, compile_model)
        else:
            parts = compile_model()
        result.append(
            dict(
                target=target,
                origin=[round(lon, 10), round(lat, 10)],
                name=spec.get("name") or feature["properties"].get("name"),
                parts=parts,
                evidence=spec["evidence"],
                sources=spec["sources"],
            )
        )
        if anchor := spec.get("ground_anchor"):
            result[-1]["ground_anchor"] = dict(
                location=anchor["location"], offset_m=_number(anchor["offset_m"])
            )
    return result
