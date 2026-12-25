# SPDX-License-Identifier: GPL-3.0-or-later
"""Detailed district stages for a host with municipal source adapters.

The host binds a district_sources() factory in city_defaults. The public file-based
pipeline shares layer builders and validation while keeping its own input contract.
"""

from pathlib import Path

from .stages import ALL, Pipeline

AREA = Pipeline("area")
stage = AREA.stage

# The slots stages hand to each other (besides the scene keys).
INTERMEDIATES = (
    "_surface",
    "_geo_metrics",
    "_building_metrics",
    "_hydro",
    "_water_refs",
    "_cover_metrics",
    "_vegetation_metrics",
    "_vegetation_sources",
    "_assembled_urls",
)
COVER_FALLBACK_FIELDS = (
    "required_cover_ids",
    "cover_fallback_eligible_ids",
    "cover_preflight",
    "missing_cover_relations",
    "cover_fallback_relations",
    "used_cover_fallback",
    "cover_fallback_record",
    "cover_fallback_source",
)


@stage("cover-fallback", version=1, context_fields=COVER_FALLBACK_FIELDS)
def cover_fallback(context, s, args):
    if args.offline:
        from .refresh_land_cover import prepare_context_fallback

        prepare_context_fallback(
            context, getattr(args, "cover_fallback", None), getattr(args, "cover_missing", None)
        )


@stage("surface", version=1, writes=("_surface",))
def surface(context, s, args):
    from .city_defaults import district_sources

    providers = district_sources()
    s["_surface"] = providers.surface(context)


@stage(
    "geography",
    version=1,
    reads=("_surface",),
    writes=("geography", "terrain", "_geo_metrics"),
    attributes={
        "geography": ("Observed", "OpenStreetMap and municipal layers"),
        "terrain": ("Derived", "LiDAR or Skadi elevation lattice"),
    },
)
def geography(context, s, args):
    from .city_defaults import district_sources

    providers = district_sources()
    s["geography"], s["terrain"], s["_geo_metrics"] = providers.geography(context, s["_surface"])


@stage(
    "buildings",
    version=2,
    reads=("_surface",),
    writes=("buildings", "_building_metrics"),
    attributes={"height_m": ("per feature", "height_status and height_method on each building")},
)
def buildings(context, s, args):
    from .city_defaults import district_sources

    providers = district_sources()
    s["buildings"], s["_building_metrics"] = providers.buildings(context, s["_surface"])


# Trolleybus wires (harness/trolley_wires.py, docs/MUNICIPAL.md): the OSM tag (Observed) and the timetable
# feed's trolleybus shapes (Derived) decide which ways carry wires and in which directions; the continuity check
# reports, per route shape, the share inside the area that runs under wires of its direction. Before
# terrain-crossings, which reads the wire clearance. A city enables it with a `trolley_wires` object.
@stage(
    "trolley-wires",
    version=1,
    reads=("geography", "_geo_metrics"),
    writes=("geography", "_geo_metrics"),
    attributes={"trolleyWire": ("Observed or Derived", "trolleyWireEvidence on each way")},
)
def trolley_wires(context, s, args):
    from .layers import trolley_wires as attach

    attach(context, s, args)


# Swept path of buses and trolleybuses (harness/transit_sweep.py, docs/MUNICIPAL.md): ways and junction turns
# that the matched transit shapes use. Enabled with `transit_sweep.matched_shapes` (a `./city transit-match` output).
@stage(
    "transit-sweep",
    version=1,
    reads=("geography", "buildings", "_geo_metrics"),
    writes=("geography", "_geo_metrics"),
    attributes={
        "width": ("Estimated where swept", "widthStatus 'swept' and widthEvidence on each widened way"),
        "transitTurn": ("Derived", "turn radius and swept width at junctions transit turns through"),
    },
)
def transit_sweep(context, s, args):
    from .layers import transit_sweep as attach

    attach(context, s, args)


# Signal supports (harness/signal_supports.py, docs/MUNICIPAL.md): one support per surveyed pole, with
# the heads mounted on it; derived from the heads where the supports layer has no record.
@stage(
    "signal-supports",
    version=1,
    reads=("geography", "_geo_metrics"),
    writes=("geography", "_geo_metrics"),
    attributes={"signalSupport": ("Observed or Derived", "evidence and position on each support")},
)
def signal_supports(context, s, args):
    from .layers import signal_supports as attach

    attach(context, s, args)


# Ground under bridges (cli/bridges-tunnels, harness/terrain_crossings.py, derived): lowers crossed ways to their
# clearance. Off by default: it digs where lidar shows flat ground and a raised real deck,
# and steepens ways at interchanges. A city or area enables it with `"terrain_crossings": true`; the environment
# switch CITY_TERRAIN_CROSSINGS=0 can only turn it off and is not a recorded stage dependency.
@stage(
    "terrain-crossings",
    version=1,
    reads=("terrain", "geography", "buildings", "_geo_metrics"),
    writes=("terrain", "_geo_metrics"),
)
def terrain_crossings(context, s, args):
    import os

    from .terrain_crossings import correct as correct_crossings

    terrain, crossings = correct_crossings(
        s["terrain"],
        s["geography"]["features"] + s["buildings"]["features"],
        enabled=context.config.get("terrain_crossings", False)
        and os.environ.get("CITY_TERRAIN_CROSSINGS") != "0",
    )
    s["terrain"] = terrain
    s["_geo_metrics"]["terrainCrossings"] = crossings


@stage("sports", version=1, reads=("geography", "terrain"), writes=("geography", "terrain"))
def sports(context, s, args):
    from .sports_terrain import grade_sports_surfaces

    grade_sports_surfaces(context, s["geography"], s["terrain"])


@stage(
    "hydrography",
    version=1,
    reads=("geography", "terrain"),
    writes=("_hydro", "_water_refs", "geography", "terrain"),
)
def hydrography(context, s, args):
    from shapely.geometry import box

    from .hydrography import join_surface, surface_levels, water_layer

    geography = s["geography"]
    hydro = water_layer(geography["features"])
    water_refs = []
    if hydro["features"]:
        from .city_defaults import ENRICH_WATER as enrich

        if context.config.get("water_file") and enrich:
            water_refs = enrich(context, hydro, box(*context.bbox))
        surface_levels(hydro, s["terrain"])
        if water_model := context.config.get("atlas_join", {}).get("water_surface"):
            hydro = join_surface(hydro, water_model)
        for f in geography["features"]:
            if f["properties"]["kind"] == "water":
                f["properties"]["hydroSurface"] = True
    s["_hydro"], s["_water_refs"] = hydro, water_refs


@stage(
    "land-cover",
    version=2,
    reads=("buildings", "geography"),
    writes=("land_cover", "_cover_metrics"),
    context_fields=(
        "used_cover_fallback",
        "required_cover_ids",
        "cover_fallback_eligible_ids",
        "missing_cover_relations",
        "cover_preflight",
    ),
)
def land_cover(context, s, args):
    from .land_cover import build_land_cover

    cover, s["_cover_metrics"] = build_land_cover(context, s["buildings"], s["geography"])
    if getattr(context, "used_cover_fallback", set()):
        record = context.cover_fallback_record
        context.records[record["key"]] = record
    from .geography_layers import add_parcels

    add_parcels(context, cover)
    s["land_cover"] = cover


@stage(
    "vegetation",
    version=2,
    reads=("geography", "buildings", "land_cover"),
    writes=("vegetation", "_vegetation_metrics", "_vegetation_sources"),
)
def vegetation(context, s, args):
    from .city_defaults import district_sources

    providers = district_sources()
    s["vegetation"], s["_vegetation_metrics"], s["_vegetation_sources"] = providers.build_vegetation(
        context, s["geography"], s["buildings"], s["land_cover"]
    )


@stage(
    "assemble",
    version=1,
    reads=(
        "_building_metrics",
        "_geo_metrics",
        "_vegetation_sources",
        "_water_refs",
        "_cover_metrics",
        "_vegetation_metrics",
        "terrain",
    ),
    writes=(
        "version",
        "title",
        "bbox",
        "sources",
        "metrics",
        "landmarks",
        "terrain",
        "terrain_detail_normal",
        "terrain_detail_height",
        "_assembled_urls",
        "_building_metrics",
        "_geo_metrics",
        "_vegetation_sources",
        "_water_refs",
        "_cover_metrics",
        "_vegetation_metrics",
    ),
)
def assemble(context, s, args):
    from .city_defaults import district_sources

    providers = district_sources()
    config = context.config
    metrics, geo_metrics = s.pop("_building_metrics"), s.pop("_geo_metrics")
    references = (
        metrics.pop("sources")
        + geo_metrics.pop("sources")
        + s.pop("_vegetation_sources")
        + s.pop("_water_refs")
    )
    from .terrain_texture import sources_for_bounds

    references.extend(sources_for_bounds(context.bbox))
    if credit := providers.cover_credit(config):
        references.append(credit)
    sources = {entry["url"]: entry for entry in references}
    s["version"], s["title"], s["bbox"] = 1, config["title"], config["bbox"]
    s["sources"] = list(sources.values())
    s["metrics"] = {
        "buildings": metrics,
        "geography": geo_metrics,
        "land_cover": s.pop("_cover_metrics"),
        "vegetation": s.pop("_vegetation_metrics"),
    }
    s["landmarks"] = config.get("landmarks", [])
    s["_assembled_urls"] = list(sources)
    terrain = s["terrain"]
    if detail_normal := terrain.pop("detail_normal", None):
        s["terrain_detail_normal"] = detail_normal
    if detail_height := terrain.pop("detail_height", None):
        s["terrain_detail_height"] = detail_height


@stage("fountains", version=1, reads=(ALL,), writes=(ALL,))
def fountains(context, s, args):
    catalog = getattr(args, "fountain_catalog", None)
    if context.config.get("fountains_file") or catalog:
        from .fountains import compile_fountains

        scene = s.scene()
        compile_fountains(context, scene, catalog)
        s.absorb(scene)


@stage(
    "water-scene",
    version=1,
    reads=("_hydro", "metrics"),
    writes=("_hydro", "hydrography", "water_views", "metrics"),
)
def water_scene(context, s, args):
    from .hydrography import coverage

    hydro = s.pop("_hydro")
    if hydro["features"]:
        s["hydrography"] = hydro
        if context.config.get("water_views"):
            s["water_views"] = context.config["water_views"]
        s["metrics"]["hydrography"] = coverage(hydro)


@stage(
    "lighting",
    version=1,
    reads=("geography", "hydrography", "buildings", "_assembled_urls", "metrics", "sources"),
    writes=("street_lighting", "clock", "metrics", "sources"),
)
def lighting(context, s, args):
    from .layers import lighting as attach

    attach(context, s, args)


# Spans holding the trolleybus wires: lamp columns reviewed by the lighting stage, facade rosettes where facades
# stand close to both kerbs, otherwise estimated poles; ends on a deck or at a footprint stay unresolved.
@stage(
    "wire-spans",
    version=1,
    reads=("geography", "buildings", "street_lighting", "metrics"),
    writes=("geography", "metrics"),
)
def wire_spans(context, s, args):
    from .layers import wire_spans as attach

    attach(context, s, args)


@stage(
    "advertising",
    version=1,
    reads=("geography", "buildings", "_assembled_urls", "metrics", "sources"),
    writes=("geography", "outdoor_advertising", "metrics", "sources"),
)
def advertising(context, s, args):
    from .layers import advertising as attach

    attach(context, s, args)


# The registered use of a footprint, as `properties.use_hint`, for the stages that choose a facade before the activity
# stage exists (the business-sign wall strips of `architecture`, then `fabric`): a shop under flats must not be drawn
# as a warehouse. The fabric rules read this hint first (docs/MUNICIPAL.md "use" in the Tyaicoon guide), and the `fabric`
# stage records it as `fabric.use` (`{"value", "basis": "supplied"}`), which is what a later refine pass reads back.
# The activity stage then removes the hint, as it always did, and keeps the same register records as
# `registeredPurposes`; its own `activity.use` is not read by the fabric rules.
@stage(
    "registered-use",
    version=1,
    reads=("buildings",),
    writes=("buildings",),
    attributes={"use_hint": ("Derived", "register purpose codes by unique footprint containment")},
)
def registered_use(context, s, args):
    from .city_defaults import district_sources

    providers = district_sources()
    from .activity import activity_config

    mapping = activity_config(context).get("registered_uses")
    if not mapping:
        return
    features = s["buildings"]["features"]
    hints = providers.registered_use_by_feature(context, features, mapping)
    for feature in features:
        if hint := hints.get(feature["id"]):
            feature["properties"]["use_hint"] = dict(
                use=hint["use"], evidence="Derived", source=hint["source"]
            )


# Let the host refresh a generated register file from its cache before the
# architecture and fabric stages compute cache keys from its content.
@stage("register-facts", version=1, cache=False)
def register_facts(context, s, args):
    if name := context.config.get("building_facts_file"):
        from .city_defaults import district_sources

        providers = district_sources()
        providers.prepare_facts(context, name)


# Runway, taxiway and approach lights and the PAPI of an area with an `airfield` block (harness/airfield_lights.py,
# docs/MUNICIPAL.md). Before architecture, as in the engine's pipeline: the buildings are the mapped footprints that
# keep a light out of a roof. The rows go to the tiled scene (scene_tiles.py), the far set to the manifest.
@stage(
    "airfield-lights",
    version=3,
    reads=("metrics", "buildings", "geography"),
    writes=("metrics", "airfield_lights"),
)
def airfield_lights(context, s, args):
    from .layers import airfield_lights as attach

    attach(context, s, args)


@stage(
    "airfield-objects",
    version=2,
    reads=("metrics", "buildings", "geography"),
    writes=("metrics", "airfield_objects"),
)
def airfield_objects(context, slots, args):
    from .layers import airfield_objects as attach

    attach(context, slots, args)


@stage("airfield-network", version=2, reads=("metrics",), writes=("metrics", "airfield_network"))
def airfield_network(context, slots, args):
    from .layers import airfield_network as attach

    attach(context, slots, args)


@stage("architecture", version=3, reads=(ALL,), writes=(ALL,))
def architecture(context, s, args):
    from .layers import architecture as compile_models

    scene = s.scene()
    compile_models(context, scene, args)
    if context.config.get("rail_station_file"):
        from .rail_station import compile_rail_station

        compile_rail_station(context, scene)
    s.absorb(scene)


@stage(
    "fabric",
    version=5,
    reads=("buildings", "architecture", "metrics", "sources"),
    writes=("buildings", "metrics", "sources"),
    attributes={
        "fabric.family": ("per building", "fabric.evidence: the deciding rule's evidence"),
        "fabric.rule": ("Derived", "id of the first matching rule (the city fabric profile, then built-in)"),
        "fabric.roof": ("Derived", "mapped roof:shape, else the rule's or the family default"),
        "fabric.context": ("Synthetic", "illustrative district context zones"),
        "fabric.facts": (
            "per fact",
            "year, floors, wall, finish and renovated state from the register facts file, each with its status",
        ),
        "fabric.basis": ("per building", "finish or structure: what a supplied exterior fact stood on"),
        "fabric.use": (
            "Derived",
            "the registered use the rules read (the registered-use stage's use_hint), recorded for the refine pass",
        ),
    },
)
def fabric(context, s, args):
    from .layers import fabric as attach

    attach(context, s, args)


@stage("education", version=2, reads=(ALL,), writes=(ALL,))
def education(context, s, args):
    from .education import compile_education

    scene = s.scene()
    compile_education(context, scene, scene.get("architecture", []), getattr(args, "education_profile", None))
    s.absorb(scene)


@stage("front-doors", version=2, reads=("bbox", "buildings", "geography", "terrain"), writes=("buildings",),
       attributes={"fabric.door": ("Derived", "a wall that faces the nearest road, where the longest wall does not"),
                   "fabric.steps": ("Synthetic", "steps at a door whose floor is higher than the ground before it")})
def front_doors(context, slots, args):
    from .front_doors import set_steps, turn_doors

    print(f"Front doors: {turn_doors(slots)} turned to a road, steps {dict(sorted(set_steps(slots).items()))}")


@stage(
    "activity",
    version=1,
    reads=("buildings", "sources", "architecture", "metrics", "clock"),
    writes=("buildings", "sources", "architecture", "metrics", "window_profiles", "clock"),
)
def activity(context, s, args):
    from .city_defaults import district_sources

    providers = district_sources()
    providers.compile_activity(context, s)


@stage("fabric-reference", version=2, reads=("buildings", "architecture", "metrics"), writes=("metrics",))
def fabric_reference_check(context, s, args):
    from .layers import fabric_reference_check as attach

    attach(context, s, args)


@stage(
    "views",
    version=1,
    reads=("geography",),
    writes=("street_views", "road_views", "atlas_join", "vehicleFleet"),
)
def views(context, s, args):
    config = context.config
    if config.get("street_views"):
        s["street_views"] = config["street_views"]
    if config.get("road_views"):
        s["road_views"] = config["road_views"]
    if config.get("atlas_join"):
        s["atlas_join"] = config["atlas_join"]
    if config.get("vehicle_fleet_file"):
        from .vehicle_fleet import compile_fleet

        s["vehicleFleet"] = compile_fleet(context, s["geography"])


@stage("validate", version=1, reads=(ALL,))
def validate(context, s, args):
    from .municipal import validate_scene

    validate_scene(s.scene())


# Both write files beside the scene (traffic-network-<hash>.json, transit files), so they always run.
@stage(
    "traffic",
    version=1,
    reads=("geography", "buildings"),
    writes=("roadTraffic", "trafficNetwork"),
    cache=False,
)
def traffic(context, s, args):
    if context.config.get("road_traffic_file"):
        from .road_traffic import compile_traffic
        from .street_atlas import store
        from .traffic_network import area_network

        s["roadTraffic"] = compile_traffic(context)
        network = area_network(context, s["geography"]["features"])
        if context.config.get("access_sites", False):
            from .access_sites import area_sites
            from .parking import area_parking

            network = area_sites(context, s["geography"], s["buildings"], network, area_parking(context))
        reference = store(output_directory(context, args), "traffic-network", network)
        s["trafficNetwork"] = dict(
            **reference, version=1, stats=network["stats"], coverage=network["coverage"]
        )


@stage("transit", version=1, reads=(ALL,), writes=(ALL,), cache=False)
def transit(context, s, args):
    if context.config.get("live_transit_inventory"):
        from .live_transit import write_service
        from .transit_setbacks import derive as derive_setbacks

        directory = output_directory(context, args)
        scene = s.scene()
        # The vehicles follow the matched shapes (docs/MUNICIPAL.md) where the area names its city.
        from .transit_match import match_timetable

        scene["liveTransit"] = match_timetable(context, args, directory, write_service(context, directory))
        if setbacks := derive_setbacks(directory, scene):
            scene["transitSetbacks"] = setbacks
        s.absorb(scene)


@stage("daylight-experience", version=1, reads=(ALL,), writes=(ALL,))
def daylight_experience(context, s, args):
    from .daylight import attach_daylight
    from .experience import derive as derive_experience
    from .experience import validate as validate_experience

    scene = s.scene()
    attach_daylight(context, scene)
    # Home view, camera bounds, zoom range and opening hour for the game (harness/experience.py).
    scene["experience"] = derive_experience(scene, context.config.get("experience"))
    for warning in validate_experience(scene["experience"], scene):
        print(f"experience: {warning}", flush=True)
    s.absorb(scene)


def output_directory(context, args):
    return Path(args.output).resolve() / context.config["id"]


def scene_of(state, config=None):
    if config is not None:
        from .scene_output import scene_of as shared_scene

        return shared_scene(state, config)
    return {k: v for k, v in state.items() if not k.startswith("_")}
