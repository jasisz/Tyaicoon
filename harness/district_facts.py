# SPDX-License-Identifier: GPL-3.0-or-later
"""Build a small offline facts layer using the same protocol as the municipal compiler."""

import json
import re
from collections import defaultdict
from datetime import date
from pathlib import Path
from urllib.parse import urlsplit

from shapely.geometry import shape

from . import build_cache, city_facts
from .context import digest, write_bytes
from .scene_tiles import Frame


def check_files(directory, manifest, *, source_folder=None):
    pointer = manifest["facts"]
    root = source_folder or directory / "facts"
    if pointer["file"] != "facts/manifest.json" or root.is_symlink():
        raise ValueError("Use a local facts/manifest.json beside the tiles")

    def check(ref):
        name = ref["file"]
        if not re.fullmatch(
            r"(manifest|sources|(?:city|routes)-[a-f0-9]+|facts--?\d+--?\d+-[a-f0-9]+)\.json", name
        ):
            raise ValueError("Invalid facts filename")
        path = root / name
        if path.is_symlink() or digest(path) != ref["sha256"]:
            raise ValueError(f"Checksum mismatch: facts/{name}")
        return name

    files = {check(dict(pointer, file="manifest.json"))}
    doc = json.loads((root / "manifest.json").read_text())
    if doc["version"] != city_facts.VERSION or doc["scene"]["sha256"] != city_facts.scene_digest(
        directory / "scene.json"
    ):
        raise ValueError("Facts belong to a different district build")
    for ref in [doc["sources"], doc["city"], doc["routes"], *doc["tiles"].values()]:
        files.add(check(ref))
    return files


def compile_facts(bundle, scene, config, *, cache=None):
    manifest_path = bundle / "scene.json"
    manifest = json.loads(manifest_path.read_text())
    frame = Frame(manifest["origin"], manifest["tile_size_m"])
    source = config["source"]
    stamp = source["date"]
    status = source["status"]
    stories = {}
    if file := config.get("stories_file"):
        stories = json.loads((Path(config["_directory"]) / file).read_text())
    folder = bundle / "facts"
    if folder.is_symlink():
        raise ValueError("Unexpected linked facts directory")
    base = dict(
        service_date=scene.get("clock", {}).get("date", stamp),
        scene=dict(
            origin=manifest["origin"],
            tile_size_m=manifest["tile_size_m"],
            sha256=city_facts.scene_digest(manifest_path),
        ),
    )
    if cache:
        # The scene pointer changes with render tiles. The fact records do not depend on models.
        facts_key = build_cache.fingerprint(
            [
                manifest["origin"],
                manifest["tile_size_m"],
                scene["title"],
                source,
                stories,
                scene["buildings"],
                scene["geography"],
            ]
        )
        previous = build_cache.load(cache / "facts", facts_key)
        if previous and all(
            build_cache.matches(folder / ref["file"], ref["sha256"])
            for ref in [previous["sources"], previous["city"], previous["routes"], *previous["tiles"].values()]
        ):
            data = city_facts.encoded(previous | base)
            write_bytes(folder / "manifest.json", data)
            city_facts.write_pointer(manifest_path, folder, data, stamp)
            print(f"Reused {len(previous['tiles'])} fact tiles")
            return
    sources = {"map": dict(source, licence=source["license"])}
    tiles = defaultdict(dict)
    cards = defaultdict(dict)
    for section in ("buildings", "geography"):
        for feature in scene[section]["features"]:
            p = feature["properties"]
            key = feature["id"]
            if section != "buildings" and key not in stories:
                continue
            x, y, r, t = shape(feature["geometry"]).bounds
            cell = frame.cell((x + r) / 2, (y + t) / 2)
            fields = {}
            if p.get("name"):
                fields["name"] = city_facts.fact(p["name"], status, "map", stamp)
            if p.get("floors"):
                fields["floors"] = city_facts.fact(dict(floors=p["floors"]), status, "map", stamp)
            tiles[cell][key] = fields
            if key not in stories:
                continue
            record = stories.pop(key)
            ref = record["source"]
            date.fromisoformat(ref["checked"])
            if not ref["name"] or not ref.get("license") or not record["lines"]:
                raise ValueError(f"Story {key} needs a named source, terms and lines")
            if status != "Synthetic":
                url = urlsplit(ref.get("url", ""))
                if url.scheme not in ("http", "https") or not url.hostname or url.username or url.password:
                    raise ValueError(f"Story {key} needs a public source URL")
            if any(
                not isinstance(line, list)
                or len(line) != 2
                or not all(isinstance(s, str) and s.strip() for s in line)
                for line in record["lines"]
            ):
                raise ValueError(f"Story {key} needs pairs of label and text")
            name = "story-" + key
            sources[name] = dict(ref, status=status, licence=ref["license"])
            cards[cell][key] = dict(
                story=[[*pair, name] for pair in record["lines"]], sources={name: sources[name]}
            )
    if stories:
        raise ValueError(f"Unmatched story IDs: {sorted(stories)}")
    city = dict(name=scene["title"], districts={}, cards=dict(version=2, sources=sources, transit={}))
    doc = city_facts.write_bundle(folder, base, tiles, {}, {}, city, sources, cards=cards)
    if cache:
        build_cache.save(cache / "facts", facts_key, doc)
    city_facts.write_pointer(manifest_path, folder, (folder / "manifest.json").read_bytes(), stamp)
    print(f"Facts for {sum(map(len, tiles.values()))} objects, {sum(map(len, cards.values()))} stories")
