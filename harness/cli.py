# SPDX-License-Identifier: GPL-3.0-or-later
"""Plan research, build offline districts and package scenes for a viewer."""

import argparse
import fcntl
import json
import os
import sys
from datetime import date
from pathlib import Path
from xml.etree.ElementTree import ParseError
from zipfile import BadZipFile

from . import build_cache, experience, research, scene_tiles, stages
from .area_pipeline import AREA, scene_of
from .bundle_io import store
from .context import (
    DEFAULT_CACHE,
    ROOT,
    BuildContext,
    area,
    digest,
    recording_profile_reads,
    unread_profile_keys,
    write_json,
)
from .geography_osm import OSM_SOURCE
from .package import package
from .validation import validate_scene, verify, verify_manifest

OUTPUT = ROOT / "generated"


def load_area(name):
    config = area(name)
    if not config.get("osm_file"):
        raise ValueError("An area needs an osm_file relative to its configuration")
    source = config.get("source", {})
    if source.get("status") not in {"Observed", "Synthetic"} or not all(
        source.get(k) for k in ("name", "url", "license", "date")
    ):
        raise ValueError("Specify source name, url, license, date and status (Observed or Synthetic)")
    date.fromisoformat(source["date"])
    if source["status"] == "Observed" and source["license"] != OSM_SOURCE["license"]:
        raise ValueError("For OpenStreetMap input use ODbL 1.0")
    return config


def export(path, out, city=None):
    if path.parent.resolve() == out.resolve():
        raise ValueError("Choose a separate output directory for tiles")
    data = json.loads(path.read_text())
    if data["version"] == 1:
        if path.name == "scene.json":
            verify(path.parent)
        else:
            validate_scene(data)
    manifest = scene_tiles.export_path(path, out, city)
    verify(out, data if data["version"] == 1 else None)
    print(scene_tiles.summary(manifest, out))
    print(f"Verified {out / 'scene.json'}")


def build(args):
    with recording_profile_reads() as reads:
        config, rows = _build(args)
    # Only a --tiles build runs every builder (the tile export reads keys such as tile_size_m and stories_file),
    # so a shorter build would report keys that are in use. Other commands (export, refine, facts, package)
    # read their own keys; the message says what the build did not read rather than what has no effect.
    if not args.tiles:
        return
    # Stages restored from the cache did not run, so add the keys each stage recorded when it last did.
    for row in rows:
        reads.update(row.get("dependencies", {}).get("config", {}))
    for key, close in unread_profile_keys(config, reads):
        hint = f" Did you mean {close!r}?" if close else ""
        print(f"Warning: build --tiles did not read the profile key {key!r}.{hint}", file=sys.stderr)


def _build(args):
    config = load_area(args.config)
    directory = args.output / config["id"]
    directory.mkdir(exist_ok=True, parents=True)
    # A second build of the same output must not prune tiles the first is still publishing.
    lock = os.open(directory, os.O_RDONLY)
    try:
        fcntl.flock(lock, fcntl.LOCK_EX)
        return _build_locked(args, config, directory)
    finally:
        os.close(lock)


def _build_locked(args, config, directory):
    if args.tiles:
        scene_tiles.city_frame(args.config)
    context = BuildContext(config, args.cache, offline=True)
    stage_cache = root = None
    if not args.no_stage_cache:
        stage_cache = stages.StageStore(stages.default_root(context.cache))
        scope = build_cache.fingerprint(
            [build_cache.source_key(), config["_directory"], list(map(str, context.roots))]
        )
        root = stage_cache.root / ".build" / config["id"] / scope
        context.build_cache = root
    state = {}
    rows = AREA.run(context, state, args, store=stage_cache)
    scene, lanes = scene_of(state, config)
    if config.get("road_traffic_file"):
        from .road_traffic import compile_traffic

        if not config.get("clock"):
            raise ValueError("Road traffic needs a clock date and time zone")
        scene["roadTraffic"] = compile_traffic(context)
    from .layers import finish

    finish(context, scene, args)
    if service_file := config.get("water_service_file"):
        from .hydrography import add_water_service

        profile_path = context.reference(service_file)
        add_water_service(scene, json.loads(profile_path.read_text()), folder=profile_path.parent)
    scene["experience"] = experience.derive(scene, config.get("experience"))
    experience.validate(scene["experience"], scene)
    if config.get("intro_file") or config.get("credits_file"):
        from .presentation import compile_presentation

        scene["presentation"] = compile_presentation(context, scene)
    # The canonical writer rejects non-finite numbers when encoding the scene.
    validate_scene(scene, check_json=False)
    if lanes:
        reference = store(directory, "traffic-network", lanes)
        scene["trafficNetwork"] = dict(
            **reference, version=1, stats=lanes["stats"], coverage=lanes["coverage"]
        )
    if feed := config.get("transit"):
        from .live_transit import service

        archive = context.reference(feed["file"])
        schedule = service(archive, digest(archive), feed["date"], feed["url"], feed["terms"])
        scene["liveTransit"] = dict(**store(directory, "transit", schedule), version=1, date=schedule["date"])
        if model_file := config.get("live_transit_fleet"):
            from .live_transit import service_models
            from .vehicle_fleet import resolve_liveries

            fleet = json.loads(context.reference(model_file).read_text())
            resolve_liveries(fleet)
            scene["liveTransit"]["models"] = service_models(fleet, schedule)
    path = directory / "scene.json"
    inputs = {
        "area": digest(
            Path(args.config)
            if Path(args.config).is_file()
            else (
                ROOT / "examples" / args.config / "area.json"
                if (ROOT / "examples" / args.config / "area.json").is_file()
                else ROOT / "configs" / f"{args.config}.json"
            )
        )
    }
    for name in config.get("architecture_imports", {}):
        inputs["architecture:" + name] = digest(context.reference(name))
    if profile := config.get("road_traffic_file"):
        fleet = json.loads(context.reference(profile).read_text())["fleet"]
        inputs["fleet"] = digest(context.reference(profile).parent / fleet)
    if feed:
        scene["sources"].append(dict(name="GTFS", url=feed["url"], license=feed["terms"], date=feed["date"]))
        inputs["transit"] = schedule["source"]["sha256"]
        if config.get("live_transit_fleet"):
            inputs["transit_fleet"] = digest(context.reference(config["live_transit_fleet"]))
    # Bookkeeping, not a read: hash every *_file the profile names without marking the whole profile read.
    for label, name in dict.items(config):
        if label.endswith("_file") and isinstance(name, str):
            inputs[label] = digest(context.reference(name))
    scene_hash, shared = build_cache.write_scene(path, scene)
    write_json(
        directory / "sources.json",
        dict(
            area=config["id"],
            crs="EPSG:4326",
            bbox=config["bbox"],
            sources=scene["sources"],
            inputs=inputs,
            scene_sha256=scene_hash,
        ),
    )
    hits = stages.write_manifest(directory / "stages.json", AREA, config["id"], rows, stage_cache)
    if stage_cache:
        stage_cache.record_run(config["id"])
    verify_manifest(directory, scene, validated=True)
    print(
        f"{scene['title']}  |  {len(scene['buildings']['features'])} buildings  |  "
        f"{len(scene['geography']['features'])} geographic features  |  "
        f"{len(scene['vegetation']['features'])} trees"
    )
    print(f"{hits}/{len(rows)} stages cached  |  SHA-256 {scene_hash}")
    print(path)
    if args.tiles:
        bundle = directory.with_name(directory.name + "-tiles")
        # Normalize tuples and mapping keys exactly as a standalone export does.
        primary = json.loads(path.read_bytes())
        with build_cache.TileWriter(bundle, root, shared) as writer:
            manifest = scene_tiles.export_path(path, bundle, args.config, primary=primary, writer=writer)
            if config.get("facts") or config.get("stories_file"):
                from .district_facts import compile_facts

                compile_facts(bundle, scene, config, cache=root)
            verify_manifest(
                bundle,
                json.loads((bundle / "scene.json").read_bytes()),
                primary,
                validated=True,
                receipts=writer,
            )
        print(scene_tiles.summary(manifest, bundle))
        print(f"Verified {bundle / 'scene.json'}")
    if args.preview:
        preview(path)
    return config, rows


def preview(path):
    from .preview import draw

    scene = json.loads(path.read_text())
    validate_scene(scene)
    output = path.with_name("preview.svg")
    output.write_text(draw(scene), encoding="utf-8")
    print(f"Open {output}")


def main():
    parser = argparse.ArgumentParser(prog="./city", description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    if len(sys.argv) > 1 and sys.argv[1] == "municipal":
        from . import municipal

        return municipal.main(sys.argv[2:])
    commands.add_parser("municipal", help="Advanced city pipelines. Use ./city municipal --help.")
    survey = commands.add_parser(
        "survey", help="Inventory a district or municipal extract and rank candidates."
    )
    survey.add_argument("config", help="Area profile or sample name")
    survey.add_argument("--out", type=Path, help="New study directory")
    survey.add_argument("--map", type=Path, help="Optional regional PBF or XML for discovery")
    survey.add_argument("--boundary", type=Path, help="Optional municipal GeoJSON in EPSG:4326")
    research.register(commands)
    from . import presentation, tracker

    presentation.register(commands)
    tracker.register(commands)
    lidar = commands.add_parser("lidar", help="Prepare a district profile from classified LAS or LAZ.")
    lidar.add_argument("config")
    lidar.add_argument("--out", type=Path, required=True)
    lidar.add_argument("--cache", type=Path, default=os.environ.get("CITY_CACHE", DEFAULT_CACHE))
    play = commands.add_parser("play", help="Build and serve the 3D game on localhost.")
    play.add_argument("config", nargs="?", default="harbor")
    play.add_argument("--port", type=int, default=8000)
    builder = commands.add_parser("build", help="Compile a district from a local XML extract.")
    builder.add_argument("config", help="Example name or path to an area JSON file.")
    builder.add_argument("--tiles", action="store_true", help="Write and verify a version 3 bundle too.")
    builder.add_argument("--preview", action="store_true", help="Write an illustrated SVG map.")
    builder.add_argument("--output", type=Path, default=OUTPUT)
    builder.add_argument("--cache", type=Path, default=os.environ.get("CITY_CACHE", DEFAULT_CACHE))
    builder.add_argument(
        "--no-stage-cache", action="store_true", help="Recompute all stages, models, tiles and facts."
    )
    builder.add_argument("--offline", action="store_true", help="Local inputs only (the default).")
    commands.add_parser("stages", help="List stages, versions and their dependencies.")
    from . import fabric_review

    fabric_review.add_command(commands)
    for command, help_text in [
        ("export-tiles", "Tile a version 1 scene and verify the feature round trip."),
        ("water", "Report open and buried water features in a built district or tiled scene."),
        ("verify", "Check a scene or bundle and its file hashes."),
        ("preview", "Draw a static SVG map of a version 1 scene."),
        ("package", "Stage a local preview site and a verified version 3 bundle for a viewer."),
    ]:
        sub = commands.add_parser(command, help=help_text)
        sub.add_argument("scene", help="Built area name, folder or scene.json path.")
        if command in {"export-tiles", "package"}:
            sub.add_argument("--out", type=Path, required=True)
        if command == "package":
            sub.add_argument("--engine", action="store_true", help="Bundle the 3D engine and map.html.")
            sub.add_argument("--facts", type=Path, help="Use a checked municipal facts or cards folder.")
        if command == "export-tiles":
            sub.add_argument("--city", help="Optional area configuration for tile size and shared origin.")
        if command == "water":
            for role in ("surface", "channel"):
                sub.add_argument(f"--expect-{role}", action="append", default=[], metavar="TYPE",
                                 help=f"Require a non-buried {role} of this type. Repeat for more types.")
        if command == "verify":
            sub.add_argument("--against", help="Compare tiles with the original version 1 scene.")
    from . import quality

    quality.register(commands)
    from . import visible_city

    visible_city.register(commands.add_parser("refine", help="Apply reviewed changes to a joined atlas and its tiles."))
    args = parser.parse_args()
    try:
        if args.command == "refine":
            visible_city.assemble(args.profile, args.base, args.output, args.passes)
            return
        if args.command == "qa":
            parser.exit(quality.command(args))
        if args.command == "fabric-review":
            parser.exit(fabric_review.command(args))
        if args.command in {"intro", "credits"}:
            presentation.create(args)
        elif args.command == "track":
            tracker.command(args)
        elif args.command == "lidar":
            from .geography_lidar import prepare

            prepare(load_area(args.config), args.out, args.cache)
        elif args.command == "survey":
            from .survey import run

            config = area(args.config)
            run(config, args.out or OUTPUT / (config["id"] + "-survey"), args.map, args.boundary)
        elif args.command == "research":
            if args.action == "start":
                research.start(args)
            elif args.action == "query":
                print(research.map_query(args.bbox, water=args.water))
            else:
                research.review(args.folder, load_area(args.area) if args.area else None)
        elif args.command == "play":
            from .engine import play as run_game

            run_game(args.config, args.port)
        elif args.command == "build":
            build(args)
        elif args.command == "stages":
            for stage in AREA.stages:
                print(
                    f"{stage.name:16} v{stage.version}  reads {', '.join(stage.reads) or '-'}  "
                    f"writes {', '.join(stage.writes)}"
                )
        else:
            path = scene_tiles.resolve_scene(args.scene)
            if args.command == "water":
                from .hydrography import check_water

                scene = json.loads(path.read_text())
                if scene.get("version") not in (1, 3) or "bbox" not in scene:
                    raise ValueError("Expected a district or tiled scene")
                checks = [dict(role=role, type=kind)
                          for role in ("surface", "channel")
                          for kind in getattr(args, "expect_" + role)]
                layer = scene.get("hydrography", {"features": []})
                print(json.dumps(check_water(layer, checks), indent=2))
            elif args.command == "export-tiles":
                export(path, args.out, args.city)
            elif args.command == "package":
                package(path, args.out, engine=args.engine, facts=args.facts)
            elif args.command == "preview":
                preview(path)
            else:
                other = (
                    json.loads(scene_tiles.resolve_scene(args.against).read_text()) if args.against else None
                )
                verify(path.parent, other)
                print(f"Verified {path}")
    except (OSError, ImportError, ValueError, KeyError, ParseError, TypeError, BadZipFile) as error:
        parser.exit(1, f"city: {error}\n")


if __name__ == "__main__":
    sys.exit(main())
