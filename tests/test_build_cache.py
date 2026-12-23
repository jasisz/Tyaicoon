# SPDX-License-Identifier: GPL-3.0-or-later
"""Incremental district builds on fictional, local inputs."""

import functools
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from test_cli import CityCommands

from harness import build_cache, context, landmark_generic, model_overlaps
from harness.architecture import compile_architecture
from harness.context import ROOT, digest
from harness.landmark_generic import GENERIC
from harness.landmark_model import draw
from harness.stages import RECEIPTS, StageStore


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
        next(self.folder.glob("models/*")).write_bytes(b"partial")
        self.build()
        self.assertEqual(len(self.calls), 1)


    def test_a_recipe_of_the_engine_is_shared_by_its_versions_and_checkouts(self):
        tower = dict(tiers=[dict(plan="square", width_m=4, height_m=9, color="#eed8a6")], cap=dict(kind="spire", height_m=5, color="#306360"))
        for entry in self.entries:
            entry.update(recipe="tiered_tower", params=dict(towers=[tower]))
        with patch("harness.architecture.draw", wraps=draw) as drawn:
            first = self.build()
            self.assertEqual(drawn.call_count, 2)
            (self.source / "recipe.py").write_text("# modified\n")
            self.assertEqual(self.build(), first)
            self.assertEqual(drawn.call_count, 2)

    def test_nothing_is_stored_after_an_engine_edit_in_the_middle_of_a_build(self):
        with patch.object(build_cache, "engine_edited", return_value=True):
            self.build()
        self.assertFalse((self.folder / "models").exists())
        self.build()
        self.assertEqual(self.calls, ["a", "b"])


class EditedEngineTests(unittest.TestCase):
    """An edit after the process started, before a recipe is first looked up. Each case is a process on a small engine of
    its own: the real modules of the cache, and one recipe."""

    SCRIPT = """
import sys, time
from pathlib import Path
from harness import build_cache, context
sys.path.insert(0, {outside!r})
from {module} import draw
recipe, root = Path(sys.modules[draw.__module__].__file__), Path({cache!r}) / "town" / ("e" * 64)
if {edit!r} is not None:
    while time.time_ns() <= context.STARTED + 10**7:
        pass
    if {known!r}:
        print(build_cache.cached(root, draw, ["test"], draw))
    recipe.write_text({edit!r})
print(build_cache.cached(root, draw, ["test"], draw))
"""
    BLUE, RED = ('def draw():\n    return "%s"\n' % color for color in ("#0000ff", "#ff0000"))

    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.folder = Path(temporary.name).resolve()
        for name in ("harness", "outside"):
            (self.folder / name).mkdir()
        for name in ("__init__", "build_cache", "context", "city_defaults", "landmark_model"):
            shutil.copy(ROOT / "harness" / f"{name}.py", self.folder / "harness")

    def run_with(self, module, source, edit=None, known=False):
        path = self.folder / ("harness" if "." in module else "outside") / f"{module.rpartition('.')[2]}.py"
        path.write_text(source)
        script = self.SCRIPT.format(
            module=module, edit=edit, known=known, outside=str(self.folder / "outside"), cache=str(self.folder / "cache")
        )
        done = subprocess.run(
            [sys.executable, "-B", "-c", script], cwd=self.folder, capture_output=True, text=True, check=False
        )
        self.assertEqual(done.returncode, 0, done.stderr)
        return done.stdout.split()

    def test_the_build_keeps_to_the_code_it_loaded(self):
        for module in ("harness.sample_recipe", "sample_outside"):
            with self.subTest(module):
                self.assertEqual(self.run_with(module, self.BLUE), ["#0000ff"])
                stored = sorted((self.folder / "cache").rglob("*"))
                self.assertEqual(self.run_with(module, self.RED, edit=self.BLUE), ["#ff0000"])
                self.assertEqual(self.run_with(module, self.RED, edit="def draw("), ["#ff0000"])
                self.assertEqual(sorted((self.folder / "cache").rglob("*")), stored)

    def test_a_key_known_before_the_edit_still_names_the_code_that_runs(self):
        self.run_with("harness.sample_recipe", self.BLUE)
        self.assertEqual(
            self.run_with("harness.sample_recipe", self.RED, edit=self.BLUE, known=True), ["#ff0000", "#ff0000"]
        )
        self.assertEqual(self.run_with("harness.sample_recipe", self.BLUE), ["#0000ff"])


class HalfWrittenModuleTests(unittest.TestCase):
    def test_a_build_outlives_a_module_that_is_half_written_while_it_runs(self):
        with tempfile.TemporaryDirectory() as folder:
            folder = Path(folder).resolve()
            for part in ("harness", "examples", "deploy"):
                shutil.copytree(ROOT / part, folder / "engine" / part, ignore=shutil.ignore_patterns("__pycache__"))
            script = """
import sys, time
from harness import cli, context, stages
started, run = context.STARTED, stages.Recorder.__exit__
def edit(self, *error):
    while time.time_ns() <= started + 10**7:
        pass
    for path in context.HARNESS.glob("*.py"):
        # Modules that are loaded already: one that is imported later would really be broken.
        if f"harness.{path.stem}" in sys.modules and "def half(" not in path.read_text():
            path.write_text(path.read_text() + "\\ndef half(")
    return run(self, *error)
stages.Recorder.__exit__ = edit
sys.argv = ["city", "build", "harbor", "--output", sys.argv[1]]
cli.main()
"""
            done = subprocess.run(
                [sys.executable, "-B", "-c", script, str(folder / "out")],
                cwd=folder / "engine",
                env=dict(os.environ, CITY_CACHE=str(folder / "cache")),
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(done.returncode, 0, done.stderr[-2000:])
            self.assertIn("edited during this build", done.stderr)
            self.assertTrue((folder / "out/harbor/scene.json").is_file())


class CodeKeyTests(unittest.TestCase):
    """Which edits a cached result survives, on an engine of three modules."""

    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.addCleanup(build_cache._module.cache_clear)
        self.folder = Path(temporary.name)
        self.write(__init__="", recipe="def fixture():\n    from . import shapes\n", shapes="WIDTH = 1\n", signs="A = 1\n")

    def write(self, **modules):
        for name, text in modules.items():
            (self.folder / f"{name}.py").write_text(text)
        build_cache._module.cache_clear()

    def key(self):
        return build_cache.reach_key(["recipe"], self.folder)

    def test_only_an_edit_within_reach_changes_the_key(self):
        first = self.key()
        self.write(signs="A = 2\n")
        self.assertEqual(self.key(), first)
        self.write(shapes="WIDTH = 2\n")  # imported inside a function
        second = self.key()
        self.assertNotEqual(second, first)
        with patch.object(build_cache.shapely, "geos_version", (0, 0, 0)):
            self.assertNotEqual(self.key(), second)

    def test_code_that_could_depend_on_something_else_has_no_key(self):
        for text in (
            "from pathlib import Path",
            "import os",
            "from . import missing",
            "from .. import other",
            "import harness.signs",
            "A = open('a')",
            "A = __import__('signs')",
            "import numpy as np\nA = np.random.rand()",
            "from numpy import loadtxt",
        ):
            self.write(shapes=text + "\n")
            self.assertIsNone(self.key(), text)

    def test_the_shipped_recipes_and_the_overlap_step_do_not_depend_on_the_whole_engine(self):
        # If this fails, look for a new import in a recipe module. Drawing needs landmark_model.py, not architecture.py.
        for function in (*GENERIC.values(), model_overlaps.settle):
            keys = {build_cache.function_key(function, engine) for engine in ("one", "two")}
            self.assertEqual(len(keys), 1, function.__qualname__)
        for function in (functools.partial(landmark_generic.tiered_tower), lambda: None, build_cache.cached):
            keys = {build_cache.function_key(function, engine) for engine in ("one", "two")}
            self.assertEqual(len(keys), 2)

    def test_an_edit_is_noticed_even_if_the_modification_time_is_kept(self):
        started = max(p.stat().st_ctime_ns for p in self.folder.iterdir())
        self.assertFalse(context.engine_edited(self.folder, started))
        path = self.folder / "signs.py"
        stat = path.stat()
        while time.time_ns() <= started + 10**7:
            pass
        path.write_text("A = 3\n")
        os.utime(path, ns=(stat.st_atime_ns, stat.st_mtime_ns))
        self.assertTrue(context.engine_edited(self.folder, started))


class PruneTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.store = StageStore(Path(temporary.name) / "stages")
        self.root = self.store.root / RECEIPTS

    def put(self, name, age):
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"x" * 100)
        os.utime(path, (time.time() - age,) * 2)
        return path

    def test_the_receipts_used_longest_ago_go_first_and_nothing_else_does(self):
        old = self.put("town/models/" + "a" * 64, 300)
        engine = self.put(f"town/{'b' * 64}/tiles", 200)
        recent = self.put("port/models/" + "c" * 64, 100)
        used = self.put("port/models/" + "d" * 64, -60)
        others = [self.put(name, 900) for name in ("town/models/notes.txt", "town/plan/tiles", "readme")]
        self.assertEqual(build_cache.prune(self.root, 400), dict(removed=0, bytes=0, total=400))
        self.assertEqual(build_cache.prune(self.root, 200, dry_run=True), dict(removed=2, bytes=200, total=200))
        self.assertTrue(old.exists())
        build_cache.prune(self.root, 200)
        self.assertEqual([p.exists() for p in (old, engine, recent, used)], [False, False, True, True])
        build_cache.prune(self.root, 0)
        self.assertEqual([p.exists() for p in (recent, used, *others)], [False, True, True, True, True])

    def test_only_the_exact_paths_of_receipts_are_removed(self):
        engine, key = "b" * 64, "a" * 64
        ours = [
            self.put(name, 500)
            for name in (
                f"town/models/{key}",
                f"town/{engine}/tiles",
                f"town/{engine}/facts",
                f"town/{engine}/models/{key}",  # as earlier versions kept them
                f"town/{engine}/settled/{key}",
            )
        ]
        others = [
            self.put(name, 900)
            for name in (
                f"town/{engine}/notes.txt",
                f"town/{engine}/debug/map.json",
                f"town/{engine}/debug/{key}",
                f"town/{engine}/models/notes.txt",
                f"town/{engine}/tiles.bak",
                f"town/notes/{key}",
                f"town/{key}",
                f"town/models/{key}.tmp",
                f"town/models/{key[1:]}",
                f"models/{key}",
                key,
            )
        ]
        elsewhere = self.root.parent / "elsewhere"
        elsewhere.mkdir()
        (elsewhere / key).write_bytes(b"x" * 100)
        os.utime(elsewhere / key, (1, 1))
        (self.root / "port").mkdir()
        (self.root / "port/models").symlink_to(elsewhere, target_is_directory=True)
        expected = dict(removed=len(ours), bytes=100 * len(ours), total=0)
        dry = build_cache.prune(self.root, 0, dry_run=True)
        self.assertEqual((dry["removed"], dry["bytes"]), (expected["removed"], expected["bytes"]))
        self.assertTrue(all(p.exists() for p in (*ours, *others)))
        self.assertEqual(build_cache.prune(self.root, 0), expected)
        self.assertFalse(any(p.exists() for p in ours))
        self.assertTrue(all(p.exists() for p in (*others, elsewhere / key)))

    def test_receipts_do_not_push_out_stage_entries(self):
        self.put("town/models/" + "a" * 64, 0)
        self.assertEqual(self.store.size(), 0)
        self.assertEqual(self.store.prune(0)["total"], 0)

    def test_an_empty_store_is_fine(self):
        self.assertEqual(build_cache.prune(self.root, 0)["removed"], 0)

    def test_reading_a_receipt_counts_as_use(self):
        path = self.put("town/models/" + "a" * 64, 0)
        build_cache.save(path, "key", [1])
        os.utime(path, (1, 1))
        self.assertEqual(build_cache.load(path, "key"), [1])
        self.assertGreater(path.stat().st_mtime, 1)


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

    def test_tiles_of_an_edited_engine_are_neither_read_nor_stored(self):
        self.build()
        with patch.object(build_cache, "engine_edited", return_value=True):
            self.assertEqual(self.build(), 0)
        self.assertEqual(self.build(), 2)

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


class CheckoutTests(unittest.TestCase):
    def test_an_edited_checkout_finds_the_models_of_another(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary).resolve()

            def build(checkout, **edits):
                folder = root / checkout
                if not folder.exists():
                    ignore = shutil.ignore_patterns("__pycache__")
                    for name in ("harness", "deploy", "examples"):
                        shutil.copytree(ROOT / name, folder / name, ignore=ignore)
                for name, text in edits.items():
                    with (folder / "harness" / f"{name}.py").open("a") as stream:
                        stream.write(text)
                command = [sys.executable, "-m", "harness.cli", "build", "harbor", "--tiles"]
                env = dict(os.environ, CITY_CACHE=str(root / "sources"), CITY_SOURCE_ROOTS="")
                command += ["--output", str(root / "build" / checkout)]
                subprocess.run(command, cwd=folder, env=env, capture_output=True, check=True)
                models = {p.name for p in (root / "sources" / ".stages" / RECEIPTS).glob("harbor/models/*")}
                files = (root / "build" / checkout).rglob("*.json")
                return models, {
                    p.relative_to(root / "build" / checkout): digest(p) for p in files if p.name != "stages.json"
                }

            models, files = build("one")
            self.assertTrue(models)
            self.assertEqual(build("two", retail="# An edit out of reach of every recipe\n"), (models, files))
            again, same = build("two", gabled_hall="# An edit within reach\n")
            self.assertTrue(again > models)
            self.assertEqual(same, files)


class DistrictCacheTests(CityCommands):
    def misses(self, name):
        report = json.loads((self.output / name / "stages.json").read_bytes())
        return {row["name"] for row in report["stages"] if not row["hit"]}

    def test_tile_size_change_rebuilds_the_bundle(self):
        folder = shutil.copytree(ROOT / "examples" / "orchard", self.root / "profile")
        profile = folder / "area.json"
        config = json.loads(profile.read_text())
        self.build(profile, "--tiles")
        profile.write_text(json.dumps(dict(config, tile_size_m=40)))
        self.build(profile, "--tiles")
        bundle = self.output / "orchard-tiles"
        self.assertEqual(json.loads((bundle / "scene.json").read_bytes())["tile_size_m"], 40)
        self.cli("verify", bundle, "--against", self.output / "orchard" / "scene.json")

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
