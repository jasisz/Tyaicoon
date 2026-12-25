# SPDX-License-Identifier: GPL-3.0-or-later
"""Build a version 1 scene from local inputs, with independently cached stages."""

import json
import math

from .scene_output import scene_of as scene_of
from .stages import ALL, Pipeline

AREA = Pipeline("area")
stage = AREA.stage


@stage("terrain", version=2, writes=("terrain", "terrain_detail_normal", "terrain_detail_height"))
def terrain(context, slots, args):
    """North-to-south rows. Heights are metres relative to the named datum."""
    path = context.config.get("terrain_file")
    if path:
        grid = json.loads(context.reference(path).read_text())
        if grid.get("bbox") != list(context.bbox):
            raise ValueError("Terrain bbox must match the area")
        if not grid.get("source") or not grid.get("datum"):
            raise ValueError("Provide the terrain source and vertical datum")
        if any(type(grid[k]) is not int or grid[k] < 2 for k in ("rows", "columns")):
            raise ValueError("Terrain needs at least two rows and columns")
        z = grid["elevations"]
        if len(z) != grid["rows"] * grid["columns"] or any(
            type(n) not in (int, float) or not math.isfinite(n) for n in z
        ):
            raise ValueError("Expected one finite elevation per terrain sample")
    else:
        z = float(context.config.get("elevation_m", 0))
        if not math.isfinite(z):
            raise ValueError("Expected a finite elevation_m")
        grid = dict(
            bbox=list(context.bbox),
            columns=2,
            rows=2,
            elevations=[z] * 4,
            source="Synthetic flat ground",
            datum="Local metres",
        )
    if bool(grid.get("detail_normal")) != bool(grid.get("detail_height")):
        raise ValueError("Terrain detail needs paired normal and height patches")
    for key in ("detail_normal", "detail_height"):
        if key in grid:
            slots["terrain_" + key] = grid.pop(key)
    slots["terrain"] = grid


@stage("geography", version=2, writes=("geography", "_geo_metrics"))
def geography(context, slots, args):
    from .geography_layers import apply_overlays, apply_services
    from .geography_osm import build_vectors
    from .layers import signal_supports, trolley_wires

    slots["geography"], slots["_geo_metrics"] = build_vectors(context)
    if context.config.get("paving_file") or context.config.get("geographic_overlays_file"):
        from .buildings import projection

        apply_overlays(context, slots["geography"], slots["_geo_metrics"], projection(context.bbox)[0])
    apply_services(context, slots["geography"], slots["_geo_metrics"])
    trolley_wires(context, slots, args)
    signal_supports(context, slots, args)


@stage(
    "buildings",
    version=2,
    writes=("buildings", "_building_metrics"),
    attributes={"height_m": ("Per building", "height_status, height_method and height_source")},
)
def buildings(context, slots, args):
    from .building_activity import mapped_use
    from .osm_footprints import build_osm_footprints

    collection, metrics = build_osm_footprints(context)
    for feature in collection["features"]:
        props = feature["properties"]
        tags = props["_activity_tags"]
        if not context.config.get("activity"):
            props.pop("_activity_tags")
        props["sourceTimestamp"] = props.pop("_activity_date")
        props["use"] = mapped_use(tags.get("building:use") or props["building_type"])
    slots["buildings"], slots["_building_metrics"] = collection, metrics


@stage(
    "surfaces",
    version=2,
    reads=("terrain", "geography", "_geo_metrics", "buildings"),
    writes=("terrain", "geography", "_geo_metrics"),
)
def surfaces(context, slots, args):
    features = slots["geography"]["features"]
    if context.config.get("terrain_crossings"):
        from .terrain_crossings import correct

        grid, report = correct(slots["terrain"], features + slots["buildings"]["features"], enabled=True)
        slots["terrain"] = grid
        slots["_geo_metrics"]["terrainCrossings"] = report
    if context.config.get("graded_sports_surfaces"):
        from .sports_terrain import grade_sports_surfaces

        grade_sports_surfaces(context, slots["geography"], slots["terrain"])
    from .layers import transit_sweep

    transit_sweep(context, slots, args)


@stage("water", version=1, reads=("terrain", "geography"), writes=("geography", "hydrography"))
def water_stage(context, slots, args):
    from .hydrography import check_water, surface_levels, water_layer

    features = slots["geography"]["features"]
    water = water_layer(features)
    check_water(water, context.config.get("water_checks", []))
    if water["features"]:
        surface_levels(water, slots["terrain"])
        for f in features:
            if f["properties"]["kind"] == "water":
                f["properties"]["hydroSurface"] = True
        slots["hydrography"] = water


@stage("land-cover", version=1, reads=("geography", "buildings"), writes=("land_cover", "_cover_metrics"))
def land_cover(context, slots, args):
    from .geography_layers import add_parcels
    from .land_cover import build_land_cover

    slots["land_cover"], slots["_cover_metrics"] = build_land_cover(
        context, slots["buildings"], slots["geography"]
    )
    add_parcels(context, slots["land_cover"])


@stage("vegetation", version=2, reads=("geography", "buildings", "land_cover"),
       writes=("geography", "vegetation", "_tree_review"))
def vegetation(context, slots, args):
    from .vegetation import review_trees, trees

    features = slots["geography"]["features"]
    rendered, slots["_tree_review"] = review_trees(
        context.config, list(trees(features)), slots["geography"], slots["buildings"], slots["land_cover"])
    slots["vegetation"] = dict(type="FeatureCollection", features=rendered)
    slots["geography"]["features"] = [f for f in features if f["properties"]["kind"] != "tree"]


@stage(
    "assemble",
    version=2,
    reads=("_geo_metrics", "_building_metrics", "_cover_metrics", "vegetation", "_tree_review"),
    writes=("version", "title", "bbox", "metrics", "sources", "landmarks", "clock"),
)
def assemble(context, slots, args):
    cfg = context.config
    slots["version"] = 1
    slots["title"] = cfg["title"]
    slots["bbox"] = list(context.bbox)
    slots["landmarks"] = cfg.get("landmarks", [])
    metrics = dict(slots["_building_metrics"])
    slots["sources"] = [cfg["source"], *metrics.pop("sources")[1:],
                        *slots["_geo_metrics"].get("sources", []), *cfg.get("sources", [])]
    slots["metrics"] = dict(
        buildings=metrics,
        geography=slots["_geo_metrics"],
        land_cover=slots["_cover_metrics"],
        vegetation=dict(count=len(slots["vegetation"]["features"]), **slots["_tree_review"]),
    )
    if clock := cfg.get("clock"):
        from datetime import date
        from zoneinfo import ZoneInfo

        date.fromisoformat(clock["date"])
        ZoneInfo(clock["timeZone"])
        w, s, e, n = context.bbox
        slots["clock"] = dict(latitude=(s + n) / 2, longitude=(w + e) / 2) | clock


@stage("airfield-lights", version=3, reads=("metrics", "buildings", "geography"), writes=("metrics", "airfield_lights"))
def airfield_lights(context, slots, args):
    from .layers import airfield_lights as attach
    attach(context, slots, args)


@stage("airfield-objects", version=1, reads=("metrics", "buildings", "geography"), writes=("metrics", "airfield_objects"))
def airfield_objects(context, slots, args):
    from .layers import airfield_objects as attach
    attach(context, slots, args)


@stage("airfield-network", version=1, reads=("metrics",), writes=("metrics", "airfield_network"))
def airfield_network(context, slots, args):
    from .layers import airfield_network as attach
    attach(context, slots, args)


@stage("architecture", version=3, reads=(ALL,), writes=(ALL,))
def architecture(context, slots, args):
    from .education import compile_education
    from .fountains import compile_fountains
    from .layers import architecture as compile_models
    from .layers import fabric, fabric_reference_check

    scene = slots.scene()
    models = compile_models(context, scene, args, signs_first=True)
    fabric(context, scene, args)
    compile_education(context, scene, models)
    compile_fountains(context, scene)
    if context.config.get("rail_station_file"):
        from .rail_station import compile_rail_station

        compile_rail_station(context, scene)
    fabric_reference_check(context, scene, args)
    slots.absorb(scene)


@stage("front-doors", version=2, reads=("bbox", "buildings", "geography", "terrain"), writes=("buildings",),
       attributes={"fabric.door": ("Derived", "a wall that faces the nearest road, where the longest wall does not"),
                   "fabric.steps": ("Synthetic", "steps at a door whose floor is higher than the ground before it")})
def front_doors(context, slots, args):
    from .front_doors import set_steps, turn_doors

    print(f"Front doors: {turn_doors(slots)} turned to a road, steps {dict(sorted(set_steps(slots).items()))}")


@stage("traffic", version=2, reads=("geography",), writes=("_lanes",))
def traffic(context, slots, args):
    if context.config.get("traffic", False):
        from .traffic_network import area_network

        slots["_lanes"] = area_network(context, slots["geography"]["features"])


@stage("parking", version=1, writes=("_parking",))
def parking(context, slots, args):
    if context.config.get("access_sites", False):
        from .parking import area_parking

        slots["_parking"] = area_parking(context)


@stage("access-sites", version=2, reads=("geography", "buildings", "_lanes", "_parking"), writes=("_lanes",))
def access_sites(context, slots, args):
    if context.config.get("access_sites", False):
        from .access_sites import area_sites

        if "_lanes" not in slots:
            raise ValueError("access_sites needs traffic: true, which builds the lane network")
        slots["_lanes"] = area_sites(
            context, slots["geography"], slots["buildings"], slots["_lanes"], slots["_parking"]
        )
