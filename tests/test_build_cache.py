# SPDX-License-Identifier: GPL-3.0-or-later
"""Incremental district builds on fictional, local inputs."""

import json
import os
import shutil
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from test_cli import CityCommands

from harness import build_cache, stages
from harness.architecture import compile_architecture
from harness.context import ROOT, digest
from harness.landmark_generic import GENERIC


class RecipeCacheTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.folder = Path(temporary.name)
        self.source = self.folder / "harness"
        self.source.mkdir()
        (self.source / "recipe.py").write_text("# original\n")
        self.buildings = []
        self.entries = []
        for x, target in enumerate(("a", "b")):
            ring = [[x, 0], [x + 1, 0], [x + 1, 1], [x, 0]]
            self.buildings.append(
                dict(id=target, properties={}, geometry=dict(type="Polygon", coordinates=[ring]))
            )
            self.entries.append(
                dict(
                    target=target,
                    recipe="fixture",
                    params={"color": "#123456"},
                    evidence="Synthetic",
                    sources=[],
                )
            )
        self.calls = []

    def build(self):
        def fixture(model, frame):
            self.calls.append(frame["id"])
            model.box([0, 0, 0], [frame["width"], 1, 1], frame["params"]["color"])

        self.calls.clear()
        (self.folder / "models.json").write_text(json.dumps(self.entries))
        context = SimpleNamespace(
            config={"architecture_file": "models.json"},
            reference=self.folder.joinpath,
            bbox=[0, 0, 2, 1],
            build_cache=self.folder / build_cache.source_key(self.source),
        )
        with patch.dict(GENERIC, fixture=fixture):
            return compile_architecture(context, dict(features=self.buildings), dict(features=[]))

    def test_hit_does_not_run_recipes(self):
        first = self.build()
        self.assertEqual(self.calls, ["a", "b"])
        self.assertEqual(self.build(), first)
        self.assertEqual(self.calls, [])

    def test_only_edited_entry_misses(self):
        self.build()
        self.entries[1]["params"]["color"] = "#abcdef"
        self.assertEqual(self.build()[1]["parts"][0]["color"], "#abcdef")
        self.assertEqual(self.calls, ["b"])

    def test_footprint_changes_the_effective_frame(self):
        first = self.build()
        self.buildings[0]["geometry"]["coordinates"][0][1][0] = 1.5
        self.assertNotEqual(first, self.build())
        self.assertEqual(self.calls, ["a"])

    def test_source_edit_invalidates_even_if_size_is_unchanged(self):
        self.build()
        (self.source / "recipe.py").write_text("# modified\n")
        self.build()
        self.assertEqual(self.calls, ["a", "b"])

    def test_truncated_record_is_a_miss(self):
        self.build()
        next(self.folder.glob("*/models/*")).write_bytes(b"partial")
        self.build()
        self.assertEqual(len(self.calls), 1)


class TileCacheTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.folder = Path(temporary.name)
        self.root = self.folder / "cache"
        self.tile = dict(architecture=[], props={"architecture": {}}, bounds=None, render={}, unrendered={})

    def build(self, elevation=1, size=100, shared=None):
        with build_cache.TileWriter(self.folder, self.root, shared or {}) as writer:
            writer.start([0, 0], size)
            for x, z in enumerate([elevation, 2]):
                cell = (x, 0)
                terrain = {"elevations": [z]}
                if not writer.reuse(cell, self.tile, terrain):
                    writer.write(cell, {}, {"terrain": terrain}, {})
            writer.finish()
        return writer.hits

    def test_only_changed_window_misses(self):
        self.assertEqual(self.build(), 0)
        self.assertEqual(self.build(), 2)
        self.assertEqual(self.build(elevation=3), 1)

    def test_frame_and_shared_features_are_dependencies(self):
        self.build()
        self.assertEqual(self.build(size=200), 0)
        self.assertEqual(self.build(size=200, shared={"geography": "changed"}), 0)

    def test_missing_and_modified_files_are_repaired(self):
        self.build()
        render = next(self.folder.glob("tile-0-*.json"))
        props = next(self.folder.glob("props-1-*.json"))
        original = render.read_bytes()
        render.write_bytes(b"?" * len(original))
        props.unlink()
        self.assertEqual(self.build(), 0)
        self.assertEqual(render.read_bytes(), original)
        self.assertTrue(props.is_file())
        self.assertEqual(self.build(), 2)

    def test_interrupted_export_keeps_the_previous_receipt(self):
        self.build()
        with self.assertRaises(RuntimeError):
            with build_cache.TileWriter(self.folder, self.root, {}) as writer:
                writer.start([0, 0], 200)
                raise RuntimeError("interrupted")
        self.assertEqual(self.build(), 2)


class FactCacheTests(unittest.TestCase):
    def test_render_edit_refreshes_pointer_and_story_edit_rebuilds_records(self):
        from harness import city_facts, district_facts

        with tempfile.TemporaryDirectory() as temporary:
            folder = Path(temporary)
            source = dict(name="Fixture", status="Synthetic", date="2020-01-01", license="Test")
            config = dict(source=source, _directory=temporary, stories_file="stories.json")
            feature = dict(id="one", geometry=dict(type="Point", coordinates=[0, 0]), properties={})
            scene = dict(title="Fixture", buildings=dict(features=[feature]), geography=dict(features=[]))

            def build(render, story):
                manifest = dict(origin=[0, 0], tile_size_m=100, tiles=[render])
                (folder / "scene.json").write_text(json.dumps(manifest))
                record = dict(source=dict(source, checked=source["date"]), lines=[["Name", story]])
                (folder / "stories.json").write_text(json.dumps({"one": record}))
                district_facts.compile_facts(folder, scene, config, cache=folder / "cache")
                current = json.loads((folder / "scene.json").read_bytes())
                district_facts.check_files(folder, current)
                return json.loads((folder / "facts" / "manifest.json").read_bytes())

            with patch.object(city_facts, "write_bundle", wraps=city_facts.write_bundle) as write:
                first = build("blue", "First")
                changed = build("red", "First")
                self.assertEqual(write.call_count, 1)
                self.assertEqual(first["tiles"], changed["tiles"])
                self.assertNotEqual(first["scene"]["sha256"], changed["scene"]["sha256"])
                edited = build("red", "Second")
                self.assertEqual(write.call_count, 2)
                self.assertNotEqual(changed["tiles"], edited["tiles"])


class FileDependencyTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name).resolve()
        for name in ("profile", "sources", "shared", "library"):
            (self.root / name).mkdir()
            (self.root / name / "data.json").write_text("{}")

    def record(self, *opened):
        self.context = SimpleNamespace(
            cache=self.root / "sources",
            config={"_directory": str(self.root / "profile")},
            records={},
            fetch=lambda key: None,
        )
        with stages.Recorder(self.context) as recorder:
            for path in opened:
                with open(path) as stream:
                    stream.read()
            with open(self.context.reference("../shared/data.json")) as stream:
                stream.read()
        return stages.collect_dependencies(recorder, None)

    def rewrite(self, path, text):
        stat = path.stat()
        path.write_text(text)
        os.utime(path, ns=(stat.st_atime_ns, stat.st_mtime_ns))

    def test_source_cache_files_are_never_hashed(self):
        source = self.root / "sources" / "data.json"
        with patch.object(stages, "_file_digest", wraps=stages._file_digest) as hashed:
            dependencies = self.record(source, self.root / "profile" / "data.json")
            self.assertTrue(stages.dependencies_hold(dependencies, self.context, None))
            self.assertNotIn(source, [Path(call.args[0]) for call in hashed.call_args_list])
        self.assertTrue(dependencies["files"]["cache:data.json"].startswith("size:2:mtime:"))
        stat = source.stat()
        os.utime(source, ns=(stat.st_atime_ns, stat.st_mtime_ns + 10**9))
        self.assertFalse(stages.dependencies_hold(dependencies, self.context, None))

    def test_profile_and_catalogue_edits_that_keep_size_and_timestamp_are_seen(self):
        for name in ("profile", "shared"):
            path = self.root / name / "data.json"
            dependencies = self.record(self.root / "profile" / "data.json")
            self.assertTrue(stages.dependencies_hold(dependencies, self.context, None))
            self.rewrite(path, "[]")
            self.assertFalse(stages.dependencies_hold(dependencies, self.context, None))

    def test_only_folders_the_profile_refers_to_are_recorded(self):
        dependencies = self.record(self.root / "library" / "data.json", self.root / "profile" / "data.json")
        self.assertEqual(set(dependencies["files"]), {"config:data.json", "config:../shared/data.json"})


class DistrictCacheTests(CityCommands):
    def misses(self, name):
        report = json.loads((self.output / name / "stages.json").read_bytes())
        return {row["name"] for row in report["stages"] if not row["hit"]}

    def test_source_reference_and_frame_changes(self):
        folder = self.root / "profile"
        folder.mkdir()
        data = self.root / "data"
        data.mkdir()
        osm = data / "district.osm"
        sample = ROOT / "examples" / "orchard"
        shutil.copyfile(sample / osm.name, osm)
        config = json.loads((sample / "area.json").read_text())
        config.update(osm_file="../data/district.osm", terrain_file="../ground.json", facts=True)
        profile = folder / "area.json"
        profile.write_text(json.dumps(config))
        grid = dict(bbox=config["bbox"], columns=2, rows=2, source="Synthetic", datum="Local")
        ground = self.root / "ground.json"
        ground.write_text(json.dumps(dict(grid, elevations=[1] * 4)))
        self.build(profile, "--tiles")
        self.build(profile, "--tiles")
        self.assertFalse(self.misses("orchard"))

        # Neither the byte count nor the modification time changes.
        stat = osm.stat()
        osm.write_bytes(osm.read_bytes().replace(b"Orchard School", b"Fiction School"))
        self.assertEqual(osm.stat().st_size, stat.st_size)
        os.utime(osm, ns=(stat.st_atime_ns, stat.st_mtime_ns))
        self.build(profile, "--tiles")
        scene = self.output / "orchard" / "scene.json"
        self.assertIn(b"Fiction School", scene.read_bytes())
        ground.write_text(json.dumps(dict(grid, elevations=[3] * 4)))
        self.build(profile, "--tiles")
        self.assertEqual(json.loads(scene.read_bytes())["terrain"]["elevations"], [3] * 4)
        profile.write_text(json.dumps(dict(config, tile_size_m=40)))
        self.build(profile, "--tiles")
        bundle = self.output / "orchard-tiles"
        self.assertEqual(json.loads((bundle / "scene.json").read_bytes())["tile_size_m"], 40)
        self.cli("verify", bundle, "--against", scene)

    def test_damaged_receipts_and_outputs_recover(self):
        self.build("harbor", "--tiles")
        bundle = self.output / "harbor-tiles"

        def contents():
            return {p.relative_to(bundle): digest(p) for p in bundle.rglob("*.json")}

        expected = contents()
        stages = self.cache / ".stages" / "harbor"
        next(stages.glob("architecture/*/*.json.gz")).write_bytes(b"partial")
        next(stages.glob("terrain/*/*.deps.json")).write_text("{}")
        next(stages.glob("buildings/*/*.json.gz")).unlink()
        next((bundle / "facts").glob("facts-*.json")).write_bytes(b"damaged")
        next(bundle.glob("props-*.json")).unlink()
        self.build("harbor", "--tiles")
        self.assertEqual(self.misses("harbor"), {"architecture", "terrain", "buildings"})
        self.assertEqual(contents(), expected)
        self.build("harbor", "--tiles")
        self.assertFalse(self.misses("harbor"))

        # Bypassing the cache must neither read nor repair an old receipt.
        receipt = next(self.cache.rglob("tiles"))
        receipt.write_bytes(b"partial")
        log = self.build("harbor", "--tiles", "--no-stage-cache")
        self.assertNotIn("reused", log.lower())
        self.assertEqual(receipt.read_bytes(), b"partial")
        self.assertEqual(contents(), expected)
        count = len(json.loads((bundle / "scene.json").read_bytes())["tiles"])
        self.assertIn(f"0/{count} tile pairs reused", self.build("harbor", "--tiles"))
        self.assertIn(f"{count}/{count} tile pairs reused", self.build("harbor", "--tiles"))

    def test_competing_builds_publish_one_complete_district(self):
        folder = shutil.copytree(ROOT / "examples" / "orchard", self.root / "profile")
        config = json.loads((folder / "area.json").read_text())

        def build(size):
            path = folder / f"{size}.json"
            path.write_text(json.dumps(dict(config, tile_size_m=size, elevation_m=size, facts=True)))
            self.build(path, "--tiles", "--cache", self.root / f"cache-{size}")

        # Different profiles, caches and tile sets, but a single output.
        with ThreadPoolExecutor(max_workers=2) as pool:
            list(pool.map(build, [20, 25]))
        scene = self.output / "orchard"
        bundle = self.output / "orchard-tiles"
        self.cli("verify", scene)
        self.cli("verify", bundle, "--against", scene)
        size = json.loads((bundle / "scene.json").read_bytes())["tile_size_m"]
        self.assertEqual(json.loads((scene / "scene.json").read_bytes())["terrain"]["elevations"], [size] * 4)
